from pathlib import Path

from linters.protocol import (
    CliRuntimeError,
    fix_crlf_only_if_present,
    record_issue,
    strip_line_ending,
)


class FastqLinter:
    """Linter and safe CRLF-only fixer for FASTQ sequencing files."""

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

        def report_issue(error_name: str, line_number: int, message: str) -> None:
            record_issue(
                issues_list,
                total_issue_counter,
                "ERROR",
                error_name,
                line_number,
                message,
            )

        read_count = 0
        total_base_count = 0
        record_line_offset = 0
        record_start_line_number = 0
        current_sequence_length = 0
        seen_read_identifiers: set[str] = set()

        try:
            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as input_handle:
                for line_number, raw_line in enumerate(input_handle, start=1):
                    cleaned_line, has_carriage_return = strip_line_ending(raw_line)
                    if has_carriage_return:
                        report_issue("CRLF_LINE_ENDING", line_number, "Line uses Windows CRLF (\\r\\n) line ending.")

                    match record_line_offset:
                        case 0:
                            record_start_line_number = line_number
                            read_count += 1
                            if not cleaned_line.startswith("@") or len(cleaned_line.strip()) <= 1:
                                report_issue("INVALID_FASTQ_HEADER", line_number, "FASTQ record header line must start with '@' followed by a read ID.")
                            else:
                                read_identifier = cleaned_line[1:].strip().split()[0]
                                if read_identifier in seen_read_identifiers:
                                    report_issue("DUPLICATE_READ_ID", line_number, f"Duplicate FASTQ read identifier '{read_identifier}'.")
                                else:
                                    seen_read_identifiers.add(read_identifier)
                            record_line_offset = 1

                        case 1:
                            current_sequence_length = len(cleaned_line)
                            total_base_count += current_sequence_length
                            record_line_offset = 2

                        case 2:
                            if not cleaned_line.startswith("+"):
                                report_issue("INVALID_FASTQ_SEPARATOR", line_number, "FASTQ separator line must start with '+'.")
                            record_line_offset = 3

                        case 3:
                            quality_length = len(cleaned_line)
                            if quality_length != current_sequence_length:
                                report_issue("QUALITY_LENGTH_MISMATCH", line_number, f"Quality string length ({quality_length}) does not match sequence length ({current_sequence_length}).")
                            record_line_offset = 0
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to read '{self.file_path}': {io_error}") from io_error

        if record_line_offset != 0:
            report_issue("TRUNCATED_FASTQ_RECORD", record_start_line_number, f"Incomplete FASTQ record starting at line {record_start_line_number} (expected 4 lines, got {record_line_offset}).")

        mean_read_length = round(total_base_count / read_count, 2) if read_count > 0 else 0.0

        report_payload: dict[str, object] = {
            "format": "fastq",
            "engine": "python",
            "stats": {
                "read_count": read_count,
                "total_base_count": total_base_count,
                "mean_read_length": mean_read_length,
            },
            "issues": issues_list,
            "total_issue_count": total_issue_counter[0],
        }
        if self.apply_fix:
            report_payload["fix_notes"] = fix_crlf_only_if_present(
                self.file_path,
                "fastq",
                output_target=self.output_target,
                multiple_inputs=self.multiple_inputs,
            )
        return report_payload
