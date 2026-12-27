"""Local drag-and-drop web UI backend powered by FastAPI.

All PDF parsing, mathematical reconciliation, and Excel generation happen
100% locally in temporary files that are cleaned up on server shutdown.
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import tempfile
import uuid
import webbrowser
from pathlib import Path
from threading import Timer
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .exporter import export_to_excel
from .models import ParsedStatement
from .parsers import PARSERS, parse_statement

_STATIC_DIR = Path(__file__).parent / "static"

# Session workspace for generated Excel downloads (auto-cleaned on process exit)
_WORK_DIR = Path(tempfile.mkdtemp(prefix="pdf_to_excel_ui_"))
atexit.register(lambda: shutil.rmtree(_WORK_DIR, ignore_errors=True))

# Maps download_id -> (file_path, download_filename)
_DOWNLOAD_REGISTRY: dict[str, tuple[Path, str]] = {}

app = FastAPI(
    title="Statement Ledger — PDF to Excel",
    description="Local Indian bank statement PDF-to-Excel converter with exact balance reconciliation.",
    version="0.1.0",
)

if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


def _serialize_statement(
    stmt: ParsedStatement,
    download_id: str,
    download_name: str,
    chronological: bool,
    preview_limit: int = 100,
) -> dict:
    meta = stmt.metadata
    rec = stmt.reconciliation
    txns = (
        list(reversed(stmt.transactions))
        if (chronological and meta.order == "reverse")
        else list(stmt.transactions)
    )

    preview_rows = [
        {
            "sno": idx,
            "txn_date": t.txn_date.isoformat(),
            "value_date": t.value_date.isoformat() if t.value_date else "",
            "txn_time": t.txn_time,
            "narration": t.narration,
            "ref_no": t.ref_no,
            "mode_or_branch": t.mode_or_branch,
            "debit": f"{t.debit:.2f}" if t.debit > 0 else "",
            "credit": f"{t.credit:.2f}" if t.credit > 0 else "",
            "balance": f"{t.balance:.2f}" if t.balance is not None else "",
            "page_number": t.page_number,
        }
        for idx, t in enumerate(txns[:preview_limit], start=1)
    ]

    return {
        "source_file": meta.source_file,
        "bank_code": meta.bank_code,
        "bank_name": meta.bank_name,
        "account_holder": meta.account_holder,
        "account_number": meta.account_number,
        "ifsc": meta.ifsc,
        "currency": meta.currency,
        "period_from": meta.period_from.isoformat() if meta.period_from else None,
        "period_to": meta.period_to.isoformat() if meta.period_to else None,
        "native_order": meta.order,
        "total_pages": meta.total_pages,
        "parser_used": stmt.parser_used,
        "download_id": download_id,
        "download_name": download_name,
        "reconciliation": {
            "passed": rec.passed if rec else False,
            "transaction_count": rec.transaction_count if rec else len(txns),
            "debit_count": rec.computed_debit_count if rec else 0,
            "credit_count": rec.computed_credit_count if rec else 0,
            "opening_balance": str(rec.computed_opening_balance) if (rec and rec.computed_opening_balance is not None) else None,
            "closing_balance": str(rec.computed_closing_balance) if (rec and rec.computed_closing_balance is not None) else None,
            "total_debits": str(rec.computed_total_debits) if rec else "0.00",
            "total_credits": str(rec.computed_total_credits) if rec else "0.00",
            "row_checks_passed": rec.row_checks_passed if rec else 0,
            "row_checks_total": rec.row_checks_total if rec else 0,
            "summary_checks": [
                {"label": lbl, "passed": ok, "detail": det}
                for lbl, ok, det in (rec.summary_checks if rec else [])
            ],
            "issues": [
                {
                    "severity": iss.severity,
                    "code": iss.code,
                    "message": iss.message,
                    "page_number": iss.page_number,
                    "row_index": iss.row_index,
                }
                for iss in (rec.issues[:50] if rec else [])
            ],
        },
        "preview_rows": preview_rows,
        "preview_truncated": len(txns) > preview_limit,
        "total_rows": len(txns),
    }


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    index_file = _STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=500, detail="Frontend assets missing.")
    return HTMLResponse(index_file.read_text(encoding="utf-8"))


@app.get("/api/banks")
async def list_banks() -> dict:
    return {
        "banks": [
            {"code": code, "name": cls.bank_name}
            for code, cls in sorted(PARSERS.items())
        ]
    }


@app.post("/api/convert")
async def convert_pdfs(
    files: list[UploadFile] = File(...),
    chronological: bool = Form(True),
    bank: Optional[str] = Form(None),
    llm_fallback: bool = Form(False),
) -> dict:
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one PDF file.")

    bank_override = bank.strip().lower() if (bank and bank.strip() and bank.strip().lower() != "auto") else None
    if bank_override and bank_override not in PARSERS:
        raise HTTPException(status_code=400, detail=f"Unsupported bank '{bank_override}'.")

    batch_id = uuid.uuid4().hex[:12]
    batch_dir = _WORK_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    parsed_statements: list[ParsedStatement] = []
    errors: list[dict] = []

    for upload in files:
        orig_name = Path(upload.filename or "statement.pdf").name
        if not orig_name.lower().endswith(".pdf"):
            errors.append({"source_file": orig_name, "error": "Only PDF files are supported."})
            continue

        pdf_path = batch_dir / f"{uuid.uuid4().hex[:8]}_{orig_name}"
        content = await upload.read()
        pdf_path.write_bytes(content)

        try:
            stmt = parse_statement(
                str(pdf_path),
                bank=bank_override,
                llm_fallback=llm_fallback,
            )
            # Keep original user filename in metadata (not the random temp prefix)
            stmt.metadata.source_file = orig_name
        except Exception as exc:
            errors.append({"source_file": orig_name, "error": str(exc)})
            continue
        finally:
            # Remove uploaded PDF right after parsing so raw statements aren't kept on disk
            pdf_path.unlink(missing_ok=True)

        dl_id = uuid.uuid4().hex
        dl_name = f"{Path(orig_name).stem}.xlsx"
        xlsx_path = batch_dir / f"{dl_id}.xlsx"
        export_to_excel(stmt, xlsx_path, chronological=chronological)
        _DOWNLOAD_REGISTRY[dl_id] = (xlsx_path, dl_name)

        parsed_statements.append(stmt)
        results.append(
            _serialize_statement(
                stmt,
                download_id=dl_id,
                download_name=dl_name,
                chronological=chronological,
            )
        )

    combined_download = None
    if len(parsed_statements) > 1:
        comb_id = uuid.uuid4().hex
        comb_name = "combined_bank_statements.xlsx"
        comb_path = batch_dir / f"{comb_id}.xlsx"
        export_to_excel(parsed_statements, comb_path, chronological=chronological)
        _DOWNLOAD_REGISTRY[comb_id] = (comb_path, comb_name)
        combined_download = {
            "download_id": comb_id,
            "download_name": comb_name,
        }

    return {
        "batch_id": batch_id,
        "statements": results,
        "errors": errors,
        "combined_download": combined_download,
        "all_passed": bool(results) and not errors and all(r["reconciliation"]["passed"] for r in results),
    }


@app.get("/api/download/{download_id}")
async def download_excel(download_id: str) -> FileResponse:
    entry = _DOWNLOAD_REGISTRY.get(download_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Download expired or not found.")
    file_path, download_name = entry
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Excel file no longer available.")
    return FileResponse(
        path=str(file_path),
        filename=download_name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def run_server(argv: list[str] | None = None) -> int:
    import uvicorn

    ap = argparse.ArgumentParser(
        prog="pdf-to-excel-ui",
        description="Launch the local drag-and-drop web UI for pdf-to-excel.",
    )
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    ap.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765).")
    ap.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser tab on startup.",
    )
    args = ap.parse_args(argv)

    url = f"http://{args.host}:{args.port}"
    print(f"Starting Statement Ledger UI at {url}")
    print("All PDFs are processed 100% locally. Press Ctrl+C to stop.")

    if not args.no_browser and not os.getenv("CI"):
        Timer(1.0, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_server())
