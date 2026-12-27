"""Command-line interface for pdf-to-excel."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .exporter import export_to_excel
from .models import ParsedStatement
from .parsers import PARSERS, parse_statement


def _collect_pdfs(inputs: list[str]) -> list[Path]:
    pdfs: list[Path] = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            pdfs.extend(sorted(p.glob("*.pdf")))
            pdfs.extend(sorted(p.glob("*.PDF")))
        elif p.is_file():
            pdfs.append(p)
        else:
            raise FileNotFoundError(f"Input path not found: {raw}")
    # Deduplicate preserving order
    seen: set[Path] = set()
    unique: list[Path] = []
    for p in pdfs:
        rp = p.resolve()
        if rp not in seen:
            seen.add(rp)
            unique.append(p)
    return unique


def _print_audit(stmt: ParsedStatement) -> None:
    rec = stmt.reconciliation
    meta = stmt.metadata
    status = "PASS" if (rec and rec.passed) else "FAIL"
    print(f"[{status}] {meta.source_file} -> {meta.bank_name} (A/c {meta.account_number or 'N/A'})")
    if rec:
        print(
            f"       Txns: {rec.transaction_count} "
            f"(Dr: {rec.computed_debit_count}, Cr: {rec.computed_credit_count}) | "
            f"Balance checks: {rec.row_checks_passed}/{rec.row_checks_total} | "
            f"Open: {rec.computed_opening_balance} | "
            f"Debits: {rec.computed_total_debits} | "
            f"Credits: {rec.computed_total_credits} | "
            f"Close: {rec.computed_closing_balance}"
        )
        for label, ok, detail in rec.summary_checks:
            mark = "OK" if ok else "MISMATCH"
            print(f"       - {label}: [{mark}] {detail}")
        for issue in rec.issues[:10]:
            print(f"       ! [{issue.severity}] {issue.code}: {issue.message}")
        if len(rec.issues) > 10:
            print(f"       ! ... and {len(rec.issues) - 10} more issues")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="pdf-to-excel",
        description="Convert Indian bank statement PDFs to verified Excel workbooks.",
    )
    ap.add_argument(
        "inputs",
        nargs="+",
        help="One or more PDF files or directories containing bank statement PDFs.",
    )
    ap.add_argument(
        "-o",
        "--output",
        help=(
            "Output .xlsx file (for single file or --combine) or output directory "
            "(for multiple PDFs). Defaults to <input_stem>.xlsx beside each PDF."
        ),
    )
    ap.add_argument(
        "--combine",
        action="store_true",
        help="Combine multiple PDF statements into a single multi-sheet Excel workbook.",
    )
    ap.add_argument(
        "--bank",
        choices=sorted(PARSERS.keys()),
        help="Override automatic bank detection.",
    )
    ap.add_argument(
        "--keep-order",
        action="store_true",
        help="Keep reverse-chronological order (e.g. RBL) instead of sorting oldest-to-newest.",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Exit with non-zero status and skip writing Excel if any reconciliation check fails.",
    )
    ap.add_argument(
        "--llm-fallback",
        action="store_true",
        help="Opt-in DeepSeek/OpenAI page-level fallback for unknown formats or failed pages.",
    )
    ap.add_argument(
        "--verify-only",
        action="store_true",
        help="Parse and verify reconciliation without writing Excel files.",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pdfs = _collect_pdfs(args.inputs)
    if not pdfs:
        print("No PDF files found.", file=sys.stderr)
        return 1

    statements: list[ParsedStatement] = []
    any_failed = False

    for pdf in pdfs:
        stmt = parse_statement(
            str(pdf),
            bank=args.bank,
            llm_fallback=args.llm_fallback,
        )
        _print_audit(stmt)
        statements.append(stmt)
        if not (stmt.reconciliation and stmt.reconciliation.passed):
            any_failed = True

    if args.strict and any_failed:
        print("\nStrict mode: aborting Excel export due to reconciliation failure.", file=sys.stderr)
        return 2

    if args.verify_only:
        return 2 if any_failed else 0

    chronological = not args.keep_order

    if args.combine or len(statements) == 1:
        if args.output:
            out_path = Path(args.output)
            if out_path.is_dir():
                out_path = out_path / (
                    "combined_statements.xlsx" if args.combine else f"{pdfs[0].stem}.xlsx"
                )
        else:
            out_path = Path("combined_statements.xlsx") if args.combine else pdfs[0].with_suffix(".xlsx")
        written = export_to_excel(statements, out_path, chronological=chronological)
        print(f"\nWrote: {written}")
    else:
        out_dir = Path(args.output) if args.output else None
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
        for pdf, stmt in zip(pdfs, statements):
            target = (out_dir / f"{pdf.stem}.xlsx") if out_dir else pdf.with_suffix(".xlsx")
            written = export_to_excel(stmt, target, chronological=chronological)
            print(f"Wrote: {written}")

    return 2 if any_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
