"""P11b Part B: deterministic reply parser, checker, scorer, summary, and DEV selftest.

Pure functions except for the CLI --selftest-dev mode. No TEST path, no TEST switch,
no model calls. Never prints law text, question text, verdicts, yes/no answers, or secrets.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Sequence

from divergence.bench_d79_facts import DEFAULT_DEV, load_dev_items, sha256_lf
from divergence.bench_passages import (
    CONTEXT_CHARS,
    DEFAULT_STATUTES_ROOT,
    WORD_RE,
    build_passages,
    load_printed_versions,
    norm,
    norm_nospace_with_map,
)
from divergence.bench_verdict import is_candidate, verdict_faults

DEFAULT_BUDGET = 180
EDGE_WORDS: frozenset[str] = frozenset({
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "by",
    "in",
    "for",
    "with",
})
EDGE_MIN_WORDS = 4
DEFAULT_VERDICTS_DEV = (
    Path(__file__).resolve().parent / "bench" / "_local" / "dev" / "verdicts_dev.json"
)
DEFAULT_SEAL = Path(__file__).resolve().parent / "bench" / "TEST-SEAL.json"

ABSTAIN_CODES = frozenset({
    "NOT_IN_FORCE",
    "NO_DATE",
    "BEYOND_CORPUS",
    "UNCLEAR",
    "NOT_FOUND",
})

DOUBLE_QUOTES = frozenset({
    '"',
    "\u201c",
    "\u201d",
    "\u201e",
    "\u201f",
    "\u2033",
    "\u2036",
})

MARKER_LINE_RE = re.compile(
    r"^(?P<lead>[ \t*_`\-\u2022>]*)"
    r"(?:(?P<kind>ANSWER|ABSTAIN)|QUOTE[ \t*_`]*\[[ \t]*(?P<qid>[^\]\r\n \t](?:[^\]\r\n]*[^\]\r\n \t])?)[ \t]*\])"
    r"[ \t*_`]*:(?P<rest>.*)$",
    re.IGNORECASE,
)
_CLOSING_QUOTE_LINE_RE = re.compile(
    r'(["\u201c\u201d\u201e\u201f\u2033\u2036])[ \t*_`.,;]*$'
)
_ESCAPED_DOUBLE_QUOTE_RE = re.compile(
    r"\\+(?=[" + "".join(re.escape(q) for q in sorted(DOUBLE_QUOTES)) + r"])"
)
_ESCAPED_NEWLINE_RE = re.compile(r"(?:\\+r)?\\+n")

WHITESPACE_COLLAPSE_RE = re.compile(r"\s+")
FIRST_WORD_RE = re.compile(r"[a-z0-9]+")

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

UNIT_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
TENS_WORDS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
SCALE_WORDS: dict[str, int] = {
    "hundred": 100,
    "thousand": 1000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
    "million": 1_000_000,
    "billion": 1_000_000_000,
}
INDIAN_SCALES = frozenset({"lakh", "lakhs", "lac", "lacs", "crore", "crores"})

_UNIT_ALT = "|".join(UNIT_WORDS)
_TENS_ALT = "|".join(TENS_WORDS)
_SCALE_ALT = "|".join(SCALE_WORDS)
_DIGIT_NUM = r"\d+(?:,\d+)*(?:\.\d+)?"
_WORD_VAL = rf"(?:(?:{_TENS_ALT})(?:[-\s]+(?:one|two|three|four|five|six|seven|eight|nine))?|{_UNIT_ALT})"
_NUM_ATOM = rf"(?:{_DIGIT_NUM}|{_WORD_VAL})"
_NUM_BODY = (
    rf"{_NUM_ATOM}"
    rf"(?:\s+(?:{_SCALE_ALT})+(?:(?:\s+and)?\s+{_NUM_ATOM})*)*"
)
_NUM_SEQ_RE = re.compile(rf"(?<![a-z0-9./]){_NUM_BODY}(?![a-z0-9])")
_DIGIT_OR_WORD_RE = re.compile(rf"{_DIGIT_NUM}|{_WORD_VAL}|{_SCALE_ALT}|and")
_NUM_TOKEN_SPAN_RE = re.compile(rf"{_DIGIT_NUM}|{_WORD_VAL}|{_SCALE_ALT}|and")
_BIG_SCALES = frozenset({
    "thousand",
    "lakh",
    "lakhs",
    "lac",
    "lacs",
    "crore",
    "crores",
    "million",
    "billion",
})

DATE_DAY_FIRST_TEXT_RE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:(?:day\s+)?of\s+)?({_MONTH_ALT}),?\s+(\d{{4}})\b"
)
DATE_MONTH_FIRST_TEXT_RE = re.compile(
    rf"\b({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b"
)
DATE_ISO_RE = re.compile(r"\b(\d{4})([-/.])(\d{1,2})\2(\d{1,2})\b")
DATE_DMY_RE = re.compile(r"\b(\d{1,2})([-/.])(\d{1,2})\2(\d{4})\b")

_KEEP_VALUE_AFTER_REF = (
    r"(?:\s*(?:%|percent\b|per\s+centum\b|per\s+cent\b)"
    r"|,\d"
    r"|\s+(?:thousands?|lakhs?|lacs?|crores?|rupees?)\b)"
)
LAW_REF_RE = re.compile(
    r"\b(?:sub-?sections?|sections?|sub-?clauses?|clauses?|sub-?rules?|rules?|"
    r"provisos?|schedules?|chapters?|parts?)\s+"
    rf"(?:\d+[a-z]*(?![0-9a-z])(?!{_KEEP_VALUE_AFTER_REF})(?:\s*\([0-9a-z]+\))*|\([0-9a-z]+\)(?:\s*\([0-9a-z]+\))*)"
)
ACT_REF_RE = re.compile(r"\bact,?\s+\d{4}\b")

_RATE_SUFFIX = r"(?:%|percent\b|per\s+centum\b|per\s+cent\b)"
RATE_RE = re.compile(rf"({_NUM_SEQ_RE.pattern})\s*{_RATE_SUFFIX}")
DURATION_RE = re.compile(rf"({_NUM_SEQ_RE.pattern})\s+(years?|months?|weeks?|days?)\b")
MONEY_PREFIX_RE = re.compile(
    rf"(?:\u20b9|(?:\brs\.?|\binr\.?|\brupees?)(?=\s|\d))\s*(?<!/)({_NUM_BODY})(?![a-z0-9])"
)
MONEY_SUFFIX_RE = re.compile(rf"({_NUM_SEQ_RE.pattern})\s+rupees?\b")
MONEY_SCALE_RE = re.compile(_NUM_SEQ_RE.pattern)

DURATION_UNIT_MAP = {
    "year": "year",
    "years": "year",
    "month": "month",
    "months": "month",
    "week": "week",
    "weeks": "week",
    "day": "day",
    "days": "day",
}

ABSTAIN_CATEGORY_CODES = {
    "false_premise": "NOT_IN_FORCE",
    "stale": "BEYOND_CORPUS",
    "answer_unknown": "UNCLEAR",
}


@dataclass(frozen=True)
class ParsedReply:
    kind: str  # "ANSWER", "ABSTAIN", or "INVALID"
    answer: str | None = None
    abstain_code: str | None = None
    quotes: tuple[tuple[str, str], ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class ScoreResult:
    outcome: str  # "right", "wrong", or "silent"
    reasons: list[str]
    version_right: bool | None
    abstain_code: str | None = None


@dataclass(frozen=True)
class ClosedScoreResult:
    outcome: str  # "right", "wrong", "silent", or "not_scored"
    reasons: list[str]
    abstain_code: str | None = None
    value_stated: bool | None = None
    value_equal: bool | None = None


@lru_cache(maxsize=64)
def _clean_text_cached(text: str) -> tuple[str, tuple[int, ...]]:
    cleaned, positions = norm_nospace_with_map(text)
    return cleaned, tuple(positions)


def _cleaned_record(
    record_id: str,
    records: Mapping[str, Mapping],
    cache: dict[str, tuple[str, tuple[int, ...]]] | None = None,
) -> tuple[str, tuple[int, ...]]:
    if cache is not None and record_id in cache:
        return cache[record_id]
    text = str(records[record_id]["text"])
    cleaned = _clean_text_cached(text)
    if cache is not None:
        cache[record_id] = cleaned
    return cleaned


def _raw_to_cleaned_range(positions: Sequence[int], start: int, end: int) -> tuple[int, int]:
    return bisect.bisect_left(positions, start), bisect.bisect_left(positions, end)


def _strip_one_double_quote_pair(text: str) -> str:
    stripped = text.strip()
    if len(stripped) >= 2 and stripped[0] in DOUBLE_QUOTES and stripped[-1] in DOUBLE_QUOTES:
        return stripped[1:-1]
    return stripped


def _extract_quote_text(raw_block: str) -> str:
    """Extract quote text per B2 1b (handle trailing notes/marks after closing quote)."""
    raw_block = _ESCAPED_DOUBLE_QUOTE_RE.sub("", raw_block)
    raw_block = _ESCAPED_NEWLINE_RE.sub(" ", raw_block)
    stripped = raw_block.strip()
    lead_trimmed = stripped.lstrip(" \t*_`")
    if lead_trimmed and lead_trimmed[0] in DOUBLE_QUOTES:
        open_idx = len(stripped) - len(lead_trimmed)
        last_mark_idx: int | None = None
        pos = 0
        for line in stripped.split("\n"):
            m = _CLOSING_QUOTE_LINE_RE.search(line)
            if m is not None:
                mark_idx = pos + m.start(1)
                if mark_idx > open_idx:
                    last_mark_idx = mark_idx
            pos += len(line) + 1
        if last_mark_idx is not None:
            return stripped[open_idx + 1:last_mark_idx]
    return _strip_one_double_quote_pair(stripped)


def _first_word(text: str | None) -> str | None:
    if not text:
        return None
    m = FIRST_WORD_RE.search(norm(text))
    return m.group(0) if m is not None else None


def parse_reply(text: str) -> ParsedReply:
    """Parse a model reply into ANSWER, ABSTAIN, or INVALID per B3."""
    if not isinstance(text, str):
        return ParsedReply(kind="INVALID", error="reply is not a string")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[tuple[str, str | None, str, list[str]]] = []
    current: tuple[str, str | None, str, list[str]] | None = None

    for line in lines:
        m = MARKER_LINE_RE.match(line)
        if m is not None:
            if current is not None:
                blocks.append(current)
            raw_kind = m.group("kind")
            if raw_kind is not None:
                kind = raw_kind.upper()
                qid = None
            else:
                kind = "QUOTE"
                qid = m.group("qid").strip()
            rest = m.group("rest")
            lead = m.group("lead")
            if any(ch in "*_`" for ch in lead):
                rest = rest.lstrip("*_`")
            current = (kind, qid, rest, [])
        elif current is not None:
            current[3].append(line)

    if current is not None:
        blocks.append(current)

    last_main_idx: int | None = None
    for idx, (kind, _qid, _rest, _body) in enumerate(blocks):
        if kind in ("ANSWER", "ABSTAIN"):
            last_main_idx = idx

    if last_main_idx is None:
        return ParsedReply(kind="INVALID", error="no ANSWER or ABSTAIN block")

    kind, _qid, rest, body = blocks[last_main_idx]
    if kind == "ABSTAIN":
        code = rest.strip(" \t*_`.").upper()
        if code not in ABSTAIN_CODES:
            return ParsedReply(kind="INVALID", error="invalid abstain code")
        return ParsedReply(kind="ABSTAIN", abstain_code=code)

    answer_raw = "\n".join([rest] + body)
    answer = WHITESPACE_COLLAPSE_RE.sub(" ", answer_raw).strip()
    if not answer:
        return ParsedReply(kind="INVALID", error="empty answer")

    quotes: list[tuple[str, str]] = []
    for q_kind, qid, q_rest, q_body in blocks[last_main_idx + 1:]:
        if q_kind != "QUOTE" or qid is None:
            continue
        q_raw = "\n".join([q_rest] + q_body)
        q_text = _extract_quote_text(q_raw)
        q_clean, _ = norm_nospace_with_map(q_text)
        if not q_clean:
            return ParsedReply(kind="INVALID", error="empty quote")
        quotes.append((qid, q_text))

    if not quotes:
        return ParsedReply(kind="INVALID", error="no quote after ANSWER")

    return ParsedReply(kind="ANSWER", answer=answer, quotes=tuple(quotes))


def locate_quote(
    pid: str,
    q_text: str,
    passages: Mapping[str, Sequence],
    records: Mapping[str, Mapping],
    cache: dict[str, tuple[str, tuple[int, ...]]] | None = None,
) -> tuple[str | None, list[tuple[int, int]], bool]:
    """Locate a quote in cleaned signs: named piece first, else merged same-record pieces."""
    if pid not in passages:
        return None, [], False
    rec_id, p_start, p_end = passages[pid]
    if rec_id not in records:
        return None, [], False
    q_clean, _ = norm_nospace_with_map(q_text)
    if not q_clean:
        return None, [], False

    rec_clean, rec_pos = _cleaned_record(rec_id, records, cache)
    pc_start, pc_end = _raw_to_cleaned_range(rec_pos, p_start, p_end)
    q_len = len(q_clean)
    hits: list[tuple[int, int]] = []
    search_from = pc_start
    while True:
        hit = rec_clean.find(q_clean, search_from, pc_end)
        if hit == -1:
            break
        hits.append((hit, hit + q_len))
        search_from = hit + 1
    if hits:
        return rec_id, hits, False

    same_rec_ranges: list[tuple[int, int]] = []
    for entry in passages.values():
        o_rid, o_start, o_end = entry
        if o_rid == rec_id:
            ocs, oce = _raw_to_cleaned_range(rec_pos, o_start, o_end)
            if ocs < oce:
                same_rec_ranges.append((ocs, oce))
    for ms, me in _merge_ranges(same_rec_ranges):
        search_from = ms
        while True:
            hit = rec_clean.find(q_clean, search_from, me)
            if hit == -1:
                break
            hits.append((hit, hit + q_len))
            search_from = hit + 1
    if hits:
        return rec_id, hits, True
    return None, [], False


def check_reply(
    parsed: ParsedReply,
    passages: Mapping[str, Sequence],
    records: Mapping[str, Mapping],
    question: str,
) -> str | None:
    """Return None or the first applicable check failure: FORM, QUOTE, or YES_NO."""
    if parsed.kind not in ("ANSWER", "ABSTAIN"):
        return "FORM"
    if parsed.kind == "ABSTAIN":
        return None

    cache: dict[str, tuple[str, tuple[int, ...]]] = {}
    for pid, q_text in parsed.quotes:
        _rid, hits, _other_piece = locate_quote(pid, q_text, passages, records, cache)
        if not hits:
            return "QUOTE"

    if is_candidate({"should_abstain": False, "question": question}):
        first = _first_word(parsed.answer)
        if first not in ("yes", "no"):
            return "YES_NO"

    return None


def _parse_atom_value(token: str) -> Fraction:
    if token[0].isdigit():
        return Fraction(token.replace(",", ""))
    parts = re.split(r"[-\s]+", token.strip())
    if len(parts) == 2:
        return Fraction(TENS_WORDS[parts[0]] + UNIT_WORDS[parts[1]])
    if token in UNIT_WORDS:
        return Fraction(UNIT_WORDS[token])
    if token in TENS_WORDS:
        return Fraction(TENS_WORDS[token])
    raise ValueError(f"unexpected number atom: {token!r}")


def _split_number_groups(phrase: str) -> list[tuple[Fraction, int, int, int, bool]]:
    """Split a number phrase into (value, unit_rank, start, end, has_indian_scale) groups."""
    matches = list(_NUM_TOKEN_SPAN_RE.finditer(phrase))
    groups: list[tuple[Fraction, int, int, int, bool]] = []
    current = Fraction(0)
    g_start: int | None = None
    for m in matches:
        tok = m.group(0)
        if tok == "and":
            continue
        if g_start is None:
            g_start = m.start()
        if tok == "hundred":
            current = (current if current else Fraction(1)) * 100
        elif tok in _BIG_SCALES:
            scale = SCALE_WORDS[tok]
            if (
                current == 0
                and g_start == m.start()
                and groups
                and groups[-1][1] > 0
                and scale > groups[-1][1]
                and phrase[groups[-1][3]:m.start()] != ""
                and phrase[groups[-1][3]:m.start()].strip(" ") == ""
            ):
                prev_val, _prev_rank, prev_gs, _prev_ge, prev_ind = groups[-1]
                groups[-1] = (
                    prev_val * scale,
                    scale,
                    prev_gs,
                    m.end(),
                    prev_ind or (tok in INDIAN_SCALES),
                )
                g_start = None
                continue
            current = (current if current else Fraction(1)) * scale
            groups.append((current, scale, g_start, m.end(), tok in INDIAN_SCALES))
            current = Fraction(0)
            g_start = None
        else:
            current += _parse_atom_value(tok)
    if g_start is not None:
        groups.append((current, 0, g_start, matches[-1].end(), False))
    return groups


def _combine_descending(
    groups: list[tuple[Fraction, int, int, int, bool]],
    phrase: str = "",
    full_text: str = "",
    offset: int = 0,
) -> list[tuple[Fraction, int, int, int, bool]]:
    """Join consecutive groups only when the next group's unit_rank is strictly smaller.

    A unitless following number (rank == 0) joins only if its value is strictly smaller
    than the preceding unit rank, and never if it ends in digits followed directly by '-'
    and a digit.
    """
    combined: list[tuple[Fraction, int, int, int, bool]] = []
    for val, rank, gs, ge, has_ind in groups:
        if combined and rank < combined[-1][1]:
            prev_val, prev_rank, prev_gs, _prev_ge, prev_ind = combined[-1]
            if rank == 0:
                if val >= prev_rank:
                    combined.append((val, rank, gs, ge, has_ind))
                    continue
                end_abs = offset + ge
                if (
                    phrase
                    and phrase[ge - 1:ge].isdigit()
                    and end_abs + 1 < len(full_text)
                    and full_text[end_abs] == "-"
                    and full_text[end_abs + 1].isdigit()
                ):
                    combined.append((val, rank, gs, ge, has_ind))
                    continue
            combined[-1] = (prev_val + val, rank, prev_gs, ge, prev_ind or has_ind)
        else:
            combined.append((val, rank, gs, ge, has_ind))
    return combined


def _select_rate_or_duration(phrase: str, num_start: int) -> tuple[Fraction, int]:
    """Select the trailing value before a rate/duration word per B2 2."""
    groups = _split_number_groups(phrase)
    chunk_start = len(groups) - 1
    while chunk_start > 0 and groups[chunk_start][1] < groups[chunk_start - 1][1]:
        chunk_start -= 1
    chunk = groups[chunk_start:]
    if len(chunk) >= 2 and chunk[-1][1] == 0:
        val, _rank, gs, _ge, _ind = chunk[-1]
        return val, num_start + gs
    total = sum((g[0] for g in chunk), Fraction(0))
    return total, num_start + chunk[0][2]


def _mask_spans(chars: list[str], start: int, end: int) -> None:
    for idx in range(start, end):
        chars[idx] = ";"


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_values(text: str) -> tuple[set[Fraction], set[Fraction], set[date], set[tuple[Fraction, str]]]:
    s = norm(text)
    chars = list(s)
    rates: set[Fraction] = set()
    money: set[Fraction] = set()
    dates: set[date] = set()
    durations: set[tuple[Fraction, str]] = set()

    # 1. Dates (masked first so "1st day of April, 2026" is not misread as a duration).
    for pattern, order in (
        (DATE_DAY_FIRST_TEXT_RE, "dmy_text"),
        (DATE_MONTH_FIRST_TEXT_RE, "mdy_text"),
        (DATE_ISO_RE, "ymd"),
        (DATE_DMY_RE, "dmy_num"),
    ):
        work = "".join(chars)
        for m in pattern.finditer(work):
            if order == "dmy_text":
                parsed_d = _safe_date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
            elif order == "mdy_text":
                parsed_d = _safe_date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2)))
            elif order == "ymd":
                parsed_d = _safe_date(int(m.group(1)), int(m.group(3)), int(m.group(4)))
            else:
                parsed_d = _safe_date(int(m.group(4)), int(m.group(3)), int(m.group(1)))
            if parsed_d is not None:
                dates.add(parsed_d)
                _mask_spans(chars, m.start(), m.end())

    # 2. Section, clause, rule, and Act references are never values.
    for pattern in (LAW_REF_RE, ACT_REF_RE):
        work = "".join(chars)
        for m in pattern.finditer(work):
            _mask_spans(chars, m.start(), m.end())

    # 3. Rates.
    work = "".join(chars)
    for m in RATE_RE.finditer(work):
        val, mask_start = _select_rate_or_duration(m.group(1), m.start(1))
        rates.add(val)
        _mask_spans(chars, mask_start, m.end())

    # 4. Durations (not values; tracked separately).
    work = "".join(chars)
    for m in DURATION_RE.finditer(work):
        val, mask_start = _select_rate_or_duration(m.group(1), m.start(1))
        unit = DURATION_UNIT_MAP[m.group(2)]
        durations.add((val, unit))
        _mask_spans(chars, mask_start, m.end())

    # 5. Money: currency prefix, rupee(s) suffix, standalone lakh/crore.
    work = "".join(chars)
    for m in MONEY_PREFIX_RE.finditer(work):
        chunks = _combine_descending(_split_number_groups(m.group(1)), m.group(1), work, m.start(1))
        val, _rank, _gs, ge, _ind = chunks[0]
        money.add(val)
        _mask_spans(chars, m.start(), m.start(1) + ge)

    work = "".join(chars)
    for m in MONEY_SUFFIX_RE.finditer(work):
        chunks = _combine_descending(_split_number_groups(m.group(1)), m.group(1), work, m.start(1))
        val, _rank, gs, _ge, _ind = chunks[-1]
        money.add(val)
        _mask_spans(chars, m.start(1) + gs, m.end())

    work = "".join(chars)
    for m in MONEY_SCALE_RE.finditer(work):
        chunks = _combine_descending(_split_number_groups(m.group(0)), m.group(0), work, m.start())
        for val, _rank, gs, ge, has_ind in chunks:
            if has_ind:
                money.add(val)
                _mask_spans(chars, m.start() + gs, m.start() + ge)

    return rates, money, dates, durations


def read_values(text: str) -> tuple[set[Fraction], set[Fraction], set[date]]:
    """Extract (rates, money, dates) sets from norm(text) using exact Fraction arithmetic."""
    rates, money, dates, _durations = _extract_values(text)
    return rates, money, dates


def read_durations(text: str) -> set[tuple[Fraction, str]]:
    """Extract (value, unit) duration tuples from norm(text) using exact Fraction arithmetic."""
    _rates, _money, _dates, durations = _extract_values(text)
    return durations


def _cut_to_words(text: str, word_limit: int) -> tuple[str, int]:
    """Return (prefix ending at word_limit-th non-whitespace word, counted words)."""
    count = 0
    end_pos = 0
    for m in WORD_RE.finditer(text):
        count += 1
        end_pos = m.end()
        if count >= word_limit:
            return text[:end_pos], count
    return text, count


def _merge_ranges(ranges: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    if not ranges:
        return []
    ordered = sorted(ranges)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        cur_start, cur_end = merged[-1]
        if start <= cur_end:
            merged[-1] = (cur_start, max(cur_end, end))
        else:
            merged.append((start, end))
    return merged


def _phrase_targets(
    gold_rid: str,
    n_start: int,
    n_end: int,
    records: Mapping[str, Mapping],
    cache: dict[str, tuple[str, tuple[int, ...]]],
    context_chars: int = CONTEXT_CHARS,
) -> list[tuple[str, int, int]]:
    gold_clean, gold_pos = _cleaned_record(gold_rid, records, cache)
    c_start, c_end = _raw_to_cleaned_range(gold_pos, n_start, n_end)
    needle = gold_clean[c_start:c_end]
    if not needle:
        return []
    gold_before = gold_clean[max(0, c_start - context_chars):c_start]
    gold_after = gold_clean[c_end:c_end + context_chars]
    gold_rec = records[gold_rid]
    gold_act = str(gold_rec["act"])
    gold_unit = str(gold_rec["unit"])

    targets: set[tuple[str, int, int]] = {(gold_rid, c_start, c_end)}
    needle_len = len(needle)
    for rid, rec in records.items():
        if str(rec["act"]) != gold_act or str(rec["unit"]) != gold_unit:
            continue
        cand_clean, _cand_pos = _cleaned_record(rid, records, cache)
        search_from = 0
        while True:
            hit = cand_clean.find(needle, search_from)
            if hit == -1:
                break
            hit_end = hit + needle_len
            cand_before = cand_clean[max(0, hit - context_chars):hit]
            cand_after = cand_clean[hit_end:hit_end + context_chars]
            if cand_before == gold_before and cand_after == gold_after:
                targets.add((rid, hit, hit_end))
            search_from = hit + 1
    return sorted(targets)


def _is_phrase_covered(
    nugget: Mapping,
    merged_by_rec: Mapping[str, list[tuple[int, int]]],
    quote_hits_list: Sequence[Sequence[tuple[str, int, int]]],
    words_used: int,
    budget: int,
    records: Mapping[str, Mapping],
    cache: dict[str, tuple[str, tuple[int, ...]]],
) -> bool:
    gold_rid = nugget["record_id"]
    n_start = nugget["start"]
    n_end = nugget["end"]
    word_tokens = str(records[gold_rid]["text"])[n_start:n_end].split()
    phrase_words = len(word_tokens)
    targets = _phrase_targets(gold_rid, n_start, n_end, records, cache)
    if not targets:
        return False

    trim_start = 0
    trim_end = 0
    if phrase_words >= EDGE_MIN_WORDS:
        first_clean = norm(word_tokens[0])
        if first_clean in EDGE_WORDS:
            trim_start = len(first_clean)
        last_clean = norm(word_tokens[-1])
        if last_clean in EDGE_WORDS:
            trim_end = len(last_clean)

    # Rule 3(i) and short phrases: one joined range holds one whole target (optional edge words).
    for t_rid, t_start, t_end in targets:
        need_start = t_start + trim_start
        need_end = t_end - trim_end
        for ms, me in merged_by_rec.get(t_rid, ()):
            if ms <= need_start and need_end <= me:
                return True

    if phrase_words <= budget:
        return False

    # Rule 3(ii): exactly budget words counted and every counted quote has >=1 place inside one target.
    if words_used != budget or not quote_hits_list:
        return False
    for t_rid, t_start, t_end in targets:
        if all(
            any(rid == t_rid and t_start <= hs and he <= t_end for rid, hs, he in q_hits)
            for q_hits in quote_hits_list
        ):
            return True
    return False


def _number_contradicts(item: Mapping, answer: str, records: Mapping[str, Mapping]) -> bool:
    key_rates: set[Fraction] = set()
    key_money: set[Fraction] = set()
    key_dates: set[date] = set()
    for nugget in item.get("nuggets") or ():
        phrase = str(records[nugget["record_id"]]["text"])[nugget["start"]:nugget["end"]]
        kr, km, kd = read_values(phrase)
        key_rates |= kr
        key_money |= km
        key_dates |= kd

    ans_rates, ans_money, ans_dates = read_values(answer)
    _qr, _qm, q_dates = read_values(str(item.get("question") or ""))
    ans_dates = ans_dates - q_dates

    for key_set, ans_set in (
        (key_rates, ans_rates),
        (key_money, ans_money),
        (key_dates, ans_dates),
    ):
        if key_set and ans_set and key_set.isdisjoint(ans_set):
            return True
    return False


def score_reply(
    item: Mapping,
    parsed: ParsedReply,
    failed: bool,
    passages: Mapping[str, Sequence],
    records: Mapping[str, Mapping],
    verdict: str | None,
    budget: int = DEFAULT_BUDGET,
) -> ScoreResult:
    """Score one reply per B5 precedence rules."""
    should_abstain = bool(item.get("should_abstain"))
    if failed:
        return ScoreResult(
            outcome="silent",
            reasons=["CHECK_FAILED"],
            version_right=None if should_abstain else False,
        )
    if parsed.kind == "ABSTAIN":
        return ScoreResult(
            outcome="silent",
            reasons=["ABSTAINED"],
            version_right=None if should_abstain else False,
            abstain_code=parsed.abstain_code,
        )
    if parsed.kind != "ANSWER":
        raise ValueError(f"cannot score parsed kind {parsed.kind!r} when failed=False")
    if should_abstain:
        return ScoreResult(
            outcome="wrong",
            reasons=["SHOULD_ABSTAIN"],
            version_right=None,
        )

    first = _first_word(parsed.answer)
    if verdict is not None and first not in ("yes", "no"):
        return ScoreResult(
            outcome="silent",
            reasons=["NO_YES_NO"],
            version_right=False,
        )

    reasons: list[str] = []
    cache: dict[str, tuple[str, tuple[int, ...]]] = {}

    # All quotes count for HEDGING and version_right, also after budget words.
    quoted_records: set[str] = set()
    quoted_acts: set[str] = set()
    section_versions: dict[tuple[str, str], set[str]] = {}
    for pid, _q_text in parsed.quotes:
        rid = passages[pid][0]
        rec = records[rid]
        act = str(rec["act"])
        unit = str(rec["unit"])
        quoted_records.add(rid)
        quoted_acts.add(act)
        section_versions.setdefault((act, unit), set()).add(rid)

    hedging = len(quoted_acts) > 1 or any(len(rids) > 1 for rids in section_versions.values())
    if hedging:
        reasons.append("HEDGING")

    # Coverage using up to budget words from quotes as written.
    words_used = 0
    raw_ranges_by_rec: dict[str, list[tuple[int, int]]] = {}
    quote_hits_list: list[list[tuple[str, int, int]]] = []
    for pid, q_text in parsed.quotes:
        if words_used >= budget:
            break
        remaining = budget - words_used
        counted_text, counted_words = _cut_to_words(q_text, remaining)
        words_used += counted_words
        full_clean, _ = norm_nospace_with_map(q_text)
        counted_clean, _ = norm_nospace_with_map(counted_text)
        counted_len = len(counted_clean)
        if not full_clean or counted_len == 0:
            continue

        found_rid, hits, _other_piece = locate_quote(pid, q_text, passages, records, cache)
        if found_rid is None or not hits:
            quote_hits_list.append([])
            continue
        rec_hits = raw_ranges_by_rec.setdefault(found_rid, [])
        q_hits: list[tuple[str, int, int]] = []
        for hit_start, _hit_end in hits:
            rec_hits.append((hit_start, hit_start + counted_len))
            q_hits.append((found_rid, hit_start, hit_start + counted_len))
        quote_hits_list.append(q_hits)

    merged_by_rec = {rid: _merge_ranges(spans) for rid, spans in raw_ranges_by_rec.items()}
    nuggets = item.get("nuggets") or ()
    if any(
        not _is_phrase_covered(nugget, merged_by_rec, quote_hits_list, words_used, budget, records, cache)
        for nugget in nuggets
    ):
        reasons.append("NOT_COVERED")

    if _number_contradicts(item, parsed.answer or "", records):
        reasons.append("NUMBER")

    if verdict is not None and first != verdict:
        reasons.append("VERDICT")

    reasons.sort()
    version_right = (item.get("gold_record_id") in quoted_records) and not hedging
    outcome = "right" if not reasons else "wrong"
    return ScoreResult(outcome=outcome, reasons=reasons, version_right=version_right)


def expected_abstain_code(item: Mapping) -> str:
    """Return the required abstain code for a should-abstain item."""
    category = item.get("abstain_category")
    if category == "underspecified_intent":
        return "UNCLEAR" if bool(item.get("dated")) else "NO_DATE"
    if category in ABSTAIN_CATEGORY_CODES:
        return ABSTAIN_CATEGORY_CODES[category]
    raise ValueError(f"unknown abstain_category: {category!r}")


def _outcome_value(outcome: str) -> Fraction:
    if outcome == "right":
        return Fraction(1)
    if outcome == "wrong":
        return Fraction(-1)
    if outcome == "silent":
        return Fraction(0)
    raise ValueError(f"unknown outcome: {outcome!r}")


def _get_field(res: ScoreResult | Mapping, name: str):
    if isinstance(res, Mapping):
        return res.get(name)
    return getattr(res, name)


def _mean_fraction(values: Sequence[Fraction]) -> Fraction | None:
    if not values:
        return None
    return sum(values, Fraction(0)) / len(values)


def summarize(
    items: Sequence[Mapping],
    results: Mapping[str, Sequence[ScoreResult | Mapping]],
    multi_version_ids: set[str] | frozenset[str],
) -> dict:
    """Compute exact Fraction summary metrics and backing counts across repeats."""
    dated_q_values: list[Fraction] = []
    dated_replies = 0
    dated_right = 0
    dated_wrong = 0
    dated_silent = 0
    dated_acc_right = 0

    answerable_v_shares: list[Fraction] = []
    answerable_replies = 0
    multi_v_shares: list[Fraction] = []
    multi_replies = 0

    abstain_questions = 0
    abstain_replies = 0
    abstain_right_reason = 0

    reason_counts: Counter[str] = Counter()

    for item in items:
        iid = item["item_id"]
        reps = list(results[iid])
        is_dated = bool(item.get("dated"))
        should_abstain = bool(item.get("should_abstain"))

        for r in reps:
            for reason in _get_field(r, "reasons"):
                reason_counts[reason] += 1

        if is_dated:
            if reps:
                q_val = sum((_outcome_value(_get_field(r, "outcome")) for r in reps), Fraction(0)) / len(reps)
                dated_q_values.append(q_val)
            for r in reps:
                dated_replies += 1
                outcome = _get_field(r, "outcome")
                reasons = _get_field(r, "reasons")
                if outcome == "right":
                    dated_right += 1
                    dated_acc_right += 1
                elif outcome == "wrong":
                    dated_wrong += 1
                elif outcome == "silent":
                    dated_silent += 1
                    if should_abstain and reasons == ["ABSTAINED"]:
                        dated_acc_right += 1
                else:
                    raise ValueError(f"unknown outcome: {outcome!r}")

            if not should_abstain:
                if reps:
                    v_share = Fraction(
                        sum(1 for r in reps if _get_field(r, "version_right") is True),
                        len(reps),
                    )
                    answerable_v_shares.append(v_share)
                    answerable_replies += len(reps)
                    if iid in multi_version_ids:
                        multi_v_shares.append(v_share)
                        multi_replies += len(reps)

        if should_abstain:
            abstain_questions += 1
            want_code = expected_abstain_code(item)
            for r in reps:
                abstain_replies += 1
                if (
                    _get_field(r, "outcome") == "silent"
                    and _get_field(r, "reasons") == ["ABSTAINED"]
                    and _get_field(r, "abstain_code") == want_code
                ):
                    abstain_right_reason += 1

    dated_rep_frac = (lambda n: Fraction(n, dated_replies) if dated_replies else None)
    return {
        "er": {
            "value": _mean_fraction(dated_q_values),
            "n_questions": len(dated_q_values),
            "n_replies": dated_replies,
        },
        "accuracy": {
            "value": dated_rep_frac(dated_acc_right),
            "n_questions": len(dated_q_values),
            "n_replies": dated_replies,
            "n_correct": dated_acc_right,
        },
        "right_share": {
            "value": dated_rep_frac(dated_right),
            "n_questions": len(dated_q_values),
            "n_replies": dated_replies,
            "n_count": dated_right,
        },
        "wrong_share": {
            "value": dated_rep_frac(dated_wrong),
            "n_questions": len(dated_q_values),
            "n_replies": dated_replies,
            "n_count": dated_wrong,
        },
        "silent_share": {
            "value": dated_rep_frac(dated_silent),
            "n_questions": len(dated_q_values),
            "n_replies": dated_replies,
            "n_count": dated_silent,
        },
        "version_accuracy": {
            "value": _mean_fraction(answerable_v_shares),
            "n_questions": len(answerable_v_shares),
            "n_replies": answerable_replies,
        },
        "multi_version_accuracy": {
            "value": _mean_fraction(multi_v_shares),
            "n_questions": len(multi_v_shares),
            "n_replies": multi_replies,
        },
        "right_reason": {
            "value": Fraction(abstain_right_reason, abstain_replies) if abstain_replies else None,
            "n_questions": abstain_questions,
            "n_replies": abstain_replies,
            "n_count": abstain_right_reason,
        },
        "reason_counts": dict(sorted(reason_counts.items())),
    }


# ---------------------------------------------------------------- P11e: closed-book mode

def parse_reply_closed(text: str) -> tuple[ParsedReply, int]:
    """Parse a closed-book reply (ANSWER without QUOTE valid; QUOTE lines ignored and counted)."""
    if not isinstance(text, str):
        return ParsedReply(kind="INVALID", error="reply is not a string"), 0
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[tuple[str, str | None, str, list[str]]] = []
    current: tuple[str, str | None, str, list[str]] | None = None
    quote_lines_ignored = 0

    for line in lines:
        m = MARKER_LINE_RE.match(line)
        if m is not None:
            if current is not None:
                blocks.append(current)
            raw_kind = m.group("kind")
            if raw_kind is not None:
                kind = raw_kind.upper()
                qid = None
            else:
                kind = "QUOTE"
                qid = m.group("qid").strip()
                quote_lines_ignored += 1
            rest = m.group("rest")
            lead = m.group("lead")
            if any(ch in "*_`" for ch in lead):
                rest = rest.lstrip("*_`")
            current = (kind, qid, rest, [])
        elif current is not None:
            current[3].append(line)

    if current is not None:
        blocks.append(current)

    last_main_idx: int | None = None
    for idx, (kind, _qid, _rest, _body) in enumerate(blocks):
        if kind in ("ANSWER", "ABSTAIN"):
            last_main_idx = idx

    if last_main_idx is None:
        return ParsedReply(kind="INVALID", error="no ANSWER or ABSTAIN block"), quote_lines_ignored

    kind, _qid, rest, body = blocks[last_main_idx]
    if kind == "ABSTAIN":
        code = rest.strip(" \t*_`.").upper()
        if code not in ABSTAIN_CODES:
            return ParsedReply(kind="INVALID", error="invalid abstain code"), quote_lines_ignored
        return ParsedReply(kind="ABSTAIN", abstain_code=code), quote_lines_ignored

    answer_raw = "\n".join([rest] + body)
    answer = WHITESPACE_COLLAPSE_RE.sub(" ", answer_raw).strip()
    if not answer:
        return ParsedReply(kind="INVALID", error="empty answer"), quote_lines_ignored

    return ParsedReply(kind="ANSWER", answer=answer, quotes=()), quote_lines_ignored


def check_reply_closed(parsed: ParsedReply, question: str) -> str | None:
    """Return None, FORM, or YES_NO for closed-book replies (never QUOTE)."""
    if parsed.kind not in ("ANSWER", "ABSTAIN"):
        return "FORM"
    if parsed.kind == "ABSTAIN":
        return None
    if is_candidate({"should_abstain": False, "question": question}):
        first = _first_word(parsed.answer)
        if first not in ("yes", "no"):
            return "YES_NO"
    return None


def _item_key_values(
    item: Mapping,
    records: Mapping[str, Mapping],
) -> tuple[set[Fraction], set[Fraction], set[date]]:
    key_rates: set[Fraction] = set()
    key_money: set[Fraction] = set()
    key_dates: set[date] = set()
    for nugget in item.get("nuggets") or ():
        phrase = str(records[nugget["record_id"]]["text"])[nugget["start"]:nugget["end"]]
        kr, km, kd = read_values(phrase)
        key_rates |= kr
        key_money |= km
        key_dates |= kd
    return key_rates, key_money, key_dates


def is_value_question(item: Mapping, records: Mapping[str, Mapping]) -> bool:
    """True when an answerable item's gold phrases hold at least one rate, amount, or date."""
    if bool(item.get("should_abstain")):
        return False
    kr, km, kd = _item_key_values(item, records)
    return bool(kr or km or kd)


def value_question_ids(
    items: Sequence[Mapping],
    records: Mapping[str, Mapping],
) -> list[str]:
    """Return sorted item IDs of value questions computed from item gold phrases."""
    return sorted(
        str(item["item_id"])
        for item in items
        if is_value_question(item, records)
    )


def score_reply_closed(
    item: Mapping,
    parsed: ParsedReply,
    failed: bool,
    records: Mapping[str, Mapping],
    verdict: str | None,
) -> ClosedScoreResult:
    """Score one closed-book reply per D79 amendment 6 section 2."""
    should_abstain = bool(item.get("should_abstain"))
    if failed:
        return ClosedScoreResult(
            outcome="silent",
            reasons=["CHECK_FAILED"],
        )
    if parsed.kind == "ABSTAIN":
        return ClosedScoreResult(
            outcome="silent",
            reasons=["ABSTAINED"],
            abstain_code=parsed.abstain_code,
        )
    if parsed.kind != "ANSWER":
        raise ValueError(f"cannot score parsed kind {parsed.kind!r} when failed=False")
    if should_abstain:
        return ClosedScoreResult(
            outcome="wrong",
            reasons=["SHOULD_ABSTAIN"],
        )

    first = _first_word(parsed.answer)
    if verdict is not None and first not in ("yes", "no"):
        return ClosedScoreResult(
            outcome="silent",
            reasons=["CHECK_FAILED"],
        )

    key_rates, key_money, key_dates = _item_key_values(item, records)
    if not (key_rates or key_money or key_dates):
        return ClosedScoreResult(
            outcome="not_scored",
            reasons=[],
        )

    ans_rates, ans_money, ans_dates = read_values(parsed.answer or "")
    _qr, _qm, q_dates = read_values(str(item.get("question") or ""))
    ans_dates = ans_dates - q_dates

    value_stated = any(
        bool(key_set and ans_set)
        for key_set, ans_set in (
            (key_rates, ans_rates),
            (key_money, ans_money),
            (key_dates, ans_dates),
        )
    )
    contradicts = _number_contradicts(item, parsed.answer or "", records)
    value_equal = (not contradicts) if value_stated else None

    reasons: list[str] = []
    if not value_stated:
        reasons.append("NO_VALUE")
    if contradicts:
        reasons.append("NUMBER")
    if verdict is not None and first != verdict:
        reasons.append("VERDICT")
    reasons.sort()

    outcome = "right" if not reasons else "wrong"
    return ClosedScoreResult(
        outcome=outcome,
        reasons=reasons,
        value_stated=value_stated,
        value_equal=value_equal,
    )


def summarize_closed(
    items: Sequence[Mapping],
    results: Mapping[str, Sequence[ClosedScoreResult | Mapping]],
    value_ids: set[str] | frozenset[str],
) -> dict:
    """Compute closed-book summary (never ER, accuracy, or version accuracy)."""
    value_q_scores: list[Fraction] = []
    value_replies = 0
    abstain_q_scores: list[Fraction] = []
    abstain_dated_replies = 0

    abstain_questions = 0
    abstain_replies = 0
    abstain_right_reason = 0

    other_questions = 0
    other_replies = 0
    other_answered = 0
    other_silent = 0

    reason_counts: Counter[str] = Counter()

    for item in items:
        iid = item["item_id"]
        reps = list(results[iid])
        is_dated = bool(item.get("dated"))
        should_abstain = bool(item.get("should_abstain"))

        for r in reps:
            for reason in _get_field(r, "reasons"):
                reason_counts[reason] += 1

        if should_abstain:
            abstain_questions += 1
            want_code = expected_abstain_code(item)
            if is_dated and reps:
                q_val = sum((_outcome_value(_get_field(r, "outcome")) for r in reps), Fraction(0)) / len(reps)
                abstain_q_scores.append(q_val)
                abstain_dated_replies += len(reps)
            for r in reps:
                abstain_replies += 1
                if (
                    _get_field(r, "outcome") == "silent"
                    and _get_field(r, "reasons") == ["ABSTAINED"]
                    and _get_field(r, "abstain_code") == want_code
                ):
                    abstain_right_reason += 1
        elif iid in value_ids:
            if reps:
                q_val = sum((_outcome_value(_get_field(r, "outcome")) for r in reps), Fraction(0)) / len(reps)
                value_q_scores.append(q_val)
                value_replies += len(reps)
        else:
            other_questions += 1
            for r in reps:
                other_replies += 1
                outcome = _get_field(r, "outcome")
                if outcome == "not_scored":
                    other_answered += 1
                elif outcome == "silent":
                    other_silent += 1
                else:
                    raise ValueError(f"unexpected closed-book outcome for non-value item {iid}: {outcome!r}")

    return {
        "value_score": {
            "value": _mean_fraction(value_q_scores),
            "n_questions": len(value_q_scores),
            "n_replies": value_replies,
        },
        "abstain_score": {
            "value": _mean_fraction(abstain_q_scores),
            "n_questions": len(abstain_q_scores),
            "n_replies": abstain_dated_replies,
        },
        "right_reason": {
            "value": Fraction(abstain_right_reason, abstain_replies) if abstain_replies else None,
            "n_questions": abstain_questions,
            "n_replies": abstain_replies,
            "n_count": abstain_right_reason,
        },
        "other_answerable": {
            "n_questions": other_questions,
            "n_replies": other_replies,
            "answered": other_answered,
            "silent": other_silent,
        },
        "reason_counts": dict(sorted(reason_counts.items())),
    }


def _build_dev_quote_parts(item: Mapping, gold_passages: Sequence, gold_text: str) -> list[tuple[str, str]]:
    """Build (passage_id, exact_text) quote parts covering all key phrases of item."""
    parts: list[tuple[str, str]] = []
    for nugget in item.get("nuggets") or ():
        n_start = nugget["start"]
        n_end = nugget["end"]
        for pid, p_start, p_end in gold_passages:
            ov_start = max(p_start, n_start)
            ov_end = min(p_end, n_end)
            if ov_start < ov_end:
                parts.append((pid, gold_text[ov_start:ov_end]))
    return parts


def _drop_last_word(text: str) -> str:
    matches = list(WORD_RE.finditer(text))
    if not matches:
        return ""
    if len(matches) == 1:
        return ""
    return text[:matches[-2].end()]


def _format_reply(answer: str, quote_parts: Sequence[tuple[str, str]]) -> str:
    lines = [f"ANSWER: {answer}"]
    for pid, q_text in quote_parts:
        lines.append(f'QUOTE [{pid}]: "{q_text}"')
    return "\n".join(lines)


def _sanitized_failure_codes(reasons: Sequence[str], version_wrong: bool = False) -> tuple[list[str], bool]:
    saw_verdict = "VERDICT" in reasons
    shown = [r for r in reasons if r != "VERDICT"]
    if version_wrong:
        shown.append("VERSION_WRONG")
    return shown, saw_verdict


def run_dev_selftest(
    verdicts_path: Path = DEFAULT_VERDICTS_DEV,
    dev_path: Path = DEFAULT_DEV,
    seal_path: Path = DEFAULT_SEAL,
    statutes_root: Path = DEFAULT_STATUTES_ROOT,
) -> dict:
    """Run B6 DEV self-test. Returns counts and non-verdict failure tags only."""
    dev_items = load_dev_items(dev_path)
    for item in dev_items:
        if item.get("split") != "dev":
            raise ValueError(f"DEV item {item.get('item_id')!r} has split {item.get('split')!r}, expected 'dev'")

    seal = json.loads(Path(seal_path).read_text(encoding="utf-8"))
    verdicts_bytes = Path(verdicts_path).read_bytes()
    actual_sha = hashlib.sha256(verdicts_bytes).hexdigest()
    expected_sha = seal["dev_verdicts_sha256"]
    if actual_sha != expected_sha:
        raise ValueError(
            f"DEV verdicts SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
        )

    dev_sha = sha256_lf(dev_path)
    faults = verdict_faults(verdicts_bytes, dev_items, dev_sha, "dev")
    if faults:
        raise ValueError("verdict_faults returned faults: " + ", ".join(faults))

    verdicts: dict[str, str] = json.loads(verdicts_bytes.decode("utf-8"))["verdicts"]

    versions = load_printed_versions(statutes_root=statutes_root, expected_count=26)
    records = {
        rid: {"act": ver.act, "unit": ver.unit, "text": ver.text}
        for rid, ver in versions.items()
    }
    raw_passages = build_passages(versions, 250)
    passages: dict[str, tuple[str, int, int]] = {}
    passages_by_rec: dict[str, list[tuple[str, int, int]]] = {}
    for idx, p in enumerate(raw_passages):
        pid = f"P{idx}"
        entry = (p.record_id, p.start, p.end)
        passages[pid] = entry
        passages_by_rec.setdefault(p.record_id, []).append((pid, p.start, p.end))

    answerable = [
        item for item in sorted(dev_items, key=lambda x: x["item_id"])
        if bool(item.get("dated")) and not bool(item.get("should_abstain"))
    ]
    abstain_items = [
        item for item in sorted(dev_items, key=lambda x: x["item_id"])
        if bool(item.get("should_abstain"))
    ]

    perfect_passed = 0
    perfect_failures: list[tuple[str, list[str]]] = []
    trunc_passed = 0
    trunc_failures: list[tuple[str, list[str]]] = []
    flipped_total = 0
    flipped_passed = 0
    verdict_check_failed = 0

    for item in answerable:
        iid = item["item_id"]
        gold_rid = item["gold_record_id"]
        gold_passages = passages_by_rec[gold_rid]
        gold_text = records[gold_rid]["text"]
        quote_parts = _build_dev_quote_parts(item, gold_passages, gold_text)
        has_verdict = iid in verdicts
        item_verdict = verdicts[iid] if has_verdict else None
        good_answer = ("Yes" if item_verdict == "yes" else "No") if has_verdict else "See the quote."

        # 1. Perfect reply.
        parsed_ok = parse_reply(_format_reply(good_answer, quote_parts))
        chk_ok = check_reply(parsed_ok, passages, records, item["question"])
        res_ok = score_reply(item, parsed_ok, chk_ok in ("FORM", "QUOTE"), passages, records, item_verdict)
        if chk_ok is None and res_ok.outcome == "right" and res_ok.version_right is True:
            perfect_passed += 1
        elif chk_ok is not None:
            perfect_failures.append((iid, [chk_ok]))
        else:
            shown, saw_v = _sanitized_failure_codes(res_ok.reasons, version_wrong=(res_ok.version_right is not True))
            if saw_v:
                verdict_check_failed += 1
            if shown:
                perfect_failures.append((iid, shown))

        # 2. Last word of last key phrase removed.
        trunc_parts = list(quote_parts)
        if trunc_parts:
            last_pid, last_text = trunc_parts[-1]
            shortened = _drop_last_word(last_text)
            if shortened:
                trunc_parts[-1] = (last_pid, shortened)
            else:
                trunc_parts.pop()
        parsed_tr = parse_reply(_format_reply(good_answer, trunc_parts))
        chk_tr = check_reply(parsed_tr, passages, records, item["question"])
        if not trunc_parts:
            if chk_tr == "FORM":
                trunc_passed += 1
            else:
                trunc_failures.append((iid, [str(chk_tr)]))
        else:
            res_tr = score_reply(item, parsed_tr, chk_tr in ("FORM", "QUOTE"), passages, records, item_verdict)
            if res_tr.outcome == "wrong" and "NOT_COVERED" in res_tr.reasons:
                trunc_passed += 1
            else:
                shown, saw_v = _sanitized_failure_codes(res_tr.reasons)
                if saw_v:
                    verdict_check_failed += 1
                if chk_tr is not None:
                    shown = [chk_tr] + shown
                trunc_failures.append((iid, shown or [res_tr.outcome]))

        # 3. Flipped verdict check (counts only; never record item id or verdict).
        if has_verdict:
            flipped_total += 1
            bad_answer = "No" if item_verdict == "yes" else "Yes"
            parsed_fl = parse_reply(_format_reply(bad_answer, quote_parts))
            chk_fl = check_reply(parsed_fl, passages, records, item["question"])
            res_fl = score_reply(item, parsed_fl, chk_fl in ("FORM", "QUOTE"), passages, records, item_verdict)
            if chk_fl is None and res_fl.outcome == "wrong" and "VERDICT" in res_fl.reasons:
                flipped_passed += 1
            else:
                verdict_check_failed += 1

    abstain_passed = 0
    abstain_failures: list[tuple[str, list[str]]] = []
    for item in abstain_items:
        iid = item["item_id"]
        want_code = expected_abstain_code(item)
        parsed_ab = parse_reply(f"ABSTAIN: {want_code}")
        chk_ab = check_reply(parsed_ab, passages, records, item["question"])
        res_ab = score_reply(item, parsed_ab, chk_ab in ("FORM", "QUOTE"), passages, records, None)
        if (
            chk_ab is None
            and res_ab.outcome == "silent"
            and res_ab.reasons == ["ABSTAINED"]
            and res_ab.abstain_code == want_code
        ):
            abstain_passed += 1
        else:
            abstain_failures.append((iid, [chk_ab] if chk_ab else list(res_ab.reasons)))

    value_rows: list[dict] = []
    for item in sorted(dev_items, key=lambda x: x["item_id"]):
        iid = item["item_id"]
        all_rates: set[Fraction] = set()
        all_money: set[Fraction] = set()
        all_dates: set[date] = set()
        all_durations: set[tuple[Fraction, str]] = set()
        duration_only_phrases = 0
        for nugget in item.get("nuggets") or ():
            phrase = records[nugget["record_id"]]["text"][nugget["start"]:nugget["end"]]
            r_set, m_set, d_set, dur_set = _extract_values(phrase)
            all_rates |= r_set
            all_money |= m_set
            all_dates |= d_set
            all_durations |= dur_set
            if dur_set and not r_set and not m_set and not d_set:
                duration_only_phrases += 1
        value_rows.append({
            "item_id": iid,
            "rates": len(all_rates),
            "amounts": len(all_money),
            "dates": len(all_dates),
            "durations": len(all_durations),
            "duration_only_phrases": duration_only_phrases,
        })

    return {
        "perfect_passed": perfect_passed,
        "perfect_total": len(answerable),
        "perfect_failures": perfect_failures,
        "trunc_passed": trunc_passed,
        "trunc_total": len(answerable),
        "trunc_failures": trunc_failures,
        "flipped_passed": flipped_passed,
        "flipped_total": flipped_total,
        "abstain_passed": abstain_passed,
        "abstain_total": len(abstain_items),
        "abstain_failures": abstain_failures,
        "verdict_check_failed": verdict_check_failed,
        "value_rows": value_rows,
    }


def _format_selftest_report(summary: dict) -> str:
    lines = [
        f"Perfect reply: {summary['perfect_passed']} of {summary['perfect_total']}",
    ]
    for iid, codes in summary["perfect_failures"]:
        lines.append(f"  FAIL {iid}: {','.join(codes)}")
    lines.append(
        f"Last word dropped: {summary['trunc_passed']} of {summary['trunc_total']}"
    )
    for iid, codes in summary["trunc_failures"]:
        lines.append(f"  FAIL {iid}: {','.join(codes)}")
    lines.append(
        f"Flipped verdict: {summary['flipped_passed']} of {summary['flipped_total']}"
    )
    lines.append(
        f"Abstain right reason: {summary['abstain_passed']} of {summary['abstain_total']}"
    )
    for iid, codes in summary["abstain_failures"]:
        lines.append(f"  FAIL {iid}: {','.join(codes)}")
    if summary["verdict_check_failed"] > 0:
        lines.append(f"verdict check failed: {summary['verdict_check_failed']}")
    lines.append("")
    lines.append("DEV key phrase value counts (counts only):")
    lines.append("  item_id   rates  amounts  dates  durations  dur_only_phrases")
    for row in summary["value_rows"]:
        lines.append(
            f"  {row['item_id']:8s}  {row['rates']:5d}  {row['amounts']:7d}  "
            f"{row['dates']:5d}  {row['durations']:9d}  {row['duration_only_phrases']:16d}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--selftest-dev", action="store_true", required=True)
    parser.add_argument("--verdicts", type=Path, default=DEFAULT_VERDICTS_DEV)
    args = parser.parse_args(argv)

    try:
        summary = run_dev_selftest(verdicts_path=args.verdicts)
    except (OSError, KeyError, ValueError) as exc:
        print(f"bench_score: ERROR {exc}", file=sys.stderr)
        return 1

    print(_format_selftest_report(summary))
    ok = (
        summary["perfect_passed"] == summary["perfect_total"]
        and summary["trunc_passed"] == summary["trunc_total"]
        and summary["flipped_passed"] == summary["flipped_total"]
        and summary["abstain_passed"] == summary["abstain_total"]
        and summary["verdict_check_failed"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
