from pathlib import Path

from linters.protocol import (
    CliRuntimeError,
    build_clean_output_path,
    record_issue,
    strip_line_ending,
)


def is_interval_metadata_line(stripped_line: str) -> bool:
    return (
        stripped_line.startswith("#")
        or stripped_line == "track"
        or stripped_line.startswith(("track ", "track\t"))
        or stripped_line == "browser"
        or stripped_line.startswith(("browser ", "browser\t"))
    )


class IntervalLinter:
    """Linter and safe non-destructive fixer for BED, GFF, GFF3, and GTF interval files."""

    def __init__(
        self,
        file_path: Path,
        apply_fix: bool = False,
        output_target: Path | None = None,
        multiple_inputs: bool = False,
    ) -> None:
        self.file_path = file_path
        self.apply_fix = apply_fix
        self.output_target = output_target
        self.multiple_inputs = multiple_inputs

    def lint(self) -> dict[str, object]:
        issues_list: list[dict[str, object]] = []
        total_issue_counter = [0]

        file_extension = self.file_path.suffix.lower()
        is_bed_format = file_extension == ".bed"

        interval_count = 0
        chr_prefixed_count = 0
        plain_chrom_count = 0
        first_chr_prefixed_line = 0
        first_plain_chrom_line = 0

        try:
            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as input_handle:
                for line_number, raw_line in enumerate(input_handle, start=1):
                    cleaned_line, has_carriage_return = strip_line_ending(raw_line)
                    if has_carriage_return:
                        record_issue(
                            issues_list,
                            total_issue_counter,
                            "ERROR",
                            "CRLF_LINE_ENDING",
                            line_number,
                            "Line uses Windows CRLF (\\r\\n) line ending.",
                        )

                    stripped_line = cleaned_line.strip()
                    if not stripped_line or is_interval_metadata_line(stripped_line):
                        continue

                    if is_bed_format:
                        column_values = cleaned_line.split("\t") if "\t" in cleaned_line else cleaned_line.split()
                        if len(column_values) < 3:
                            record_issue(
                                issues_list,
                                total_issue_counter,
                                "ERROR",
                                "INVALID_COLUMN_COUNT",
                                line_number,
                                f"BED interval requires at least 3 columns, found {len(column_values)}.",
                            )
                            continue
                        chromosome_name = column_values[0].strip()
                        start_text = column_values[1].strip()
                        end_text = column_values[2].strip()
                    else:
                        column_values = cleaned_line.split("\t")
                        if len(column_values) != 9:
                            record_issue(
                                issues_list,
                                total_issue_counter,
                                "ERROR",
                                "INVALID_COLUMN_COUNT",
                                line_number,
                                f"GFF/GTF interval requires exactly 9 tab-separated columns, found {len(column_values)}.",
                            )
                            continue
                        chromosome_name = column_values[0].strip()
                        start_text = column_values[3].strip()
                        end_text = column_values[4].strip()

                    interval_count += 1
                    if chromosome_name.startswith("chr"):
                        chr_prefixed_count += 1
                        if first_chr_prefixed_line == 0:
                            first_chr_prefixed_line = line_number
                    else:
                        plain_chrom_count += 1
                        if first_plain_chrom_line == 0:
                            first_plain_chrom_line = line_number

                    try:
                        start_position = int(start_text)
                        end_position = int(end_text)
                    except ValueError:
                        record_issue(
                            issues_list,
                            total_issue_counter,
                            "ERROR",
                            "NON_NUMERIC_COORDINATE",
                            line_number,
                            f"Non-numeric interval coordinate(s): start='{start_text}', end='{end_text}'.",
                        )
                        continue

                    if is_bed_format:
                        if not (0 <= start_position < end_position):
                            record_issue(
                                issues_list,
                                total_issue_counter,
                                "ERROR",
                                "INVALID_COORDINATES",
                                line_number,
                                f"BED coordinates must satisfy 0 <= start < end, got start={start_position}, end={end_position}.",
                            )
                    else:
                        if not (1 <= start_position <= end_position):
                            record_issue(
                                issues_list,
                                total_issue_counter,
                                "ERROR",
                                "INVALID_COORDINATES",
                                line_number,
                                f"GFF/GTF coordinates must satisfy 1 <= start <= end, got start={start_position}, end={end_position}.",
                            )
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to read '{self.file_path}': {io_error}") from io_error

        if chr_prefixed_count > 0 and plain_chrom_count > 0:
            conflict_line = max(first_chr_prefixed_line, first_plain_chrom_line)
            record_issue(
                issues_list,
                total_issue_counter,
                "ERROR",
                "MIXED_CHR_PREFIX",
                conflict_line,
                f"Mixed chromosome naming convention ({chr_prefixed_count} 'chr'-prefixed vs {plain_chrom_count} plain).",
            )

        report_payload: dict[str, object] = {
            "format": "interval",
            "engine": "python",
            "stats": {
                "interval_count": interval_count,
                "chr_prefixed_count": chr_prefixed_count,
                "plain_chrom_count": plain_chrom_count,
            },
            "issues": issues_list,
            "total_issue_count": total_issue_counter[0],
        }
        if self.apply_fix:
            report_payload["fix_notes"] = self._fix_interval_file()
        return report_payload

    def _fix_interval_file(self) -> list[str]:
        output_path = build_clean_output_path(
            self.file_path,
            output_target=self.output_target,
            multiple_inputs=self.multiple_inputs,
        )
        file_extension = self.file_path.suffix.lower()
        is_bed_format = file_extension == ".bed"

        raw_lines: list[str] = []
        chr_prefixed_count = 0
        plain_chrom_count = 0
        manual_review_lines: list[int] = []

        try:
            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as input_handle:
                for line_number, raw_line in enumerate(input_handle, start=1):
                    cleaned_line, unused_has_carriage_return = strip_line_ending(raw_line)
                    raw_lines.append(cleaned_line)
                    stripped_line = cleaned_line.strip()
                    if not stripped_line or is_interval_metadata_line(stripped_line):
                        continue

                    column_values = (
                        (cleaned_line.split("\t") if "\t" in cleaned_line else cleaned_line.split())
                        if is_bed_format
                        else cleaned_line.split("\t")
                    )
                    if (is_bed_format and len(column_values) < 3) or (not is_bed_format and len(column_values) != 9):
                        manual_review_lines.append(line_number)
                        continue

                    chromosome_name = column_values[0].strip()
                    if chromosome_name.startswith("chr"):
                        chr_prefixed_count += 1
                    else:
                        plain_chrom_count += 1

                    start_text = column_values[1].strip() if is_bed_format else column_values[3].strip()
                    end_text = column_values[2].strip() if is_bed_format else column_values[4].strip()
                    try:
                        start_position = int(start_text)
                        end_position = int(end_text)
                        if is_bed_format and not (0 <= start_position < end_position):
                            manual_review_lines.append(line_number)
                        elif (not is_bed_format) and not (1 <= start_position <= end_position):
                            manual_review_lines.append(line_number)
                    except ValueError:
                        manual_review_lines.append(line_number)
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to read '{self.file_path}' during fix: {io_error}") from io_error

        prefer_chr_prefix = chr_prefixed_count >= plain_chrom_count
        normalized_prefix_count = 0

        try:
            with output_path.open("w", encoding="utf-8", newline="\n") as output_handle:
                for cleaned_line in raw_lines:
                    stripped_line = cleaned_line.strip()
                    if not stripped_line or is_interval_metadata_line(stripped_line):
                        output_handle.write(f"{cleaned_line}\n")
                        continue

                    if chr_prefixed_count > 0 and plain_chrom_count > 0:
                        delimiter_used = "\t" if ("\t" in cleaned_line or not is_bed_format) else " "
                        column_values = (
                            cleaned_line.split(delimiter_used) if delimiter_used == "\t" else cleaned_line.split()
                        )
                        if column_values:
                            chromosome_name = column_values[0].strip()
                            if prefer_chr_prefix and not chromosome_name.startswith("chr"):
                                column_values[0] = f"chr{chromosome_name}"
                                normalized_prefix_count += 1
                            elif (not prefer_chr_prefix) and chromosome_name.startswith("chr"):
                                column_values[0] = chromosome_name[3:]
                                normalized_prefix_count += 1
                            output_handle.write(f"{delimiter_used.join(column_values)}\n")
                            continue

                    output_handle.write(f"{cleaned_line}\n")
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to write '{output_path}': {io_error}") from io_error

        majority_style = "'chr'-prefixed" if prefer_chr_prefix else "plain"
        fix_notes = [
            f"[FIX] Wrote '{output_path}' (normalized_chr_prefixes={normalized_prefix_count} "
            f"to {majority_style} majority)."
        ]
        if manual_review_lines:
            line_preview = ", ".join(str(item_line) for item_line in manual_review_lines[:10])
            fix_notes.append(
                f"[MANUAL REVIEW] '{output_path}' still contains invalid/inverted coordinates or column errors "
                f"on line(s): {line_preview}. Coordinates are never auto-flipped."
            )
        return fix_notes
