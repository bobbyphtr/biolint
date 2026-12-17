from pathlib import Path
from typing import Protocol

MAX_REPORTED_ISSUES = 50
DEFAULT_OUTPUT_DIRECTORY = Path("outputs")


class CliRuntimeError(Exception):
    """Raised by linters and factory functions on runtime, IO, or scanner errors."""


class Linter(Protocol):
    """Single-method throwable protocol implemented by all format-specific linters."""

    def lint(self) -> dict[str, object]:
        """Run format checks (and optional safe fixes), raising CliRuntimeError on failure."""
        ...


def record_issue(
    issues_list: list[dict[str, object]],
    total_issue_counter: list[int],
    severity_level: str,
    issue_code: str,
    line_number: int,
    message_text: str,
) -> None:
    total_issue_counter[0] += 1
    if len(issues_list) < MAX_REPORTED_ISSUES:
        issues_list.append(
            {
                "severity": severity_level,
                "code": issue_code,
                "line": line_number,
                "message": message_text,
            }
        )


def strip_line_ending(raw_line: str) -> tuple[str, bool]:
    has_carriage_return = raw_line.endswith("\r\n") or raw_line.endswith("\r") or ("\r" in raw_line)
    cleaned_line = raw_line.rstrip("\r\n")
    return cleaned_line, has_carriage_return


def build_clean_output_path(
    file_path: Path,
    output_target: Path | None = None,
    multiple_inputs: bool = False,
) -> Path:
    """Resolve the --fix destination path, defaulting to outputs/<stem>.clean<ext>."""
    default_filename = f"{file_path.stem}.clean{file_path.suffix}"
    if output_target is None:
        DEFAULT_OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
        return DEFAULT_OUTPUT_DIRECTORY / default_filename

    looks_like_directory = (
        output_target.is_dir()
        or str(output_target).endswith(("/", "\\"))
        or output_target.suffix == ""
    )
    if looks_like_directory:
        if output_target.exists() and not output_target.is_dir():
            raise CliRuntimeError(f"Output path '{output_target}' is not a directory.")
        output_target.mkdir(parents=True, exist_ok=True)
        return output_target / default_filename

    if multiple_inputs:
        raise CliRuntimeError("When fixing multiple files, --output must be a directory path.")
    output_target.parent.mkdir(parents=True, exist_ok=True)
    return output_target


def fix_crlf_only_if_present(
    file_path: Path,
    file_format: str,
    output_target: Path | None = None,
    multiple_inputs: bool = False,
) -> list[str]:
    """Strip carriage returns into the clean output file only when CRLF endings exist."""
    has_any_carriage_return = False
    cleaned_lines: list[str] = []

    try:
        with file_path.open("r", encoding="utf-8", errors="replace", newline="") as input_handle:
            for raw_line in input_handle:
                cleaned_line, line_has_carriage_return = strip_line_ending(raw_line)
                if line_has_carriage_return:
                    has_any_carriage_return = True
                cleaned_lines.append(cleaned_line)
    except OSError as io_error:
        raise CliRuntimeError(f"Failed to read '{file_path}' during fix: {io_error}") from io_error

    fix_notes: list[str] = []
    if has_any_carriage_return:
        output_path = build_clean_output_path(
            file_path,
            output_target=output_target,
            multiple_inputs=multiple_inputs,
        )
        try:
            with output_path.open("w", encoding="utf-8", newline="\n") as output_handle:
                for cleaned_line in cleaned_lines:
                    output_handle.write(f"{cleaned_line}\n")
        except OSError as io_error:
            raise CliRuntimeError(f"Failed to write '{output_path}': {io_error}") from io_error
        fix_notes.append(f"[FIX] Stripped CRLF/CR line endings into '{output_path}'.")
    else:
        fix_notes.append(f"[FIX] No CRLF line endings found in '{file_path}'; no clean copy written.")

    fix_notes.append(
        f"[MANUAL REVIEW] Destructive {file_format.upper()} ambiguities "
        "(truncated reads, quality-length mismatches, duplicate IDs, inconsistent columns, "
        "and Excel-corrupted gene dates) are NOT auto-guessed and require manual inspection."
    )
    return fix_notes
