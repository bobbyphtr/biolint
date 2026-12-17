import csv
from pathlib import Path
import re

from linters.protocol import (
    CliRuntimeError,
    fix_crlf_only_if_present,
    record_issue,
    strip_line_ending,
)

EXCEL_MONTH_DAY_PATTERN = re.compile(
    r"^(?:\d{1,2}[-/](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[-/]\d{1,2}(?:[-/]\d{2,4})?)$",
    re.IGNORECASE,
)
EXCEL_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EXCEL_SLASH_DATE_PATTERN = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}$")
EXCEL_SCIENTIFIC_PATTERN = re.compile(r"^\d+(?:\.\d+)?[eE][+-]?\d+$")
GENE_COLUMN_NAME_PATTERN = re.compile(r"(?:gene|symbol|hgnc|locus|feature|orf)", re.IGNORECASE)
IDENTIFIER_COLUMN_NAME_PATTERN = re.compile(r"(?:^id$|_id$|^name$|_name$)", re.IGNORECASE)


def is_excel_corrupted_gene_value(cell_value: str) -> bool:
    """Detect date-mangled or scientific-notation strings characteristic of Excel gene corruption."""
    trimmed_value = cell_value.strip()
    if not trimmed_value:
        return False
    return bool(
        EXCEL_MONTH_DAY_PATTERN.match(trimmed_value)
        or EXCEL_ISO_DATE_PATTERN.match(trimmed_value)
        or EXCEL_SLASH_DATE_PATTERN.match(trimmed_value)
        or EXCEL_SCIENTIFIC_PATTERN.match(trimmed_value)
    )


def identify_gene_columns(header_values: list[str]) -> list[int]:
    matched_indices = [
        column_index
        for column_index, header_name in enumerate(header_values)
        if GENE_COLUMN_NAME_PATTERN.search(header_name.strip())
        or IDENTIFIER_COLUMN_NAME_PATTERN.search(header_name.strip())
    ]
    if matched_indices:
        return matched_indices
    return [0] if header_values else []


class TableLinter:
    """Linter and safe CRLF-only fixer for CSV and TSV gene expression tables."""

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
        delimiter_character = "\t" if file_extension == ".tsv" else ","

        try:
            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as raw_handle:
                for line_number, raw_line in enumerate(raw_handle, start=1):
                    unused_cleaned_line, has_carriage_return = strip_line_ending(raw_line)
                    if has_carriage_return:
                        record_issue(
                            issues_list,
                            total_issue_counter,
                            "ERROR",
                            "CRLF_LINE_ENDING",
                            line_number,
                            "Line uses Windows CRLF (\\r\\n) line ending.",
                        )

            row_count = 0
            expected_column_count = 0
            gene_column_indices: list[int] = []
            seen_row_identifiers: set[str] = set()
            header_processed = False
            previous_reader_line_number = 0

            with self.file_path.open("r", encoding="utf-8", errors="replace", newline="") as table_handle:
                table_reader = csv.reader(table_handle, delimiter=delimiter_character)
                for table_row in table_reader:
                    row_line_number = previous_reader_line_number + 1
                    previous_reader_line_number = table_reader.line_num

                    if not table_row or (len(table_row) == 1 and table_row[0].strip() == ""):
                        continue

                    if not header_processed:
                        header_processed = True
                        expected_column_count = len(table_row)
                        gene_column_indices = identify_gene_columns(table_row)
                        continue

                    row_count += 1
                    if len(table_row) != expected_column_count:
                        record_issue(
                            issues_list,
                            total_issue_counter,
                            "ERROR",
                            "INCONSISTENT_COLUMN_COUNT",
                            row_line_number,
                            f"Expected {expected_column_count} columns, found {len(table_row)}.",
                        )

                    first_column_value = table_row[0].strip()
                    if first_column_value:
                        if first_column_value in seen_row_identifiers:
                            record_issue(
                                issues_list,
                                total_issue_counter,
                                "ERROR",
                                "DUPLICATE_ROW_ID",
                                row_line_number,
                                f"Duplicate first-column identifier '{first_column_value}'.",
                            )
                        else:
                            seen_row_identifiers.add(first_column_value)

                    for column_index in gene_column_indices:
                        if column_index < len(table_row):
                            candidate_symbol = table_row[column_index].strip()
                            if is_excel_corrupted_gene_value(candidate_symbol):
                                record_issue(
                                    issues_list,
                                    total_issue_counter,
                                    "ERROR",
                                    "EXCEL_CORRUPTED_GENE",
                                    row_line_number,
                                    f"Possible Excel-corrupted gene symbol '{candidate_symbol}' in column {column_index + 1}.",
                                )
        except (OSError, csv.Error) as table_error:
            raise CliRuntimeError(f"Failed to read '{self.file_path}': {table_error}") from table_error

        report_payload: dict[str, object] = {
            "format": "table",
            "engine": "python",
            "stats": {
                "row_count": row_count,
                "column_count": expected_column_count,
            },
            "issues": issues_list,
            "total_issue_count": total_issue_counter[0],
        }
        if self.apply_fix:
            report_payload["fix_notes"] = fix_crlf_only_if_present(
                self.file_path,
                "table",
                output_target=self.output_target,
                multiple_inputs=self.multiple_inputs,
            )
        return report_payload
