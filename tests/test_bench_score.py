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
    locate_quote,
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
    assert summary["flipped_total"] == 8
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

def test_b9_2a_quote_in_other_passage_of_same_record_passes():
    text = "first part words here second part words here"
    records = {"r1": {"act": "1961", "unit": "10", "text": text}}
    passages = {
        "P1": ("r1", 0, 21),
        "P2": ("r1", 22, len(text)),
    }
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "second part words here"')
    assert check_reply(parsed, passages, records, "What applies?") is None
    rid, hits, other = locate_quote("P1", "second part words here", passages, records)
    assert rid == "r1"
    assert len(hits) == 1
    assert other is True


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


# ---------------------------------------------------------------- B2 parse_reply tests (1a, 1b)

@pytest.mark.parametrize(
    "reply",
    [
        'ANSWER: 5%\nQUOTE [P1]: "a lantern fee of five per cent"\nNote: This applies to all.',
        'ANSWER: 5%\nQUOTE [P1]: "a lantern fee of five per cent"\n\nThis sentence follows a blank line.',
        '```\nANSWER: 5%\nQUOTE [P1]: "a lantern fee of five per cent"\n```',
        'ANSWER: 5%\n- QUOTE [P1]: "a lantern fee of five per cent"',
        'ANSWER: 5%\n> QUOTE [P1]: "a lantern fee of five per cent"',
        'ANSWER: 5%\n\u2022 QUOTE [P1]: "a lantern fee of five per cent"',
        'ANSWER: 5%\n**QUOTE [P1]: "a lantern fee of five per cent"**',
        'ANSWER: 5%\nQUOTE [P1]: "a lantern fee of five per cent".',
    ],
)
def test_b2_1_parse_reply_accepted(reply: str):
    records = {
        "r1": {
            "act": "1961",
            "unit": "901",
            "text": "Keeper shall pay a lantern fee of five per cent on each sale.",
        }
    }
    passages = {"P1": ("r1", 0, len(records["r1"]["text"]))}
    parsed = parse_reply(reply)
    assert check_reply(parsed, passages, records, "What rate?") is None


def test_b2_1b_two_line_quote_with_inner_closing_mark_kept():
    law_text = 'For this section, \u201cblue lantern\u201d\nmeans a lantern painted blue.'
    records = {"r1": {"act": "1961", "unit": "901", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}
    reply = 'ANSWER: 5%\nQUOTE [P1]: "For this section, \u201cblue lantern\u201d\nmeans a lantern painted blue."'
    parsed = parse_reply(reply)
    assert check_reply(parsed, passages, records, "What does it mean?") is None
    assert "means a lantern painted blue." in parsed.quotes[0][1]


def test_b2_1b_negative_cases_still_give_quote():
    law_text = "Keeper shall pay a lantern fee of five per cent on each sale."
    records = {"r1": {"act": "1961", "unit": "901", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}

    bad_word = 'ANSWER: 5%\nQUOTE [P1]: "a lantern fee of seven per cent"\nNote: This applies to all.'
    assert check_reply(parse_reply(bad_word), passages, records, "What rate?") == "QUOTE"

    no_marks = "ANSWER: 5%\nQUOTE [P1]: a lantern fee of five per cent\nNote: This applies to all."
    assert check_reply(parse_reply(no_marks), passages, records, "What rate?") == "QUOTE"


# ---------------------------------------------------------------- B2 number tests (14 rows)

@pytest.mark.parametrize(
    "text, exp_rates, exp_money, exp_dates, exp_durations",
    [
        ("ten lakh and one hundred and eighty days", set(), {Fraction(1_000_000)}, set(), {(Fraction(180), "day")}),
        ("ten lakh and two hundred per cent", {Fraction(200)}, {Fraction(1_000_000)}, set(), set()),
        ("Rs. 10 lakh and 20 lakh", set(), {Fraction(1_000_000), Fraction(2_000_000)}, set(), set()),
        ("five lakh and ten lakh rupees", set(), {Fraction(500_000), Fraction(1_000_000)}, set(), set()),
        ("one crore ten lakh fifty thousand rupees", set(), {Fraction(11_050_000)}, set(), set()),
        ("two hundred and fifty thousand rupees", set(), {Fraction(250_000)}, set(), set()),
        ("under this rule 10% applies", {Fraction(10)}, set(), set(), set()),
        ("under this rule 10,000 rupees", set(), {Fraction(10_000)}, set(), set()),
        ("under the proviso 10 lakh is exempt", set(), {Fraction(1_000_000)}, set(), set()),
        ("under rule 10 and section 194S(1)", set(), set(), set(), set()),
        ("1st of April, 2026", set(), set(), {date(2026, 4, 1)}, set()),
        ("2026/04/01", set(), set(), {date(2026, 4, 1)}, set()),
        ("INR. 10,000", set(), {Fraction(10_000)}, set(), set()),
        ("10-20%", {Fraction(20)}, set(), set(), set()),
    ],
)
def test_b2_2_read_values_and_durations(text: str, exp_rates, exp_money, exp_dates, exp_durations):
    rates, money, dates = read_values(text)
    durations = read_durations(text)
    assert rates == exp_rates
    assert money == exp_money
    assert dates == exp_dates
    assert durations == exp_durations


# ---------------------------------------------------------------- B2 long key phrase tests (3)

def test_b2_3_181_pieces_with_gaps_covered_by_179_words():
    # 179 true words, with two split by a space ("busi ness", "lan tern") -> 181 pieces.
    law_words = [f"w{i}" for i in range(1, 178)] + ["busi", "ness", "lan", "tern"]
    law_text = " ".join(law_words)
    assert len(law_text.split()) == 181
    quote_text = " ".join([f"w{i}" for i in range(1, 178)] + ["business", "lantern"])
    assert len(quote_text.split()) == 179

    records = {"r1": {"act": "1961", "unit": "10", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}
    item = {
        "item_id": "B2-3i",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": 0, "end": len(law_text)}],
    }
    parsed = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "{quote_text}"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None, budget=180)
    assert res.outcome == "right"
    assert res.reasons == []


def test_b2_3_189_words_ambiguous_piece_inside_and_outside():
    # 189-word phrase w1..w189, followed by a repeat of "w5" and a unique "outsideword".
    phrase_words = [f"w{i}" for i in range(1, 190)]
    phrase_text = " ".join(phrase_words)
    full_text = f"{phrase_text} w5 outsideword"
    records = {"r1": {"act": "1961", "unit": "10", "text": full_text}}
    passages = {"P1": ("r1", 0, len(full_text))}
    item = {
        "item_id": "B2-3ii",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": 0, "end": len(phrase_text)}],
    }

    q2_ok = " ".join(f"w{i}" for i in range(6, 185))  # 179 words + "w5" = 180
    parsed_ok = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "w5"\nQUOTE [P1]: "{q2_ok}"')
    assert check_reply(parsed_ok, passages, records, item["question"]) is None
    res_ok = score_reply(item, parsed_ok, False, passages, records, None, budget=180)
    assert res_ok.outcome == "right"
    assert res_ok.reasons == []

    # One piece stands only outside the phrase -> NOT_COVERED.
    q2_bad = " ".join(f"w{i}" for i in range(6, 184))  # 178 words + "w5" + "outsideword" = 180
    parsed_bad = parse_reply(
        f'ANSWER: ok\nQUOTE [P1]: "w5"\nQUOTE [P1]: "{q2_bad}"\nQUOTE [P1]: "outsideword"'
    )
    assert check_reply(parsed_bad, passages, records, item["question"]) is None
    res_bad = score_reply(item, parsed_bad, False, passages, records, None, budget=180)
    assert res_bad.outcome == "wrong"
    assert res_bad.reasons == ["NOT_COVERED"]


# ---------------------------------------------------------------- C1 number rules (11 tests)

@pytest.mark.parametrize(
    "text, exp_rates, exp_money, exp_dates, exp_durations",
    [
        ("ten thousand crore", set(), {Fraction(100_000_000_000)}, set(), set()),
        ("one lakh crore rupees", set(), {Fraction(1_000_000_000_000)}, set(), set()),
        ("\u20b91.5 lakh crore", set(), {Fraction(1_500_000_000_000)}, set(), set()),
        ("one thousand crore rupees", set(), {Fraction(10_000_000_000)}, set(), set()),
        ("ten thousand crore fifty lakh rupees", set(), {Fraction(100_005_000_000)}, set(), set()),
        ("Rs. 2,500 crore", set(), {Fraction(25_000_000_000)}, set(), set()),
        ("one hundred and fifty lakh rupees", set(), {Fraction(15_000_000)}, set(), set()),
        ("twenty lakh and 2,50,000", set(), {Fraction(2_000_000)}, set(), set()),
        ("twenty lakh and 2024-25", set(), {Fraction(2_000_000)}, set(), set()),
        ("two lakh and fifty rupees", set(), {Fraction(200_050)}, set(), set()),
        ("Rs 1 lakh 20 thousand and 500", set(), {Fraction(120_500)}, set(), set()),
    ],
)
def test_c1_read_values_and_durations(text: str, exp_rates, exp_money, exp_dates, exp_durations):
    rates, money, dates = read_values(text)
    durations = read_durations(text)
    assert rates == exp_rates
    assert money == exp_money
    assert dates == exp_dates
    assert durations == exp_durations


# ---------------------------------------------------------------- C2 E1 escaped double quotes

_E1_LAW_TEXT = (
    "For this section, \u201cblue lantern\u201d means a lantern painted blue "
    "and \u201ckeeper\u201d\n"
    "shall record Path a\\b in the log."
)


@pytest.mark.parametrize(
    "quote_line",
    [
        'QUOTE [P1]: "\\"blue lantern\\" means a lantern painted blue"',
        'QUOTE [P1]: "\\\u201cblue lantern\\\u201d means a lantern painted blue"',
        'QUOTE [P1]: "\\\\"blue lantern\\\\" means a lantern painted blue"',
        'QUOTE [P1]: "\\\\\u201cblue lantern\\\\\u201d means a lantern painted blue"',
        'QUOTE [P1]: \\"means a lantern painted blue\\"',
        'QUOTE [P1]: "means a lantern painted blue and \\"keeper\\""',
        'QUOTE [P1]: "shall record Path a\\b in the log."',
        'QUOTE [P1]: "\\"blue lantern\\" means a lantern painted blue and \\"keeper\\" shall record Path a\\b"',
    ],
)
def test_e1_escaped_double_quotes_accepted(quote_line: str):
    records = {"r1": {"act": "1961", "unit": "901", "text": _E1_LAW_TEXT}}
    passages = {"P1": ("r1", 0, len(_E1_LAW_TEXT))}
    parsed = parse_reply(f"ANSWER: ok\n{quote_line}")
    assert check_reply(parsed, passages, records, "What does it mean?") is None


@pytest.mark.parametrize(
    "quote_line",
    [
        'QUOTE [P1]: "\\"green lantern\\" means a lantern painted blue"',
        'QUOTE [P1]: "\\"blue lantern\\" ... painted blue"',
        'QUOTE [P1]: "\\"blue lantern\\" means a \\lantern painted blue"',
    ],
)
def test_e1_escaped_double_quotes_rejected(quote_line: str):
    records = {"r1": {"act": "1961", "unit": "901", "text": _E1_LAW_TEXT}}
    passages = {"P1": ("r1", 0, len(_E1_LAW_TEXT))}
    parsed = parse_reply(f"ANSWER: ok\n{quote_line}")
    assert check_reply(parsed, passages, records, "What does it mean?") == "QUOTE"


# ---------------------------------------------------------------- C4 J1: locate_quote same version

def test_c4_j1_named_piece_other_piece_false():
    text = "alpha harbour lantern fee beta"
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {"P1": ("r1", 0, len(text))}
    rid, hits, other = locate_quote("P1", "harbour lantern fee", passages, records)
    assert rid == "r1"
    assert len(hits) == 1
    assert other is False
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "harbour lantern fee"')
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_c4_j1_other_piece_same_version():
    text = "alpha piece words beta piece words"
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {"P1": ("r1", 0, 17), "P2": ("r1", 18, len(text))}
    rid, hits, other = locate_quote("P1", "beta piece words", passages, records)
    assert rid == "r1"
    assert len(hits) == 1
    assert other is True
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "beta piece words"')
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_c4_j1_across_two_touching_pieces():
    text = "lantern fee of five per cent applies"
    split = text.index("five")
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {"P1": ("r1", 0, split - 1), "P2": ("r1", split, len(text))}
    rid, hits, other = locate_quote("P1", "of five per", passages, records)
    assert rid == "r1"
    assert len(hits) == 1
    assert other is True
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "of five per"')
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_c4_j1_across_unshown_gap_gives_quote():
    text = "first words hidden middle section final words"
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {
        "P1": ("r1", 0, 11),
        "P2": ("r1", text.index("final"), len(text)),
    }
    rid, hits, other = locate_quote("P1", "words final", passages, records)
    assert (rid, hits, other) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "words final"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"
    # Text present in the record but never shown in any passage also fails.
    assert locate_quote("P1", "hidden middle section", passages, records) == (None, [], False)
    parsed_hidden = parse_reply('ANSWER: ok\nQUOTE [P1]: "hidden middle section"')
    assert check_reply(parsed_hidden, passages, records, "What applies?") == "QUOTE"


def test_c4_j1_words_only_in_other_version_gives_quote():
    records = {
        "r1": {"act": "1961", "unit": "901", "text": "alpha lantern fee five"},
        "r2": {"act": "1961", "unit": "901", "text": "alpha lantern fee seven"},
    }
    passages = {"P1": ("r1", 0, 22), "P2": ("r2", 0, 23)}
    assert locate_quote("P1", "lantern fee seven", passages, records) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "lantern fee seven"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


def test_c4_j1_other_piece_v1_while_v2_named_gives_quote():
    t1 = "common head clause unique old harbour clause"
    t2 = "common head clause unique new harbour clause"
    records = {
        "v1": {"act": "1961", "unit": "901", "text": t1},
        "v2": {"act": "1961", "unit": "901", "text": t2},
    }
    passages = {
        "P1": ("v1", 0, 18),
        "P2": ("v1", 19, len(t1)),
        "P3": ("v2", 0, 18),
        "P4": ("v2", 19, len(t2)),
    }
    assert locate_quote("P3", "unique old harbour clause", passages, records) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P3]: "unique old harbour clause"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


def test_c4_j1_another_section_gives_quote():
    records = {
        "s10": {"act": "1961", "unit": "10", "text": "alpha bell rule"},
        "s20": {"act": "1961", "unit": "20", "text": "beta whistle rule"},
    }
    passages = {"P1": ("s10", 0, 15), "P2": ("s20", 0, 17)}
    assert locate_quote("P1", "beta whistle rule", passages, records) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "beta whistle rule"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


def test_c4_j1_unknown_pid_record_and_empty_quote():
    records = {"r1": {"act": "1961", "unit": "901", "text": "alpha beta gamma"}}
    passages = {"P1": ("r1", 0, 16), "P_BAD": ("missing_rec", 0, 5)}
    assert locate_quote("P99", "alpha", passages, records) == (None, [], False)
    assert locate_quote("P_BAD", "alpha", passages, records) == (None, [], False)
    assert locate_quote("P1", "   ", passages, records) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P99]: "alpha"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


def test_c4_j1_short_quote_in_named_and_other_uses_named_only_for_coverage():
    ctx_l = "l" * 40
    ctx_r = "r" * 40
    part1 = "short pin alpha"
    part2 = f"{ctx_l} short pin {ctx_r}"
    text = f"{part1} {part2}"
    n_start = len(part1) + 1 + len(ctx_l) + 1
    n_end = n_start + len("short pin")
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {
        "P1": ("r1", 0, len(part1)),
        "P2": ("r1", len(part1) + 1, len(text)),
    }
    item = {
        "item_id": "C4-J1-named",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": n_start, "end": n_end}],
    }
    rid, hits, other = locate_quote("P1", "short pin", passages, records)
    assert rid == "r1"
    assert len(hits) == 1
    assert other is False
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "short pin"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None)
    assert res.outcome == "wrong"
    assert res.reasons == ["NOT_COVERED"]


# ---------------------------------------------------------------- C4 J2: edge words

def _score_phrase_quote(phrase: str, quote: str) -> list[str]:
    text = f"lead {phrase} tail"
    n_start = text.index(phrase)
    n_end = n_start + len(phrase)
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {"P1": ("r1", 0, len(text))}
    item = {
        "item_id": "C4-J2",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": n_start, "end": n_end}],
    }
    parsed = parse_reply(f'ANSWER: ok\nQUOTE [P1]: "{quote}"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None)
    return res.reasons


_EDGE_WORD_CASES = ("a", "an", "the", "and", "or", "of", "by", "in", "for", "with")


@pytest.mark.parametrize("word", _EDGE_WORD_CASES)
def test_c4_j2_edge_word_missing_at_start(word: str):
    phrase = f"{word} lantern fee applies"
    assert _score_phrase_quote(phrase, "lantern fee applies") == []


@pytest.mark.parametrize("word", _EDGE_WORD_CASES)
def test_c4_j2_edge_word_missing_at_end(word: str):
    phrase = f"lantern fee applies {word}"
    assert _score_phrase_quote(phrase, "lantern fee applies") == []


def test_c4_j2_both_ends_missing_covered():
    assert _score_phrase_quote("by lantern fee applies for", "lantern fee applies") == []


def test_c4_j2_two_edge_words_missing_not_covered():
    assert _score_phrase_quote("by the lantern fee applies", "lantern fee applies") == ["NOT_COVERED"]
    assert _score_phrase_quote("lantern fee applies in the", "lantern fee applies") == ["NOT_COVERED"]


@pytest.mark.parametrize("word", ("not", "no", "if", "unless", "except", "only", "to", "any"))
def test_c4_j2_non_edge_words_missing_at_start_not_covered(word: str):
    phrase = f"{word} lantern fee applies"
    assert _score_phrase_quote(phrase, "lantern fee applies") == ["NOT_COVERED"]


def test_c4_j2_three_word_phrase_not_covered():
    assert _score_phrase_quote("by lantern fee", "lantern fee") == ["NOT_COVERED"]
    assert _score_phrase_quote("lantern fee by", "lantern fee") == ["NOT_COVERED"]


def test_c4_j2_middle_word_missing_not_covered():
    phrase = "lantern by fee applies"
    text = f"lead {phrase} tail"
    n_start = text.index(phrase)
    n_end = n_start + len(phrase)
    records = {"r1": {"act": "1961", "unit": "901", "text": text}}
    passages = {"P1": ("r1", 0, len(text))}
    item = {
        "item_id": "C4-J2-mid",
        "question": "What applies?",
        "should_abstain": False,
        "abstain_category": None,
        "gold_record_id": "r1",
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": n_start, "end": n_end}],
    }
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "lantern"\nQUOTE [P1]: "fee applies"')
    assert check_reply(parsed, passages, records, item["question"]) is None
    res = score_reply(item, parsed, False, passages, records, None)
    assert res.reasons == ["NOT_COVERED"]


def test_c4_j2_first_word_with_comma_not_covered():
    assert _score_phrase_quote("by, lantern fee applies", "lantern fee applies") == ["NOT_COVERED"]


# ---------------------------------------------------------------- C4 J3: escaped newlines

@pytest.mark.parametrize(
    "sep",
    ["\\n", "\\\\n", "\\r\\n", "\\\\r\\\\n"],
)
def test_c4_j3_escaped_newlines_in_quote_accepted(sep: str):
    law_text = "alpha lantern\nfee applies daily"
    records = {"r1": {"act": "1961", "unit": "901", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}
    reply = f'ANSWER: ok\nQUOTE [P1]: "alpha lantern{sep}fee applies daily"'
    parsed = parse_reply(reply)
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_c4_j3_law_text_with_path_backslash_preserved():
    law_text = "Record Path a\\b\nunder this clause."
    records = {"r1": {"act": "1961", "unit": "901", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}
    reply = 'ANSWER: ok\nQUOTE [P1]: "Record Path a\\b\\nunder this clause."'
    parsed = parse_reply(reply)
    assert "a\\b" in parsed.quotes[0][1]
    assert check_reply(parsed, passages, records, "What applies?") is None


def test_c4_j3_wrong_word_beside_escaped_newline_gives_quote():
    law_text = "alpha lantern\nfee applies daily"
    records = {"r1": {"act": "1961", "unit": "901", "text": law_text}}
    passages = {"P1": ("r1", 0, len(law_text))}
    reply = 'ANSWER: ok\nQUOTE [P1]: "alpha lantern\\ntax applies daily"'
    parsed = parse_reply(reply)
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


# ---------------------------------------------------------------- P11b Part G: extra tests

@pytest.mark.parametrize("word", ("not", "no", "if", "unless", "except", "only", "to", "any"))
def test_c4_j2_non_edge_words_missing_at_end_not_covered(word: str):
    phrase = f"lantern fee applies {word}"
    assert _score_phrase_quote(phrase, "lantern fee applies") == ["NOT_COVERED"]


def test_p11b_g_other_version_never_makes_text_count_as_shown():
    v1_text = "opening words hidden lantern clause"
    v2_text = "opening words visible bell clause and more"
    records = {
        "v1": {"act": "1961", "unit": "901", "text": v1_text},
        "v2": {"act": "1961", "unit": "901", "text": v2_text},
    }
    passages = {
        "P1": ("v1", 0, 13),
        "P2": ("v2", 0, len(v2_text)),
    }
    assert locate_quote("P1", "hidden lantern clause", passages, records) == (None, [], False)
    parsed = parse_reply('ANSWER: ok\nQUOTE [P1]: "hidden lantern clause"')
    assert check_reply(parsed, passages, records, "What applies?") == "QUOTE"


@pytest.mark.parametrize(
    "text, exp_money",
    [
        ("five lakh lakh rupees", {Fraction(500_000), Fraction(100_000)}),
        ("one lakh and 1,00,000 rupees", {Fraction(100_000)}),
        ("Rs 1 lakh and 500- only", {Fraction(100_500)}),
    ],
)
def test_p11b_g_read_values_extra_amounts(text: str, exp_money):
    rates, money, dates = read_values(text)
    assert rates == set()
    assert money == exp_money
    assert dates == set()
