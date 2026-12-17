import json
from pathlib import Path
import subprocess

from linters.protocol import (
    CliRuntimeError,
    build_clean_output_path,
    strip_line_ending,
)


class FastaLinter:
    """Linter and safe non-destructive fixer for FASTA sequence files."""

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
        report_payload = self._lint_with_c_engine()
        if self.apply_fix:
            report_payload["fix_notes"] = self._fix_fasta_file()
        return report_payload

    def _lint_with_c_engine(self) -> dict[str, object]:
        scanner_binary_path = Path(__file__).resolve().parent.parent / "fastascan"
        if not scanner_binary_path.is_file():
            raise CliRuntimeError(
                f"Compiled C scanner not found at '{scanner_binary_path}'. Run 'make build' first."
            )

        completed_process = subprocess.run(
            [str(scanner_binary_path), str(self.file_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed_process.returncode != 0:
            stderr_output = completed_process.stderr.strip() or "fastascan failed without stderr output."
            raise CliRuntimeError(f"C scanner error for '{self.file_path}': {stderr_output}")

        try:
            parsed_report = json.loads(completed_process.stdout)
        except json.JSONDecodeError as decode_error:
            raise CliRuntimeError(
                f"Failed to parse JSON output from fastascan for '{self.file_path}': {decode_error}"
            ) from decode_error
        return parsed_report

    def _fix_fasta_file(self) -> list[str]:
        output_path = build_clean_output_path(
            self.file_path,
            output_target=self.output_target,
            multiple_inputs=self.multiple_inputs,
        )

        parsed_records: list[tuple[str, str]] = []
        current_header_text: str | None = None
        current_sequence_fragments: list[str] = []

        dropped_preamble_lines = 0
        dropped_empty_records = 0
        renamed_duplicate_count = 0
        stripped_illegal_char_count = 0
        identifier_counts: dict[str, int] = {}
        non_final_line_length_counts: dict[int, int] = {}

        def flush_record() -> None:
            nonlocal dropped_empty_records
            if current_header_text is None:
                return
            for non_final_fragment in current_sequence_fragments[:-1]:
                fragment_length = len(non_final_fragment)
                if fragment_length > 0:
                    non_final_line_length_counts[fragment_length] = (
                        non_final_line_length_counts.get(fragment_length, 0) + 1
                    )
            joined_sequence = "".join(current_sequence_fragments)
            if not joined_sequence:
                dropped_empty_records += 1
                return
            parsed_records.append((current_header_text, joined_sequence))

        try:
            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as input_handle:
                for raw_line in input_handle:
                    cleaned_line, unused_has_carriage_return = strip_line_ending(raw_line)
                    if not cleaned_line.strip():
                        continue

                    if cleaned_line.startswith(">"):
                        flush_record()
                        current_sequence_fragments = []
                        stripped_header_body = cleaned_line[1:].strip()
                        if not stripped_header_body:
                            base_identifier = f"unnamed_sequence_{len(parsed_records) + 1}"
                            description_suffix = ""
                        else:
                            header_tokens = stripped_header_body.split(None, 1)
                            base_identifier = header_tokens[0]
                            description_suffix = f" {header_tokens[1]}" if len(header_tokens) > 1 else ""

                        occurrence_number = identifier_counts.get(base_identifier, 0) + 1
                        identifier_counts[base_identifier] = occurrence_number
                        if occurrence_number > 1:
                            final_identifier = f"{base_identifier}_dup{occurrence_number}"
                            renamed_duplicate_count += 1
                        else:
                            final_identifier = base_identifier

                        current_header_text = f">{final_identifier}{description_suffix}"
                        continue

                    if current_header_text is None:
                        dropped_preamble_lines += 1
                        continue

                    filtered_characters: list[str] = []
                    for sequence_character in cleaned_line:
                        if ("A" <= sequence_character <= "Z") or ("a" <= sequence_character <= "z") or sequence_character in ("*", "-"):
                            filtered_characters.append(sequence_character.upper())
                        else:
                            stripped_illegal_char_count += 1
                    if filtered_characters:
                        current_sequence_fragments.append("".join(filtered_characters))
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to read '{self.file_path}' during fix: {io_error}") from io_error

        flush_record()

        detected_wrap_width: int | None = None
        if non_final_line_length_counts:
            detected_wrap_width = max(
                non_final_line_length_counts,
                key=lambda line_length: non_final_line_length_counts[line_length],
            )

        try:
            with output_path.open("w", encoding="utf-8", newline="\n") as output_handle:
                for header_line, full_sequence in parsed_records:
                    output_handle.write(f"{header_line}\n")
                    if detected_wrap_width is None:
                        output_handle.write(f"{full_sequence}\n")
                    else:
                        for offset_index in range(0, len(full_sequence), detected_wrap_width):
                            output_handle.write(
                                f"{full_sequence[offset_index:offset_index + detected_wrap_width]}\n"
                            )
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to write '{output_path}': {io_error}") from io_error

        wrap_label = f"{detected_wrap_width}bp" if detected_wrap_width is not None else "unwrapped"
        return [
            f"[FIX] Wrote '{output_path}' ({len(parsed_records)} records; wrap_width={wrap_label}, "
            f"dropped_preamble_lines={dropped_preamble_lines}, "
            f"dropped_empty_records={dropped_empty_records}, "
            f"renamed_duplicates={renamed_duplicate_count}, "
            f"stripped_illegal_chars={stripped_illegal_char_count})."
        ]
