#include <ctype.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

#define MAX_REPORTED_ISSUES 50
#define INITIAL_HEADER_CAPACITY 64

typedef enum {
    ISSUE_CRLF_LINE_ENDING,
    ISSUE_DATA_BEFORE_HEADER,
    ISSUE_EMPTY_HEADER,
    ISSUE_LEADING_HEADER_SPACE,
    ISSUE_EMPTY_SEQUENCE,
    ISSUE_UNEVEN_LINE_WRAP,
    ISSUE_ILLEGAL_CHARACTER,
    ISSUE_DUPLICATE_HEADER_ID
} FastaIssueCode;

static const char *const ISSUE_CODE_NAMES[] = {
    [ISSUE_CRLF_LINE_ENDING]     = "CRLF_LINE_ENDING",
    [ISSUE_DATA_BEFORE_HEADER]   = "DATA_BEFORE_HEADER",
    [ISSUE_EMPTY_HEADER]         = "EMPTY_HEADER",
    [ISSUE_LEADING_HEADER_SPACE] = "LEADING_HEADER_SPACE",
    [ISSUE_EMPTY_SEQUENCE]       = "EMPTY_SEQUENCE",
    [ISSUE_UNEVEN_LINE_WRAP]     = "UNEVEN_LINE_WRAP",
    [ISSUE_ILLEGAL_CHARACTER]    = "ILLEGAL_CHARACTER",
    [ISSUE_DUPLICATE_HEADER_ID]  = "DUPLICATE_HEADER_ID"
};

typedef struct {
    FastaIssueCode code;
    size_t line_number;
    char message[256];
} LintIssue;

typedef struct {
    size_t sequence_count;
    size_t total_base_count;
    size_t gc_base_count;
    LintIssue issues[MAX_REPORTED_ISSUES];
    size_t stored_issue_count;
    size_t total_issue_count;
} ScanReport;

typedef struct {
    char *identifier;
    size_t line_number;
} HeaderEntry;

typedef struct {
    HeaderEntry *header_entries;
    size_t header_count;
    size_t header_capacity;
    bool seen_first_header;
    bool current_record_has_bases;
    size_t current_header_line_number;
    size_t expected_wrap_width;
    size_t previous_sequence_line_length;
    size_t previous_sequence_line_number;
    bool has_previous_sequence_line;
} ParserState;

static void record_issue(ScanReport *report, FastaIssueCode issue_code, size_t line_number, const char *issue_message) {
    if (report->stored_issue_count < MAX_REPORTED_ISSUES) {
        LintIssue *target_issue = &report->issues[report->stored_issue_count];
        target_issue->code = issue_code;
        target_issue->line_number = line_number;
        snprintf(target_issue->message, sizeof(target_issue->message), "%s", issue_message);
        report->stored_issue_count++;
    }
    report->total_issue_count++;
}

static bool append_header_entry(
    ParserState *parser_state,
    const char *identifier_start,
    size_t identifier_length,
    size_t line_number
) {
    if (parser_state->header_count == parser_state->header_capacity) {
        size_t next_capacity = (parser_state->header_capacity == 0) ? INITIAL_HEADER_CAPACITY : (parser_state->header_capacity * 2);
        HeaderEntry *resized_array = (HeaderEntry *)realloc(parser_state->header_entries, next_capacity * sizeof(HeaderEntry));
        if (resized_array == NULL) {
            return false;
        }
        parser_state->header_entries = resized_array;
        parser_state->header_capacity = next_capacity;
    }

    char *copied_identifier = (char *)malloc(identifier_length + 1);
    if (copied_identifier == NULL) {
        return false;
    }
    memcpy(copied_identifier, identifier_start, identifier_length);
    copied_identifier[identifier_length] = '\0';

    parser_state->header_entries[parser_state->header_count].identifier = copied_identifier;
    parser_state->header_entries[parser_state->header_count].line_number = line_number;
    parser_state->header_count++;
    return true;
}

/* Sort by identifier first, then line number so the earliest occurrence comes first. */
static int compare_header_entries(const void *first_pointer, const void *second_pointer) {
    const HeaderEntry *first_entry = (const HeaderEntry *)first_pointer;
    const HeaderEntry *second_entry = (const HeaderEntry *)second_pointer;
    int name_comparison = strcmp(first_entry->identifier, second_entry->identifier);
    if (name_comparison != 0) {
        return name_comparison;
    }
    if (first_entry->line_number < second_entry->line_number) {
        return -1;
    }
    return (first_entry->line_number > second_entry->line_number) ? 1 : 0;
}

static void check_duplicate_headers(ScanReport *report, ParserState *parser_state) {
    if (parser_state->header_count < 2) {
        return;
    }
    qsort(parser_state->header_entries, parser_state->header_count, sizeof(HeaderEntry), compare_header_entries);

    size_t first_occurrence_line = parser_state->header_entries[0].line_number;
    for (size_t header_index = 1; header_index < parser_state->header_count; header_index++) {
        HeaderEntry *current_entry = &parser_state->header_entries[header_index];
        HeaderEntry *previous_entry = &parser_state->header_entries[header_index - 1];
        if (strcmp(current_entry->identifier, previous_entry->identifier) == 0) {
            char message_buffer[256];
            snprintf(
                message_buffer,
                sizeof(message_buffer),
                "Duplicate sequence ID '%s' (first seen on line %zu)",
                current_entry->identifier,
                first_occurrence_line
            );
            record_issue(report, ISSUE_DUPLICATE_HEADER_ID, current_entry->line_number, message_buffer);
        } else {
            first_occurrence_line = current_entry->line_number;
        }
    }
}

static void free_header_entries(ParserState *parser_state) {
    for (size_t header_index = 0; header_index < parser_state->header_count; header_index++) {
        free(parser_state->header_entries[header_index].identifier);
    }
    free(parser_state->header_entries);
}

static bool is_valid_iupac_character(unsigned char nucleotide_char) {
    return (nucleotide_char >= 'A' && nucleotide_char <= 'Z') ||
           (nucleotide_char >= 'a' && nucleotide_char <= 'z') ||
           nucleotide_char == '*' ||
           nucleotide_char == '-';
}

static void print_json_escaped_string(const char *raw_text) {
    putchar('"');
    for (size_t char_index = 0; raw_text[char_index] != '\0'; char_index++) {
        unsigned char current_byte = (unsigned char)raw_text[char_index];
        switch (current_byte) {
            case '"':  fputs("\\\"", stdout); break;
            case '\\': fputs("\\\\", stdout); break;
            case '\b': fputs("\\b", stdout);  break;
            case '\f': fputs("\\f", stdout);  break;
            case '\n': fputs("\\n", stdout);  break;
            case '\r': fputs("\\r", stdout);  break;
            case '\t': fputs("\\t", stdout);  break;
            default:
                if (current_byte < 0x20) {
                    printf("\\u%04x", (unsigned int)current_byte);
                } else {
                    putchar((int)current_byte);
                }
                break;
        }
    }
    putchar('"');
}

static void print_json_report(const ScanReport *report) {
    double mean_sequence_length = (report->sequence_count > 0)
        ? ((double)report->total_base_count / (double)report->sequence_count)
        : 0.0;
    double gc_percent = (report->total_base_count > 0)
        ? (100.0 * (double)report->gc_base_count / (double)report->total_base_count)
        : 0.0;

    printf(
        "{\"format\":\"fasta\",\"engine\":\"c\","
        "\"stats\":{\"sequence_count\":%zu,\"total_base_count\":%zu,"
        "\"mean_sequence_length\":%.4f,\"gc_percent\":%.4f},\"issues\":[",
        report->sequence_count,
        report->total_base_count,
        mean_sequence_length,
        gc_percent
    );

    for (size_t issue_index = 0; issue_index < report->stored_issue_count; issue_index++) {
        const LintIssue *current_issue = &report->issues[issue_index];
        if (issue_index > 0) {
            putchar(',');
        }
        printf("{\"severity\":\"ERROR\",\"code\":");
        print_json_escaped_string(ISSUE_CODE_NAMES[current_issue->code]);
        printf(",\"line\":%zu,\"message\":", current_issue->line_number);
        print_json_escaped_string(current_issue->message);
        putchar('}');
    }

    printf("],\"total_issue_count\":%zu}\n", report->total_issue_count);
}

static bool handle_header_line(
    ScanReport *report,
    ParserState *parser_state,
    const char *line_buffer,
    size_t trimmed_length,
    size_t line_number
) {
    if (parser_state->seen_first_header && !parser_state->current_record_has_bases) {
        record_issue(report, ISSUE_EMPTY_SEQUENCE, parser_state->current_header_line_number, "Header is followed by another header with 0 sequence bases");
    }

    parser_state->seen_first_header = true;
    report->sequence_count++;
    parser_state->current_header_line_number = line_number;
    parser_state->current_record_has_bases = false;
    parser_state->expected_wrap_width = 0;
    parser_state->previous_sequence_line_length = 0;
    parser_state->previous_sequence_line_number = 0;
    parser_state->has_previous_sequence_line = false;

    if (trimmed_length > 1 && (line_buffer[1] == ' ' || line_buffer[1] == '\t')) {
        record_issue(report, ISSUE_LEADING_HEADER_SPACE, line_number, "Whitespace immediately follows '>' in header line");
    }

    size_t token_start = 1;
    while (token_start < trimmed_length && isspace((unsigned char)line_buffer[token_start])) {
        token_start++;
    }
    if (token_start >= trimmed_length) {
        record_issue(report, ISSUE_EMPTY_HEADER, line_number, "Header line has empty sequence identifier");
        return true;
    }

    size_t token_end = token_start;
    while (token_end < trimmed_length && !isspace((unsigned char)line_buffer[token_end])) {
        token_end++;
    }
    if (!append_header_entry(parser_state, line_buffer + token_start, token_end - token_start, line_number)) {
        fprintf(stderr, "Error: out of memory while storing header IDs\n");
        return false;
    }
    return true;
}

static void handle_sequence_line(
    ScanReport *report,
    ParserState *parser_state,
    const char *line_buffer,
    size_t trimmed_length,
    size_t line_number
) {
    if (!parser_state->seen_first_header) {
        record_issue(report, ISSUE_DATA_BEFORE_HEADER, line_number, "Non-empty sequence or data line appears before first '>' header");
        return;
    }

    /* Validate the prior sequence line now that we know it was non-final. */
    if (parser_state->has_previous_sequence_line && parser_state->previous_sequence_line_length != parser_state->expected_wrap_width) {
        char message_buffer[256];
        snprintf(
            message_buffer,
            sizeof(message_buffer),
            "Non-final sequence line length %zu differs from established wrap width %zu",
            parser_state->previous_sequence_line_length,
            parser_state->expected_wrap_width
        );
        record_issue(report, ISSUE_UNEVEN_LINE_WRAP, parser_state->previous_sequence_line_number, message_buffer);
    }

    if (parser_state->expected_wrap_width == 0) {
        parser_state->expected_wrap_width = trimmed_length;
    }
    parser_state->previous_sequence_line_length = trimmed_length;
    parser_state->previous_sequence_line_number = line_number;
    parser_state->has_previous_sequence_line = true;
    parser_state->current_record_has_bases = true;

    bool reported_illegal_on_line = false;
    for (size_t char_index = 0; char_index < trimmed_length; char_index++) {
        unsigned char nucleotide_char = (unsigned char)line_buffer[char_index];
        if (!is_valid_iupac_character(nucleotide_char)) {
            if (!reported_illegal_on_line) {
                char message_buffer[256];
                if (nucleotide_char >= 0x20 && nucleotide_char <= 0x7e) {
                    snprintf(message_buffer, sizeof(message_buffer), "Illegal character '%c' at column %zu", (char)nucleotide_char, char_index + 1);
                } else {
                    snprintf(message_buffer, sizeof(message_buffer), "Illegal non-printable byte 0x%02x at column %zu", (unsigned int)nucleotide_char, char_index + 1);
                }
                record_issue(report, ISSUE_ILLEGAL_CHARACTER, line_number, message_buffer);
                reported_illegal_on_line = true;
            }
            continue;
        }

        report->total_base_count++;
        if (nucleotide_char == 'G' || nucleotide_char == 'g' || nucleotide_char == 'C' || nucleotide_char == 'c') {
            report->gc_base_count++;
        }
    }
}

static bool scan_fasta_file(FILE *input_file, const char *fasta_file_path, ScanReport *report) {
    ParserState parser_state;
    memset(&parser_state, 0, sizeof(parser_state));

    char *line_buffer = NULL;
    size_t line_capacity = 0;
    ssize_t line_byte_length = 0;
    size_t line_number = 0;
    bool scan_succeeded = true;

    while ((line_byte_length = getline(&line_buffer, &line_capacity, input_file)) != -1) {
        line_number++;
        size_t trimmed_length = (size_t)line_byte_length;
        bool had_newline = false;

        if (trimmed_length > 0 && line_buffer[trimmed_length - 1] == '\n') {
            had_newline = true;
            trimmed_length--;
            line_buffer[trimmed_length] = '\0';
        }
        if (had_newline && trimmed_length > 0 && line_buffer[trimmed_length - 1] == '\r') {
            record_issue(report, ISSUE_CRLF_LINE_ENDING, line_number, "Line ends with CRLF (\\r\\n)");
            trimmed_length--;
            line_buffer[trimmed_length] = '\0';
        }
        if (trimmed_length == 0) {
            continue;
        }

        if (line_buffer[0] == '>') {
            if (!handle_header_line(report, &parser_state, line_buffer, trimmed_length, line_number)) {
                scan_succeeded = false;
                break;
            }
        } else {
            handle_sequence_line(report, &parser_state, line_buffer, trimmed_length, line_number);
        }
    }

    if (scan_succeeded && ferror(input_file)) {
        fprintf(stderr, "Error: failed while reading '%s': %s\n", fasta_file_path, strerror(errno));
        scan_succeeded = false;
    }

    if (scan_succeeded) {
        if (parser_state.seen_first_header && !parser_state.current_record_has_bases) {
            record_issue(report, ISSUE_EMPTY_SEQUENCE, parser_state.current_header_line_number, "Header is followed by EOF with 0 sequence bases");
        }
        check_duplicate_headers(report, &parser_state);
    }

    free(line_buffer);
    free_header_entries(&parser_state);
    return scan_succeeded;
}

int main(int argument_count, char **argument_values) {
    if (argument_count != 2) {
        fprintf(stderr, "Usage: %s <fasta_file_path>\n", argument_values[0]);
        return 2;
    }

    const char *fasta_file_path = argument_values[1];
    FILE *input_file = fopen(fasta_file_path, "rb");
    if (input_file == NULL) {
        fprintf(stderr, "Error: cannot open file '%s': %s\n", fasta_file_path, strerror(errno));
        return 2;
    }

    ScanReport report;
    memset(&report, 0, sizeof(report));
    if (!scan_fasta_file(input_file, fasta_file_path, &report)) {
        fclose(input_file);
        return 2;
    }

    print_json_report(&report);
    fclose(input_file);
    return 0;
}
