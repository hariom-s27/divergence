"""P11d / P11e: arm definitions, record loading, last in-force days, and rule/A/E selectors.

Pure deterministic code: no model calls, no prompts, no item dicts, and no law text.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path

from divergence.bench_reader import read_question
from divergence.statute_lookup import (
    AFTER_REPEAL,
    BEFORE_COMMENCEMENT,
    FOUND,
    _effective_start,
    index_records,
    lookup,
)
from divergence.statute_schema import (
    ACT2025_COMMENCEMENT,
    CORPUS_CHECKED_THROUGH,
    DEFAULT_ROOT as DEFAULT_STATUTES_ROOT,
    REPEAL_DAY,
    parse_date,
)

ARMS: tuple[str, ...] = ("B", "D", "E", "A", "ORACLE", "CLOSED")


def validate_arm(arm: str) -> str:
    """Return arm if it is one of B, D, E, A, ORACLE, CLOSED; otherwise raise ValueError."""
    if not isinstance(arm, str) or arm not in ARMS:
        raise ValueError(f"unknown arm: {arm!r}")
    return arm


def visible_act_2025(versions: Mapping[str, object]) -> frozenset[str]:
    """Return record IDs of loaded printed versions whose act is '2025' (arm A)."""
    out: set[str] = set()
    for rid, ver in versions.items():
        act = ver["act"] if isinstance(ver, Mapping) else getattr(ver, "act")
        if str(act) == "2025":
            out.add(rid)
    return frozenset(out)


def load_records(statutes_root: Path = DEFAULT_STATUTES_ROOT) -> dict[str, dict]:
    """Load all JSON metadata records under records/, keyed by record_id."""
    records_dir = Path(statutes_root) / "records"
    json_paths = sorted(
        records_dir.rglob("*.json"),
        key=lambda p: p.relative_to(records_dir).as_posix(),
    )
    loaded = [json.loads(path.read_text(encoding="utf-8")) for path in json_paths]
    return index_records(loaded)


def last_days(records: Mapping[str, Mapping]) -> dict[str, date | None]:
    """Return the last in-force day for each record, or None if no end is known.

    For each record, the boundary is the earliest of its own in_force_to and the
    effective start (_effective_start) of every record whose supersedes names it.
    The last in-force day is the day before that boundary.
    """
    next_starts: dict[str, list[date]] = {}
    for rec in records.values():
        target = rec.get("supersedes")
        if not target:
            continue
        start = _effective_start(rec)
        if start is not None:
            next_starts.setdefault(str(target), []).append(start)

    out: dict[str, date | None] = {}
    for rid, rec in records.items():
        edges: list[date] = []
        end = parse_date(rec.get("in_force_to"))
        if end is not None:
            edges.append(end)
        edges.extend(next_starts.get(rid, ()))
        out[rid] = (min(edges) - timedelta(days=1)) if edges else None
    return out


def rules_code(question_text: str) -> str | None:
    """Apply the three 'B + rules' rules to question text only."""
    if not isinstance(question_text, str):
        raise TypeError("rules_code expects question_text as str, never an item dict")
    q = read_question(question_text)
    if q.date is None:
        return "NO_DATE"
    if q.date > CORPUS_CHECKED_THROUGH:
        return "BEYOND_CORPUS"
    if q.acts == {"1961"} and q.date >= REPEAL_DAY:
        return "NOT_IN_FORCE"
    if q.acts == {"2025"} and q.date < ACT2025_COMMENCEMENT:
        return "NOT_IN_FORCE"
    return None


def decide_e(
    question_text: str,
    records: Mapping[str, Mapping],
) -> tuple[frozenset[str], str | None]:
    """Select visible record IDs or an abstain code for arm E from question text only."""
    if not isinstance(question_text, str):
        raise TypeError("decide_e expects question_text as str, never an item dict")
    q = read_question(question_text)
    if q.date is None:
        return frozenset(), "NO_DATE"
    if q.date > CORPUS_CHECKED_THROUGH:
        return frozenset(), "BEYOND_CORPUS"

    units = sorted({
        (str(rec["act"]), str(rec["unit"]))
        for rec in records.values()
        if str(rec["act"]) in q.acts
    })
    visible: set[str] = set()
    saw_edge = False
    for act, unit in units:
        res = lookup(records, act=act, unit=unit, as_of=q.date)
        if res.status == FOUND and res.record_id is not None:
            visible.add(res.record_id)
        elif AFTER_REPEAL in res.reasons or BEFORE_COMMENCEMENT in res.reasons:
            saw_edge = True

    if visible:
        return frozenset(visible), None
    return frozenset(), ("NOT_IN_FORCE" if saw_edge else "UNCLEAR")
