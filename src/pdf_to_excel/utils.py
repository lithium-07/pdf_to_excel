"""Utility functions for Indian currency decimals, dates, and text cleanup."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

ZERO = Decimal("0.00")

_AMOUNT_CLEAN_RE = re.compile(r"[₹,\s]|Rs\.?", re.IGNORECASE)
_DR_CR_SUFFIX_RE = re.compile(r"\s*(DR|CR)\s*$", re.IGNORECASE)


def parse_amount(raw: Optional[str]) -> Optional[Decimal]:
    """Parse an Indian/standard currency string into an exact 2-decimal Decimal.

    Handles Indian grouping (43,87,796.32), standard grouping (360,189.63),
    leading negative signs (-24,99,416.06), rupee symbols (₹ / Rs.),
    trailing Dr/Cr indicators, and blank/dash cells.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text or text in {"-", "--", "NIL", "nil", "NA", "N/A"}:
        return None

    # Strip trailing DR/CR if present (caller handles sign/type separately if needed)
    text = _DR_CR_SUFFIX_RE.sub("", text).strip()
    text = _AMOUNT_CLEAN_RE.sub("", text)
    if not text or text in {"-", "."}:
        return None

    try:
        val = Decimal(text)
    except InvalidOperation:
        return None
    return val.quantize(Decimal("0.01"))


def parse_amount_or_zero(raw: Optional[str]) -> Decimal:
    """Parse amount string, returning Decimal('0.00') if empty or dash."""
    val = parse_amount(raw)
    return val if val is not None else ZERO


_DATE_FORMATS = (
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d %B %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%Y-%m-%d",
)


def parse_date(raw: Optional[str]) -> Optional[date]:
    """Parse common Indian bank statement date formats into a datetime.date."""
    if not raw:
        return None
    text = raw.strip().lstrip("'").strip()
    # Strip trailing time if embedded (e.g. "01-07-2026 12:34:11" or "01-08-2026\n16:14:22")
    parts = text.split()
    if len(parts) >= 2 and re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", parts[-1]):
        text = " ".join(parts[:-1])
    else:
        text = " ".join(parts)

    # Normalize mixed-case month abbreviations like "AUG" -> "Aug"
    text = re.sub(
        r"\b([A-Za-z]{3,9})\b",
        lambda m: m.group(1).capitalize(),
        text,
    )

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def extract_time(raw: Optional[str]) -> str:
    """Extract HH:MM:SS or HH:MM time token from a date/time string if present."""
    if not raw:
        return ""
    m = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", raw)
    return m.group(1) if m else ""


def clean_narration(text: str) -> str:
    """Normalize multi-line narration into a clean single-line string without losing tokens."""
    if not text:
        return ""
    # Join lines cleanly; preserve single spaces, strip excessive whitespace
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = " ".join(lines)
    return re.sub(r"\s{2,}", " ", joined).strip()


def clean_ref(text: str) -> str:
    """Clean wrapped reference/cheque numbers (removes newlines, leading Excel apostrophes, spaces)."""
    if not text:
        return ""
    cleaned = re.sub(r"\s+", "", text.strip()).lstrip("'")
    return "" if cleaned in {"-", "--"} else cleaned
