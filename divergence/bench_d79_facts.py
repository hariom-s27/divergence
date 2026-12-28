"""Deterministic facts and text verification for D79 (P11a Part A).

Reads committed metadata only (never local statute bodies, TEST.jsonl or verdict files)
and never prints which TEST question belongs to which group, section or version pair.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections import Counter
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from divergence.bench_slots import active_slots, load_spec, read_slots
from divergence.statute_schema import (
    ACT2025_COMMENCEMENT,
    CORPUS_CHECKED_THROUGH,
    REPEAL_DAY,
    parse_date,
    tax_year_start,
)

# retired before the seal, see logs/P10f_report.md
RETIRED = {"T-001", "T-012"}
FACTS_VERSION = 1

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent
DEFAULT_SLOTS = PACKAGE_DIR / "bench" / "slots" / "SLOTS-v1.csv"
DEFAULT_SPEC = PACKAGE_DIR / "bench" / "SPEC-v1.json"
DEFAULT_DEV = PACKAGE_DIR / "bench" / "items" / "DEV.jsonl"
DEFAULT_MAPPING = PACKAGE_DIR / "statutes" / "MAPPING.csv"
DEFAULT_RECORDS = PACKAGE_DIR / "statutes" / "records"
DEFAULT_DOC = PACKAGE_DIR / "DECISION-D79.md"
DEFAULT_OUT = PACKAGE_DIR / "bench" / "d79_facts.json"

FACTS_MARK_RE = re.compile(r"\[facts:\s*([^\]]+)\]")
SPLIT_LIST_RE = re.compile(r"[;,]")
NOTE_TAG_RE = re.compile(r"[,;\s]+")
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
MONTH_NAMES = (
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
REQUIRED_SIM_ROUNDS = 10000
FILL_SHARES = (0.05, 0.10, 0.20, 0.30, 0.50)
FILL_MARKS = (
    "⟦date of the commit⟧",
    "⟦sim: false_alarm⟧",
    "⟦sim: detect_5⟧",
    "⟦sim: detect_holm⟧",
    "⟦sim: inside_table⟧",
    "⟦sim: file⟧",
    "⟦sim: sha⟧",
)

# Exact phrases in divergence/DECISION-D79.md (backticked markers, Option 1).
PHRASE_SPECS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("test.items",), "| {v} `[facts: test.items]` |"),
    (("test.dated",), "| {v} `[facts: test.dated]` |"),
    (("test.undated",), "| {v} `[facts: test.undated]` |"),
    (("test.answerable",), "| {v} `[facts: test.answerable]` |"),
    (("test.dated_abstain",), "| {v} `[facts: test.dated_abstain]` |"),
    (("test.multiversion",), "| {v} `[facts: test.multiversion]` |"),
    (("test.multiversion_sections",), "| {v} `[facts: test.multiversion_sections]` |"),
    (("dev.tuning",), "| {v} `[facts: dev.tuning]` |"),
    (("corpus.body_chars",), "({v} characters `[facts: corpus.body_chars]`)"),
    (("rules.test_agree",), "for {v} of 100 questions `[facts: rules.test_agree]`"),
    (("er.max",), "is {v} `[facts: er.max]`"),
    (("test.singleversion",), "{v} single-version `[facts: test.singleversion]`"),
    (("groups.dated",), "gives {v} groups `[facts: groups.dated]`"),
    (("groups.patterns",), "{v} sign patterns `[facts: groups.patterns]`"),
    (("groups.multiversion",), "only {v} of the 10 `[facts: groups.multiversion]`"),
    (("pairs.count",), "gives {v} units `[facts: pairs.count]`"),
    (("pairs.count_with_single",), "would give {v} `[facts: pairs.count_with_single]`"),
    (("test.outside_dev_sections",),
     "the {v} questions in sections that DEV does not use `[facts: test.outside_dev_sections]`"),
    (("test.in_dev_sections", "test.shared_gold"),
     "- {v1} of 100 TEST questions are in sections that DEV also uses, and "
     "{v2} of the 72 answerable ones share a gold record with a DEV question "
     "`[facts: test.in_dev_sections, test.shared_gold]`"),
)


def _display_path(path: Path) -> str:
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return Path(path).name


def sha256_lf(path: Path) -> str:
    """SHA-256 of file bytes after converting CRLF to LF."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def _record_paths(records_dir: Path) -> list[Path]:
    root = Path(records_dir)
    return sorted(root.rglob("*.json"), key=lambda p: p.relative_to(root).as_posix())


def sha256_records_dir(records_dir: Path) -> str:
    """Single SHA-256 over all record JSON files in sorted POSIX relative path order (LF)."""
    root = Path(records_dir)
    digest = hashlib.sha256()
    for path in _record_paths(root):
        rel = path.relative_to(root).as_posix().encode("utf-8")
        data = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(rel)
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()


def load_active_test_questions(
    slots_path: Path = DEFAULT_SLOTS,
    spec_path: Path = DEFAULT_SPEC,
    retired: set[str] | frozenset[str] = RETIRED,
) -> list[dict[str, str]]:
    """Return rows of split test whose slot is active under active_slots()."""
    spec = load_spec(spec_path)
    cap = spec["max_test_items_per_unit"]
    rows = read_slots(slots_path)
    active_ids, _pulled, errors = active_slots(rows, "test", retired, cap)
    if errors:
        raise ValueError("active_slots returned errors: " + "; ".join(errors))
    active_set = set(active_ids)
    return [row for row in rows if row["split"] == "test" and row["slot_id"] in active_set]


def load_records_metadata(records_dir: Path = DEFAULT_RECORDS) -> list[dict]:
    """Load metadata JSON records from all subfolders without reading body files."""
    return [json.loads(path.read_text(encoding="utf-8")) for path in _record_paths(records_dir)]


def load_dev_items(dev_path: Path = DEFAULT_DEV) -> list[dict]:
    """Load DEV JSONL items."""
    text = Path(dev_path).read_text(encoding="utf-8").replace("\r\n", "\n")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def load_mapping_links(
    mapping_path: Path = DEFAULT_MAPPING,
) -> list[tuple[tuple[str, str], tuple[str, str]]]:
    """Parse MAPPING.csv links between section_1961 and each entry in operative_2025."""
    text = Path(mapping_path).read_text(encoding="utf-8").replace("\r\n", "\n")
    links: list[tuple[tuple[str, str], tuple[str, str]]] = []
    for row in csv.DictReader(io.StringIO(text)):
        s1961 = (row.get("section_1961") or "").strip()
        op2025 = (row.get("operative_2025") or "").strip()
        if not s1961 or not op2025:
            continue
        for part in SPLIT_LIST_RE.split(op2025):
            s2025 = part.strip()
            if s2025:
                links.append((("1961", s1961), ("2025", s2025)))
    return links


def printed_version_counts(records: list[dict]) -> dict[tuple[str, str], int]:
    """Count printed versions per (act, unit): status != never_operative and body_chars > 0."""
    counts: Counter[tuple[str, str]] = Counter()
    for record in records:
        if record.get("status") != "never_operative" and (record.get("body_chars") or 0) > 0:
            counts[(record["act"], record["unit"])] += 1
    return dict(counts)


def is_dated(row: dict[str, str]) -> bool:
    return bool((row.get("as_of") or "").strip() or (row.get("tax_year") or "").strip())


def is_abstain(row: dict[str, str]) -> bool:
    return row.get("should_abstain") == "true"


def is_answerable(row: dict[str, str]) -> bool:
    return is_dated(row) and not is_abstain(row)


def is_multiversion(row: dict[str, str], version_counts: dict[tuple[str, str], int]) -> bool:
    return is_answerable(row) and version_counts.get((row["act"], row["unit"]), 0) > 1


def rule_date(row: dict[str, str]) -> date | None:
    """Return comparison date for a slot row; tax_year YYYY-YY maps to YYYY-04-01."""
    as_of = (row.get("as_of") or "").strip()
    tax_year = (row.get("tax_year") or "").strip()
    if as_of and tax_year:
        raise ValueError("row has both as_of and tax_year")
    if as_of:
        return parse_date(as_of)
    if tax_year:
        return date(tax_year_start(tax_year), 4, 1)
    return None


def three_rules_abstain(row: dict[str, str]) -> bool:
    """The three rules: abstain if undated, after 2026-11-15, or wrong side of 2026-04-01."""
    point = rule_date(row)
    if point is None:
        return True
    if point > CORPUS_CHECKED_THROUGH:
        return True
    act = row["act"]
    if act == "1961":
        return point >= REPEAL_DAY
    if act == "2025":
        return point < ACT2025_COMMENCEMENT
    raise ValueError(f"unknown act: {act!r}")


def dated_groups(
    dated_questions: list[dict[str, str]],
    mapping_links: list[tuple[tuple[str, str], tuple[str, str]]],
) -> list[list[int]]:
    """Group dated questions linked by slot_id, section (act, unit), or MAPPING.csv chains.

    Returns groups (lists of indices into dated_questions) holding at least one dated question,
    sorted deterministically by each group's smallest index.
    """
    parent: dict[tuple[str, ...], tuple[str, ...]] = {}

    def find(node: tuple[str, ...]) -> tuple[str, ...]:
        while parent.get(node, node) != node:
            parent[node] = parent.get(parent[node], parent[node])
            node = parent[node]
        parent.setdefault(node, node)
        return node

    def union(a: tuple[str, ...], b: tuple[str, ...]) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for (act1, unit1), (act2, unit2) in mapping_links:
        union(("sec", act1, unit1), ("sec", act2, unit2))

    for row in dated_questions:
        if not is_dated(row):
            raise ValueError("dated_groups expects dated questions only")
        union(("slot", row["slot_id"]), ("sec", row["act"], row["unit"]))

    grouped: dict[tuple[str, ...], list[int]] = {}
    for idx, row in enumerate(dated_questions):
        root = find(("slot", row["slot_id"]))
        grouped.setdefault(root, []).append(idx)
    return sorted(grouped.values(), key=lambda idxs: idxs[0])


def version_pair_groups(
    questions: list[dict[str, str]],
    version_counts: dict[tuple[str, str], int],
    include_single: bool = False,
) -> dict[tuple[str, ...], list[int]]:
    """Group multi-version questions by slot version pair (sorted unique gold_record_id tuple).

    When include_single=True, the slot's single-version answerable gold_record_ids also enter
    the key tuple; slots without any multi-version question are excluded either way.
    Values are sorted lists of indices of the multi-version questions in `questions`.
    """
    by_slot: dict[str, list[tuple[int, str, bool]]] = {}
    for idx, row in enumerate(questions):
        if not is_answerable(row):
            continue
        gid = (row.get("gold_record_id") or "").strip()
        if not gid:
            raise ValueError("answerable question missing gold_record_id")
        mv = is_multiversion(row, version_counts)
        by_slot.setdefault(row["slot_id"], []).append((idx, gid, mv))

    pairs: dict[tuple[str, ...], list[int]] = {}
    for items in by_slot.values():
        mv_items = [item for item in items if item[2]]
        if not mv_items:
            continue
        if include_single:
            key = tuple(sorted({gid for _idx, gid, _mv in items}))
        else:
            key = tuple(sorted({gid for _idx, gid, _mv in mv_items}))
        pairs.setdefault(key, []).extend(idx for idx, _gid, _mv in mv_items)
    return {key: sorted(idxs) for key, idxs in sorted(pairs.items())}


def _has_note_tag(notes: str | None, tag: str) -> bool:
    return tag in {tok for tok in NOTE_TAG_RE.split(notes or "") if tok}


def _is_dev_answerable(item: dict) -> bool:
    dated = bool((item.get("as_of") or "").strip() or (item.get("tax_year") or "").strip())
    return dated and not bool(item.get("should_abstain"))


def compute_facts(
    slots_path: Path = DEFAULT_SLOTS,
    spec_path: Path = DEFAULT_SPEC,
    dev_path: Path = DEFAULT_DEV,
    mapping_path: Path = DEFAULT_MAPPING,
    records_dir: Path = DEFAULT_RECORDS,
    retired: set[str] | frozenset[str] = RETIRED,
) -> dict:
    """Compute all D79 facts document fields from committed files."""
    test_qs = load_active_test_questions(slots_path, spec_path, retired)
    records = load_records_metadata(records_dir)
    dev_items = load_dev_items(dev_path)
    mapping_links = load_mapping_links(mapping_path)
    version_counts = printed_version_counts(records)

    dated_qs = [q for q in test_qs if is_dated(q)]
    undated_count = len(test_qs) - len(dated_qs)
    answerable_qs = [q for q in dated_qs if not is_abstain(q)]
    dated_abstain_count = len(dated_qs) - len(answerable_qs)
    mv_qs = [q for q in answerable_qs if is_multiversion(q, version_counts)]
    sv_count = len(answerable_qs) - len(mv_qs)
    mv_sections = {(q["act"], q["unit"]) for q in mv_qs}

    groups = dated_groups(dated_qs, mapping_links)
    mv_group_count = sum(1 for idxs in groups if any(is_multiversion(dated_qs[i], version_counts) for i in idxs))

    pairs = version_pair_groups(dated_qs, version_counts, include_single=False)
    pairs_with_single = version_pair_groups(dated_qs, version_counts, include_single=True)

    rules_agree = sum(1 for q in test_qs if three_rules_abstain(q) == is_abstain(q))

    dev_tuning = sum(1 for item in dev_items if not _has_note_tag(item.get("notes"), "not-for-tuning"))
    dev_sections = {(item["act"], item["unit"]) for item in dev_items}
    in_dev_sections = sum(1 for q in test_qs if (q["act"], q["unit"]) in dev_sections)
    outside_dev_sections = len(test_qs) - in_dev_sections

    dev_gold_ids = set()
    for item in dev_items:
        if _is_dev_answerable(item):
            gid = (item.get("gold_record_id") or "").strip()
            if gid:
                dev_gold_ids.add(gid)
    shared_gold = sum(1 for q in answerable_qs if (q.get("gold_record_id") or "").strip() in dev_gold_ids)

    body_chars_total = sum((r.get("body_chars") or 0) for r in records)
    er_max = f"{len(answerable_qs)}/{len(dated_qs)}"

    entries = [
        ("test.items", len(test_qs), "Active TEST questions (rows of split test in active slots)."),
        ("test.dated", len(dated_qs), "Active TEST questions with non-empty as_of or tax_year."),
        ("test.undated", undated_count, "Active TEST questions with empty as_of and tax_year."),
        ("test.answerable", len(answerable_qs), "Dated active TEST questions with should_abstain != true."),
        ("test.dated_abstain", dated_abstain_count, "Dated active TEST questions with should_abstain == true."),
        ("test.multiversion", len(mv_qs),
         "Answerable TEST questions whose section (act, unit) has > 1 printed version."),
        ("test.multiversion_sections", len(mv_sections),
         "Distinct (act, unit) sections among multi-version TEST questions."),
        ("test.singleversion", sv_count, "Answerable TEST questions that are not multi-version."),
        ("dev.tuning", dev_tuning, "DEV items whose notes do not hold the tag not-for-tuning."),
        ("corpus.body_chars", body_chars_total, "Sum of body_chars across all statute record JSONs (empty = 0)."),
        ("rules.test_agree", rules_agree,
         "Active TEST questions where the three rules agree with should_abstain."),
        ("er.max", er_max, "Maximum Effective Reliability expressed as '<answerable>/<dated>'."),
        ("groups.dated", len(groups),
         "Groups of dated TEST questions linked by slot_id, section or operative_2025 chains."),
        ("groups.patterns", 2 ** len(groups), "Number of sign-flip patterns (2 ** groups.dated)."),
        ("groups.multiversion", mv_group_count,
         "Groups that hold at least one multi-version TEST question."),
        ("pairs.count", len(pairs),
         "Distinct sorted unique gold_record_id tuples across multi-version questions per slot."),
        ("pairs.count_with_single", len(pairs_with_single),
         "Same as pairs.count, also adding single-version answerable gold_record_ids of those slots."),
        ("test.in_dev_sections", in_dev_sections,
         "Active TEST questions whose (act, unit) appears in DEV.jsonl."),
        ("test.outside_dev_sections", outside_dev_sections,
         "Active TEST questions whose (act, unit) does not appear in DEV.jsonl."),
        ("test.shared_gold", shared_gold,
         "Answerable TEST questions whose gold_record_id is also an answerable DEV item's gold_record_id."),
    ]
    facts = [
        {"key": key, "value": value, "definition": definition}
        for key, value, definition in sorted(entries, key=lambda item: item[0])
    ]
    sources = {
        "dev": {"path": _display_path(dev_path), "sha256": sha256_lf(dev_path)},
        "mapping": {"path": _display_path(mapping_path), "sha256": sha256_lf(mapping_path)},
        "records": {
            "path": _display_path(records_dir),
            "file_count": len(records),
            "sha256": sha256_records_dir(records_dir),
        },
        "slots": {"path": _display_path(slots_path), "sha256": sha256_lf(slots_path)},
    }
    return {"version": FACTS_VERSION, "sources": sources, "facts": facts}


def facts_bytes(doc: dict) -> bytes:
    """Canonical JSON serialization: sorted keys, indent 2, LF terminator."""
    return (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def facts_map(doc: dict) -> dict[str, int | str]:
    return {fact["key"]: fact["value"] for fact in doc["facts"]}


def _format_value(value: int | str) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def extract_fact_keys(text: str) -> tuple[set[str], int]:
    """Extract all keys from [facts: ...] marks (excluding example <key>) and mark count."""
    keys: set[str] = set()
    mark_count = 0
    for raw in FACTS_MARK_RE.findall(text):
        parts = [part.strip() for part in raw.split(",") if part.strip()]
        if parts == ["<key>"]:
            continue
        mark_count += 1
        keys.update(parts)
    return keys, mark_count


def check_text(doc_text: str, values: dict[str, int | str]) -> tuple[list[str], set[str]]:
    """Verify DECISION-D79.md fact marks and exact phrases. Returns (errors, bad_keys)."""
    text = doc_text.replace("\r\n", "\n")
    errors: list[str] = []
    bad_keys: set[str] = set()

    found_keys, mark_count = extract_fact_keys(text)
    expected_keys = set(values.keys())
    unknown = sorted(found_keys - expected_keys)
    missing = sorted(expected_keys - found_keys)
    if unknown:
        errors.append("unknown fact key(s) in text: " + ", ".join(unknown))
    if missing:
        errors.append("missing fact key(s) in text: " + ", ".join(missing))
        bad_keys.update(missing)
    if mark_count != len(PHRASE_SPECS):
        errors.append(f"expected {len(PHRASE_SPECS)} [facts: ...] marks (excluding <key>), found {mark_count}")

    for keys, template in PHRASE_SPECS:
        if any(key not in values for key in keys):
            errors.append("missing computed key(s) for phrase: " + ", ".join(keys))
            bad_keys.update(keys)
            continue
        if len(keys) == 1:
            phrase = template.format(v=_format_value(values[keys[0]]))
        else:
            phrase = template.format(v1=_format_value(values[keys[0]]), v2=_format_value(values[keys[1]]))
        count = text.count(phrase)
        if count != 1:
            errors.append(
                f"text mismatch for {', '.join(keys)}: expected 1 occurrence of {phrase!r}, found {count}"
            )
            bad_keys.update(keys)
    return errors, bad_keys


def _print_key_status(values: dict[str, int | str], bad_keys: set[str]) -> None:
    for key in sorted(values):
        status = "DIFFERENT" if key in bad_keys else "OK"
        print(f"{key} {values[key]} {status}")


def format_date_long(iso_date: str) -> str:
    """Format YYYY-MM-DD as '28 December 2026' (day without leading zero, English month)."""
    if not DATE_RE.match(iso_date):
        raise ValueError(f"invalid date (expected YYYY-MM-DD): {iso_date!r}")
    parsed = date.fromisoformat(iso_date)
    return f"{parsed.day} {MONTH_NAMES[parsed.month]} {parsed.year}"


def format_pct(value: float) -> str:
    """Whole percent (round half up); '<1%' below 0.01, '>99%' above 0.99."""
    if value < 0.01:
        return "<1%"
    if value > 0.99:
        return ">99%"
    pct = int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"{pct}%"


def format_pct_range(lo: float, hi: float) -> str:
    """En-dash range '12–34%'; if both ends format identically, write once."""
    first = format_pct(lo)
    second = format_pct(hi)
    if first == second:
        return first
    return f"{first[:-1]}–{second}"


def format_inside_table(summary: dict) -> str:
    """Build the 4-line Markdown table for ⟦sim: inside_table⟧."""
    small_by_share = {round(row["share"], 4): row for row in summary["inside_small"]}
    full_by_share = {round(row["share"], 4): row for row in summary["inside_full"]}
    missing_small = [s for s in FILL_SHARES if round(s, 4) not in small_by_share]
    missing_full = [s for s in FILL_SHARES if round(s, 4) not in full_by_share]
    if missing_small or missing_full:
        raise ValueError(f"simulation summary missing shares: small={missing_small}, full={missing_full}")
    small_cells = [
        format_pct_range(small_by_share[round(s, 4)]["min"], small_by_share[round(s, 4)]["max"])
        for s in FILL_SHARES
    ]
    full_cells = [format_pct(full_by_share[round(s, 4)]["value"]) for s in FILL_SHARES]
    return "\n".join([
        "| Share of questions that differ | 5% | 10% | 20% | 30% | 50% |",
        "|---|---|---|---|---|---|",
        "| Small differences | " + " | ".join(small_cells) + " |",
        "| Full differences | " + " | ".join(full_cells) + " |",
    ])


def fill_d79_text(
    doc_text: str,
    sim_doc: dict,
    sim_path: Path,
    iso_date: str,
    current_slots_sha: str,
    values: dict[str, int | str],
) -> tuple[str, dict[str, str]]:
    """Replace the 7 D79 fill marks using verified simulation JSON. Returns (new_text, replacements)."""
    if sim_doc.get("rounds") != REQUIRED_SIM_ROUNDS:
        raise ValueError(f"simulation rounds must be {REQUIRED_SIM_ROUNDS}, got {sim_doc.get('rounds')!r}")
    if sim_doc.get("slots_sha256") != current_slots_sha:
        raise ValueError("simulation slots_sha256 does not match current SLOTS-v1.csv")

    text = doc_text.replace("\r\n", "\n")
    for mark in FILL_MARKS:
        count = text.count(mark)
        if count != 1:
            raise ValueError(f"mark {mark} must occur exactly once, found {count}")

    summary = sim_doc["summary"]
    sim_file = Path(sim_path)
    sim_sha = hashlib.sha256(sim_file.read_bytes()).hexdigest()
    replacements = {
        "⟦date of the commit⟧": format_date_long(iso_date),
        "⟦sim: false_alarm⟧": format_pct(summary["false_alarm_5"]["max"]),
        "⟦sim: detect_5⟧": format_pct_range(summary["detect_5"]["min"], summary["detect_5"]["max"]),
        "⟦sim: detect_holm⟧": format_pct_range(summary["detect_holm"]["min"], summary["detect_holm"]["max"]),
        "⟦sim: inside_table⟧": format_inside_table(summary),
        "⟦sim: file⟧": sim_file.name,
        "⟦sim: sha⟧": sim_sha,
    }
    for mark, value in replacements.items():
        text = text.replace(mark, value, 1)

    if "⟦" in text or "⟧" in text:
        raise ValueError("leftover ⟦ or ⟧ mark remains after filling")

    text_errors, _bad_keys = check_text(text, values)
    if text_errors:
        raise ValueError("facts text check failed after filling: " + "; ".join(text_errors))
    return text, replacements


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="check text first, then write d79_facts.json")
    mode.add_argument("--check", action="store_true", help="recompute and check JSON file and D79 text")
    mode.add_argument("--fill", action="store_true", help="fill date and simulation marks in DECISION-D79.md")
    parser.add_argument("--sim", type=Path, default=None, help="simulation JSON path (required with --fill)")
    parser.add_argument("--date", dest="fill_date", default=None, help="YYYY-MM-DD date (required with --fill)")
    parser.add_argument("--slots", type=Path, default=DEFAULT_SLOTS)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--dev", type=Path, default=DEFAULT_DEV)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    try:
        computed = compute_facts(
            slots_path=args.slots,
            spec_path=args.spec,
            dev_path=args.dev,
            mapping_path=args.mapping,
            records_dir=args.records,
        )
    except (OSError, KeyError, ValueError) as exc:
        print(f"d79 facts: ERROR {exc}")
        return 1

    values = facts_map(computed)
    try:
        doc_text = args.doc.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"d79 facts: ERROR reading {args.doc.name}: {exc}")
        return 1

    if args.fill:
        if args.sim is None or not args.fill_date:
            print("d79 facts: ERROR --fill requires --sim PATH and --date YYYY-MM-DD")
            return 1
        try:
            sim_doc = json.loads(args.sim.read_text(encoding="utf-8"))
            current_slots_sha = computed["sources"]["slots"]["sha256"]
            filled_text, replacements = fill_d79_text(
                doc_text, sim_doc, args.sim, args.fill_date, current_slots_sha, values
            )
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"d79 facts: FILL ERROR {exc}")
            print("d79 facts: nothing written")
            return 1
        args.doc.write_bytes(filled_text.encode("utf-8"))
        print(f"d79 facts: filled {args.doc.name} ({len(replacements)} marks)")
        for mark, val in replacements.items():
            if "\n" in val:
                print(f"  {mark} ->")
                for line in val.splitlines():
                    print(f"    {line}")
            else:
                print(f"  {mark} -> {val}")
        return 0

    text_errors, bad_keys = check_text(doc_text, values)

    if args.write:
        if text_errors:
            _print_key_status(values, bad_keys)
            for err in text_errors:
                print(f"d79 facts: TEXT ERROR {err}")
            print("d79 facts: nothing written")
            return 1
        if args.out.exists():
            print(f"d79 facts: ERROR {args.out} exists; refusing to overwrite")
            return 1
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "xb") as stream:
            stream.write(facts_bytes(computed))
        print(f"d79 facts: wrote {args.out.name} ({len(values)} facts)")
        return 0

    # --check
    json_errors: list[str] = []
    if not args.out.is_file():
        json_errors.append(f"missing JSON file: {args.out}")
        bad_keys.update(values.keys())
    else:
        raw = args.out.read_bytes()
        expected_raw = facts_bytes(computed)
        if b"\r\n" in raw:
            json_errors.append("JSON file contains CRLF line endings")
        try:
            stored = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            json_errors.append(f"invalid JSON file: {exc}")
            bad_keys.update(values.keys())
        else:
            if stored.get("version") != computed["version"]:
                json_errors.append(f"version mismatch: stored={stored.get('version')!r}, computed={computed['version']!r}")
            if stored.get("sources") != computed["sources"]:
                json_errors.append("sources metadata mismatch")
            stored_list = stored.get("facts")
            if not isinstance(stored_list, list):
                json_errors.append("facts field is not a list")
                bad_keys.update(values.keys())
            else:
                stored_by_key = {item.get("key"): item for item in stored_list if isinstance(item, dict)}
                computed_by_key = {item["key"]: item for item in computed["facts"]}
                for key in sorted(set(stored_by_key) | set(computed_by_key)):
                    if stored_by_key.get(key) != computed_by_key.get(key):
                        bad_keys.add(key)
                        json_errors.append(f"JSON mismatch for {key}")
            if not json_errors and raw != expected_raw:
                json_errors.append("JSON serialization differs from canonical output")

    _print_key_status(values, bad_keys)
    for err in json_errors:
        print(f"d79 facts: JSON ERROR {err}")
    for err in text_errors:
        print(f"d79 facts: TEXT ERROR {err}")
    if json_errors or text_errors:
        return 1
    print(f"d79 facts: OK ({len(values)} facts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
