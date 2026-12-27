"""Bank parser registry and unified parse_statement entry point."""

from __future__ import annotations

from typing import Optional

from ..detector import detect_bank
from ..models import ParsedStatement
from ..verifier import verify_statement
from .axis import AxisBankParser
from .base import BaseBankParser
from .canara import CanaraBankParser
from .hdfc import HDFCBankParser
from .icici import ICICIBankParser
from .indusind import IndusIndBankParser
from .rbl import RBLBankParser
from .ubi import UnionBankParser

PARSERS: dict[str, type[BaseBankParser]] = {
    "axis": AxisBankParser,
    "canara": CanaraBankParser,
    "hdfc": HDFCBankParser,
    "icici": ICICIBankParser,
    "indusind": IndusIndBankParser,
    "rbl": RBLBankParser,
    "ubi": UnionBankParser,
}


def parse_statement(
    pdf_path: str,
    bank: Optional[str] = None,
    llm_fallback: bool = False,
) -> ParsedStatement:
    """Detect bank (unless overridden), parse PDF, and run full balance reconciliation.

    If `llm_fallback=True` and either bank detection fails or mathematical reconciliation
    fails on specific pages, attempts DeepSeek (OpenAI-compatible) page-level recovery
    and re-verifies the result with the exact same mathematical reconciliation engine.
    """
    detected_bank: Optional[str] = bank.lower() if bank else None
    if detected_bank is None:
        try:
            detected_bank = detect_bank(pdf_path)
        except ValueError:
            if not llm_fallback:
                raise
            from ..llm_fallback import parse_with_llm

            stmt = parse_with_llm(pdf_path)
            stmt.reconciliation = verify_statement(stmt)
            return stmt

    if detected_bank not in PARSERS:
        raise ValueError(
            f"Unsupported bank '{detected_bank}'. Supported: {', '.join(sorted(PARSERS))}."
        )

    parser = PARSERS[detected_bank]()
    stmt = parser.parse(pdf_path)
    stmt.reconciliation = verify_statement(stmt)

    if not stmt.reconciliation.passed and llm_fallback:
        from ..llm_fallback import repair_failed_pages_with_llm

        repaired = repair_failed_pages_with_llm(pdf_path, stmt)
        repaired.reconciliation = verify_statement(repaired)
        # Only adopt LLM repair if it strictly improves reconciliation
        if repaired.reconciliation.error_count < stmt.reconciliation.error_count:
            return repaired

    return stmt
