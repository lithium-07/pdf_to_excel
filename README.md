# pdf_to_excel

A **foolproof, mathematically verified** Indian bank statement PDF-to-Excel converter built specifically for the 7 banks below—with **zero LLM required** for normal operation and an optional DeepSeek fallback safety net.

## Supported Banks

| Bank | Code | PDF Engine / Layout | Extra Cross-Checks Verified |
| :--- | :--- | :--- | :--- |
| **Axis Bank** | `axis` | OpenPDF boxed table | Opening & Closing Balance, Total Debits & Credits |
| **Canara Bank** | `canara` | Apache FOP grid table | Opening & Closing Balance |
| **HDFC Bank** | `hdfc` | PDFium coordinate layout | Opening, Closing, Total Debits/Credits, Dr/Cr Counts |
| **ICICI Bank** | `icici` | Multi-page content-stream table | Opening (`B/F`), Closing, **Per-Page Totals** on every page |
| **IndusInd Bank** | `indusind` | pdfmake grid table | Full balance chain + accounting equation |
| **RBL Bank** | `rbl` | JasperReports horizontal-grid (reverse order) | Opening, Closing, Dr/Cr Counts, negative sweep balances |
| **Union Bank of India** | `ubi` | JasperReports boxed table | Full balance chain + Total Record Count |

## Why Deterministic Parsers + Mathematical Reconciliation (Not LLM-First)?

1. **All 7 banks generate clean digital vector PDFs** (not scanned images). Generic Excel PDF importers break because multi-line narrations wrap vertically above/below centered dates (ICICI, Axis, RBL) or across lines (HDFC, Canara, UBI, IndusInd).
2. **100% Mathematical Proof on Every Row**: Every parsed statement is audited using exact `Decimal` arithmetic (`0.00` tolerance):
   - Every row `i`: `prev_balance - debit + credit == balance` (supporting both chronological and reverse-chronological statements like RBL).
   - Aggregate equation: `opening_balance - sum(debits) + sum(credits) == closing_balance`.
   - Statement-printed summary checks: Opening/Closing Balance, Total Debits/Credits, Debit/Credit Counts, Record Count, and ICICI per-page totals.
   - If even ₹0.01 or 1 row is missing, duplicated, or swapped, the tool flags the exact page and row (`FAIL`) and refuses to export silently in `--strict` mode.
3. **Fast, Free, and Private**: Parses 100+ page statements locally in seconds, costs $0, and never uploads sensitive financial statements to third-party APIs.
4. **Optional DeepSeek Safety Net (`--llm-fallback`)**: If a bank ever redesigns its PDF layout in the future—or you feed an unrecognized bank PDF—pass `--llm-fallback` with `DEEPSEEK_API_KEY` set. It re-parses **only the failing page(s)** and re-runs the exact same mathematical reconciliation check on the LLM's output.

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Optional: install DeepSeek / OpenAI-compatible fallback dependency
pip install -e ".[llm]"
```

## Usage

### Option 1: Drag-and-Drop Web UI (Recommended)

Launch the local web interface (opens in your browser, 100% offline/local — your bank statements never leave your machine):

```bash
pdf-to-excel-ui
```

- Drag and drop one or multiple bank statement PDFs at once
- Auto-detects each bank and shows instant **RECONCILED · 100%** audit proof (balance chain, opening/closing balance, totals, counts)
- Searchable live preview of parsed rows right in the browser
- Download individual `.xlsx` files or one **Combined Workbook** across all uploaded statements

Custom port or headless mode:
```bash
pdf-to-excel-ui --port 8765 --no-browser
```

### Option 2: Command-Line Interface

#### Convert a single bank statement PDF
```bash
pdf-to-excel statement.pdf -o statement.xlsx
```

#### Batch-convert an entire folder of statements (one Excel file per PDF)
```bash
pdf-to-excel ./statements/ -o ./excel_out/ --strict
```

#### Combine multiple bank statements into a single workbook
```bash
pdf-to-excel ./statements/ --combine -o all_banks.xlsx --strict
```
Produces:
- **`Audit Overview`**: One-line PASS/FAIL reconciliation summary per statement
- **`All Transactions`**: Unified chronological ledger across all banks
- **Per-bank tabs**: Dedicated formatted sheet per account with live Excel `=SUM(...)` formulas

#### Verify reconciliation only (no Excel written)
```bash
pdf-to-excel --verify-only ./statements/
```

#### Optional DeepSeek LLM fallback (only if a future bank template breaks)
```bash
export DEEPSEEK_API_KEY="sk-..."
pdf-to-excel new_bank.pdf -o new_bank.xlsx --llm-fallback --strict
```

### CLI Options
| Flag | Description |
| :--- | :--- |
| `-o, --output PATH` | Output `.xlsx` file (single / `--combine`) or directory (batch) |
| `--combine` | Merge multiple PDFs into one multi-sheet workbook |
| `--bank {axis,canara,hdfc,icici,indusind,rbl,ubi}` | Override automatic bank detection |
| `--keep-order` | Preserve native reverse-chronological order (e.g., RBL) instead of sorting oldest-to-newest |
| `--strict` | Exit with code `2` and skip writing Excel if any reconciliation check fails |
| `--verify-only` | Run parsing + mathematical audit without writing Excel |
| `--llm-fallback` | Opt-in DeepSeek/OpenAI-compatible page-level fallback |

## Running Tests

```bash
pip install -e ".[dev]"
pytest

# Also verify 100% reconciliation against your own local folder of bank PDFs:
BANK_STATEMENT_DIR=/path/to/your/pdfs pytest
```

## Privacy Note

`.gitignore` excludes all `*.pdf`, `*.xlsx`, `*.csv`, `.env`, and `samples/` files so personal bank statements are never accidentally committed to Git.
