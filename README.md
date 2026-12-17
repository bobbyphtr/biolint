# biolint

Zero-dependency pre-flight command-line linter and safe non-destructive fixer for core bioinformatics file formats (**FASTA**, **FASTQ**, **BED/GFF/GTF**, and **CSV/TSV**).

`biolint` pairs a compiled C streaming FASTA scanner (`fastascan.c`) with a modular Python 3 CLI and standard-library checkers to catch silent formatting bugs before downstream pipelines fail.

## Key Features

- **Four core formats behind one CLI:** FASTA (`.fa`, `.fasta`, `.fna`, `.faa`), FASTQ (`.fq`, `.fastq`), genomic intervals (`.bed`, `.gff`, `.gff3`, `.gtf`), and gene expression tables (`.csv`, `.tsv`).
- **Compiled C FASTA engine:** `fastascan` streams files in binary mode via `fopen(..., "rb")` and POSIX `getline`, computes summary stats (`sequence_count`, `total_base_count`, `mean_sequence_length`, `gc_percent`), and emits structured JSON to stdout.
- **Safe non-destructive `--fix`:** Never overwrites raw input files. By default, cleaned files are written to `outputs/<stem>.clean<ext>`, or to a custom directory/file via `-o` / `--output`. Ambiguous errors (Excel-mangled gene dates, inverted BED ranges, mismatched FASTQ quality lengths) are flagged under `[MANUAL REVIEW]` instead of guessed.
- **Pipeline-friendly exit codes:** `0` when all files pass, `1` when lint errors are found, and `2` on CLI, file, or runtime errors.
- **Zero external runtime dependencies:** Requires only `clang`, `make`, and Python 3.10+.

## Repository Layout

```text
biolint/
├── Makefile                    # Builds the compiled C FASTA scanner
├── biolint.py                  # CLI entry point and linter factory
├── fastascan.c                 # Streaming C FASTA scanner emitting JSON
├── reporter.py                 # ANSI-aware aligned CLI report printer
├── linters/
│   ├── __init__.py
│   ├── protocol.py             # Linter Protocol, CliRuntimeError, shared helpers
│   ├── fasta_linter.py         # C scanner JSON bridge + safe 8-rule FASTA fixer
│   ├── fastq_linter.py         # FASTQ checker + CRLF fixer
│   ├── interval_linter.py      # BED/GFF/GTF checker + majority chr fixer
│   └── table_linter.py         # CSV/TSV gene table checker + CRLF fixer
├── samples/
│   └── original_sample/        # Public test fixtures and provenance (SOURCES.md)
├── outputs/                    # Default destination for --fix cleaned files
├── .gitignore
└── README.md
```

## Build

Compile the C FASTA scanner first (builds cleanly with zero warnings using `clang`):

```bash
make build
```

To remove the compiled `fastascan` binary:

```bash
make clean
```

## Usage

Lint one or multiple files in a single run:

```bash
python3 biolint.py samples/original_sample/good.fasta
python3 biolint.py samples/original_sample/duplicates_no_spaces.fasta samples/original_sample/ce.fa
```

Run safe non-destructive fixes (writes `<stem>.clean<ext>` into `outputs/` by default):

```bash
python3 biolint.py --fix samples/original_sample/nucleotide_lib.fa
python3 biolint.py outputs/nucleotide_lib.clean.fa
```

Specify a custom output directory or output file path with `-o` / `--output`:

```bash
# Write multiple cleaned files into a custom directory
python3 biolint.py --fix -o custom_outputs/ \
  samples/original_sample/duplicates_no_spaces.fasta \
  samples/original_sample/broken_intervals.bed

# Write a single cleaned file to an explicit file path
python3 biolint.py --fix -o custom_outputs/repaired.fa \
  samples/original_sample/nucleotide_lib.fa
```

### Exit Codes

| Exit Code | Meaning |
| --- | --- |
| `0` | All input files passed with zero issues |
| `1` | One or more input files reported lint errors |
| `2` | CLI argument, missing file, or runtime error |

## Validation Rules & Safe Repairs

| Format | Engine | Checks Enforced | What `--fix` Safely Repairs |
| --- | --- | --- | --- |
| **FASTA** | C (`fastascan`) + Python fixer | `CRLF_LINE_ENDING`, `DATA_BEFORE_HEADER`, `EMPTY_HEADER`, `LEADING_HEADER_SPACE`, `EMPTY_SEQUENCE`, `ILLEGAL_CHARACTER`, `UNEVEN_LINE_WRAP`, `DUPLICATE_HEADER_ID` | Strips `\r\n`, drops preamble & empty records, trims/names headers, suffixes duplicate IDs (`_dup2`), removes non-IUPAC chars & uppercases bases, normalizes line wrapping while retaining the original wrap width (or unwrapped layout) |
| **FASTQ** | Python | `CRLF_LINE_ENDING`, `INVALID_FASTQ_HEADER`, `INVALID_FASTQ_SEPARATOR`, `QUALITY_LENGTH_MISMATCH`, `TRUNCATED_FASTQ_RECORD`, `DUPLICATE_READ_ID` | Strips `\r\n`; flags truncated/mismatched reads as `[MANUAL REVIEW]` |
| **BED / GFF / GTF** | Python | `CRLF_LINE_ENDING`, `INVALID_COLUMN_COUNT`, `NON_NUMERIC_COORDINATE`, `INVALID_COORDINATES`, `MIXED_CHR_PREFIX` | Normalizes mixed `chr` prefixes to majority style & strips `\r\n`; flags invalid coordinates as `[MANUAL REVIEW]` |
| **CSV / TSV** | Python | `CRLF_LINE_ENDING`, `INCONSISTENT_COLUMN_COUNT`, `DUPLICATE_ROW_ID`, `EXCEL_CORRUPTED_GENE` (e.g. `2-Sep`, `1-Mar`) | Strips `\r\n`; flags Excel-mangled genes and row errors as `[MANUAL REVIEW]` |

## Sample Datasets

Sample files in [samples/original_sample/](samples/original_sample/) include both valid references (such as the 1.06 MB *C. elegans* `ce.fa` genome from `samtools/htslib`) and broken inputs (such as Biopython's `nucleotide_lib.fa` with a duplicate `>RABGSTB` header, plus FASTA, FASTQ, BED, and CSV error cases). See [samples/original_sample/SOURCES.md](samples/original_sample/SOURCES.md) for full provenance and URLs.
