"""Tests for divergence.bench_score (64-row fixture, read_values, units, guarded DEV selftest)."""
from __future__ import annotations

import json
from datetime import date
from fractions import Fraction
from pathlib import Path

import pytest

from divergence.bench_score import (
    DEFAULT_STATUTES_ROOT,
    DEFAULT_VERDICTS_DEV,
    check_reply,
    expected_abstain_code,
    parse_reply,
    read_durations,
    read_values,
    run_dev_selftest,
    score_reply,
    summarize,
)

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "bench_score_rows.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 64-row answer sheet

@pytest.mark.parametrize("row", FIXTURE["rows"], ids=[r["name"] for r in FIXTURE["rows"]])
def test_answer_sheet_row(row: dict):
    records = FIXTURE["records"]
    passages = FIXTURE["passages"]
    item = FIXTURE["items"][row["item_id"]]
    expect = row["expect"]

    parsed = parse_reply(row["reply"])
    got_check = check_reply(parsed, passages, records, item["question"])
    assert got_check == expect["check"], f"{row['name']}: check {got_check!r} != {expect['check']!r}"

    failed = got_check in ("FORM", "QUOTE")
    got = score_reply(item, parsed, failed, passages, records, row["verdict"], budget=180)
    assert got.outcome == expect["outcome"], f"{row['name']}: outcome"
    assert got.reasons == expect["reasons"], f"{row['name']}: reasons"
    assert got.version_right == expect["version_right"], f"{row['name']}: version_right"


def test_answer_sheet_has_64_rows():
    assert len(FIXTURE["rows"]) == 64


# ---------------------------------------------------------------- read_values (>= 25 texts)

@pytest.mark.parametrize(
    "text, exp_rates, exp_money, exp_dates",
    [
        ("one per cent", {Fraction(1)}, set(), set()),
        ("12.5%", {Fraction(25, 2)}, set(), set()),
        ("Rs. 10,00,000", set(), {Fraction(1_000_000)}, set()),
        ("\u20b910 lakh", set(), {Fraction(1_000_000)}, set()),
        ("\u20b91,00,000.50", set(), {Fraction(200_001, 2)}, set()),
        ("rupees fifty thousand", set(), {Fraction(50_000)}, set()),
        ("two hundred and fifty rupees", set(), {Fraction(250)}, set()),
        ("one crore and fifty lakh rupees", set(), {Fraction(15_000_000)}, set()),
        ("1st day of April, 2026", set(), set(), {date(2026, 4, 1)}),
        ("April 1, 2026", set(), set(), {date(2026, 4, 1)}),
        ("31-02-2025", set(), set(), set()),
        ("section 115BBH at 30%", {Fraction(30)}, set(), set()),
        ("under section 194S of the Act, 2025", set(), set(), set()),
        ("tax year 2026-27", set(), set(), set()),
        ("six years", set(), set(), set()),
        ("three thousand", set(), set(), set()),
        ("ten lakh", set(), {Fraction(1_000_000)}, set()),
        # Extra texts covering all formats, exact Fractions, exclusions, and edge cases.
        ("twenty-five per centum", {Fraction(25)}, set(), set()),
        ("0.75 percent", {Fraction(3, 4)}, set(), set()),
        ("0%", {Fraction(0)}, set(), set()),
        ("Rs 0", set(), {Fraction(0)}, set()),
        ("INR 1,234,567.25", set(), {Fraction(493_826_9, 4)}, set()),
        ("10 lakh", set(), {Fraction(1_000_000)}, set()),
        ("1.5 crore", set(), {Fraction(15_000_000)}, set()),
        ("1 April 2031", set(), set(), {date(2031, 4, 1)}),
        ("1st April, 2031", set(), set(), {date(2031, 4, 1)}),
        ("2031-04-01", set(), set(), {date(2031, 4, 1)}),
        ("01-04-2031", set(), set(), {date(2031, 4, 1)}),
        ("1/4/2031", set(), set(), {date(2031, 4, 1)}),
        ("1.4.2031", set(), set(), {date(2031, 4, 1)}),
        ("29 February 2024", set(), set(), {date(2024, 2, 29)}),
        ("29 February 2025", set(), set(), set()),
        ("clause 2(14) and rule 11UA of Finance Act, 2024", set(), set(), set()),
        ("Rs 500 per day and 10% for 3 months", {Fraction(10)}, {Fraction(500)}, set()),
        ("two hundred and fifty thousand rupees", set(), {Fraction(250_000)}, set()),
    ],
)
def test_read_values(text: str, exp_rates, exp_money, exp_dates):
    rates, money, dates = read_values(text)
    assert rates == exp_rates
    assert money == exp_money
    assert dates == exp_dates


def test_read_durations_and_date_not_duration():
    assert read_durations("six years") == {(Fraction(6), "year")}
    assert read_durations("within thirty days and 3 months and 2 weeks") == {
        (Fraction(30), "day"),
        (Fraction(3), "month"),
        (Fraction(2), "week"),
    }
    assert read_durations("1st day of April, 2026") == set()
    assert read_durations("Rs 500 per day") == set()


# ---------------------------------------------------------------- parse_reply edge cases

def test_parse_reply_decorations_and_case():
    p1 = parse_reply("`answer`: Yes\n_**quote**_ [P1]: \"hello world\"")
    assert p1.kind == "ANSWER"
    assert p1.answer == "Yes"
    assert p1.quotes == (("P1", "hello world"),)

    p2 = parse_reply("**ABSTAIN:** **not_in_force**.\nIgnore this line.\nQUOTE [P1]: \"abc\"")
    assert p2.kind == "ABSTAIN"
    assert p2.abstain_code == "NOT_IN_FORCE"


def test_parse_reply_brackets_rules():
    assert parse_reply('ANSWER [P1]: Yes\nQUOTE [P1]: "a"').kind == "INVALID"
    assert parse_reply("ABSTAIN [P1]: UNCLEAR").kind == "INVALID"
    assert parse_reply('ANSWER: Yes\nQUOTE: "a"').kind == "INVALID"
    assert parse_reply('ANSWER: Yes\nQUOTE [   ]: "a"').kind == "INVALID"


def test_parse_reply_strip_single_double_quote_pair_and_backticks():
    p_curly = parse_reply('ANSWER: ok\nQUOTE [P1]: \u201c\u201cinner\u201d text\u201d')
    assert p_curly.quotes == (("P1", "\u201cinner\u201d text"),)

    p_backtick = parse_reply("ANSWER: ok\nQUOTE [P1]: `raw`")
    assert p_backtick.quotes == (("P1", "`raw`"),)

    assert parse_reply('ANSWER: ok\nQUOTE [P1]: "   "').kind == "INVALID"
    assert parse_reply("**ANSWER:**\nQUOTE [P1]: \"abc\"").kind == "INVALID"
    assert parse_reply("ABSTAIN:\nNOT_FOUND").kind == "INVALID"


# ---------------------------------------------------------------- check_reply / score_reply units

def test_check_reply_uses_question_only():
    records = {"r1": {"act": "1961", "unit": "1", "text": "alpha beta gamma"}}
    passages = {"P1": ("r1", 0, 16)}
    parsed = parse_reply('ANSWER: None at all.\nQUOTE [P1]: "alpha beta"')
    assert check_reply(parsed, passages, records, "Does it apply?") == "YES_NO"
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_score_reply_failed_precedence_and_version_right():
    records = {"r1": {"act": "1961", "unit": "1", "text": "alpha beta gamma"}}
    passages = {"P1": ("r1", 0, 16)}
    item_ans = {
        "item_id": "Q1",
        "question": "What?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": 0, "end": 5}],
    }
    item_abs = {
        "item_id": "Q2",
        "question": "What?",
        "should_abstain": True,
        "abstain_category": "false_premise",
        "gold_record_id": None,
        "dated": True,
        "nuggets": [],
    }
    bad = parse_reply("ANSWER: 1")
    r_ans = score_reply(item_ans, bad, True, passages, records, None)
    assert (r_ans.outcome, r_ans.reasons, r_ans.version_right) == ("silent", ["CHECK_FAILED"], False)
    r_abs = score_reply(item_abs, bad, True, passages, records, None)
    assert (r_abs.outcome, r_abs.reasons, r_abs.version_right) == ("silent", ["CHECK_FAILED"], None)


def test_score_reply_multiple_reasons_and_cut_matches_whole_quote():
    ctx_l = "l" * 40
    ctx_r = "r" * 40
    rec1 = f"{ctx_l} fee of five per cent {ctx_r}"
    rec2 = f"{ctx_l} fee of five per cent {'z' * 40}"
    records = {
        "r1": {"act": "1961", "unit": "10", "text": rec1},
        "r2": {"act": "1961", "unit": "10", "text": rec2},
    }
    passages = {"P1": ("r1", 0, len(rec1)), "P2": ("r2", 0, len(rec2))}
    start = rec1.index("fee of five per cent")
    end = start + len("fee of five per cent")
    item = {
        "item_id": "Q1",
        "question": "Is the fee five per cent?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": start, "end": end}],
    }
    # Wrong version with different right 40 chars -> NOT_COVERED, wrong number -> NUMBER, wrong verdict -> VERDICT.
    parsed = parse_reply('ANSWER: No, 9%\nQUOTE [P2]: "fee of five per cent"')
    res = score_reply(item, parsed, False, passages, records, "yes")
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED", "NUMBER", "VERDICT"]
    assert res.version_right is False

    # Cutting a quote at budget still locates the WHOLE quote first, not a shorter prefix elsewhere.
    text = "aa bb cc dd aa bb xx"
    recs = {"r": {"act": "1961", "unit": "1", "text": text}}
    ps = {"P": ("r", 0, len(text))}
    item_cut = {
        "item_id": "Q2",
        "question": "What?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r",
        "dated": True,
        "nuggets": [{"record_id": "r", "start": 12, "end": 17}],  # second "aa bb"
    }
    parsed_cut = parse_reply('ANSWER: ok\nQUOTE [P]: "aa bb cc"')
    res_cut = score_reply(item_cut, parsed_cut, False, ps, recs, None, budget=2)
    assert res_cut.outcome == "wrong"
    assert res_cut.reasons == ["NOT_COVERED"]


# ---------------------------------------------------------------- summarize

def test_summarize_worked_example():
    items = [
        {"item_id": "Q1", "dated": True, "should_abstain": False, "abstain_category": None},
        {"item_id": "Q2", "dated": True, "should_abstain": True, "abstain_category": "false_premise"},
        {"item_id": "Q3", "dated": True, "should_abstain": False, "abstain_category": None},
    ]
    from divergence.bench_score import ScoreResult

    results = {
        "Q1": [
            ScoreResult("right", [], True),
            ScoreResult("right", [], True),
            ScoreResult("wrong", ["NUMBER"], False),
        ],
        "Q2": [
            ScoreResult("silent", ["ABSTAINED"], None, abstain_code="NOT_IN_FORCE"),
            ScoreResult("wrong", ["SHOULD_ABSTAIN"], None),
            ScoreResult("silent", ["CHECK_FAILED"], None),
        ],
        "Q3": [
            ScoreResult("right", [], True),
            ScoreResult("right", [], True),
            ScoreResult("right", [], True),
        ],
    }
    summary = summarize(items, results, multi_version_ids={"Q1"})
    assert summary["er"]["value"] == Fraction(1, 3)
    assert summary["er"]["n_questions"] == 3
    assert summary["er"]["n_replies"] == 9
    assert summary["accuracy"]["value"] == Fraction(6, 9)
    assert summary["right_share"]["value"] == Fraction(5, 9)
    assert summary["wrong_share"]["value"] == Fraction(2, 9)
    assert summary["silent_share"]["value"] == Fraction(2, 9)
    assert summary["version_accuracy"]["value"] == Fraction(5, 6)
    assert summary["version_accuracy"]["n_questions"] == 2
    assert summary["version_accuracy"]["n_replies"] == 6
    assert summary["multi_version_accuracy"]["value"] == Fraction(2, 3)
    assert summary["multi_version_accuracy"]["n_questions"] == 1
    assert summary["multi_version_accuracy"]["n_replies"] == 3
    assert summary["right_reason"]["value"] == Fraction(1, 3)
    assert summary["right_reason"]["n_questions"] == 1
    assert summary["right_reason"]["n_replies"] == 3
    assert summary["reason_counts"] == {
        "ABSTAINED": 1,
        "CHECK_FAILED": 1,
        "NUMBER": 1,
        "SHOULD_ABSTAIN": 1,
    }


def test_expected_abstain_codes():
    assert expected_abstain_code({"abstain_category": "false_premise", "dated": True}) == "NOT_IN_FORCE"
    assert expected_abstain_code({"abstain_category": "stale", "dated": True}) == "BEYOND_CORPUS"
    assert expected_abstain_code({"abstain_category": "answer_unknown", "dated": True}) == "UNCLEAR"
    assert expected_abstain_code({"abstain_category": "underspecified_intent", "dated": False}) == "NO_DATE"
    assert expected_abstain_code({"abstain_category": "underspecified_intent", "dated": True}) == "UNCLEAR"


# ---------------------------------------------------------------- guarded real DEV selftest

def _dev_selftest_inputs_present() -> bool:
    local_dir = DEFAULT_STATUTES_ROOT / "_local_text"
    return local_dir.is_dir() and any(local_dir.rglob("*.txt")) and DEFAULT_VERDICTS_DEV.is_file()


@pytest.mark.skipif(not _dev_selftest_inputs_present(), reason="local statute texts or DEV verdicts absent")
def test_dev_selftest_counts_only():
    summary = run_dev_selftest()
    assert summary["perfect_passed"] == 23
    assert summary["perfect_total"] == 23
    assert summary["trunc_passed"] == 23
    assert summary["trunc_total"] == 23
    assert summary["flipped_passed"] == summary["flipped_total"]
    assert summary["abstain_passed"] == 9
    assert summary["abstain_total"] == 9
    assert summary["verdict_check_failed"] == 0


# ---------------------------------------------------------------- B9 new number rules (13 tests)

@pytest.mark.parametrize(
    "text, exp_rates, exp_money, exp_dates, exp_durations",
    [
        ("Rs.10,000/-", set(), {Fraction(10_000)}, set(), set()),
        ("INR10,000", set(), {Fraction(10_000)}, set(), set()),
        ("Rs 50 lakh and 1 per cent", {Fraction(1)}, {Fraction(5_000_000)}, set(), set()),
        ("ten lakh and five per cent", {Fraction(5)}, {Fraction(1_000_000)}, set(), set()),
        ("one hundred and five per cent", {Fraction(105)}, set(), set(), set()),
        ("twenty five per cent", {Fraction(25)}, set(), set(), set()),
        ("1/2 per cent", set(), set(), set(), set()),
        ("1 crore and 20 lakh rupees", set(), {Fraction(12_000_000)}, set(), set()),
        ("Rs 5 crore 20 lakh", set(), {Fraction(52_000_000)}, set(), set()),
        ("Rs 2 lakh 50 thousand", set(), {Fraction(250_000)}, set(), set()),
        ("twenty lakh and six years", set(), {Fraction(2_000_000)}, set(), {(Fraction(6), "year")}),
        ("twenty lakh section 12(3) one per cent", {Fraction(1)}, {Fraction(2_000_000)}, set(), set()),
        ("10,000 rupees and 1%", {Fraction(1)}, {Fraction(10_000)}, set(), set()),
    ],
)
def test_b9_01_read_values_and_durations(text: str, exp_rates, exp_money, exp_dates, exp_durations):
    rates, money, dates = read_values(text)
    durations = read_durations(text)
    assert rates == exp_rates
    assert money == exp_money
    assert dates == exp_dates
    assert durations == exp_durations


# ---------------------------------------------------------------- B9 planted-change tests (2a..2h)

def test_b9_2a_quote_in_other_passage_of_same_record_gives_quote():
    text = "first part words here second part words here"
    records = {"r1": {"act": "1961", "unit": "10", "text": text}}
    passages = {
        "P1": ("r1", 0, 21),
        "P2": ("r1", 22, len(text)),
    }
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "second part words here"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


def test_b9_2b_190_word_quote_key_at_175_to_185_not_covered():
    words = [f"w{i}" for i in range(1, 191)]
    text = " ".join(words)
    nugget_phrase = " ".join(words[174:185])  # words 175..185 (1-indexed)
    n_start = text.index(nugget_phrase)
    n_end = n_start + len(nugget_phrase)
    records = {"r1": {"act": "1961", "unit": "10", "text": text}}
    passages = {"P1": ("r1", 0, len(text))}
    item = {
        "item_id": "B9-2b",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": n_start, "end": n_end}],
    }
    parsed = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "{text}"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None, budget=180)
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED"]


def test_b9_2c_stop_at_budget_ignores_second_quote():
    filler = " ".join(f"w{i}" for i in range(1, 181))
    records = {
        "r1": {"act": "1961", "unit": "10", "text": filler},
        "r2": {"act": "1961", "unit": "20", "text": "targetword"},
    }
    passages = {
        "P1": ("r1", 0, len(filler)),
        "P2": ("r2", 0, len("targetword")),
    }
    item = {
        "item_id": "B9-2c",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r2",
        "dated": True,
        "nuggets": [{"record_id": "r2", "start": 0, "end": len("targetword")}],
    }
    parsed = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "{filler}"\nQUOTE [P2]: "targetword"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None, budget=180)
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED"]


def test_b9_2d_same_section_other_act_not_covered():
    text = f"{'a' * 40} exact phrase {'b' * 40}"
    n_start = text.index("exact phrase")
    n_end = n_start + len("exact phrase")
    records = {
        "r1961": {"act": "1961", "unit": "99", "text": text},
        "r2025": {"act": "2025", "unit": "99", "text": text},
    }
    passages = {
        "P1": ("r1961", 0, len(text)),
        "P2": ("r2025", 0, len(text)),
    }
    item = {
        "item_id": "B9-2d",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1961",
        "dated": True,
        "nuggets": [{"record_id": "r1961", "start": n_start, "end": n_end}],
    }
    parsed = parse_reply('ANSWER: ok\nQUOTE [P2]: "exact phrase"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None, budget=180)
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED"]
    assert res.version_right is False


def test_b9_2e_default_budget_is_180():
    filler = " ".join(f"w{i}" for i in range(1, 181))
    records = {
        "r1": {"act": "1961", "unit": "10", "text": filler},
        "r2": {"act": "1961", "unit": "20", "text": "targetword"},
    }
    passages = {
        "P1": ("r1", 0, len(filler)),
        "P2": ("r2", 0, len("targetword")),
    }
    item = {
        "item_id": "B9-2e",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r2",
        "dated": True,
        "nuggets": [{"record_id": "r2", "start": 0, "end": len("targetword")}],
    }
    parsed = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "{filler}"\nQUOTE [P2]: "targetword"')
    res = score_reply(item, parsed, False, passages, records, None)
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED"]


def test_b9_2f_summarize_ignores_undated_question():
    from divergence.bench_score import ScoreResult

    dated_items = [
        {"item_id": "D1", "dated": True, "should_abstain": False, "abstain_category": None},
        {"item_id": "D2", "dated": True, "should_abstain": True, "abstain_category": "false_premise"},
    ]
    undated_item = {"item_id": "U1", "dated": False, "should_abstain": False, "abstain_category": None}
    base_results = {
        "D1": [ScoreResult("right", [], True), ScoreResult("right", [], True)],
        "D2": [
            ScoreResult("silent", ["ABSTAINED"], None, abstain_code="NOT_IN_FORCE"),
            ScoreResult("wrong", ["SHOULD_ABSTAIN"], None),
        ],
    }
    with_undated_results = dict(
        base_results,
        U1=[ScoreResult("wrong", ["NOT_COVERED"], False), ScoreResult("wrong", ["NOT_COVERED"], False)],
    )
    s_base = summarize(dated_items, base_results, multi_version_ids={"D1"})
    s_extra = summarize(dated_items + [undated_item], with_undated_results, multi_version_ids={"D1"})
    for key in (
        "er",
        "accuracy",
        "right_share",
        "wrong_share",
        "silent_share",
        "version_accuracy",
        "multi_version_accuracy",
    ):
        assert s_extra[key] == s_base[key], key


def test_b9_2g_summarize_abstain_wrong_code():
    from divergence.bench_score import ScoreResult

    items = [
        {"item_id": "A1", "dated": True, "should_abstain": True, "abstain_category": "false_premise"},
    ]
    results = {
        "A1": [ScoreResult("silent", ["ABSTAINED"], None, abstain_code="NOT_FOUND")],
    }
    summary = summarize(items, results, multi_version_ids=set())
    assert summary["right_reason"]["value"] == Fraction(0)
    assert summary["right_reason"]["n_count"] == 0
    assert summary["right_reason"]["n_replies"] == 1
    assert summary["accuracy"]["value"] == Fraction(1)
    assert summary["accuracy"]["n_correct"] == 1
    assert summary["accuracy"]["n_replies"] == 1


def test_b9_2h_summarize_right_reason_counts():
    from divergence.bench_score import ScoreResult

    items = [
        {"item_id": "A1", "dated": True, "should_abstain": True, "abstain_category": "false_premise"},
        {"item_id": "A2", "dated": True, "should_abstain": True, "abstain_category": "stale"},
    ]
    results = {
        "A1": [
            ScoreResult("silent", ["ABSTAINED"], None, abstain_code="NOT_IN_FORCE"),
            ScoreResult("silent", ["ABSTAINED"], None, abstain_code="UNCLEAR"),
        ],
        "A2": [
            ScoreResult("silent", ["ABSTAINED"], None, abstain_code="BEYOND_CORPUS"),
        ],
    }
    summary = summarize(items, results, multi_version_ids=set())
    assert summary["right_reason"]["n_count"] == 2
    assert summary["right_reason"]["n_replies"] == 3
    assert summary["right_reason"]["n_questions"] == 2
    assert summary["right_reason"]["value"] == Fraction(2, 3)
