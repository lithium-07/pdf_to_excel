"""Base parser interface and shared geometric extraction helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterable

from ..models import ParsedStatement


class BaseBankParser(ABC):
    """Abstract base class for deterministic bank statement parsers."""

    bank_code: str = ""
    bank_name: str = ""

    @abstractmethod
    def parse(self, pdf_path: str) -> ParsedStatement:
        """Parse the given PDF into a normalized ParsedStatement."""


def group_words_by_y(
    words: Iterable[tuple],
    y_tolerance: float = 2.5,
) -> list[tuple[float, list[tuple]]]:
    """Group PyMuPDF word tuples into visual horizontal lines sorted top-to-bottom.

    Each PyMuPDF word tuple is (x0, y0, x1, y1, text, block_no, line_no, word_no).
    Returns a list of (mean_y0, sorted_words_left_to_right).
    """
    sorted_words = sorted(words, key=lambda w: (round(w[1], 1), w[0]))
    lines: list[list[tuple]] = []
    anchors: list[float] = []

    for w in sorted_words:
        y0 = w[1]
        if anchors and abs(y0 - anchors[-1]) <= y_tolerance:
            lines[-1].append(w)
        else:
            anchors.append(y0)
            lines.append([w])

    result: list[tuple[float, list[tuple]]] = []
    for anchor, line_words in zip(anchors, lines):
        line_words.sort(key=lambda w: w[0])
        result.append((anchor, line_words))
    return result


def words_in_x_range(
    words: Iterable[tuple],
    x_min: float,
    x_max: float,
    use_center: bool = True,
) -> str:
    """Return space-joined text of words whose x-position falls in [x_min, x_max)."""
    selected = []
    for w in words:
        pos = (w[0] + w[2]) / 2.0 if use_center else w[0]
        if x_min <= pos < x_max:
            selected.append(w)
    selected.sort(key=lambda w: (round(w[1], 1), w[0]))
    return " ".join(w[4] for w in selected).strip()
