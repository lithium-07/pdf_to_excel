"""Optional DeepSeek (OpenAI-compatible) LLM fallback for unknown formats or broken pages.

This module is strictly OPT-IN (`--llm-fallback`) and requires `DEEPSEEK_API_KEY`
(or `OPENAI_API_KEY` with custom `LLM_BASE_URL`). All 7 supported banks parse
deterministically without any LLM or network calls. When enabled, any LLM-extracted
rows are STILL audited by the exact same mathematical balance-chain verifier so
hallucinated numbers are caught immediately.
"""

from __future__ import annotations

import json
import os
from typing import Optional

import pymupdf

from .models import (
    ParsedStatement,
    StatementMetadata,
    StatementSummary,
    Transaction,
)
from .utils import (
    clean_narration,
    clean_ref,
    parse_amount,
    parse_amount_or_zero,
    parse_date,
)

_SYSTEM_PROMPT = """You are a strict bank statement extraction engine.
Extract EVERY transaction row from the given bank statement page text into JSON.
Rules:
1. Return ONLY a valid JSON object: {"transactions": [...]}
2. Each transaction object must have keys:
   - "txn_date": string (YYYY-MM-DD)
   - "value_date": string or null (YYYY-MM-DD)
   - "narration": string (complete, single line)
   - "ref_no": string (empty string if none)
   - "mode_or_branch": string (empty string if none)
   - "debit": string (decimal like "1500.00" or "0.00")
   - "credit": string (decimal like "0.00" or "2500.00")
   - "balance": string (decimal like "452576.29", preserve leading "-" if negative)
3. Do NOT skip any row. Do NOT include opening/closing balance markers or page totals.
4. Preserve exact digits from the statement. Never round or alter numbers."""


def _get_llm_client():
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "LLM fallback requires the optional 'openai' package. "
            "Install with: pip install 'pdf-to-excel[llm]'"
        ) from exc

    api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "LLM fallback requires DEEPSEEK_API_KEY (or OPENAI_API_KEY) to be set."
        )
    base_url = os.getenv("LLM_BASE_URL", "https://api.deepseek.com")
    model = os.getenv("LLM_MODEL", "deepseek-chat")
    return OpenAI(api_key=api_key, base_url=base_url), model


def _extract_page_with_llm(client, model: str, page_text: str, page_number: int) -> list[Transaction]:
    resp = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Page {page_number} text:\n\n{page_text}"},
        ],
    )
    content = resp.choices[0].message.content or "{}"
    data = json.loads(content)
    raw_txns = data.get("transactions", [])

    txns: list[Transaction] = []
    for item in raw_txns:
        dt = parse_date(str(item.get("txn_date", "")))
        if dt is None:
            continue
        txns.append(
            Transaction(
                txn_date=dt,
                value_date=parse_date(item.get("value_date")),
                narration=clean_narration(str(item.get("narration", ""))),
                ref_no=clean_ref(str(item.get("ref_no", ""))),
                mode_or_branch=clean_narration(str(item.get("mode_or_branch", ""))),
                debit=parse_amount_or_zero(str(item.get("debit", "0.00"))),
                credit=parse_amount_or_zero(str(item.get("credit", "0.00"))),
                balance=parse_amount(str(item.get("balance", ""))),
                page_number=page_number,
            )
        )
    return txns


def parse_with_llm(pdf_path: str) -> ParsedStatement:
    """Parse an unrecognized bank PDF page-by-page using DeepSeek/OpenAI-compatible LLM."""
    client, model = _get_llm_client()
    doc = pymupdf.open(pdf_path)
    transactions: list[Transaction] = []
    try:
        total_pages = len(doc)
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if not text:
                continue
            transactions.extend(_extract_page_with_llm(client, model, text, idx))
    finally:
        doc.close()

    for idx, t in enumerate(transactions, start=1):
        t.row_index = idx

    return ParsedStatement(
        metadata=StatementMetadata(
            bank_code="unknown",
            bank_name="Unknown Bank (LLM Fallback)",
            source_file=os.path.basename(pdf_path),
            total_pages=total_pages,
        ),
        transactions=transactions,
        summary=StatementSummary(),
        parser_used=f"llm:{model}",
    )


def repair_failed_pages_with_llm(
    pdf_path: str,
    statement: ParsedStatement,
) -> ParsedStatement:
    """Re-extract ONLY the pages that failed reconciliation via LLM, keeping verified pages intact."""
    if not statement.reconciliation or statement.reconciliation.passed:
        return statement

    bad_pages = sorted(
        {
            issue.page_number
            for issue in statement.reconciliation.issues
            if issue.severity == "ERROR" and issue.page_number is not None
        }
    )
    if not bad_pages:
        return statement

    client, model = _get_llm_client()
    doc = pymupdf.open(pdf_path)
    repaired_by_page: dict[int, list[Transaction]] = {}
    try:
        for pno in bad_pages:
            if 1 <= pno <= len(doc):
                text = doc[pno - 1].get_text("text").strip()
                if text:
                    repaired_by_page[pno] = _extract_page_with_llm(client, model, text, pno)
    finally:
        doc.close()

    # Rebuild transaction list preserving page ordering
    new_txns: list[Transaction] = []
    replaced_pages: set[int] = set()
    for t in statement.transactions:
        if t.page_number in repaired_by_page:
            if t.page_number not in replaced_pages:
                new_txns.extend(repaired_by_page[t.page_number])
                replaced_pages.add(t.page_number)
        else:
            new_txns.append(t)

    # Include any repaired page that had 0 deterministic transactions originally
    for pno in bad_pages:
        if pno not in replaced_pages and pno in repaired_by_page:
            new_txns.extend(repaired_by_page[pno])

    for idx, t in enumerate(new_txns, start=1):
        t.row_index = idx

    return ParsedStatement(
        metadata=statement.metadata,
        transactions=new_txns,
        summary=statement.summary,
        page_totals=statement.page_totals,
        parser_used=f"deterministic+llm_repair({model}:pages={bad_pages})",
    )
