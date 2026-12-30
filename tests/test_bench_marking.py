"""Tests for P11f blind marking. Runs, names and law text are invented; files go to tmp_path only."""
from __future__ import annotations

import hashlib
import json
import random
import re
import subprocess
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from divergence import bench_marking as bm
from divergence.bench_run import DEV_HASH_KEY, _git_run
from divergence.bench_score import ParsedReply
from divergence.bench_verdict import json_bytes, verdict_record

V1, V2 = "act:1961:901:v1", "act:1961:901:v2"
HEAD = "\U0001f3ee 901. (1) \"Lantern\" & </script><b>lamp</b> are words of this invented section.\n"
TEXT = {
    V1: HEAD + "(2) A keeper pays a lantern fee of five shells for each lamp in the harbour.\n",
    V2: HEAD + "(2) A keeper pays a lantern fee of seven shells for each lamp in the harbour.\n"
               "(3) The board keeps the lantern book in the old tower near the gate.\n",
}
KEY_PHRASE = "lantern fee of seven shells"
WIDE = "A keeper pays a lantern fee of seven shells for each lamp"
OTHER = "The board keeps the lantern book in the old tower"
OLD = "A keeper pays a lantern fee of five shells for each lamp"
HEADQ = "\"Lantern\" & </script><b>lamp</b> are words"
N_QUESTIONS = 12
ABSTAIN_ID = "D-013-a"
COUNTS = {
    "replies": 106, "cases": 15, "questions": 12, "replies_right": 98, "replies_wrong": 8,
    "cases_right": 12, "cases_wrong": 3, "key_phrases": 12,
    "cases_answers_differ": 1,
}


def item_id(i: int) -> str:
    return f"D-{i:03d}-a"


def answer(text: str, *quotes: tuple[str, str]) -> str:
    return "\n".join([f"ANSWER: {text}"] + [f"QUOTE [{pid}]: \"{q}\"" for pid, q in quotes])


def plan(run: str, repeat: int, iid: str) -> tuple[str, str, list[str], str | None]:
    """(reply text, outcome, reasons, final check), all written by hand."""
    if iid == ABSTAIN_ID:
        if run == "dev-e-p2":
            return "ABSTAIN: NOT_IN_FORCE", "silent", ["ABSTAINED"], None
        return answer("Seven shells.", ("P1", WIDE)), "wrong", ["SHOULD_ABSTAIN"], None
    if iid == item_id(1) and run == "dev-d-p2" and repeat < 3:
        return answer("See P2 and [P1].", ("P1", OTHER)), "wrong", ["NOT_COVERED"], None
    if iid == item_id(2) and run == "dev-e-p2":
        return answer("Five shells.", ("P2", OLD)), "wrong", ["NOT_COVERED"], None
    if iid == item_id(3) and run == "dev-b-p2":
        if repeat == 1:
            return "ABSTAIN: NOT_FOUND", "silent", ["ABSTAINED"], None
        if repeat == 2:
            return answer("Seven.", ("P1", "words that stand nowhere")), "silent", ["CHECK_FAILED"], "QUOTE"
        return answer("Seven   SHELLS, says the board.", ("P1", WIDE)), "right", [], None
    if iid == item_id(4) and run == "dev-b-p2":
        return answer("The words.", ("P1", HEADQ)), "wrong", ["NOT_COVERED"], None
    return answer("Seven shells.", ("P1", WIDE)), "right", [], None


def write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj).encode("utf-8"))


def set_git(monkeypatch, status: str = "", code: int = 0) -> None:
    def fake(_root, args):
        out = {"status": status, "rev-parse": "c" * 40 + "\n"}[args[0]]
        return subprocess.CompletedProcess(args, code, stdout=out, stderr="")

    monkeypatch.setattr(bm, "_git_run", fake)


@pytest.fixture
def cfg(tmp_path, monkeypatch) -> bm.Config:
    set_git(monkeypatch)
    statutes = tmp_path / "statutes"
    for n, (rid, start, end) in enumerate(((V1, "2022-04-01", "2024-04-01"), (V2, "2024-04-01", None)), 1):
        raw = TEXT[rid].encode("utf-8")
        stem = rid.replace(":", "_")
        body = statutes / "_local_text" / "1961" / f"{stem}.txt"
        body.parent.mkdir(parents=True, exist_ok=True)
        body.write_bytes(raw)
        write_json(statutes / "records" / f"{stem}.json", {
            "record_id": rid, "source_kind": "act", "act": "1961", "unit": "901", "version_id": n,
            "status": "in_force", "in_force_from": start, "in_force_to": end, "retrospective_from": None,
            "heading": "Section 901", "storage_mode": "local_only",
            "body_chars": len(TEXT[rid]), "body_sha256": hashlib.sha256(raw).hexdigest(),
        })
    start = TEXT[V2].index(KEY_PHRASE)
    items = [{
        "item_id": item_id(i), "slot_id": f"D-{i:03d}", "split": "dev", "dated": True, "should_abstain": False,
        "gold_record_id": V2, "question": f"As in force on 1 May 2024, what is the lantern fee in invented tale {i}?",
        "nuggets": [{"record_id": V2, "start": start, "end": start + len(KEY_PHRASE)}],
    } for i in range(1, N_QUESTIONS + 1)]
    items.append({
        "item_id": ABSTAIN_ID, "slot_id": "D-013", "split": "dev", "dated": True, "should_abstain": True,
        "gold_record_id": None, "question": "What is the lantern fee in no tale?", "nuggets": [],
    })
    dev = tmp_path / "DEV.jsonl"
    dev.write_bytes("".join(json.dumps(item) + "\n" for item in items).encode("utf-8"))
    dev_sha = hashlib.sha256(dev.read_bytes()).hexdigest()
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_bytes(json_bytes(verdict_record("dev", dev_sha, {})))
    write_json(tmp_path / "TEST-SEAL.json", {
        "dev_items_sha256": dev_sha, "dev_verdicts_sha256": hashlib.sha256(verdicts.read_bytes()).hexdigest(),
    })
    passages = {"P1": [V2, 0, len(TEXT[V2])], "P2": [V1, 0, len(TEXT[V1])]}
    ids = [item["item_id"] for item in items]
    for run in bm.RUNS:
        run_dir = tmp_path / "local_runs" / run
        write_json(run_dir / "manifest.json", {
            "settings": {"arm": bm.RUN_ARMS[run], "item_ids": ids}, "repeats": 3, "hashes": {DEV_HASH_KEY: dev_sha},
        })
        public = []
        for repeat in (1, 2, 3):
            for iid in ids:
                text, outcome, reasons, check = plan(run, repeat, iid)
                by_code = iid == ABSTAIN_ID and run == "dev-e-p2"
                write_json(run_dir / f"rep{repeat}" / f"{iid}.json", {
                    "calls": [] if by_code else [{"text": text}], "final_text": text,
                    "passages": {} if by_code else passages, "final_check": check, "failed": check is not None,
                })
                public.append({"item_id": iid, "repeat": repeat, "outcome": outcome, "reasons": reasons})
        write_json(tmp_path / "public_runs" / f"{run}.json", {"replies": public})
    for name in ("scorer.py", "code.py", "amendment.md"):
        (tmp_path / name).write_bytes(b"invented\n")
    return bm.Config(
        dev_path=dev, test_seal_path=tmp_path / "TEST-SEAL.json", verdicts_path=verdicts, statutes_root=statutes,
        local_runs_dir=tmp_path / "local_runs", public_runs_dir=tmp_path / "public_runs",
        scorer_path=tmp_path / "scorer.py", code_path=tmp_path / "code.py", lock_dir=tmp_path / "audit",
        amendment_path=tmp_path / "amendment.md", repo_root=tmp_path,
        local_dir=tmp_path / "marking" / "p11f", seal_path=tmp_path / "audit" / "seal.json",
        result_path=tmp_path / "audit" / "result.json", expected=COUNTS,
    )


def quiet(_line: str) -> None:
    return None


def make(cfg: bm.Config) -> dict:
    assert bm.make_command(False, cfg, quiet) == 0
    return json.loads((cfg.local_dir / "key.json").read_bytes())


def world_and_replies(cfg):
    world = bm.load_world(cfg)
    return world, [r for run in bm.RUNS for r in bm.rescore_run(run, cfg, world)]


def page_data(page: str) -> dict:
    return json.loads(page.split('<script type="application/json" id="data">')[1].split("</script>")[0])


def read_page(cfg, name: str) -> tuple[str, dict]:
    page = (cfg.local_dir / name).read_bytes().decode("utf-8")
    return page, page_data(page)


def full_marks(cfg, marker: str, step: int, changes: dict | None = None) -> dict:
    _page, data = read_page(cfg, f"{marker}_step{step}.html")
    good = {"answer": "yes", "quotes": "yes", "note": ""} if step == 1 else {"need": "needed", "note": ""}
    marks = {card["code"]: dict(good) for q in data["questions"] for card in q["cards"]}
    for code, change in (changes or {}).items():
        marks[code].update(change)
    return {"schema": data["schema"], "page_id": data["page_id"], "marker": marker, "marks": marks}


def lock(cfg, tmp_path, marker: str, step: int, doc: dict) -> int:
    path = tmp_path / "download.json"
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    return bm.lock_command(marker, step, path, cfg, quiet)


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# ---------------------------------------------------------------- settings of the amendment

def test_fixed_settings():
    assert bm.RUNS == ("dev-b-p2", "dev-d-p2", "dev-e-p2")
    assert (bm.SEED, bm.SECOND_N) == (20261231, 11)
    assert bm.EXPECTED == {
        "replies": 169, "cases": 74, "questions": 21, "replies_right": 118, "replies_wrong": 51,
        "cases_right": 47, "cases_wrong": 27, "key_phrases": 29, "cases_answers_differ": 14,
    }
    assert bm.Config().local_dir.as_posix().endswith("divergence/bench/_local/marking/p11f")
    assert bm.SEAL_PATH.name == "2026-12-31_p11f_marking_seal.json"
    assert bm.RESULT_PATH.name == "2026-12-31_p11f_marking_result.json"


# ---------------------------------------------------------------- R1 and R2: scoring again, cases

def make_reply(run="dev-b-p2", repeat=1, iid="D-1", outcome="right", places=((V2, 1, 5),), reasons=(), kind="ANSWER"):
    return bm.Reply(run, repeat, iid, outcome, tuple(reasons), ParsedReply(kind, answer="x"), tuple(places))


ITEMS = {"D-1": {"should_abstain": False, "nuggets": [{}]}, "D-2": {"should_abstain": True}}


def test_same_quotes_form_one_case_and_different_quotes_two():
    a, b = (V2, 1, 5), (V2, 7, 9)
    same = [make_reply(places=(a, b)), make_reply(run="dev-e-p2", places=(b, a, a))]
    cases = bm.build_cases(same, ITEMS)
    assert len(cases) == 1 and len(cases[0].replies) == 2
    assert len(bm.build_cases([*same, make_reply(repeat=2, places=(a,))], ITEMS)) == 2


def test_case_with_two_outcomes_or_two_reasons_stops():
    with pytest.raises(bm.MarkingError, match="two outcomes"):
        bm.build_cases([make_reply(), make_reply(repeat=2, outcome="wrong", reasons=("NUMBER",))], ITEMS)
    with pytest.raises(bm.MarkingError, match="two sets of reasons"):
        bm.build_cases([
            make_reply(outcome="wrong", reasons=("VERDICT",)),
            make_reply(repeat=2, outcome="wrong", reasons=("NUMBER",)),
        ], ITEMS)


def test_abstain_items_silent_and_failed_replies_are_left_out(cfg):
    left_out = [
        make_reply(iid="D-2", outcome="wrong"),
        make_reply(kind="ABSTAIN", outcome="silent"),
        make_reply(outcome="silent", reasons=("CHECK_FAILED",)),
    ]
    assert bm.build_cases(left_out, ITEMS) == []
    world, replies = world_and_replies(cfg)
    assert len(replies) == 3 * 3 * 13
    cases = bm.build_cases(replies, world.items)
    assert ABSTAIN_ID not in {c.item_id for c in cases}
    assert bm.count_cases(cases, world.items) == COUNTS
    assert bm.count_differing_answers(cases) == 1


@pytest.mark.parametrize("key", sorted(COUNTS))
def test_wrong_expected_count_stops_and_writes_nothing(cfg, key):
    bad = replace(cfg, expected={**COUNTS, key: COUNTS[key] + 1})
    with pytest.raises(bm.MarkingError, match=f"wrong count: {key}:"):
        bm.make_command(False, bad, quiet)
    assert not cfg.local_dir.exists() and not cfg.seal_path.exists()


@pytest.mark.parametrize("change", [{"outcome": "wrong"}, {"reasons": ["NUMBER"]}])
def test_score_that_differs_from_the_committed_file_stops(cfg, change):
    path = cfg.public_runs_dir / "dev-d-p2.json"
    doc = json.loads(path.read_bytes())
    entry = next(e for e in doc["replies"] if e["item_id"] == "D-005-a" and e["repeat"] == 2)
    entry.update(change)
    write_json(path, doc)
    with pytest.raises(bm.MarkingError) as err:
        bm.make_command(True, cfg, quiet)
    assert str(err.value) == "score differs from the committed file: run dev-d-p2, item D-005-a, repeat 2"


def test_missing_committed_reply_stops(cfg):
    path = cfg.public_runs_dir / "dev-b-p2.json"
    doc = json.loads(path.read_bytes())
    doc["replies"].pop()
    write_json(path, doc)
    with pytest.raises(bm.MarkingError, match="not in the committed file"):
        bm.make_command(True, cfg, quiet)


# ---------------------------------------------------------------- R3: codes and orders

def test_codes_and_orders_do_not_follow_from_the_seed_but_the_draw_does(cfg, monkeypatch):
    world, replies = world_and_replies(cfg)
    one, two = (bm.make_pack(replies, cfg, world) for _ in range(2))
    assert not set(one.key["cases"]) & set(two.key["cases"])
    assert one.key["order"]["owner"]["questions"] != two.key["order"]["owner"]["questions"]
    assert set(one.key["order"]["second"]["questions"]) == set(two.key["order"]["second"]["questions"])

    def shown(pack):
        by_question = {q["question"]: q for q in page_data(pack.pages["owner"])["questions"]}
        return {
            text: sorted((c["answer"], json.dumps(c["quotes"])) for c in q["cards"]) for text, q in by_question.items()
        }

    assert shown(one) == shown(two)
    cases = bm.build_cases(replies, world.items)
    rng = random.Random(20261231)
    assert bm.draw_replies(cases, bm.SEED) == [rng.choice(c.replies) for c in cases]
    ids = sorted(item_id(i) for i in range(1, N_QUESTIONS + 1))
    assert set(one.key["order"]["second"]["questions"]) == set(random.Random(20261231).sample(ids, 11))

    calls = {"choice": 0, "below": 0}
    source = random.Random(5)

    def fake_choice(values):
        calls["choice"] += 1
        return source.choice(values)

    def fake_below(n):
        calls["below"] += 1
        return 0

    monkeypatch.setattr(bm.secrets, "choice", fake_choice)
    monkeypatch.setattr(bm.secrets, "randbelow", fake_below)
    fixed = bm.make_pack(replies, cfg, world)
    source.seed(5)
    again = bm.make_pack(replies, cfg, world)
    assert calls["choice"] == 2 * 8 * COUNTS["cases"]
    assert calls["below"] > 2 * (N_QUESTIONS - 1)
    assert fixed.key["cases"] == again.key["cases"] and fixed.key["order"] == again.key["order"]
    assert fixed.key["order"]["owner"]["questions"] == ids[1:] + ids[:1]
    for iid, codes in fixed.key["order"]["owner"]["cards"].items():
        made = [c for c, case in fixed.key["cases"].items() if case["item_id"] == iid]
        assert sorted(codes) == sorted(made)


def test_codes_have_the_right_form_and_a_double_code_is_drawn_again(monkeypatch):
    letters = iter("A" * 8 + "A" * 8 + "B" * 8)
    monkeypatch.setattr(bm.secrets, "choice", lambda _values: next(letters))
    assert bm.new_codes(2) == ["A" * 8, "B" * 8]


def test_second_page_has_11_questions_with_the_codes_of_the_owner(cfg):
    key = make(cfg)
    _page, owner = read_page(cfg, "owner_step1.html")
    _page, second = read_page(cfg, "second_step1.html")
    assert (len(owner["questions"]), len(second["questions"])) == (12, 11)
    assert (owner["marker"], second["marker"]) == ("owner", "second")
    assert owner["page_id"] != second["page_id"]

    def codes(data):
        return {q["question"]: {c["code"] for c in q["cards"]} for q in data["questions"]}

    assert codes(second).items() <= codes(owner).items()
    assert {c for group in codes(owner).values() for c in group} == set(key["cases"])
    shown = [key["cases"][q["cards"][0]["code"]]["item_id"] for q in second["questions"]]
    assert shown == key["order"]["second"]["questions"]


# ---------------------------------------------------------------- R4: the page

def test_nothing_hidden_is_in_the_page_files(cfg):
    make(cfg)
    start = TEXT[V2].index(KEY_PHRASE)
    for name in ("owner_step1.html", "second_step1.html"):
        page, data = read_page(cfg, name)
        for word in (*bm.RUNS, *bm.REASON_CODES, "20261231", V1, V2, '"arm"', '"repeat"', '"run"',
                     '"outcome"', '"reasons"', '"right"', '"wrong"', '"silent"', '"nuggets"', '"item_id"'):
            assert word not in page, word
        assert not re.search(r"D-\d{3}", page)
        assert not re.search(r"\bP\d+\b", page)
        for shift in (0, 1):
            assert f"{start + shift},{start + shift + len(KEY_PHRASE)}" not in page
        assert set(data) == {"schema", "page_id", "marker", "title", "guide", "unit", "fields", "questions"}
        for question in data["questions"]:
            assert set(question) == {"question", "section", "from", "text", "cards"}
            for card in question["cards"]:
                assert set(card) == {"code", "answer", "quotes"}
                assert all(set(q) == {"text", "section", "from", "span"} for q in card["quotes"])


def test_page_is_self_contained(cfg):
    make(cfg)
    page, _data = read_page(cfg, "owner_step1.html")
    tag = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
           "style-src 'unsafe-inline'; script-src 'unsafe-inline'\">")
    assert page.count(tag) == 1
    rest = page.replace(tag, "").lower()
    for word in ("http", "//", "src=", "href=", "@import", "<link", "<img", "<iframe", "content-security"):
        assert word not in rest, word
    assert '<html lang="en">' in page


def test_texts_are_shown_with_textcontent_only():
    code = bm.PAGE_START + bm.PAGE_END
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser", "eval(",
                 "localStorage", "sessionStorage", "indexedDB", "document.cookie", "setInterval"):
        assert word not in code, word
    assert "textContent" in code


def test_text_with_markup_cannot_break_the_page(cfg):
    make(cfg)
    page, data = read_page(cfg, "owner_step1.html")
    assert page.lower().count("</script>") == 2
    raw = page.split('id="data">')[1].split("</script>")[0]
    assert not set("<>&") & set(raw)
    assert "\\u003c/script\\u003e" in raw and "\\u0026" in raw
    assert all(q["text"] == TEXT[V2] for q in data["questions"])
    assert HEADQ in {quote["text"] for q in data["questions"] for c in q["cards"] for quote in c["quotes"]}


def test_page_shows_act_date_right_place_and_other_version(cfg):
    make(cfg)
    _page, data = read_page(cfg, "owner_step1.html")
    other = 0
    for question in data["questions"]:
        assert (question["section"], question["from"]) == ("Income-tax Act, 1961, section 901", "1 April 2024")
        units = question["text"].encode("utf-16-le")
        for card in question["cards"]:
            for quote in card["quotes"]:
                if quote["span"] is None:
                    other += 1
                    assert quote["from"] == "1 April 2022"
                else:
                    start, end = quote["span"]
                    assert units[2 * start:2 * end].decode("utf-16-le") == quote["text"]
    assert other == 1
    assert "This quote is not from the version shown on this page." in bm.PAGE_END


def test_guides_word_for_word():
    assert "\n".join(bm.STEPS[1]["guide"]) == (
        "Judge by the law text on this page and the date in the question. Ignore style and length.\n"
        "Question 1: the answer is right if it answers everything the question asks and says nothing wrong.\n"
        "Question 2: the quotes prove the answer if a careful reader could reach the whole answer from the quotes "
        "alone. If the answer is wrong, judge whether the quotes support what it says.\n"
        "Choose unsure only if you cannot decide, and write why. Do not use any AI tool. Do not open run files or "
        "reports while you mark."
    )
    assert "\n".join(bm.STEPS[2]["guide"]) == (
        "Needed: without this phrase the question is not fully answered. Helpful: true and related, but the question "
        "is fully answered without it. Does not belong: it is not about what the question asks. Do not use any AI tool."
    )


@pytest.mark.parametrize("text, shown", [
    ("See P2 and [P11].", "See [passage] and [passage]."),
    ("P-3, P 3, p4 and [P-5]", "[passage], [passage], [passage] and [passage]"),
    ("Passage 3 and passages 12 say so", "[passage] and [passage] say so"),
    ("passage no. 3, passage no 4, passage [3]", "[passage], [passage], [passage]"),
    ("Form PX, IP4 and 12 lamps", "Form PX, IP4 and 12 lamps"),
    ("the passage of 3 ships [3], GDP 5, passageway 3", "the passage of 3 ships [3], GDP 5, passageway 3"),
])
def test_passage_numbers_are_hidden(text, shown):
    assert bm.hide_passage_numbers(text) == (shown, text != shown)


@pytest.mark.parametrize("spoil, message", [
    (lambda d: d["questions"][0].update(item_id="x"), "must not be there"),
    (lambda d: d["questions"][0]["cards"][0].update(outcome="x"), "must not be there"),
    (lambda d: d["questions"][0].update(question="tale of dev-b-p2"), "a run name"),
    (lambda d: d["questions"][0].update(text="D-001-a"), "a run name"),
    (lambda d: d["questions"][0].update(text="seed 20261231"), "a run name"),
    (lambda d: d["questions"][0].update({"from": "NOT_COVERED"}), "a reason code"),
    (lambda d: d["questions"][0].update({"from": "NUMBER"}), "a reason code"),
    (lambda d: d["questions"][0].update(text="law NO_YES_NO"), "a reason code"),
    (lambda d: d["questions"][0].update(question="why CHECK_FAILED"), "a reason code"),
    (lambda d: d["questions"][0]["cards"][0].update(answer="SHOULD_ABSTAIN"), "a reason code"),
    (lambda d: d["questions"][0]["cards"][0]["quotes"][0].update(text="NOT_COVERED"), "a reason code"),
    (lambda d: d["questions"][0].update({"from": "wrong"}), "an outcome"),
    (lambda d: d["questions"][0].update(text="see http"), "an address"),
    (lambda d: d["questions"][0]["cards"][0].update(answer="P4"), "a passage number"),
    (lambda d: d["questions"][0]["cards"][0].update(answer="passage no. 3"), "a passage number"),
])
def test_page_check_finds_what_must_be_hidden(cfg, spoil, message):
    make(cfg)
    world = bm.load_world(cfg)
    page, data = read_page(cfg, "owner_step1.html")
    bm.assert_page_clean(page, data, 1, world)
    spoil(data)
    with pytest.raises(bm.MarkingError, match=message):
        bm.assert_page_clean(bm.build_page(data), data, 1, world)


# ---------------------------------------------------------------- R5 and R6: make and demo

def shown_differ(cases) -> int:
    """Counted again by hand: draw with the public seed, compare without case and extra blanks."""
    rng = random.Random(20261231)
    total = 0
    for case in cases:
        shown = rng.choice(case.replies).parsed.answer.lower().split()
        total += sum(1 for reply in case.replies if reply.parsed.answer.lower().split() != shown)
    return total


def test_dry_run_prints_counts_only_and_writes_nothing(cfg, tmp_path, monkeypatch):
    set_git(monkeypatch, status="?? new.txt\n")
    before = snapshot(tmp_path)
    world, replies = world_and_replies(cfg)
    differ = shown_differ(bm.build_cases(replies, world.items))
    lines: list[str] = []
    assert bm.make_command(True, cfg, lines.append) == 0
    assert lines == [
        "Replies: 106 (scorer right 98, wrong 8)",
        "Cases: 15 (scorer right 12, wrong 3)",
        "Questions: 12",
        "Most cases per question: 2",
        "Cases whose answer texts differ: 1",
        f"Replies whose answer text differs from the shown one: {differ}",
        "Shown answers with a passage number: 1",
        "Dry run: nothing was written.",
    ]
    assert snapshot(tmp_path) == before


def test_make_refuses_an_existing_folder_or_seal(cfg):
    cfg.local_dir.mkdir(parents=True)
    with pytest.raises(bm.MarkingError, match="folder exists"):
        bm.make_command(False, cfg, quiet)
    cfg.local_dir.rmdir()
    write_json(cfg.seal_path, {})
    with pytest.raises(bm.MarkingError, match="seal file exists"):
        bm.make_command(False, cfg, quiet)
    assert not cfg.local_dir.exists()


def private_words(cfg, key: dict) -> set[str]:
    words = set(key["cases"]) | {case["item_id"] for case in key["cases"].values()} | set(key["page_ids"].values())
    return words | {KEY_PHRASE, WIDE, OTHER, OLD, "lantern", "tale", "shells", "secret remark"}


def test_seal_file_holds_counts_and_hashes_only(cfg):
    key = make(cfg)
    text = cfg.seal_path.read_bytes().decode("utf-8")
    seal = json.loads(text)
    assert set(seal) == {"note", "schema", "git_commit", "counts", "sha256"}
    assert seal["note"] == "DEV, for tuning, not a result"
    world, replies = world_and_replies(cfg)
    differ = shown_differ(bm.build_cases(replies, world.items))
    assert differ > 0
    assert (seal["counts"], seal["git_commit"]) == ({**COUNTS, "replies_differ_from_shown": differ}, "c" * 40)
    assert seal["sha256"]["divergence/bench_marking.py"] == hashlib.sha256(b"invented\n").hexdigest()
    for name in ("key.json", "owner_step1.html", "second_step1.html"):
        assert seal["sha256"][name] == hashlib.sha256((cfg.local_dir / name).read_bytes()).hexdigest()
    assert len(seal["sha256"]) == 7
    assert not [word for word in private_words(cfg, key) if word in text]
    assert set(key["cases"][next(iter(key["cases"]))]) == {"item_id", "outcome", "reasons", "replies"}
    assert sum(len(case["replies"]) for case in key["cases"].values()) == COUNTS["replies"]


def test_demo_writes_only_its_own_files_and_can_run_again(cfg, tmp_path):
    demo = bm.demo_config(replace(cfg, local_dir=tmp_path / "marking" / "demo"))
    before = snapshot(tmp_path)
    assert bm.demo_command(demo, quiet) == 0
    new = set(snapshot(tmp_path)) - set(before)
    assert new == {f"marking/demo/{n}" for n in (
        "owner_step1.html", "second_step1.html", "key.json", "demo_seal.json", "owner_step2.html",
        "key_step2_owner.json")}
    _page, data = read_page(demo, "owner_step1.html")
    assert (len(data["questions"]), sum(len(q["cards"]) for q in data["questions"])) == (2, 5)
    assert lock(demo, tmp_path, "owner", 1, full_marks(demo, "owner", 1)) == 0
    assert lock(demo, tmp_path, "owner", 2, full_marks(demo, "owner", 2)) == 0
    assert demo.lock_dir == demo.local_dir
    names = {p.name for p in demo.local_dir.glob("*_lock_*")}
    assert names == {f"2026-12-31_p11f_marking_lock_owner_step{n}.json" for n in (1, 2)}
    assert lock(demo, tmp_path, "second", 1, full_marks(demo, "second", 1)) == 0
    assert bm.demo_command(demo, quiet) == 0
    for step in (1, 2):
        assert lock(demo, tmp_path, "owner", step, full_marks(demo, "owner", step)) == 0
    after = snapshot(tmp_path)
    assert all(after[name] == data for name, data in before.items())
    with pytest.raises(bm.MarkingError, match="demo folder"):
        bm.demo_command(cfg, quiet)


def test_default_demo_folder():
    demo = bm.demo_config()
    assert demo.local_dir.as_posix().endswith("divergence/bench/_local/marking/demo")
    assert demo.seal_path.parent == demo.local_dir


# ---------------------------------------------------------------- R7: lock

def first_code(cfg, marker="owner", step=1) -> str:
    return read_page(cfg, f"{marker}_step{step}.html")[1]["questions"][0]["cards"][0]["code"]


@pytest.mark.parametrize("spoil, message", [
    (lambda d, c: d["marks"].pop(c), r"1 case\(s\) without a full mark, in question 1$"),
    (lambda d, c: d["marks"][c].update(answer=None), r"1 case\(s\) without a full mark, in question 1$"),
    (lambda d, c: d["marks"].update(ZZZZZZZZ=dict(d["marks"][c])), r"1 code\(s\) in the file are not on this page"),
    (lambda d, c: d.update(page_id="0" * 32), "wrong page id"),
    (lambda d, c: d.update(marker="second"), "another marker"),
    (lambda d, c: d.update(schema="p11f-step2-v1"), "wrong schema"),
    (lambda d, c: d["marks"][c].update(quotes="unsure"), r"1 case\(s\) unsure without a note, in question 1$"),
    (lambda d, c: d["marks"][c].update(answer="unsure", note="  "), "unsure without a note"),
    (lambda d, c: d["marks"][c].update(answer="maybe"), "unknown value"),
])
def test_lock_refuses_and_writes_nothing(cfg, tmp_path, spoil, message):
    make(cfg)
    doc = full_marks(cfg, "owner", 1)
    spoil(doc, first_code(cfg))
    before = snapshot(cfg.local_dir), snapshot(cfg.lock_dir)
    with pytest.raises(bm.MarkingError, match=message):
        lock(cfg, tmp_path, "owner", 1, doc)
    assert (snapshot(cfg.local_dir), snapshot(cfg.lock_dir)) == before


def test_lock_writes_step_2_and_refuses_a_second_lock(cfg, tmp_path):
    key = make(cfg)
    with pytest.raises(bm.MarkingError, match="step 1 of marker owner is not locked yet"):
        lock(cfg, tmp_path, "owner", 2, {})
    doc = full_marks(cfg, "owner", 1, {first_code(cfg): {"answer": "unsure", "note": "secret remark"}})
    assert lock(cfg, tmp_path, "owner", 1, doc) == 0
    assert json.loads((cfg.local_dir / "owner_step1_locked.json").read_bytes()) == doc
    before = snapshot(cfg.local_dir)
    with pytest.raises(bm.MarkingError, match="already locked"):
        lock(cfg, tmp_path, "owner", 1, full_marks(cfg, "owner", 1))
    assert snapshot(cfg.local_dir) == before

    page, data = read_page(cfg, "owner_step2.html")
    assert data["schema"] == "p11f-step2-v1"
    assert [label for _value, label in data["fields"][0]["options"]] == [
        "needed to answer the question", "helpful but not needed", "does not belong", "unsure"]
    assert all(c["phrase"] == KEY_PHRASE for q in data["questions"] for c in q["cards"])
    assert sum(len(q["cards"]) for q in data["questions"]) == COUNTS["key_phrases"]
    codes = {c["code"] for q in data["questions"] for c in q["cards"]}
    assert not codes & set(key["cases"])
    assert not re.search(r"D-\d{3}", page) and "20261231" not in page

    short = full_marks(cfg, "owner", 2)
    short["marks"].popitem()
    with pytest.raises(bm.MarkingError, match=r"1 phrase\(s\) without a full mark"):
        lock(cfg, tmp_path, "owner", 2, short)
    unsure = full_marks(cfg, "owner", 2, {first_code(cfg, step=2): {"need": "unsure"}})
    with pytest.raises(bm.MarkingError, match="unsure without a note"):
        lock(cfg, tmp_path, "owner", 2, unsure)
    assert lock(cfg, tmp_path, "owner", 2, full_marks(cfg, "owner", 2)) == 0
    with pytest.raises(bm.MarkingError, match="already locked"):
        lock(cfg, tmp_path, "owner", 2, full_marks(cfg, "owner", 2))


def test_locked_file_is_never_overwritten_by_write_new(tmp_path):
    path = tmp_path / "a.json"
    assert bm.write_new(path, b"one") == hashlib.sha256(b"one").hexdigest()
    with pytest.raises(bm.MarkingError, match="refusing to overwrite"):
        bm.write_new(path, b"two")
    assert path.read_bytes() == b"one"


def test_changed_key_is_refused_by_lock_and_score(cfg, tmp_path):
    make(cfg)
    doc = full_marks(cfg, "owner", 1)
    path = cfg.local_dir / "key.json"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(bm.MarkingError, match="hash of the seal"):
        lock(cfg, tmp_path, "owner", 1, doc)
    with pytest.raises(bm.MarkingError, match="hash of the seal"):
        bm.score_command(False, "none", cfg, quiet)
    assert not (cfg.local_dir / "owner_step2.html").exists()


# ---------------------------------------------------------------- R8: score

@pytest.mark.parametrize("first, second, human", [
    ("yes", "yes", "right"), ("no", "yes", "wrong"), ("yes", "no", "wrong"), ("no", "no", "wrong"),
    ("no", "unsure", "wrong"), ("unsure", "no", "wrong"), ("yes", "unsure", "unsure"), ("unsure", "yes", "unsure"),
    ("unsure", "unsure", "unsure"),
])
def test_human_mark(first, second, human):
    assert bm.human_mark({"answer": first, "quotes": second}) == human


def hand_made() -> tuple[dict, dict]:
    """Seven cases, 21 replies, every number counted by hand."""
    b, d, e = bm.RUNS
    rows = [
        # code, item, outcome, reasons, replies per run (b, d, e), answer, quotes
        ("C1", "Q1", "right", [], (3, 3, 1), "yes", "yes"),
        ("C2", "Q1", "right", [], (0, 0, 2), "no", "yes"),
        ("C3", "Q2", "right", [], (1, 0, 0), "yes", "no"),
        ("C4", "Q2", "right", [], (0, 1, 0), "no", "no"),
        ("C5", "Q3", "wrong", ["NOT_COVERED", "VERDICT"], (2, 0, 1), "yes", "yes"),
        ("C6", "Q3", "wrong", ["NOT_COVERED"], (0, 2, 0), "no", "yes"),
        ("C7", "Q3", "wrong", ["NUMBER"], (1, 1, 3), "unsure", "yes"),
    ]
    cases, marks = {}, {}
    for code, iid, outcome, reasons, counts, first, second in rows:
        replies = [[run, n + 1] for run, count in zip((b, d, e), counts) for n in range(count)]
        cases[code] = {"item_id": iid, "outcome": outcome, "reasons": reasons, "replies": replies}
        marks[code] = {"answer": first, "quotes": second, "note": ""}
    return {"cases": cases}, marks


def test_score_numbers_of_a_hand_made_example():
    result, ids = bm.compute_result(*hand_made())
    assert result["table_cases"] == {
        "scorer_right": {"human_right": 1, "human_wrong": 3, "human_unsure": 0},
        "scorer_wrong": {"human_right": 1, "human_wrong": 1, "human_unsure": 1},
    }
    assert result["table_replies"] == {
        "scorer_right": {"human_right": 7, "human_wrong": 4, "human_unsure": 0},
        "scorer_wrong": {"human_right": 3, "human_wrong": 2, "human_unsure": 5},
    }
    assert result["disagreement_replies"] == {
        "differ": 7, "marked": 16, "fraction": "7/16", "decimal": 0.4375, "unsure": 5}
    assert result["disagreement_cases"] == {
        "differ": 4, "marked": 6, "fraction": "2/3", "decimal": 0.666667, "unsure": 1}
    arms = result["arms_replies"]
    assert arms["B"]["table"] == {
        "scorer_right": {"human_right": 3, "human_wrong": 1, "human_unsure": 0},
        "scorer_wrong": {"human_right": 2, "human_wrong": 0, "human_unsure": 1},
    }
    assert [arms[a]["disagreement"]["fraction"] for a in "BDE"] == ["1/2", "1/6", "3/4"]
    assert [arms[a]["disagreement"]["unsure"] for a in "BDE"] == [1, 1, 3]
    arms = result["arms_cases"]
    assert {arm: row["table"] for arm, row in arms.items()} == {
        "B": {"scorer_right": {"human_right": 1, "human_wrong": 1, "human_unsure": 0},
              "scorer_wrong": {"human_right": 1, "human_wrong": 0, "human_unsure": 1}},
        "D": {"scorer_right": {"human_right": 1, "human_wrong": 1, "human_unsure": 0},
              "scorer_wrong": {"human_right": 0, "human_wrong": 1, "human_unsure": 1}},
        "E": {"scorer_right": {"human_right": 1, "human_wrong": 1, "human_unsure": 0},
              "scorer_wrong": {"human_right": 1, "human_wrong": 0, "human_unsure": 1}},
    }
    assert [arms[a]["disagreement"]["fraction"] for a in "BDE"] == ["2/3", "1/3", "2/3"]
    assert result["kinds_of_mistake"] == {
        "too_soft": {
            "answer": {"cases": 2, "replies": 3, "questions": 2},
            "quotes": {"cases": 2, "replies": 2, "questions": 1},
        },
        "too_strict": {
            "NOT_COVERED": {"cases": 1, "replies": 3, "questions": 1},
            "VERDICT": {"cases": 1, "replies": 3, "questions": 1},
        },
    }
    assert result["scorer"] == "look for the cause"
    assert ids == ["Q1", "Q2", "Q3"]


def simple_key(sizes: list[tuple[str, int]]) -> dict:
    return {"cases": {
        f"C{n}": {"item_id": iid, "outcome": "right", "reasons": [], "replies": [["dev-b-p2", 1]] * size}
        for n, (iid, size) in enumerate(sizes)}}


def test_exactly_one_tenth_stays_and_more_does_not():
    yes, no = {"answer": "yes", "quotes": "yes"}, {"answer": "no", "quotes": "yes"}
    result, _ids = bm.compute_result(simple_key([("Q1", 1), ("Q2", 9)]), {"C0": no, "C1": yes})
    assert result["disagreement_replies"]["fraction"] == "1/10" and result["scorer"] == "stays"
    result, _ids = bm.compute_result(simple_key([("Q1", 1), ("Q2", 8)]), {"C0": no, "C1": yes})
    assert result["scorer"] == "look for the cause"


def test_one_kind_in_three_questions_looks_for_the_cause():
    yes, no = {"answer": "yes", "quotes": "yes"}, {"answer": "no", "quotes": "yes"}
    both, quotes = {"answer": "no", "quotes": "no"}, {"answer": "yes", "quotes": "no"}
    key = simple_key([("Q1", 1), ("Q2", 1), ("Q3", 1), ("Q4", 97)])
    result, _ids = bm.compute_result(key, {"C0": no, "C1": no, "C2": no, "C3": yes})
    assert Fraction(result["disagreement_replies"]["fraction"]) < Fraction(1, 10)
    assert result["scorer"] == "look for the cause"
    result, _ids = bm.compute_result(key, {"C0": no, "C1": no, "C2": both, "C3": yes})
    assert result["scorer"] == "look for the cause"
    result, _ids = bm.compute_result(key, {"C0": no, "C1": no, "C2": quotes, "C3": yes})
    assert result["scorer"] == "stays"
    same = simple_key([("Q1", 1), ("Q1", 1), ("Q1", 1), ("Q4", 97)])
    result, _ids = bm.compute_result(same, {"C0": no, "C1": no, "C2": no, "C3": yes})
    assert result["scorer"] == "stays"


def test_all_unsure_gives_no_decision():
    with pytest.raises(bm.MarkingError, match="every mark is unsure"):
        bm.compute_result(simple_key([("Q1", 2)]), {"C0": {"answer": "unsure", "quotes": "yes"}})


def test_agreement_of_the_two_markers():
    def m(first, second):
        return {"answer": first, "quotes": second, "note": ""}

    owner = {"A": m("yes", "yes"), "B": m("no", "yes"), "C": m("yes", "no"), "D": m("unsure", "yes"), "E": m("no", "no")}
    second = {"A": m("yes", "yes"), "B": m("yes", "no"), "C": m("yes", "yes"), "D": m("unsure", "yes")}
    assert bm.marker_agreement(owner, second) == {
        "cases_seen_by_both": 4, "same_human_mark": 3, "same_first_mark": 3, "same_second_mark": 2}


def item_codes(cfg, marker: str, step: int) -> dict[str, list[str]]:
    name = "key.json" if step == 1 else f"key_step2_{marker}.json"
    key = json.loads((cfg.local_dir / name).read_bytes())
    order = key["order"][marker] if step == 1 else key["order"]
    return order["cards"]


def test_score_from_files_without_and_with_a_second_marker(cfg, tmp_path):
    key = make(cfg)
    with pytest.raises(bm.MarkingError, match="step 1 of marker owner is not locked yet"):
        bm.score_command(False, "none", cfg, quiet)
    wrong = {code: {"answer": "no"} for code, case in key["cases"].items() if case["outcome"] == "wrong"}
    soft = item_codes(cfg, "owner", 1)["D-005-a"][0]
    lock(cfg, tmp_path, "owner", 1, full_marks(cfg, "owner", 1, {
        **wrong, soft: {"quotes": "no", "note": "secret remark"}}))
    phrases = item_codes(cfg, "owner", 2)
    lock(cfg, tmp_path, "owner", 2, full_marks(cfg, "owner", 2, {
        phrases["D-005-a"][0]: {"need": "helpful"}, phrases["D-006-a"][0]: {"need": "not_belong"},
        phrases["D-007-a"][0]: {"need": "helpful"}, phrases["D-008-a"][0]: {"need": "unsure", "note": "secret remark"}}))

    lines: list[str] = []
    assert bm.score_command(False, "none", cfg, lines.append) == 0
    assert not cfg.result_path.exists()
    doc = json.loads(lines[0])
    assert doc["second_option"] == "none" and doc["counts"] == json.loads(cfg.seal_path.read_bytes())["counts"]
    assert doc["sha256"]["divergence/bench_marking.py"] == hashlib.sha256(b"invented\n").hexdigest()
    assert doc["second marker"] == "none" and doc["key_phrases"]["second marker"] is None
    assert doc["disagreement_replies"] == {
        "differ": 9, "marked": 106, "fraction": "9/106", "decimal": 0.084906, "unsure": 0}
    assert doc["disagreement_cases"]["fraction"] == "1/15"
    assert doc["scorer"] == "stays"
    assert doc["key_phrases"]["owner"] == {"needed": 8, "helpful": 2, "not_belong": 1, "unsure": 1, "n": 12}
    assert doc["key_phrases"]["owner_has_3_or_more_helpful_or_not_belong"] is True
    assert lines[1].startswith("LOCAL") and lines[1].endswith(": D-005-a")

    questions = key["order"]["second"]["questions"]
    lock(cfg, tmp_path, "second", 1, full_marks(cfg, "second", 1))
    seen = item_codes(cfg, "second", 1)
    lock(cfg, tmp_path, "second", 2, full_marks(cfg, "second", 2))
    assert bm.score_command(True, "both", cfg, quiet) == 0
    text = cfg.result_path.read_bytes().decode("utf-8")
    doc = json.loads(text)
    assert doc["second_option"] == "both"
    n_cases = sum(len(codes) for codes in seen.values())
    differ = sum(1 for codes in seen.values() for code in codes if code in wrong or code == soft)
    assert doc["second marker"]["cases_seen_by_both"] == n_cases
    assert doc["second marker"]["same_human_mark"] == n_cases - differ
    assert doc["key_phrases"]["second marker"] == {"needed": 11, "helpful": 0, "not_belong": 0, "unsure": 0, "n": 11}
    changed = sum(1 for iid in ("D-005-a", "D-006-a", "D-007-a", "D-008-a") if iid in questions)
    assert doc["key_phrases"]["both_same"] == {"n": 11, "same": 11 - changed}
    assert not [word for word in private_words(cfg, key) | set(phrases) if word in text]
    assert not re.search(r'"(yes|no)"', text)
    with pytest.raises(bm.MarkingError, match="refusing to overwrite"):
        bm.score_command(True, "both", cfg, quiet)
    assert cfg.result_path.read_bytes().decode("utf-8") == text


def test_public_check_stops_a_code_or_an_item_id():
    bm.assert_public_clean({"a": 1}, ["ABCDEFGH"], ["D-001-a"])
    for word in ("ABCDEFGH", "D-001-a"):
        with pytest.raises(bm.MarkingError, match="public file check"):
            bm.assert_public_clean({"a": [word]}, ["ABCDEFGH"], ["D-001-a"])


def test_main_prints_a_short_error(capsys, monkeypatch):
    def fail(_dry_run):
        raise bm.MarkingError("wrong count")

    monkeypatch.setattr(bm, "make_command", fail)
    assert bm.main(["make", "--dry-run"]) == 1
    assert capsys.readouterr().err == "error: wrong count\n"


# ---------------------------------------------------------------- P11f corrections

def test_cards_of_both_steps_stand_in_the_order_of_secret_order(monkeypatch, tmp_path):
    monkeypatch.setattr(bm, "secret_order", lambda values: list(reversed(values)))
    monkeypatch.setattr(bm, "new_codes", lambda count: ["AAAAAAA" + c for c in bm.CODE_ALPHABET[:count]])
    world = bm.demo_world()
    replies = bm.demo_replies(world)
    pack = bm.make_pack(replies, bm.demo_config(bm.Config(local_dir=tmp_path)), world)
    order = pack.key["order"]["owner"]
    assert order["questions"] == ["DEMO-2", "DEMO-1"]
    assert order["cards"] == {"DEMO-1": ["AAAAAAAC", "AAAAAAAB", "AAAAAAAA"], "DEMO-2": ["AAAAAAAE", "AAAAAAAD"]}
    data = page_data(pack.pages["owner"])
    shown = [[card["code"] for card in q["cards"]] for q in data["questions"]]
    assert shown == [order["cards"]["DEMO-2"], order["cards"]["DEMO-1"]]
    by_code = dict(zip(sorted(pack.key["cases"]), bm.draw_replies(bm.build_cases(replies, world.items), bm.SEED)))
    for question in data["questions"]:
        for card in question["cards"]:
            assert card["answer"] == bm.hide_passage_numbers(by_code[card["code"]].parsed.answer)[0]

    page, key2 = bm.build_step2(world, pack.key, "owner")
    assert key2["order"]["questions"] == ["DEMO-2", "DEMO-1"]
    assert key2["order"]["cards"] == {"DEMO-1": ["AAAAAAAC", "AAAAAAAB", "AAAAAAAA"], "DEMO-2": ["AAAAAAAD"]}
    cards = [card for q in page_data(page)["questions"] for card in q["cards"]]
    assert [card["code"] for card in cards] == ["AAAAAAAD", "AAAAAAAC", "AAAAAAAB", "AAAAAAAA"]
    for card in cards:
        place = key2["phrases"][card["code"]]
        nugget = world.items[place["item_id"]]["nuggets"][place["index"]]
        assert card["phrase"] == world.versions[nugget["record_id"]].text[nugget["start"]:nugget["end"]]


def test_the_last_call_of_a_reply_is_scored(cfg):
    path = cfg.local_runs_dir / "dev-d-p2" / "rep2" / "D-006-a.json"
    saved = json.loads(path.read_bytes())
    saved["calls"].insert(0, {"text": answer("Five shells.", ("P2", OLD))})
    write_json(path, saved)
    replies = bm.rescore_run("dev-d-p2", cfg, bm.load_world(cfg))
    reply = next(r for r in replies if (r.item_id, r.repeat) == ("D-006-a", 2))
    assert (reply.outcome, reply.parsed.answer) == ("right", "Seven shells.")


@pytest.mark.parametrize("name, spoil, message", [
    ("manifest", lambda d: d["settings"].update(arm="B"), "another arm"),
    ("manifest", lambda d: d.update(repeats=2), "does not have 3 repeats"),
    ("manifest", lambda d: d["hashes"].update({DEV_HASH_KEY: "0" * 64}), "another DEV.jsonl"),
    ("saved", lambda d: d.update(final_check="QUOTE"), "saved check differs"),
    ("public", lambda d: d["replies"].append(dict(d["replies"][0])), "names D-001-a repeat 1 twice"),
    ("public", lambda d: d["replies"].append({**d["replies"][0], "item_id": "D-099-a"}), "1 replies without a saved"),
])
def test_rescore_run_stops(cfg, name, spoil, message):
    path = {
        "manifest": cfg.local_runs_dir / "dev-d-p2" / "manifest.json",
        "saved": cfg.local_runs_dir / "dev-d-p2" / "rep1" / "D-005-a.json",
        "public": cfg.public_runs_dir / "dev-d-p2.json",
    }[name]
    world = bm.load_world(cfg)
    doc = json.loads(path.read_bytes())
    spoil(doc)
    write_json(path, doc)
    with pytest.raises(bm.MarkingError, match=message):
        bm.rescore_run("dev-d-p2", cfg, world)


def test_make_refuses_an_unclean_tree(cfg, monkeypatch):
    for status, code, message in ((" M a.py\n", 0, "not clean"), ("?? b.txt\n", 0, "not clean"), ("", 128, "failed")):
        set_git(monkeypatch, status, code)
        with pytest.raises(bm.MarkingError, match=message):
            bm.make_command(False, cfg, quiet)
    assert not cfg.local_dir.exists() and not cfg.seal_path.exists()


def test_clean_tree_check_with_real_git(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "_git_run", _git_run)
    assert _git_run(tmp_path, ["init", "-q"]).returncode == 0
    bm.assert_tree_clean(tmp_path)
    (tmp_path / "new.txt").write_bytes(b"x")
    with pytest.raises(bm.MarkingError, match="not clean"):
        bm.assert_tree_clean(tmp_path)


def test_differing_replies_are_counted_against_the_shown_one():
    def reply(repeat, text):
        return replace(make_reply(repeat=repeat), parsed=ParsedReply("ANSWER", answer=text))

    members = (reply(1, "Seven shells"), reply(2, " seven   SHELLS "), reply(3, "Seven"))
    case = bm.Case("D-1", (), "right", (), members)
    assert bm.count_differing_replies([case], [members[0]]) == 1
    assert bm.count_differing_replies([case], [members[2]]) == 2
    assert bm.count_differing_answers([case]) == 1


def test_radio_button_and_label_share_one_nowrap_element():
    assert ".choice { display: inline-block; white-space: nowrap; }" in bm.PAGE_START
    for line in ('var choice = add(group, "span", null, "choice");', 'add(choice, "input")',
                 'add(choice, "label", option[1])'):
        assert line in bm.PAGE_END


def lock_both(cfg, tmp_path, marker: str) -> None:
    for step in (1, 2):
        lock(cfg, tmp_path, marker, step, full_marks(cfg, marker, step))


def test_public_lock_files_hold_hashes_only(cfg, tmp_path):
    key = make(cfg)
    path = tmp_path / "download.json"
    codes = set(key["cases"])
    for step in (1, 2):
        doc = full_marks(cfg, "owner", step, {first_code(cfg, step=step): {"note": "secret remark"}})
        path.write_bytes(json.dumps(doc).encode("utf-8"))
        lines: list[str] = []
        assert bm.lock_command("owner", step, path, cfg, lines.append) == 0
        assert lines[-1] == "Commit the lock file before you go on."
        codes |= set(doc["marks"])
        text = (cfg.lock_dir / f"2026-12-31_p11f_marking_lock_owner_step{step}.json").read_bytes().decode("utf-8")
        found = json.loads(text)
        names = [f"owner_step{step}_locked.json"] + (["key_step2_owner.json", "owner_step2.html"] if step == 1 else [])
        assert found == {
            "note": "DEV, for tuning, not a result", "schema": "p11f-lock-v1", "marker": "owner", "step": step,
            "sha256": {
                "seal": hashlib.sha256(cfg.seal_path.read_bytes()).hexdigest(),
                **{n: hashlib.sha256((cfg.local_dir / n).read_bytes()).hexdigest() for n in names},
            },
        }
        assert not [word for word in private_words(cfg, key) | codes if word in text]


def test_lock_refuses_an_existing_public_lock_file(cfg, tmp_path):
    make(cfg)
    path = cfg.lock_dir / "2026-12-31_p11f_marking_lock_owner_step1.json"
    write_json(path, {})
    before = snapshot(tmp_path / "marking")
    with pytest.raises(bm.MarkingError, match="already locked"):
        lock(cfg, tmp_path, "owner", 1, full_marks(cfg, "owner", 1))
    assert path.read_bytes() == b"{}" and snapshot(tmp_path / "marking") == before


ORDER = ["owner_step1_locked.json", "2026-12-31_p11f_marking_lock_owner_step1.json", "key_step2_owner.json",
         "owner_step2.html"]


@pytest.mark.parametrize("fail_at", range(4))
def test_order_of_writing_and_the_error_of_a_failed_write(cfg, tmp_path, monkeypatch, fail_at):
    make(cfg)
    doc = full_marks(cfg, "owner", 1)
    real, tried = bm.write_new, []

    def fake(path, data, *, overwrite=False):
        tried.append(path.name)
        if len(tried) == fail_at + 1:
            raise OSError("disk full")
        return real(path, data, overwrite=overwrite)

    monkeypatch.setattr(bm, "write_new", fake)
    with pytest.raises(bm.MarkingError) as err:
        lock(cfg, tmp_path, "owner", 1, doc)
    assert tried == ORDER[:fail_at + 1]
    done = ", ".join(ORDER[:fail_at]) or "nothing"
    assert str(err.value) == (
        f"writing stopped at {ORDER[fail_at]} (OSError), which may be incomplete; already written: {done}")


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize("name", [
    "owner_step1_locked.json", "key_step2_owner.json", "owner_step2.html", "seal.json",
    "2026-12-31_p11f_marking_lock_owner_step1.json",
])
def test_changed_or_missing_files_are_refused_by_lock_step_2_and_score(cfg, tmp_path, name, missing):
    make(cfg)
    lock(cfg, tmp_path, "owner", 1, full_marks(cfg, "owner", 1))
    marks2 = full_marks(cfg, "owner", 2)
    path = next(p for p in (cfg.local_dir / name, cfg.lock_dir / name) if p.is_file())
    good = path.read_bytes()

    def spoil():
        if missing:
            path.unlink()
        elif "_lock_" in name:
            path.write_bytes(good.replace(b'"seal": "', b'"seal": "0'))
        else:
            path.write_bytes(good + b"\n")

    message = "missing" if missing else "does not have the hash of the lock file"
    spoil()
    with pytest.raises(bm.MarkingError, match=message):
        lock(cfg, tmp_path, "owner", 2, marks2)
    assert not (cfg.local_dir / "owner_step2_locked.json").exists()
    path.write_bytes(good)
    lock(cfg, tmp_path, "owner", 2, marks2)
    assert bm.score_command(False, "none", cfg, quiet) == 0
    spoil()
    lines: list[str] = []
    with pytest.raises(bm.MarkingError, match=message):
        bm.score_command(True, "none", cfg, lines.append)
    assert lines == [] and not cfg.result_path.exists()


def test_files_of_the_other_marker_and_of_step_2_are_checked_too(cfg, tmp_path):
    make(cfg)
    lock_both(cfg, tmp_path, "second")
    lock(cfg, tmp_path, "owner", 1, full_marks(cfg, "owner", 1))
    marks2 = full_marks(cfg, "owner", 2)
    path = cfg.local_dir / "second_step1_locked.json"
    good = path.read_bytes()
    path.write_bytes(good + b"\n")
    with pytest.raises(bm.MarkingError, match="second_step1_locked.json does not have the hash"):
        lock(cfg, tmp_path, "owner", 2, marks2)
    path.write_bytes(good)
    lock(cfg, tmp_path, "owner", 2, marks2)
    for name in ("owner_step2_locked.json", "second_step2_locked.json", "key_step2_second.json", "second_step2.html"):
        path = cfg.local_dir / name
        good = path.read_bytes()
        path.write_bytes(good + b"\n")
        with pytest.raises(bm.MarkingError, match=f"{name} does not have the hash"):
            bm.score_command(False, "both", cfg, quiet)
        path.write_bytes(good)
    assert bm.score_command(False, "both", cfg, quiet) == 0


def test_second_option_must_fit_the_locks(cfg, tmp_path, monkeypatch):
    make(cfg)
    lock_both(cfg, tmp_path, "owner")

    def fits() -> list[str]:
        good = []
        for option in ("none", "step1", "both"):
            lines: list[str] = []
            try:
                bm.score_command(False, option, cfg, lines.append)
            except bm.MarkingError as exc:
                assert str(exc).startswith(f"--second {option} does not fit") and lines == []
            else:
                assert json.loads(lines[0])["second_option"] == option
                good.append(option)
        return good

    assert fits() == ["none"]
    lock(cfg, tmp_path, "second", 1, full_marks(cfg, "second", 1))
    assert fits() == ["step1"]
    lock(cfg, tmp_path, "second", 2, full_marks(cfg, "second", 2))
    assert fits() == ["both"]
    with pytest.raises(bm.MarkingError, match="unknown value"):
        bm.score_command(False, "maybe", cfg, quiet)

    def not_yet(*_args):
        raise AssertionError("read before the check of --second")

    monkeypatch.setattr(bm, "check_key_hash", not_yet)
    with pytest.raises(bm.MarkingError, match="--second none does not fit"):
        bm.score_command(False, "none", cfg, quiet)


@pytest.mark.parametrize("folder", ["local", "public"])
def test_half_a_lock_of_the_second_marker_counts_as_a_lock(cfg, folder):
    path = bm.locked_path(cfg, "second", 1) if folder == "local" else bm.lock_file_path(cfg, "second", 1)
    write_json(path, {})
    with pytest.raises(bm.MarkingError, match="--second none does not fit"):
        bm.score_command(False, "none", cfg, quiet)
    with pytest.raises(bm.MarkingError, match="missing public lock file" if folder == "local" else "wrong form"):
        bm.check_locks(cfg)


def test_score_needs_the_option_second(capsys):
    with pytest.raises(SystemExit):
        bm.main(["score"])
    assert "--second" in capsys.readouterr().err


def test_each_no_and_each_reason_is_a_kind():
    def kinds(outcome, reasons, first, second):
        return bm.mistake_kinds(outcome, reasons, {"answer": first, "quotes": second})

    assert kinds("right", [], "no", "no") == [("too_soft", "answer"), ("too_soft", "quotes")]
    assert kinds("right", [], "unsure", "no") == [("too_soft", "quotes")]
    assert kinds("wrong", ["VERDICT", "NUMBER"], "yes", "yes") == [("too_strict", "NUMBER"), ("too_strict", "VERDICT")]
    assert kinds("right", [], "yes", "yes") == kinds("wrong", ["NUMBER"], "no", "yes") == []
