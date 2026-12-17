#!/usr/bin/env python3
import argparse
from pathlib import Path
import sys

from linters import (
    CliRuntimeError,
    FastaLinter,
    FastqLinter,
    IntervalLinter,
    Linter,
    TableLinter,
)
from reporter import ReportPrinter

FASTA_EXTENSIONS = {".fa", ".fasta", ".fna", ".faa"}
FASTQ_EXTENSIONS = {".fq", ".fastq"}
INTERVAL_EXTENSIONS = {".bed", ".gff", ".gff3", ".gtf"}
TABLE_EXTENSIONS = {".csv", ".tsv"}


def create_linter(
    file_path: Path,
    apply_fix: bool,
    output_target: Path | None = None,
    multiple_inputs: bool = False,
) -> Linter:
    """Validate input path and return the concrete Linter matching the file extension."""
    if not file_path.exists():
        raise CliRuntimeError(f"Input file not found: '{file_path}'.")
    if not file_path.is_file():
        raise CliRuntimeError(f"Input path is not a regular file: '{file_path}'.")

    file_extension = file_path.suffix.lower()
    if file_extension in FASTA_EXTENSIONS:
        return FastaLinter(
            file_path=file_path,
            apply_fix=apply_fix,
            output_target=output_target,
            multiple_inputs=multiple_inputs,
        )
    if file_extension in FASTQ_EXTENSIONS:
        return FastqLinter(
            file_path=file_path,
            apply_fix=apply_fix,
            output_target=output_target,
            multiple_inputs=multiple_inputs,
        )
    if file_extension in INTERVAL_EXTENSIONS:
        return IntervalLinter(
            file_path=file_path,
            apply_fix=apply_fix,
            output_target=output_target,
            multiple_inputs=multiple_inputs,
        )
    if file_extension in TABLE_EXTENSIONS:
        return TableLinter(
            file_path=file_path,
            apply_fix=apply_fix,
            output_target=output_target,
            multiple_inputs=multiple_inputs,
        )
    raise CliRuntimeError(f"Unsupported file extension '{file_extension}' for '{file_path}'.")


def parse_cli_arguments(command_line_arguments: list[str] | None = None) -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser(
        prog="biolint.py",
        description="Universal pre-flight bioinformatics file linter (FASTA, FASTQ, BED/GFF/GTF, CSV/TSV).",
    )
    argument_parser.add_argument(
        "--fix",
        action="store_true",
        help="Write non-destructive cleaned outputs (default: outputs/<stem>.clean<ext>) without modifying originals.",
    )
    argument_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        metavar="OUTPUT_PATH",
        help="Custom output directory or file path for --fix cleaned files (default: outputs/).",
    )
    argument_parser.add_argument(
        "file_paths",
        nargs="+",
        metavar="file_path",
        help="One or more bioinformatics files to lint.",
    )
    return argument_parser.parse_args(command_line_arguments)


def main() -> int:
    parsed_arguments = parse_cli_arguments()
    resolved_paths = [Path(raw_path) for raw_path in parsed_arguments.file_paths]
    multiple_inputs = len(resolved_paths) > 1
    report_printer = ReportPrinter()

    try:
        total_error_files = 0
        total_issue_count = 0
        for file_path in resolved_paths:
            linter = create_linter(
                file_path,
                parsed_arguments.fix,
                output_target=parsed_arguments.output,
                multiple_inputs=multiple_inputs,
            )
            report_payload = linter.lint()
            report_printer.print_file_report(file_path, report_payload)

            file_issue_count = int(report_payload["total_issue_count"])
            total_issue_count += file_issue_count
            has_error_issue = any(
                issue_entry.get("severity") == "ERROR" for issue_entry in report_payload["issues"]
            ) or file_issue_count > 0
            if has_error_issue:
                total_error_files += 1

        if len(resolved_paths) > 1:
            passed_files = len(resolved_paths) - total_error_files
            report_printer.print_summary(
                len(resolved_paths),
                passed_files,
                total_error_files,
                total_issue_count,
            )

        return 1 if total_error_files > 0 else 0
    except CliRuntimeError as runtime_error:
        report_printer.print_error(str(runtime_error))
        return 2


if __name__ == "__main__":
    sys.exit(main())
