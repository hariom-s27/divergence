"""Read Act, effective date, and search text from a question string only."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from divergence.statute_schema import tax_year_start

MONTHS: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_MONTH_ALT = "|".join(MONTHS)
AS_IN_FORCE_RE = re.compile(
    rf"\bas\s+in\s+force\s+on\s+(\d{{1,2}})\s+({_MONTH_ALT})\s+(\d{{4}})\b",
    re.IGNORECASE,
)
YEAR_PHRASE_RE = re.compile(
    r"\b(?:previous|tax)\s+year\s+(\d{4}-\d{2})\b",
    re.IGNORECASE,
)
FOR_PREFIX_RE = re.compile(r"\bfor\s+$", re.IGNORECASE)
AY_SUFFIX_RE = re.compile(
    r"\s*\(\s*assessment\s+year\s+\d{4}-\d{2}\s*\)",
    re.IGNORECASE,
)
TRAILING_COMMA_RE = re.compile(r"\s*,")
MULTI_SPACE_RE = re.compile(r"\s+")
SPACE_BEFORE_QMARK_RE = re.compile(r"\s+\?")

ACT_1961_RE = re.compile(r"\bIncome-tax\s+Act,\s*1961\b", re.IGNORECASE)
ACT_2025_RE = re.compile(r"\bIncome-tax\s+Act,\s*2025\b", re.IGNORECASE)
PREV_YEAR_RE = re.compile(r"\bprevious\s+year\b", re.IGNORECASE)
TAX_YEAR_RE = re.compile(r"\btax\s+year\b", re.IGNORECASE)


@dataclass(frozen=True)
class QuestionRead:
    acts: set[str]
    date: date | None
    search_text: str


def _read_acts(question: str) -> set[str]:
    has_1961 = bool(ACT_1961_RE.search(question))
    has_2025 = bool(ACT_2025_RE.search(question))
    if has_1961 and has_2025:
        return {"1961", "2025"}
    if has_1961:
        return {"1961"}
    if has_2025:
        return {"2025"}
    has_prev = bool(PREV_YEAR_RE.search(question))
    has_tax = bool(TAX_YEAR_RE.search(question))
    if has_prev and not has_tax:
        return {"1961"}
    if has_tax and not has_prev:
        return {"2025"}
    return {"1961", "2025"}


def _clean_search_text(question: str, strip_start: int, strip_end: int) -> str:
    removed = question[:strip_start] + " " + question[strip_end:]
    collapsed = MULTI_SPACE_RE.sub(" ", removed).strip()
    return SPACE_BEFORE_QMARK_RE.sub("?", collapsed)


def read_question(question: str) -> QuestionRead:
    """Extract candidate Acts, comparison date, and stripped search text from question text only."""
    acts = _read_acts(question)

    m_as_of = AS_IN_FORCE_RE.search(question)
    if m_as_of is not None:
        day = int(m_as_of.group(1))
        month = MONTHS[m_as_of.group(2).lower()]
        year = int(m_as_of.group(3))
        try:
            parsed_date = date(year, month, day)
        except ValueError:
            return QuestionRead(acts=acts, date=None, search_text=question)
        strip_start = m_as_of.start()
        strip_end = m_as_of.end()
        m_comma = TRAILING_COMMA_RE.match(question, strip_end)
        if m_comma is not None:
            strip_end = m_comma.end()
        return QuestionRead(
            acts=acts,
            date=parsed_date,
            search_text=_clean_search_text(question, strip_start, strip_end),
        )

    m_year = YEAR_PHRASE_RE.search(question)
    if m_year is not None:
        try:
            first_year = tax_year_start(m_year.group(1))
        except ValueError:
            return QuestionRead(acts=acts, date=None, search_text=question)
        parsed_date = date(first_year, 4, 1)
        strip_start = m_year.start()
        m_for = FOR_PREFIX_RE.search(question[:strip_start])
        if m_for is not None:
            strip_start = m_for.start()
        strip_end = m_year.end()
        m_ay = AY_SUFFIX_RE.match(question, strip_end)
        if m_ay is not None:
            strip_end = m_ay.end()
        m_comma = TRAILING_COMMA_RE.match(question, strip_end)
        if m_comma is not None:
            strip_end = m_comma.end()
        return QuestionRead(
            acts=acts,
            date=parsed_date,
            search_text=_clean_search_text(question, strip_start, strip_end),
        )

    return QuestionRead(acts=acts, date=None, search_text=question)
