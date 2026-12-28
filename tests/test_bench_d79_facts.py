"""Unit and real-file tests for divergence.bench_d79_facts (P11a Part A)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from divergence import bench_d79_facts as d79


def _row(
    slot_id: str,
    act: str,
    unit: str,
    *,
    as_of: str = "",
    tax_year: str = "",
    should_abstain: str = "false",
    gold_record_id: str = "",
) -> dict[str, str]:
    return {
        "slot_id": slot_id,
        "split": "test",
        "stratum": "version_lookup",
        "reserve": "false",
        "side": "a",
        "pair_id": slot_id,
        "act": act,
        "unit": unit,
        "as_of": as_of,
        "tax_year": tax_year,
        "boundary": "",
        "boundary_kind": "",
        "gold_status": "FOUND" if should_abstain == "false" else "NO_APPLICABLE_VERSION",
        "gold_record_id": gold_record_id,
        "gold_reasons": "",
        "should_abstain": should_abstain,
        "abstain_category": "",
        "act_post_cutoff": "true" if act == "2025" else "false",
    }


def _write_mapping(path: Path, rows: list[dict[str, str]]) -> Path:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, ["section_1961", "section_2025", "operative_2025"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_dated_groups_slot_section_mapping_and_chain(tmp_path: Path) -> None:
    mapping_path = _write_mapping(
        tmp_path / "MAPPING.csv",
        [
            {"section_1961": "10", "section_2025": "110", "operative_2025": "110"},
            # Chain: 1961:20 -> 2025:200 (no question on 2025:200) -> 1961:21 via second row
            {"section_1961": "20", "section_2025": "200", "operative_2025": "200; 201"},
            {"section_1961": "21", "section_2025": "200", "operative_2025": "200, 202"},
            # Empty operative_2025 must not link anything
            {"section_1961": "30", "section_2025": "300", "operative_2025": ""},
        ],
    )
    links = d79.load_mapping_links(mapping_path)
    dated = [
        _row("S-1", "1961", "10", as_of="2024-01-01"),   # 0: linked to 1 via mapping
        _row("S-2", "2025", "110", as_of="2026-05-01"),  # 1: linked to 0 via mapping, to 2 via slot S-2
        _row("S-2", "1961", "99", as_of="2024-02-01"),   # 2: linked to 1 via slot S-2, to 3 via section 1961:99
        _row("S-3", "1961", "99", as_of="2024-03-01"),   # 3: linked to 2 via section 1961:99
        _row("S-4", "1961", "20", as_of="2024-04-01"),   # 4: linked to 5 via chain through unqueried 2025:200
        _row("S-5", "1961", "21", as_of="2024-05-01"),   # 5: linked to 4 via chain
        _row("S-6", "1961", "30", as_of="2024-06-01"),   # 6: alone (operative_2025 empty)
        _row("S-7", "2025", "300", as_of="2026-06-01"),  # 7: alone (operative_2025 empty)
    ]
    groups = d79.dated_groups(dated, links)
    assert [sorted(g) for g in groups] == [[0, 1, 2, 3], [4, 5], [6], [7]]


def test_dated_groups_rejects_undated() -> None:
    with pytest.raises(ValueError):
        d79.dated_groups([_row("S-1", "1961", "10")], [])


def test_version_pair_groups_one_two_and_single_partner() -> None:
    vcounts = {("1961", "10"): 2, ("1961", "20"): 3, ("2025", "300"): 1}
    rows = [
        # S-1 and S-2 share the same multi-version list; S-2 also has a single-version partner
        _row("S-1", "1961", "10", as_of="2024-01-01", gold_record_id="act:1961:10:v1"),
        _row("S-1", "1961", "10", as_of="2025-01-01", gold_record_id="act:1961:10:v2"),
        _row("S-2", "1961", "10", as_of="2024-02-01", gold_record_id="act:1961:10:v2"),
        _row("S-2", "1961", "10", as_of="2025-02-01", gold_record_id="act:1961:10:v1"),
        _row("S-2", "2025", "300", as_of="2026-05-01", gold_record_id="act:2025:300:v1"),
        # S-3 has a second distinct multi-version list plus an abstain partner (ignored in both)
        _row("S-3", "1961", "20", as_of="2024-01-01", gold_record_id="act:1961:20:v1"),
        _row("S-3", "1961", "20", as_of="2026-05-01", should_abstain="true"),
        # S-4 has only single-version questions (excluded in both)
        _row("S-4", "2025", "300", as_of="2026-06-01", gold_record_id="act:2025:300:v1"),
    ]
    pairs = d79.version_pair_groups(rows, vcounts, include_single=False)
    assert pairs == {
        ("act:1961:10:v1", "act:1961:10:v2"): [0, 1, 2, 3],
        ("act:1961:20:v1",): [5],
    }
    pairs_with_single = d79.version_pair_groups(rows, vcounts, include_single=True)
    assert pairs_with_single == {
        ("act:1961:10:v1", "act:1961:10:v2"): [0, 1],
        ("act:1961:10:v1", "act:1961:10:v2", "act:2025:300:v1"): [2, 3],
        ("act:1961:20:v1",): [5],
    }


@pytest.mark.parametrize(
    ("act", "as_of", "tax_year", "expected"),
    [
        # Undated
        ("1961", "", "", True),
        ("2025", "", "", True),
        # Border dates: 2026-03-31 / 2026-04-01
        ("1961", "2026-03-31", "", False),
        ("1961", "2026-04-01", "", True),
        ("2025", "2026-03-31", "", True),
        ("2025", "2026-04-01", "", False),
        # Border dates: 2026-11-15 / 2026-11-16
        ("1961", "2026-11-15", "", True),
        ("1961", "2026-11-16", "", True),
        ("2025", "2026-11-15", "", False),
        ("2025", "2026-11-16", "", True),
        # Tax years map to 1 April of the first year
        ("1961", "", "2025-26", False),
        ("1961", "", "2026-27", True),
        ("2025", "", "2025-26", True),
        ("2025", "", "2026-27", False),
    ],
)
def test_three_rules_border_dates_and_tax_year(
    act: str, as_of: str, tax_year: str, expected: bool
) -> None:
    row = _row("S-1", act, "10", as_of=as_of, tax_year=tax_year)
    assert d79.three_rules_abstain(row) is expected


def test_check_text_catches_changed_number_and_unknown_key() -> None:
    computed = d79.compute_facts()
    values = d79.facts_map(computed)
    doc_text = d79.DEFAULT_DOC.read_text(encoding="utf-8")

    # Sanity: committed doc passes
    errors, bad_keys = d79.check_text(doc_text, values)
    assert errors == []
    assert bad_keys == set()

    # Changed number
    changed_text = doc_text.replace("| 100 `[facts: test.items]` |", "| 99 `[facts: test.items]` |", 1)
    assert changed_text != doc_text
    errors, bad_keys = d79.check_text(changed_text, values)
    assert errors
    assert "test.items" in bad_keys

    # Unknown key
    unknown_text = doc_text + "\nExtra 1 `[facts: invented.key]`\n"
    errors, _bad_keys = d79.check_text(unknown_text, values)
    assert any("invented.key" in err for err in errors)

    # Missing mark
    missing_text = doc_text.replace("`[facts: groups.dated]`", "", 1)
    errors, bad_keys = d79.check_text(missing_text, values)
    assert errors
    assert "groups.dated" in bad_keys


def test_write_refuses_overwrite_and_text_failure_writes_nothing(tmp_path: Path) -> None:
    # Existing file must not be overwritten
    existing = tmp_path / "facts.json"
    existing.write_text("sentinel\n", encoding="utf-8")
    rc = d79.main(["--write", "--out", str(existing)])
    assert rc == 1
    assert existing.read_text(encoding="utf-8") == "sentinel\n"

    # Bad doc text must write nothing
    bad_doc = tmp_path / "DECISION-D79.md"
    bad_doc.write_text(
        d79.DEFAULT_DOC.read_text(encoding="utf-8").replace(
            "| 100 `[facts: test.items]` |", "| 101 `[facts: test.items]` |", 1
        ),
        encoding="utf-8",
    )
    target = tmp_path / "should_not_exist.json"
    rc = d79.main(["--write", "--doc", str(bad_doc), "--out", str(target)])
    assert rc == 1
    assert not target.exists()


def test_real_committed_files_check() -> None:
    assert d79.main(["--check"]) == 0
    raw = d79.DEFAULT_OUT.read_bytes()
    assert b"\r\n" not in raw
    doc = json.loads(raw.decode("utf-8"))
    assert doc["version"] == 1
    assert "date" not in doc
    assert len(doc["facts"]) == 20
