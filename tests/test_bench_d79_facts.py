"""Unit and real-file tests for divergence.bench_d79_facts (P11a Part A)."""
from __future__ import annotations

import csv
import hashlib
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
            # section_2025 and operative_2025 differ: only operative_2025 links
            {"section_1961": "40", "section_2025": "400; 401", "operative_2025": "401"},
            # Two values in operative_2025: both operative sections link, non-operative does not
            {"section_1961": "50", "section_2025": "500; 501; 502", "operative_2025": "501; 502"},
        ],
    )
    links = d79.load_mapping_links(mapping_path)
    assert links == [
        (("1961", "10"), ("2025", "110")),
        (("1961", "20"), ("2025", "200")),
        (("1961", "20"), ("2025", "201")),
        (("1961", "21"), ("2025", "200")),
        (("1961", "21"), ("2025", "202")),
        (("1961", "40"), ("2025", "401")),
        (("1961", "50"), ("2025", "501")),
        (("1961", "50"), ("2025", "502")),
    ]
    dated = [
        _row("S-1", "1961", "10", as_of="2024-01-01"),   # 0: linked to 1 via mapping
        _row("S-2", "2025", "110", as_of="2026-05-01"),  # 1: linked to 0 via mapping, to 2 via slot S-2
        _row("S-2", "1961", "99", as_of="2024-02-01"),   # 2: linked to 1 via slot S-2, to 3 via section 1961:99
        _row("S-3", "1961", "99", as_of="2024-03-01"),   # 3: linked to 2 via section 1961:99
        _row("S-4", "1961", "20", as_of="2024-04-01"),   # 4: linked to 5 via chain through unqueried 2025:200
        _row("S-5", "1961", "21", as_of="2024-05-01"),   # 5: linked to 4 via chain
        _row("S-6", "1961", "30", as_of="2024-06-01"),   # 6: alone (operative_2025 empty)
        _row("S-7", "2025", "300", as_of="2026-06-01"),  # 7: alone (operative_2025 empty)
        _row("S-8", "1961", "40", as_of="2024-07-01"),   # 8: linked to 10 (2025:401), not 9 (2025:400)
        _row("S-9", "2025", "400", as_of="2026-07-01"),  # 9: alone (non-operative)
        _row("S-10", "2025", "401", as_of="2026-07-01"), # 10: linked to 8
        _row("S-11", "1961", "50", as_of="2024-08-01"),  # 11: linked to 13 and 14, not 12
        _row("S-12", "2025", "500", as_of="2026-08-01"), # 12: alone (non-operative)
        _row("S-13", "2025", "501", as_of="2026-08-01"), # 13: linked to 11 and 14
        _row("S-14", "2025", "502", as_of="2026-08-01"), # 14: linked to 11 and 13
    ]
    groups = d79.dated_groups(dated, links)
    assert [sorted(g) for g in groups] == [
        [0, 1, 2, 3],
        [4, 5],
        [6],
        [7],
        [8, 10],
        [9],
        [11, 13, 14],
        [12],
    ]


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
    orig_doc = d79.DEFAULT_DOC.read_text(encoding="utf-8")
    changed_doc = orig_doc.replace(
        "| 100 `[facts: test.items]` |", "| 101 `[facts: test.items]` |", 1
    )
    assert changed_doc != orig_doc
    bad_doc = tmp_path / "DECISION-D79.md"
    bad_doc.write_text(changed_doc, encoding="utf-8")
    target = tmp_path / "should_not_exist.json"
    rc = d79.main(["--write", "--doc", str(bad_doc), "--out", str(target)])
    assert rc == 1
    assert not target.exists()


def test_printed_version_counts_filters_unprinted_and_never_operative() -> None:
    records = [
        {"act": "1961", "unit": "10", "status": "in_force", "body_chars": 100},
        {"act": "1961", "unit": "10", "status": "repealed_saved", "body_chars": 50},
        {"act": "1961", "unit": "10", "status": "never_operative", "body_chars": 200},
        {"act": "1961", "unit": "10", "status": "in_force", "body_chars": 0},
        {"act": "1961", "unit": "10", "status": "in_force", "body_chars": None},
        {"act": "1961", "unit": "10", "status": "in_force"},
        {"act": "2025", "unit": "20", "status": "never_operative", "body_chars": 10},
        {"act": "2025", "unit": "20", "status": "in_force", "body_chars": 0},
        {"act": "2025", "unit": "20", "status": "in_force", "body_chars": None},
    ]
    assert d79.printed_version_counts(records) == {("1961", "10"): 2}


def test_not_for_tuning_tag_exact_match() -> None:
    assert d79._has_note_tag("not-for-tuning", "not-for-tuning") is True
    assert d79._has_note_tag("no-change; not-for-tuning", "not-for-tuning") is True
    assert d79._has_note_tag("not-for-tuning, extra", "not-for-tuning") is True
    assert d79._has_note_tag("not-for-tuning-extra", "not-for-tuning") is False
    assert d79._has_note_tag("xnot-for-tuning", "not-for-tuning") is False
    assert d79._has_note_tag("prefix-not-for-tuning-suffix", "not-for-tuning") is False
    assert d79._has_note_tag("", "not-for-tuning") is False
    assert d79._has_note_tag(None, "not-for-tuning") is False


def test_real_committed_files_check() -> None:
    assert d79.main(["--check"]) == 0
    raw = d79.DEFAULT_OUT.read_bytes()
    assert b"\r\n" not in raw
    doc = json.loads(raw.decode("utf-8"))
    assert doc["version"] == 1
    assert "date" not in doc
    assert len(doc["facts"]) == 20


def _invented_doc_with_marks() -> str:
    values = d79.facts_map(d79.compute_facts())
    lines = ["Example `[facts: <key>]`"]
    for keys, template in d79.PHRASE_SPECS:
        if len(keys) == 1:
            lines.append(template.format(v=d79._format_value(values[keys[0]])))
        else:
            lines.append(
                template.format(
                    v1=d79._format_value(values[keys[0]]),
                    v2=d79._format_value(values[keys[1]]),
                )
            )
    lines.extend([
        "Date: ⟦date of the commit⟧",
        "False alarm: ⟦sim: false_alarm⟧",
        "Detect 5: ⟦sim: detect_5⟧",
        "Detect holm: ⟦sim: detect_holm⟧",
        "⟦sim: inside_table⟧",
        "Output: `divergence/bench/audit/⟦sim: file⟧`, SHA-256 `⟦sim: sha⟧`.",
    ])
    return "\n".join(lines) + "\n"


def _invented_sim_doc(slots_sha: str, rounds: int = 10000) -> dict:
    return {
        "version": 1,
        "rounds": rounds,
        "slots_sha256": slots_sha,
        "summary": {
            "false_alarm_5": {"min": 0.03, "max": 0.125},
            "detect_5": {"min": 0.12, "max": 0.34},
            "detect_holm": {"min": 0.251, "max": 0.254},
            "inside_small": [
                {"share": 0.05, "min": 0.992, "max": 0.999},
                {"share": 0.10, "min": 0.954, "max": 0.976},
                {"share": 0.20, "min": 0.70, "max": 0.80},
                {"share": 0.30, "min": 0.40, "max": 0.55},
                {"share": 0.50, "min": 0.005, "max": 0.02},
            ],
            "inside_full": [
                {"share": 0.05, "value": 0.601},
                {"share": 0.10, "value": 0.25},
                {"share": 0.20, "value": 0.04},
                {"share": 0.30, "value": 0.009},
                {"share": 0.50, "value": 0.001},
            ],
        },
    }


def test_fill_format_rules() -> None:
    assert d79.format_date_long("2026-01-05") == "5 January 2026"
    assert d79.format_date_long("2026-12-28") == "28 December 2026"
    assert d79.format_pct(0.0) == "<1%"
    assert d79.format_pct(0.0099) == "<1%"
    assert d79.format_pct(0.01) == "1%"
    assert d79.format_pct(0.015) == "2%"
    assert d79.format_pct(0.125) == "13%"
    assert d79.format_pct(0.99) == "99%"
    assert d79.format_pct(0.9901) == ">99%"
    assert d79.format_pct(1.0) == ">99%"
    assert d79.format_pct_range(0.12, 0.34) == "12–34%"
    assert d79.format_pct_range(0.12, 0.124) == "12%"
    assert d79.format_pct_range(0.992, 0.999) == ">99%"
    assert d79.format_pct_range(0.001, 0.009) == "<1%"
    assert d79.format_pct_range(0.005, 0.02) == "<1–2%"


def test_fill_succeeds_once_and_refuses_invalid_inputs(tmp_path: Path) -> None:
    slots_sha = d79.sha256_lf(d79.DEFAULT_SLOTS)
    sim_path = tmp_path / "2099-02-03_fake_sim.json"
    sim_bytes = (json.dumps(_invented_sim_doc(slots_sha), indent=2, sort_keys=True) + "\n").encode("utf-8")
    sim_path.write_bytes(sim_bytes)
    sim_sha = hashlib.sha256(sim_bytes).hexdigest()

    doc_path = tmp_path / "D79.md"
    orig_text = _invented_doc_with_marks()
    doc_path.write_bytes(orig_text.encode("utf-8"))

    # Valid --fill succeeds once and preserves LF
    rc = d79.main(["--fill", "--sim", str(sim_path), "--date", "2026-01-05", "--doc", str(doc_path)])
    assert rc == 0
    filled_bytes = doc_path.read_bytes()
    assert b"\r\n" not in filled_bytes
    filled = filled_bytes.decode("utf-8")
    assert "⟦" not in filled and "⟧" not in filled
    assert "Date: 5 January 2026" in filled
    assert "False alarm: 13%" in filled
    assert "Detect 5: 12–34%" in filled
    assert "Detect holm: 25%" in filled
    assert "| Small differences | >99% | 95–98% | 70–80% | 40–55% | <1–2% |" in filled
    assert "| Full differences | 60% | 25% | 4% | <1% | <1% |" in filled
    assert f"2099-02-03_fake_sim.json`, SHA-256 `{sim_sha}`" in filled

    # Second --fill must be refused (marks are gone)
    rc2 = d79.main(["--fill", "--sim", str(sim_path), "--date", "2026-01-05", "--doc", str(doc_path)])
    assert rc2 == 1
    assert doc_path.read_bytes() == filled_bytes

    # Missing mark refused, writes nothing
    missing_doc = tmp_path / "missing.md"
    missing_text = orig_text.replace("⟦sim: file⟧", "", 1)
    assert missing_text != orig_text
    missing_doc.write_bytes(missing_text.encode("utf-8"))
    assert d79.main(["--fill", "--sim", str(sim_path), "--date", "2026-01-05", "--doc", str(missing_doc)]) == 1
    assert missing_doc.read_bytes() == missing_text.encode("utf-8")

    # Duplicate mark refused, writes nothing
    dup_doc = tmp_path / "dup.md"
    dup_text = orig_text + "Extra ⟦sim: sha⟧\n"
    dup_doc.write_bytes(dup_text.encode("utf-8"))
    assert d79.main(["--fill", "--sim", str(sim_path), "--date", "2026-01-05", "--doc", str(dup_doc)]) == 1
    assert dup_doc.read_bytes() == dup_text.encode("utf-8")

    # Leftover bracket mark refused, writes nothing
    extra_doc = tmp_path / "extra.md"
    extra_text = orig_text + "Stray ⟦unknown⟧\n"
    extra_doc.write_bytes(extra_text.encode("utf-8"))
    assert d79.main(["--fill", "--sim", str(sim_path), "--date", "2026-01-05", "--doc", str(extra_doc)]) == 1
    assert extra_doc.read_bytes() == extra_text.encode("utf-8")

    # Wrong rounds refused, writes nothing
    bad_rounds_sim = tmp_path / "bad_rounds.json"
    bad_rounds_sim.write_text(json.dumps(_invented_sim_doc(slots_sha, rounds=500)), encoding="utf-8")
    fresh_doc = tmp_path / "fresh.md"
    fresh_doc.write_bytes(orig_text.encode("utf-8"))
    assert d79.main(["--fill", "--sim", str(bad_rounds_sim), "--date", "2026-01-05", "--doc", str(fresh_doc)]) == 1
    assert fresh_doc.read_bytes() == orig_text.encode("utf-8")

    # Wrong slots_sha256 refused, writes nothing
    bad_sha_sim = tmp_path / "bad_sha.json"
    bad_sha_sim.write_text(json.dumps(_invented_sim_doc("0" * 64, rounds=10000)), encoding="utf-8")
    assert d79.main(["--fill", "--sim", str(bad_sha_sim), "--date", "2026-01-05", "--doc", str(fresh_doc)]) == 1
    assert fresh_doc.read_bytes() == orig_text.encode("utf-8")
