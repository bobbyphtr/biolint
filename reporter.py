import os
from pathlib import Path
import sys

FILENAME_COLUMN_WIDTH = 42
ISSUE_CODE_COLUMN_WIDTH = 24
SUMMARY_DIVIDER_WIDTH = 74


class ReportPrinter:
    """Standardized Ruff-style CLI formatter for biolint reports and errors."""

    def __init__(self, use_color: bool | None = None) -> None:
        if use_color is None:
            no_color_set = bool(os.environ.get("NO_COLOR"))
            self.use_stdout_color = sys.stdout.isatty() and not no_color_set
            self.use_stderr_color = sys.stderr.isatty() and not no_color_set
        else:
            self.use_stdout_color = bool(use_color)
            self.use_stderr_color = bool(use_color)

    def _apply_ansi_style(self, text_value: str, ansi_code: str, color_enabled: bool) -> str:
        if not color_enabled:
            return text_value
        return f"\033[{ansi_code}m{text_value}\033[0m"

    def _style_pass_badge(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "1;32", self.use_stdout_color)

    def _style_fail_badge(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "1;31", self.use_stdout_color)

    def _style_bold(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "1", self.use_stdout_color)

    def _style_dim(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "2", self.use_stdout_color)

    def _style_cyan(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "36", self.use_stdout_color)

    def _style_yellow(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "33", self.use_stdout_color)

    def _style_green(self, text_value: str) -> str:
        return self._apply_ansi_style(text_value, "32", self.use_stdout_color)

    def format_stats_line(self, file_format: str, stats_mapping: dict[str, object]) -> str:
        if file_format == "fasta":
            sequence_count = int(stats_mapping.get("sequence_count", 0))
            total_base_count = int(stats_mapping.get("total_base_count", 0))
            mean_sequence_length = float(stats_mapping.get("mean_sequence_length", 0.0))
            gc_percent = float(stats_mapping.get("gc_percent", 0.0))
            return (
                f"{sequence_count:,} seqs · {total_base_count:,} bp · "
                f"mean {mean_sequence_length:,.2f} bp · GC {gc_percent:.2f}%"
            )
        if file_format == "fastq":
            read_count = int(stats_mapping.get("read_count", 0))
            total_base_count = int(stats_mapping.get("total_base_count", 0))
            mean_read_length = float(stats_mapping.get("mean_read_length", 0.0))
            return f"{read_count:,} reads · {total_base_count:,} bp · mean {mean_read_length:,.2f} bp"
        if file_format == "interval":
            interval_count = int(stats_mapping.get("interval_count", 0))
            chr_prefixed_count = int(stats_mapping.get("chr_prefixed_count", 0))
            plain_chrom_count = int(stats_mapping.get("plain_chrom_count", 0))
            return (
                f"{interval_count:,} intervals · {chr_prefixed_count:,} chr-prefixed · "
                f"{plain_chrom_count:,} plain"
            )
        if file_format == "table":
            row_count = int(stats_mapping.get("row_count", 0))
            column_count = int(stats_mapping.get("column_count", 0))
            return f"{row_count:,} rows · {column_count:,} columns"

        return ", ".join(f"{stat_name}={stat_value}" for stat_name, stat_value in stats_mapping.items())

    def compact_display_issues(self, issues_list: list[dict[str, object]]) -> list[tuple[str, str, str]]:
        """Collapse repeated CRLF_LINE_ENDING entries into one summary row while preserving order."""
        crlf_entries = [
            issue_entry for issue_entry in issues_list if issue_entry.get("code") == "CRLF_LINE_ENDING"
        ]
        crlf_line_numbers = [int(issue_entry["line"]) for issue_entry in crlf_entries]

        collapsed_crlf_row: tuple[str, str, str] | None = None
        if len(crlf_line_numbers) == 1:
            collapsed_crlf_row = (
                f"L{crlf_line_numbers[0]}",
                "CRLF_LINE_ENDING",
                str(crlf_entries[0]["message"]),
            )
        elif len(crlf_line_numbers) >= 2:
            sorted_crlf_lines = sorted(crlf_line_numbers)
            minimum_line = sorted_crlf_lines[0]
            maximum_line = sorted_crlf_lines[-1]
            crlf_count = len(crlf_line_numbers)
            is_contiguous_range = (
                len(set(sorted_crlf_lines)) == crlf_count
                and crlf_count == (maximum_line - minimum_line + 1)
            )
            if is_contiguous_range:
                line_label = f"L{minimum_line}-{maximum_line}"
            elif crlf_count <= 3:
                line_label = ",".join(f"L{line_item}" for line_item in sorted_crlf_lines)
            else:
                line_label = f"L{minimum_line}+"

            collapsed_crlf_row = (
                line_label,
                "CRLF_LINE_ENDING",
                f"Windows CRLF (\\r\\n) line endings ({crlf_count} lines)",
            )

        display_rows: list[tuple[str, str, str]] = []
        crlf_row_inserted = False
        for issue_entry in issues_list:
            issue_code = str(issue_entry["code"])
            if issue_code == "CRLF_LINE_ENDING":
                if not crlf_row_inserted and collapsed_crlf_row is not None:
                    display_rows.append(collapsed_crlf_row)
                    crlf_row_inserted = True
                continue
            line_number = int(issue_entry["line"])
            display_rows.append((f"L{line_number}", issue_code, str(issue_entry["message"])))

        return display_rows

    def print_file_report(self, file_path: Path, report_payload: dict[str, object]) -> None:
        issues_list = report_payload["issues"]
        total_issue_count = int(report_payload["total_issue_count"])
        file_format = str(report_payload["format"])
        engine_name = str(report_payload["engine"])

        status_passed = total_issue_count == 0
        styled_badge = self._style_pass_badge("PASS") if status_passed else self._style_fail_badge("FAIL")
        padded_filename = str(file_path).ljust(FILENAME_COLUMN_WIDTH)
        styled_filename = self._style_bold(padded_filename)

        engine_display = "C" if engine_name == "c" else engine_name.capitalize()
        format_label = f"{file_format.upper()} ({engine_display})"
        styled_format = self._style_dim(format_label)
        print(f"  {styled_badge}  {styled_filename}  {styled_format}")

        stats_line = self.format_stats_line(file_format, report_payload["stats"])
        print(f"        {self._style_dim(stats_line)}")

        display_rows = self.compact_display_issues(issues_list)
        if display_rows:
            longest_label_length = max(
                len(line_label) for line_label, unused_code, unused_message in display_rows
            )
            line_label_width = max(6, longest_label_length + 2)
            for line_label, issue_code, issue_message in display_rows:
                styled_line_label = self._style_cyan(line_label.ljust(line_label_width))
                code_padding = max(ISSUE_CODE_COLUMN_WIDTH, len(issue_code) + 2)
                styled_issue_code = self._style_yellow(issue_code.ljust(code_padding))
                print(f"        {styled_line_label}{styled_issue_code}{issue_message}")

        if total_issue_count > len(issues_list):
            omitted_count = total_issue_count - len(issues_list)
            omitted_text = f"... {omitted_count} additional issue(s) omitted (cap={len(issues_list)})"
            print(f"        {self._style_dim(omitted_text)}")

        for fix_note in report_payload.get("fix_notes", []):
            note_text = str(fix_note)
            if note_text.startswith("[FIX]"):
                styled_note = self._style_green(note_text)
            elif note_text.startswith("[MANUAL REVIEW]"):
                styled_note = self._style_yellow(note_text)
            else:
                styled_note = note_text
            print(f"        {styled_note}")

        print()

    def print_summary(
        self,
        total_file_count: int,
        passed_file_count: int,
        failed_file_count: int,
        total_issue_count: int,
    ) -> None:
        divider_line = "─" * SUMMARY_DIVIDER_WIDTH
        print(f"  {self._style_dim(divider_line)}")
        file_word = "file" if total_file_count == 1 else "files"
        issue_word = "issue" if total_issue_count == 1 else "issues"
        summary_text = (
            f"Summary: {total_file_count} {file_word} checked · "
            f"{passed_file_count} passed · {failed_file_count} failed "
            f"({total_issue_count} total {issue_word})"
        )
        print(f"  {summary_text}")

    def print_error(self, error_message: str) -> None:
        styled_prefix = self._apply_ansi_style("Error:", "1;31", self.use_stderr_color)
        print(f"{styled_prefix} {error_message}", file=sys.stderr)
