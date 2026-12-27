"""Automatic bank detector from PDF statement content."""

from __future__ import annotations

import re
import pymupdf


def detect_bank(pdf_path: str) -> str:
    """Detect which supported bank produced the given PDF statement.

    Inspects the first few pages (plus the last page, since banks like HDFC
    put footer/header branding there) for unambiguous bank identifiers
    (IFSC prefixes, bank names, statement titles, and PDF producer metadata).
    """
    doc = pymupdf.open(pdf_path)
    try:
        n = len(doc)
        sample_indices = list(range(min(4, n)))
        if n > 4:
            sample_indices.append(n - 1)
        combined = "\n".join(doc[i].get_text("text") for i in sample_indices)
        meta_creator = (doc.metadata or {}).get("creator", "")
    finally:
        doc.close()

    upper = combined.upper()
    upper_flat = re.sub(r"\s+", " ", upper)

    # Use unambiguous statement-level branding/headers/footers (never generic
    # counterparty bank names that appear inside transaction narrations).
    if (
        "HDFC BANK LIMITED" in upper
        or "HDFCBANK.COM" in upper
        or "HDFC BANK GSTIN" in upper
        or ("STATEMENT OF ACCOUNT" in upper and "STATEMENT SUMMARY :-" in upper)
    ):
        return "hdfc"
    if (
        "CANARABANK.NET.IN" in upper
        or "CANARA BANK DOES NOT SEEK" in upper
        or re.search(r"IFSC\s+CODE\s+CNRB0\d{6}", upper_flat)
    ):
        return "canara"
    if (
        "WWW.ICICI.BANK.IN" in upper
        or "ICICI BANK TOWERS" in upper
        or "STATEMENT SUMMARY FOR CUSTOMER ID:" in upper
    ):
        return "icici"
    if (
        "STATEMENT OF AXIS ACCOUNT" in upper
        or "AXIS BANK LTD" in upper
        or "WWW.AXIS.BANK.IN" in upper
    ):
        return "axis"
    if (
        "UNION BANK OF INDIA" in upper
        and ("OPTRANSACTIONHISTORYLSTNTXNUX3" in meta_creator.upper() or "1800 2222 44" in upper or "ULOAN" in upper)
    ):
        return "ubi"
    if (
        "OPTRANSACTIONHISTORYUX5" in meta_creator.upper()
        or "RBL BANK" in upper
        or ("+91 22 6232 7777" in combined and "TRANSACTIONS LIST -" in upper)
    ):
        return "rbl"
    if (
        "INDUSIND BANK" in upper
        and "ACCOUNT STATEMENT" in upper
        and "PAYMENT NARRATION" in upper
    ) or (
        "PDFMAKE" in meta_creator.upper()
        and "BANK REFERENCE" in upper_flat
        and "PAYMENT NARRATION" in upper_flat
        and "AVAILABLE BALANCE" in upper_flat
    ):
        return "indusind"

    raise ValueError(
        f"Could not detect bank for '{pdf_path}'. Supported banks: "
        "axis, canara, hdfc, icici, indusind, rbl, ubi."
    )
