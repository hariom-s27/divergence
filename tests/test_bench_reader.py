"""Tests for divergence.bench_reader (invented questions plus DEV 32/32 check)."""
from __future__ import annotations

from datetime import date

from divergence.bench_d79_facts import load_dev_items
from divergence.bench_reader import read_question
from divergence.statute_schema import tax_year_start


def test_as_in_force_valid_and_case_insensitive():
    q = "as in force on 7 may 2024, what rule applies under the Income-tax Act, 1961?"
    res = read_question(q)
    assert res.acts == {"1961"}
    assert res.date == date(2024, 5, 7)
    assert res.search_text == "what rule applies under the Income-tax Act, 1961?"


def test_as_in_force_upper_case_month_and_no_comma():
    q = "As in force on 12 OCTOBER 2026 what applies under section 99 of the Income-tax Act, 2025?"
    res = read_question(q)
    assert res.acts == {"2025"}
    assert res.date == date(2026, 10, 12)
    assert res.search_text == "what applies under section 99 of the Income-tax Act, 2025?"


def test_leap_day_valid_and_non_leap_invalid():
    ok = read_question("As in force on 29 February 2024, does the Income-tax Act, 1961 apply?")
    assert ok.date == date(2024, 2, 29)
    assert ok.acts == {"1961"}

    bad = read_question("As in force on 29 February 2025, does the Income-tax Act, 1961 apply?")
    assert bad.date is None
    assert bad.search_text == "As in force on 29 February 2025, does the Income-tax Act, 1961 apply?"


def test_impossible_date_31_february_does_not_fall_through():
    q = "As in force on 31 February 2024, for previous year 2023-24, what applies?"
    res = read_question(q)
    assert res.date is None
    assert res.search_text == q
    assert res.acts == {"1961"}


def test_previous_year_with_assessment_year_and_comma():
    q = "For previous year 2024-25 (assessment year 2025-26), what limit applies under section 99?"
    res = read_question(q)
    assert res.acts == {"1961"}
    assert res.date == date(2024, 4, 1)
    assert res.search_text == "what limit applies under section 99?"


def test_tax_year_at_end_strips_for_and_space_before_question_mark():
    q = "How does section 99 define the sample term for tax year 2026-27?"
    res = read_question(q)
    assert res.acts == {"2025"}
    assert res.date == date(2026, 4, 1)
    assert res.search_text == "How does section 99 define the sample term?"


def test_invalid_year_span_gives_none():
    q = "For previous year 2024-26, what applies in tax year 2026-27?"
    res = read_question(q)
    assert res.date is None
    assert res.search_text == q
    assert res.acts == {"1961", "2025"}


def test_year_century_rollover_valid():
    q = "For previous year 1999-00, what rule applies?"
    res = read_question(q)
    assert res.date == date(1999, 4, 1)
    assert res.acts == {"1961"}
    assert res.search_text == "what rule applies?"


def test_assessment_year_only_never_used_as_date():
    q = "For assessment year 2025-26, what rule applies under the Income-tax Act, 1961?"
    res = read_question(q)
    assert res.date is None
    assert res.acts == {"1961"}
    assert res.search_text == q


def test_both_acts_named_and_no_act_no_year():
    both = read_question(
        "Compare the Income-tax Act, 1961 and the Income-tax Act, 2025 for tax year 2026-27."
    )
    assert both.acts == {"1961", "2025"}
    assert both.date == date(2026, 4, 1)
    assert isinstance(both.acts, set)

    neither = read_question("What does section 99 say about widgets?")
    assert neither.acts == {"1961", "2025"}
    assert neither.date is None
    assert neither.search_text == "What does section 99 say about widgets?"


def test_named_act_overrides_year_phrase():
    q = "For previous year 2026-27, what says section 99 of the Income-tax Act, 2025?"
    res = read_question(q)
    assert res.acts == {"2025"}
    assert res.date == date(2026, 4, 1)
    assert res.search_text == "what says section 99 of the Income-tax Act, 2025?"


def test_dev_jsonl_32_of_32():
    items = load_dev_items()
    assert len(items) == 32
    for item in items:
        res = read_question(item["question"])
        assert res.acts == {item["act"]}, item["item_id"]
        if item["as_of"]:
            expected = date.fromisoformat(item["as_of"])
        elif item["tax_year"]:
            expected = date(tax_year_start(item["tax_year"]), 4, 1)
        else:
            expected = None
        assert res.date == expected, item["item_id"]
