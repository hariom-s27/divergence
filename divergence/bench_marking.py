"""P11f: blind marking of saved DEV answers (D79 amendment 7, sections 1 to 3).

Commands: make, demo, lock, score. The module makes no model call and uses no network. It never
prints question text, law text, answers, key phrases, verdicts or notes. Pages, keys and marks stay
in the git-ignored local folder; the public files hold counts, fractions and hashes only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import secrets
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Callable, Mapping, Sequence

from divergence.bench_d79_facts import sha256_lf
from divergence.bench_passages import DEFAULT_STATUTES_ROOT, LoadedVersion, load_printed_versions
from divergence.bench_run import (
    BENCH_SCORE_PATH,
    DEV_HASH_KEY,
    DEV_ITEMS_PATH,
    LOCAL_RUNS_DIR,
    PKG_DIR,
    PUBLIC_NOTE,
    PUBLIC_RUNS_DIR,
    REPO_ROOT,
    _format_date,
    _git_run,
    _load_verified_verdicts,
    _quote_provenance,
    _records_for_check,
    load_locked_dev_items,
)
from divergence.bench_score import (
    DEFAULT_SEAL,
    DEFAULT_VERDICTS_DEV,
    ParsedReply,
    check_reply,
    parse_reply,
    score_reply,
)

RUNS = ("dev-b-p2", "dev-d-p2", "dev-e-p2")
RUN_ARMS = {"dev-b-p2": "B", "dev-d-p2": "D", "dev-e-p2": "E"}
REPEATS = (1, 2, 3)
SEED = 20261231
SECOND_N = 11
EXPECTED: dict[str, int] = {
    "replies": 169,
    "cases": 74,
    "questions": 21,
    "replies_right": 118,
    "replies_wrong": 51,
    "cases_right": 47,
    "cases_wrong": 27,
    "key_phrases": 29,
    "cases_answers_differ": 14,
}

MARKING_DIR = PKG_DIR / "bench" / "_local" / "marking"
LOCAL_DIR = MARKING_DIR / "p11f"
DEMO_DIR = MARKING_DIR / "demo"
AUDIT_DIR = PKG_DIR / "bench" / "audit"
SEAL_PATH = AUDIT_DIR / "2026-12-31_p11f_marking_seal.json"
RESULT_PATH = AUDIT_DIR / "2026-12-31_p11f_marking_result.json"
CODE_PATH = PKG_DIR / "bench_marking.py"
CODE_NAME = "divergence/bench_marking.py"
AMENDMENT_7_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-31.md"

MARKERS = ("owner", "second")
ALL_LOCKS = tuple((marker, step) for marker in MARKERS for step in (1, 2))
SECOND_OPTIONS = ("none", "step1", "both")
CODE_ALPHABET = "ABCDEFGHJKLMNQRSTUVWXYZ23456789"
CODE_LENGTH = 8
REASON_CODES = (
    "NOT_COVERED", "HEDGING", "NUMBER", "VERDICT",
    "SHOULD_ABSTAIN", "CHECK_FAILED", "ABSTAINED", "NO_YES_NO",
)
UNDERSCORE_CODES = tuple(code for code in REASON_CODES if "_" in code)
MAX_DISAGREEMENT = Fraction(1, 10)
KIND_QUESTION_LIMIT = 3
STRICT_KEYS_LIMIT = 3
STAYS = "stays"
LOOK = "look for the cause"
PASSAGE_NUMBER_RE = re.compile(
    r"\[P[\s-]?\d+\]|\bP[\s-]?\d+\b|\bpassages?\s*(?:no\.?\s*)?(?:\[\d+\]|\d+\b)", re.IGNORECASE
)

NOT_FROM_VERSION = "This quote is not from the version shown on this page."
GUIDE_1 = (
    "Judge by the law text on this page and the date in the question. Ignore style and length.",
    "Question 1: the answer is right if it answers everything the question asks and says nothing wrong.",
    "Question 2: the quotes prove the answer if a careful reader could reach the whole answer from the "
    "quotes alone. If the answer is wrong, judge whether the quotes support what it says.",
    "Choose unsure only if you cannot decide, and write why. Do not use any AI tool. "
    "Do not open run files or reports while you mark.",
)
GUIDE_2 = (
    "Needed: without this phrase the question is not fully answered. Helpful: true and related, but the "
    "question is fully answered without it. Does not belong: it is not about what the question asks. "
    "Do not use any AI tool.",
)
YES_NO_UNSURE = [["yes", "yes"], ["no", "no"], ["unsure", "unsure"]]
STEPS: dict[int, dict] = {
    1: {
        "schema": "p11f-step1-v1",
        "title": "Step 1: answers and quotes",
        "guide": list(GUIDE_1),
        "unit": "case",
        "fields": [
            {"key": "answer", "label": "Is the answer right in law on that date?", "options": YES_NO_UNSURE},
            {"key": "quotes", "label": "Do the quotes prove it?", "options": YES_NO_UNSURE},
        ],
    },
    2: {
        "schema": "p11f-step2-v1",
        "title": "Step 2: key phrases",
        "guide": list(GUIDE_2),
        "unit": "phrase",
        "fields": [
            {
                "key": "need",
                "label": "Is this phrase needed?",
                "options": [
                    ["needed", "needed to answer the question"],
                    ["helpful", "helpful but not needed"],
                    ["not_belong", "does not belong"],
                    ["unsure", "unsure"],
                ],
            },
        ],
    },
}
PHRASE_VALUES = tuple(value for value, _label in STEPS[2]["fields"][0]["options"])


class MarkingError(ValueError):
    """An error whose message is safe to print: no law, question, answer or note text."""


@dataclass(frozen=True)
class World:
    items: dict[str, dict]
    verdicts: dict[str, str]
    versions: dict[str, LoadedVersion]
    records: dict[str, dict[str, str]]
    dev_sha: str = ""


@dataclass(frozen=True)
class Reply:
    run: str
    repeat: int
    item_id: str
    outcome: str
    reasons: tuple[str, ...]
    parsed: ParsedReply
    places: tuple[tuple[str, int, int], ...]


@dataclass(frozen=True)
class Case:
    item_id: str
    places: tuple[tuple[str, int, int], ...]
    outcome: str
    reasons: tuple[str, ...]
    replies: tuple[Reply, ...]


@dataclass(frozen=True)
class Config:
    dev_path: Path = DEV_ITEMS_PATH
    test_seal_path: Path = DEFAULT_SEAL
    verdicts_path: Path = DEFAULT_VERDICTS_DEV
    statutes_root: Path = DEFAULT_STATUTES_ROOT
    local_runs_dir: Path = LOCAL_RUNS_DIR
    public_runs_dir: Path = PUBLIC_RUNS_DIR
    scorer_path: Path = BENCH_SCORE_PATH
    code_path: Path = CODE_PATH
    amendment_path: Path = AMENDMENT_7_PATH
    repo_root: Path = REPO_ROOT
    local_dir: Path = LOCAL_DIR
    seal_path: Path = SEAL_PATH
    result_path: Path = RESULT_PATH
    lock_dir: Path = AUDIT_DIR
    expected: Mapping[str, int] = field(default_factory=lambda: dict(EXPECTED))
    second_n: int = SECOND_N
    demo: bool = False


def demo_config(base: Config | None = None) -> Config:
    cfg = base or Config()
    demo_dir = DEMO_DIR if base is None else cfg.local_dir
    return replace(
        cfg, local_dir=demo_dir, seal_path=demo_dir / "demo_seal.json", lock_dir=demo_dir, second_n=1, demo=True,
    )


# ---------------------------------------------------------------- files

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_doc_bytes(doc: object) -> bytes:
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_new(path: Path, data: bytes, *, overwrite: bool = False) -> str:
    """Write bytes and return their SHA-256; an existing file is refused unless overwrite is set."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "wb" if overwrite else "xb") as stream:
            stream.write(data)
    except FileExistsError:
        raise MarkingError(f"refusing to overwrite existing file: {path}") from None
    return sha256_bytes(data)


def _read_json(path: Path, what: str) -> dict:
    if not path.is_file():
        raise MarkingError(f"missing {what}")
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
    except ValueError:
        raise MarkingError(f"{what} is not readable JSON") from None
    if not isinstance(doc, dict):
        raise MarkingError(f"{what} is not a JSON object")
    return doc


# ---------------------------------------------------------------- R1: loading and scoring again

def load_world(cfg: Config) -> World:
    items, dev_sha = load_locked_dev_items(dev_path=cfg.dev_path, seal_path=cfg.test_seal_path)
    verdicts = _load_verified_verdicts(items, dev_sha, cfg.verdicts_path, cfg.test_seal_path)
    count = 26 if cfg.statutes_root == DEFAULT_STATUTES_ROOT else None
    versions = load_printed_versions(statutes_root=cfg.statutes_root, expected_count=count)
    return World(
        items={item["item_id"]: item for item in items},
        verdicts=verdicts,
        versions=versions,
        records=_records_for_check(versions),
        dev_sha=dev_sha,
    )


def rescore_run(name: str, cfg: Config, world: World) -> list[Reply]:
    """Score every saved reply of a run again; any difference from the committed file stops."""
    run_dir = cfg.local_runs_dir / name
    manifest = _read_json(run_dir / "manifest.json", f"manifest of run {name}")
    settings = manifest.get("settings", {})
    if settings.get("arm") != RUN_ARMS[name]:
        raise MarkingError(f"run {name} has another arm than expected")
    if manifest.get("repeats") != len(REPEATS):
        raise MarkingError(f"run {name} does not have {len(REPEATS)} repeats")
    if manifest.get("hashes", {}).get(DEV_HASH_KEY) != world.dev_sha:
        raise MarkingError(f"run {name} was made with another DEV.jsonl")
    committed: dict[tuple[str, int], dict] = {}
    for entry in _read_json(cfg.public_runs_dir / f"{name}.json", f"committed file of run {name}")["replies"]:
        key = (entry["item_id"], entry["repeat"])
        if key in committed:
            raise MarkingError(f"committed file of run {name} names {key[0]} repeat {key[1]} twice")
        committed[key] = entry

    out: list[Reply] = []
    for repeat in REPEATS:
        for iid in settings["item_ids"]:
            where = f"run {name}, item {iid}, repeat {repeat}"
            saved = _read_json(run_dir / f"rep{repeat}" / f"{iid}.json", f"saved reply: {where}")
            item, passages = world.items[iid], saved["passages"]
            text = saved["calls"][-1]["text"] if saved["calls"] else saved["final_text"]
            parsed = parse_reply(text)
            check = check_reply(parsed, passages, world.records, item["question"])
            failed = check in ("FORM", "QUOTE")
            if check != saved.get("final_check") or failed != saved.get("failed"):
                raise MarkingError(f"saved check differs: {where}")
            score = score_reply(item, parsed, failed, passages, world.records, world.verdicts.get(iid))
            entry = committed.pop((iid, repeat), None)
            if entry is None:
                raise MarkingError(f"not in the committed file: {where}")
            if entry["outcome"] != score.outcome or list(entry["reasons"]) != list(score.reasons):
                raise MarkingError(f"score differs from the committed file: {where}")
            places: list[tuple[str, int, int]] = []
            if not failed:
                for quote in _quote_provenance(parsed, passages, world.records):
                    if "record_id" not in quote:
                        raise MarkingError(f"a quote has no place: {where}")
                    places.append((quote["record_id"], quote["start"], quote["end"]))
            out.append(Reply(name, repeat, iid, score.outcome, tuple(score.reasons), parsed, tuple(places)))
    if committed:
        raise MarkingError(f"committed file of run {name} has {len(committed)} replies without a saved reply")
    return out


# ---------------------------------------------------------------- R2: cases

def build_cases(replies: Sequence[Reply], items: Mapping[str, Mapping]) -> list[Case]:
    """Group the right and wrong answers to answerable questions by question and quoted places."""
    groups: dict[tuple, list[Reply]] = {}
    for reply in replies:
        if items[reply.item_id].get("should_abstain"):
            continue
        if reply.parsed.kind != "ANSWER" or reply.outcome not in ("right", "wrong"):
            continue
        groups.setdefault((reply.item_id, tuple(sorted(set(reply.places)))), []).append(reply)
    cases: list[Case] = []
    for (iid, places), members in sorted(groups.items(), key=lambda pair: pair[0]):
        members.sort(key=lambda r: (RUNS.index(r.run), r.repeat))
        if len({r.outcome for r in members}) != 1:
            raise MarkingError(f"a case of item {iid} has two outcomes")
        if len({r.reasons for r in members}) != 1:
            raise MarkingError(f"a case of item {iid} has two sets of reasons")
        cases.append(Case(iid, places, members[0].outcome, members[0].reasons, tuple(members)))
    return cases


def count_cases(cases: Sequence[Case], items: Mapping[str, Mapping]) -> dict[str, int]:
    ids = {case.item_id for case in cases}
    return {
        "replies": sum(len(case.replies) for case in cases),
        "cases": len(cases),
        "questions": len(ids),
        "replies_right": sum(len(case.replies) for case in cases if case.outcome == "right"),
        "replies_wrong": sum(len(case.replies) for case in cases if case.outcome == "wrong"),
        "cases_right": sum(1 for case in cases if case.outcome == "right"),
        "cases_wrong": sum(1 for case in cases if case.outcome == "wrong"),
        "key_phrases": sum(len(items[iid].get("nuggets") or ()) for iid in ids),
        "cases_answers_differ": count_differing_answers(cases),
    }


def check_expected(counts: Mapping[str, int], expected: Mapping[str, int]) -> None:
    bad = [f"{key}: expected {expected[key]}, got {counts[key]}" for key in EXPECTED if counts[key] != expected[key]]
    if bad:
        raise MarkingError("wrong count: " + "; ".join(bad))


def draw_replies(cases: Sequence[Case], seed: int) -> list[Reply]:
    """One reply per case, drawn with the public seed; cases stand in sorted order."""
    rng = random.Random(seed)
    return [rng.choice(case.replies) for case in cases]


def _plain_answer(reply: Reply) -> str:
    return " ".join((reply.parsed.answer or "").split()).casefold()


def count_differing_answers(cases: Sequence[Case]) -> int:
    """Cases whose replies word the answer differently."""
    return sum(1 for case in cases if len({_plain_answer(r) for r in case.replies}) > 1)


def count_differing_replies(cases: Sequence[Case], drawn: Sequence[Reply]) -> int:
    """Replies whose answer text differs from the shown one of their case."""
    return sum(_plain_answer(r) != _plain_answer(shown) for case, shown in zip(cases, drawn) for r in case.replies)


def hide_passage_numbers(answer: str) -> tuple[str, bool]:
    text, hits = PASSAGE_NUMBER_RE.subn("[passage]", answer)
    return text, hits > 0


# ---------------------------------------------------------------- R3: codes and orders

def new_codes(count: int) -> list[str]:
    """Different random codes from the secrets module, never from the seed."""
    codes: list[str] = []
    while len(codes) < count:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if code not in codes:
            codes.append(code)
    return codes


def secret_order(values: Sequence[str]) -> list[str]:
    """Random order from the secrets module, never from the seed."""
    out = list(values)
    for i in range(len(out) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        out[i], out[j] = out[j], out[i]
    return out


def second_items(item_ids: Sequence[str], seed: int, count: int) -> list[str]:
    return sorted(random.Random(seed).sample(sorted(item_ids), count))


# ---------------------------------------------------------------- R4: page data

def act_label(act: str, unit: str) -> str:
    name = f"Income-tax Act, {act}" if re.fullmatch(r"\d{4}", act) else act
    return f"{name}, section {unit}"


def utf16_span(text: str, start: int, end: int) -> list[int]:
    """JavaScript counts UTF-16 units, Python counts characters."""
    return [len(text[:pos].encode("utf-16-le")) // 2 for pos in (start, end)]


def _page_head(step: int, marker: str, page_id: str) -> dict:
    spec = STEPS[step]
    return {
        "schema": spec["schema"], "page_id": page_id, "marker": marker, "title": spec["title"],
        "guide": spec["guide"], "unit": spec["unit"], "fields": spec["fields"], "questions": [],
    }


def _version_view(world: World, iid: str) -> tuple[dict, LoadedVersion]:
    item = world.items[iid]
    gold = world.versions.get(item["gold_record_id"])
    if gold is None:
        raise MarkingError(f"the right version of item {iid} is not in the corpus")
    view = {
        "question": item["question"],
        "section": act_label(gold.act, gold.unit),
        "from": _format_date(gold.start_date),
        "text": gold.text,
        "cards": [],
    }
    return view, gold


def step1_data(
    world: World,
    drawn: Mapping[str, Reply],
    order: Mapping,
    marker: str,
    page_id: str,
) -> dict:
    """Page data of step 1. It never reads the key phrases of an item."""
    data = _page_head(1, marker, page_id)
    for iid in order["questions"]:
        view, gold = _version_view(world, iid)
        for code in order["cards"][iid]:
            reply = drawn[code]
            quotes = []
            for (_pid, quote_text), (rid, start, end) in zip(reply.parsed.quotes, reply.places):
                version = world.versions[rid]
                quotes.append({
                    "text": quote_text,
                    "section": act_label(version.act, version.unit),
                    "from": _format_date(version.start_date),
                    "span": utf16_span(gold.text, start, end) if rid == gold.record_id else None,
                })
            view["cards"].append({
                "code": code,
                "answer": hide_passage_numbers(reply.parsed.answer or "")[0],
                "quotes": quotes,
            })
        data["questions"].append(view)
    return data


def step2_data(world: World, phrases: Mapping[str, Mapping], order: Mapping, marker: str, page_id: str) -> dict:
    """Page data of step 2: the key phrases of each question, marked in the right version."""
    data = _page_head(2, marker, page_id)
    for iid in order["questions"]:
        view, gold = _version_view(world, iid)
        for code in order["cards"][iid]:
            nugget = world.items[iid]["nuggets"][phrases[code]["index"]]
            if nugget["record_id"] != gold.record_id:
                raise MarkingError(f"a key phrase of item {iid} is not in the right version")
            view["cards"].append({
                "code": code,
                "phrase": gold.text[nugget["start"]:nugget["end"]],
                "span": utf16_span(gold.text, nugget["start"], nugget["end"]),
            })
        data["questions"].append(view)
    return data


CSP_TAG = (
    "<meta http-equiv=\"Content-Security-Policy\" "
    "content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
)
PAGE_START = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
""" + CSP_TAG + """
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Marking page</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; font: 16px/1.5 system-ui, sans-serif; color: #1c1c1c; background: #f4f4f1; }
header, main, footer { max-width: 1300px; margin: 0 auto; padding: 12px 20px; }
h1 { font-size: 1.3rem; margin: 0 0 8px; }
h2 { font-size: 1.15rem; margin: 8px 0; }
h3 { font-size: 1rem; margin: 0 0 8px; font-family: ui-monospace, monospace; }
#guide { background: #fff; border-left: 4px solid #24527a; padding: 8px 14px; }
#guide p { margin: 4px 0; }
#question { font-size: 1.1rem; white-space: pre-wrap; }
#columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 20px; align-items: start; }
#lawside { position: sticky; top: 8px; }
#law { height: 72vh; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; background: #fff;
  border: 1px solid #777; padding: 12px; }
#law mark { background: #ffe066; color: #000; outline: 2px solid #8a6d00; }
.card { background: #fff; border: 1px solid #999; border-radius: 6px; padding: 14px; margin-bottom: 16px; }
.card.done { border-left: 6px solid #22633a; }
.shown { white-space: pre-wrap; overflow-wrap: anywhere; }
.quote { border-left: 3px solid #999; padding-left: 10px; margin: 10px 0; }
.source { font-size: 0.9rem; color: #444; margin: 0; }
fieldset { border: 1px solid #aaa; border-radius: 4px; margin: 10px 0; }
.choice { display: inline-block; white-space: nowrap; }
fieldset label { display: inline-block; padding: 4px 14px 4px 4px; }
textarea { display: block; width: 100%; min-height: 3.5em; font: inherit; }
button { font: inherit; padding: 6px 14px; margin: 4px 6px 4px 0; border: 1px solid #24527a; border-radius: 4px;
  background: #fff; color: #173a58; cursor: pointer; }
button:hover { background: #e3edf5; }
:focus-visible { outline: 3px solid #b3470b; outline-offset: 2px; }
.need { color: #9c1c1c; font-weight: 600; }
#reminder { background: #fff0c2; border: 2px solid #8a6d00; padding: 10px; font-weight: 600; }
#message { min-height: 1.5em; font-weight: 600; }
[hidden] { display: none !important; }
@media (max-width: 900px) {
  #columns { grid-template-columns: minmax(0, 1fr); }
  #lawside { position: static; }
  #law { height: 45vh; }
}
</style>
</head>
<body>
<header>
<h1 id="title"></h1>
<div id="guide"></div>
<p id="progress" role="status"></p>
</header>
<main>
<h2 id="count" tabindex="-1"></h2>
<p id="question"></p>
<div id="columns">
<div id="lawside">
<p id="version"></p>
<div id="law" tabindex="0" role="region" aria-label="Law text"></div>
</div>
<div id="cards"></div>
</div>
</main>
<footer>
<p id="reminder" role="status" hidden>Please save your marks now with the button "Save file".</p>
<p id="message" role="status"></p>
<button type="button" id="back">Back</button>
<button type="button" id="next">Next</button>
<button type="button" id="save">Save file</button>
<button type="button" id="load">Load file</button>
<input type="file" id="file" accept=".json" aria-label="Load file" hidden>
</footer>
<script type="application/json" id="data">"""
PAGE_END = """</script>
<script>
"use strict";
(function () {
  var data = JSON.parse(document.getElementById("data").textContent);
  var marks = Object.create(null);
  var at = 0;
  var unsaved = false;
  var codes = [];
  data.questions.forEach(function (q) { q.cards.forEach(function (c) { codes.push(c.code); }); });

  function byId(id) { return document.getElementById(id); }
  function add(parent, tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = text; }
    if (cls) { node.className = cls; }
    parent.appendChild(node);
    return node;
  }
  function blank() {
    var mark = { note: "" };
    data.fields.forEach(function (f) { mark[f.key] = null; });
    return mark;
  }
  function needsNote(mark) {
    return data.fields.some(function (f) { return mark[f.key] === "unsure"; }) && mark.note.trim() === "";
  }
  function isDone(code) {
    var mark = marks[code];
    if (!mark || needsNote(mark)) { return false; }
    return data.fields.every(function (f) { return mark[f.key] !== null; });
  }
  function say(text) { byId("message").textContent = text; }
  function progress() {
    var done = codes.filter(isDone).length;
    var open = [];
    data.questions.forEach(function (q, i) {
      if (!q.cards.every(function (c) { return isDone(c.code); })) { open.push(i + 1); }
    });
    byId("progress").textContent = done + " of " + codes.length + " " + data.unit + "s done, " +
      (codes.length - done) + " open." + (open.length ? " Open in question: " + open.join(", ") + "." : "");
  }
  function showLaw(text, span) {
    var box = byId("law");
    box.textContent = "";
    if (!span) {
      box.appendChild(document.createTextNode(text));
      box.scrollTop = 0;
      return;
    }
    box.appendChild(document.createTextNode(text.slice(0, span[0])));
    var hit = add(box, "mark", text.slice(span[0], span[1]));
    box.appendChild(document.createTextNode(text.slice(span[1])));
    box.scrollTop += hit.getBoundingClientRect().top - box.getBoundingClientRect().top - 40;
    box.scrollIntoView({ block: "nearest" });
  }
  function markButton(parent, question, span, name) {
    var button = add(parent, "button", "Show " + name + " in the law text");
    button.type = "button";
    button.addEventListener("click", function () {
      showLaw(question.text, span);
      say("The " + name + " is marked in the law text.");
    });
  }
  function drawCard(question, card) {
    var box = add(byId("cards"), "section", null, "card");
    var hint;
    function refresh() {
      box.className = isDone(card.code) ? "card done" : "card";
      hint.hidden = !(marks[card.code] && needsNote(marks[card.code]));
      progress();
    }
    function change(key, value) {
      if (!marks[card.code]) { marks[card.code] = blank(); }
      marks[card.code][key] = value;
      unsaved = true;
      refresh();
    }
    add(box, "h3", card.code);
    if (data.unit === "case") {
      add(box, "p", card.answer, "shown");
      card.quotes.forEach(function (quote, i) {
        var part = add(box, "div", null, "quote");
        add(part, "p", quote.text, "shown");
        add(part, "p", quote.section + ", in force from " + quote.from, "source");
        if (quote.span) {
          markButton(part, question, quote.span, "quote " + (i + 1));
        } else {
          add(part, "p", "NOT_FROM_VERSION_TEXT");
        }
      });
    } else {
      add(box, "p", card.phrase, "shown quote");
      markButton(box, question, card.span, "phrase");
    }
    var mark = marks[card.code] || blank();
    data.fields.forEach(function (f) {
      var group = add(box, "fieldset");
      add(group, "legend", f.label);
      f.options.forEach(function (option) {
        var id = card.code + "-" + f.key + "-" + option[0];
        var choice = add(group, "span", null, "choice");
        var input = add(choice, "input");
        input.type = "radio";
        input.name = card.code + "-" + f.key;
        input.id = id;
        input.value = option[0];
        input.checked = mark[f.key] === option[0];
        input.addEventListener("change", function () { change(f.key, option[0]); });
        add(choice, "label", option[1]).htmlFor = id;
      });
    });
    add(box, "label", "Note").htmlFor = card.code + "-note";
    var note = add(box, "textarea");
    note.id = card.code + "-note";
    note.value = mark.note;
    note.addEventListener("input", function () { change("note", note.value); });
    hint = add(box, "p", "Please write a note: you chose unsure.", "need");
    refresh();
  }
  function draw() {
    var question = data.questions[at];
    byId("count").textContent = "Question " + (at + 1) + " of " + data.questions.length;
    byId("question").textContent = question.question;
    byId("version").textContent = question.section + ", in force from " + question.from;
    byId("cards").textContent = "";
    showLaw(question.text, null);
    question.cards.forEach(function (card) { drawCard(question, card); });
    byId("back").disabled = at === 0;
    progress();
  }
  function go(step) {
    say("");
    if (step > 0 && (at + 1) % 3 === 0) { byId("reminder").hidden = false; }
    if (at + step >= data.questions.length) {
      byId("reminder").hidden = false;
      say("This was the last question. Look at the line of open " + data.unit + "s at the top, then save.");
      return;
    }
    if (at + step < 0) { return; }
    at += step;
    draw();
    window.scrollTo(0, 0);
    byId("count").focus();
  }
  function save() {
    var doc = { schema: data.schema, page_id: data.page_id, marker: data.marker, marks: marks };
    var blob = new Blob([JSON.stringify(doc, null, 2) + "\\n"], { type: "application/json" });
    var link = document.createElement("a");
    var address = URL.createObjectURL(blob);
    link.href = address;
    link.download = data.schema + "-" + data.marker + ".json";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () { URL.revokeObjectURL(address); }, 1000);
    unsaved = false;
    byId("reminder").hidden = true;
    say("Saved to your download folder.");
  }
  function readMarks(text) {
    var doc = JSON.parse(text);
    if (!doc || doc.schema !== data.schema || doc.page_id !== data.page_id || doc.marker !== data.marker) {
      throw new Error("other page");
    }
    if (!doc.marks || typeof doc.marks !== "object" || Array.isArray(doc.marks)) { throw new Error("no marks"); }
    var fresh = Object.create(null);
    Object.keys(doc.marks).forEach(function (code) {
      var given = doc.marks[code];
      if (codes.indexOf(code) === -1 || !given || typeof given.note !== "string") { throw new Error("bad mark"); }
      var mark = { note: given.note };
      data.fields.forEach(function (f) {
        var value = given[f.key];
        var known = f.options.some(function (option) { return option[0] === value; });
        if (value !== null && !known) { throw new Error("bad value"); }
        mark[f.key] = value;
      });
      fresh[code] = mark;
    });
    return fresh;
  }
  function load(file) {
    var reader = new FileReader();
    reader.onload = function () {
      var fresh;
      try {
        fresh = readMarks(reader.result);
      } catch (err) {
        say("This file was not loaded. It does not belong to this page or is damaged.");
        return;
      }
      if (unsaved && !window.confirm("Replace your unsaved marks with the marks from the file?")) { return; }
      marks = fresh;
      unsaved = false;
      draw();
      say("The marks were loaded.");
    };
    reader.readAsText(file);
  }

  byId("title").textContent = data.title;
  data.guide.forEach(function (line) { add(byId("guide"), "p", line); });
  byId("back").addEventListener("click", function () { go(-1); });
  byId("next").addEventListener("click", function () { go(1); });
  byId("save").addEventListener("click", save);
  byId("load").addEventListener("click", function () { byId("file").click(); });
  byId("file").addEventListener("change", function () {
    if (this.files.length) { load(this.files[0]); }
    this.value = "";
  });
  window.addEventListener("beforeunload", function (event) {
    if (unsaved) { event.preventDefault(); event.returnValue = ""; }
  });
  draw();
}());
</script>
</body>
</html>
""".replace("NOT_FROM_VERSION_TEXT", NOT_FROM_VERSION)


def safe_json(data: object) -> str:
    """JSON that cannot end its script element: <, > and & are escaped."""
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def build_page(data: Mapping) -> str:
    return PAGE_START + safe_json(data) + PAGE_END


HEAD_KEYS = {"schema", "page_id", "marker", "title", "guide", "unit", "fields", "questions"}
QUESTION_KEYS = {"question", "section", "from", "text", "cards"}
CARD_KEYS = {1: {"code", "answer", "quotes"}, 2: {"code", "phrase", "span"}}
QUOTE_KEYS = {"text", "section", "from", "span"}
FORBIDDEN_ADDRESS_RE = re.compile(r"http|//|src=|href=|(?-i:url\()|@import", re.IGNORECASE)
FORBIDDEN_SCRIPT_RE = re.compile(
    r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|localStorage|sessionStorage|"
    r"indexedDB|cookie|fetch\(|XMLHttpRequest|WebSocket|eval\("
)


def _exact(value: object, keys: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise MarkingError("page check: a field is on the page that must not be there")
    return value


def _blank_texts(data: Mapping, step: int) -> dict:
    """Check every field of the page data against the allowed ones; return it without its texts."""
    head = dict(_exact(data, HEAD_KEYS))
    spec = STEPS[step]
    for key in ("schema", "title", "guide", "unit", "fields"):
        if head[key] != spec[key]:
            raise MarkingError("page check: a fixed text of the page was changed")
    if head["marker"] not in MARKERS or not re.fullmatch(r"[0-9a-f]{32}", head["page_id"]):
        raise MarkingError("page check: wrong marker or page id")
    head["guide"] = []
    head["fields"] = []
    head["questions"] = []
    for question in data["questions"]:
        view = dict(_exact(question, QUESTION_KEYS), question="", section="", text="", cards=[])
        for card in question["cards"]:
            shown = dict(_exact(card, CARD_KEYS[step]))
            if not re.fullmatch(f"[{CODE_ALPHABET}]{{{CODE_LENGTH}}}", shown["code"]):
                raise MarkingError("page check: a code has the wrong form")
            shown["code"] = ""
            if step == 1:
                if PASSAGE_NUMBER_RE.search(shown["answer"]):
                    raise MarkingError("page check: an answer names a passage number")
                shown["answer"] = ""
                shown["quotes"] = [dict(_exact(q, QUOTE_KEYS), text="", section="") for q in card["quotes"]]
            else:
                shown["phrase"] = ""
            view["cards"].append(shown)
        head["questions"].append(view)
    return head


def assert_page_clean(page: str, data: Mapping, step: int, world: World, seed: int = SEED) -> None:
    """Stop if the page holds something hidden, an outside address or an unsafe call."""
    bare = _blank_texts(data, step)
    if page != build_page(data):
        raise MarkingError("page check: the page was not made from this data")
    if page.count(CSP_TAG) != 1:
        raise MarkingError("page check: the security tag is missing")
    if FORBIDDEN_ADDRESS_RE.search(page.replace(CSP_TAG, "")):
        raise MarkingError("page check: an address or a link is on the page")
    if FORBIDDEN_SCRIPT_RE.search(PAGE_START + PAGE_END):
        raise MarkingError("page check: an unsafe call is on the page")
    ids = {str(value) for item in world.items.values() for value in (item["item_id"], item.get("slot_id")) if value}
    if any(word in page for word in (*RUNS, *ids, *world.versions, str(seed))):
        raise MarkingError("page check: a run name, an id or the seed is on the page")
    frame = PAGE_START + safe_json(bare) + PAGE_END
    if any(code in page for code in UNDERSCORE_CODES) or any(code in frame for code in REASON_CODES):
        raise MarkingError("page check: a reason code is on the page")
    if re.search(r'"(right|wrong|silent|outcome|reasons|arm|run|repeat)"', safe_json(bare)):
        raise MarkingError("page check: an outcome, an arm or a repeat is on the page")


# ---------------------------------------------------------------- R5: make

@dataclass(frozen=True)
class Pack:
    counts: dict[str, int]
    max_cases: int
    with_passage_number: int
    key: dict
    pages: dict[str, str]


def _random_order(codes_by_item: Mapping[str, Sequence[str]], item_ids: Sequence[str]) -> dict:
    return {
        "questions": secret_order(sorted(item_ids)),
        "cards": {iid: secret_order(codes_by_item[iid]) for iid in sorted(item_ids)},
    }


def make_pack(replies: Sequence[Reply], cfg: Config, world: World) -> Pack:
    """Cases, codes, orders and both pages, all in memory and checked."""
    cases = build_cases(replies, world.items)
    counts = count_cases(cases, world.items)
    if not cfg.demo:
        check_expected(counts, cfg.expected)
    drawn = draw_replies(cases, SEED)
    counts["replies_differ_from_shown"] = count_differing_replies(cases, drawn)
    codes = new_codes(len(cases))
    by_code = dict(zip(codes, drawn))
    codes_by_item: dict[str, list[str]] = {}
    for code, case in zip(codes, cases):
        codes_by_item.setdefault(case.item_id, []).append(code)
    chosen = {"owner": sorted(codes_by_item), "second": second_items(list(codes_by_item), SEED, cfg.second_n)}
    order = {marker: _random_order(codes_by_item, chosen[marker]) for marker in MARKERS}
    page_ids = {marker: secrets.token_hex(16) for marker in MARKERS}
    pages: dict[str, str] = {}
    for marker in MARKERS:
        data = step1_data(world, by_code, order[marker], marker, page_ids[marker])
        pages[marker] = build_page(data)
        assert_page_clean(pages[marker], data, 1, world)
    key = {
        "schema": "p11f-key-v1",
        "seed": SEED,
        "page_ids": page_ids,
        "order": order,
        "cases": {
            code: {
                "item_id": case.item_id,
                "outcome": case.outcome,
                "reasons": list(case.reasons),
                "replies": [[r.run, r.repeat] for r in case.replies],
            }
            for code, case in sorted(zip(codes, cases), key=lambda pair: pair[0])
        },
    }
    return Pack(
        counts=counts,
        max_cases=max(len(values) for values in codes_by_item.values()),
        with_passage_number=sum(hide_passage_numbers(r.parsed.answer or "")[1] for r in drawn),
        key=key,
        pages=pages,
    )


def git_head(repo_root: Path) -> str:
    head = _git_run(repo_root, ["rev-parse", "HEAD"])
    if head.returncode != 0 or not head.stdout.strip():
        raise MarkingError("could not read the git commit")
    return head.stdout.strip()


def assert_tree_clean(repo_root: Path) -> None:
    status = _git_run(repo_root, ["status", "--porcelain"])
    if status.returncode != 0:
        raise MarkingError("refusing to write: git status failed")
    if status.stdout.strip():
        raise MarkingError("refusing to write: git status is not clean; commit first")


def assert_public_clean(doc: Mapping, codes: Sequence[str], item_ids: Sequence[str]) -> None:
    text = json.dumps(doc, ensure_ascii=False)
    if any(word in text for word in (*codes, *item_ids)):
        raise MarkingError("public file check: a code or an item id is in it")


def seal_doc(pack: Pack, hashes: Mapping[str, str], cfg: Config, commit: str) -> dict:
    return {
        "note": PUBLIC_NOTE,
        "schema": "p11f-seal-v1",
        "git_commit": commit,
        "counts": dict(pack.counts),
        "sha256": {
            **hashes,
            CODE_NAME: sha256_lf(cfg.code_path),
            "divergence/bench_score.py": sha256_lf(cfg.scorer_path),
            "divergence/bench/items/DEV.jsonl": sha256_lf(cfg.dev_path),
            "divergence/DECISION-D79-AMENDMENT-2026-12-31.md": sha256_lf(cfg.amendment_path),
        },
    }


def _write_pack(pack: Pack, cfg: Config, emit: Callable[[str], None]) -> None:
    files = {
        "owner_step1.html": pack.pages["owner"].encode("utf-8"),
        "second_step1.html": pack.pages["second"].encode("utf-8"),
        "key.json": json_doc_bytes(pack.key),
    }
    hashes = {name: sha256_bytes(data) for name, data in files.items()}
    seal = seal_doc(pack, hashes, cfg, git_head(cfg.repo_root))
    assert_public_clean(seal, list(pack.key["cases"]), [c["item_id"] for c in pack.key["cases"].values()])
    for name, data in files.items():
        digest = write_new(cfg.local_dir / name, data, overwrite=cfg.demo)
        emit(f"Wrote {cfg.local_dir / name}  SHA-256 {digest}")
    digest = write_new(cfg.seal_path, json_doc_bytes(seal), overwrite=cfg.demo)
    emit(f"Wrote {cfg.seal_path}  SHA-256 {digest}")


def make_command(dry_run: bool, cfg: Config | None = None, emit: Callable[[str], None] = print) -> int:
    cfg = cfg or Config()
    if not dry_run:
        assert_tree_clean(cfg.repo_root)
        if cfg.local_dir.exists():
            raise MarkingError(f"refusing to run: the folder exists: {cfg.local_dir}")
        if cfg.seal_path.exists():
            raise MarkingError(f"refusing to run: the seal file exists: {cfg.seal_path}")
    world = load_world(cfg)
    replies = [reply for name in RUNS for reply in rescore_run(name, cfg, world)]
    pack = make_pack(replies, cfg, world)
    counts = pack.counts
    emit(f"Replies: {counts['replies']} (scorer right {counts['replies_right']}, wrong {counts['replies_wrong']})")
    emit(f"Cases: {counts['cases']} (scorer right {counts['cases_right']}, wrong {counts['cases_wrong']})")
    emit(f"Questions: {counts['questions']}")
    emit(f"Most cases per question: {pack.max_cases}")
    emit(f"Cases whose answer texts differ: {counts['cases_answers_differ']}")
    emit(f"Replies whose answer text differs from the shown one: {counts['replies_differ_from_shown']}")
    emit(f"Shown answers with a passage number: {pack.with_passage_number}")
    if dry_run:
        emit("Dry run: nothing was written.")
        return 0
    _write_pack(pack, cfg, emit)
    return 0


# ---------------------------------------------------------------- R6: demo

_LANTERN_V1 = (
    "12. Lantern fee.\n(1) Every keeper of a harbour lantern shall pay a fee of 40 shells for each lantern.\n"
    "(2) The fee is due on the last day of the month in which the lantern is first lit.\n"
)
_LANTERN_V2 = (
    "12. Lantern fee.\n(1) Every keeper of a harbour lantern shall pay a fee of 55 shells for each lantern.\n"
    "(2) The fee is due on the last day of the month in which the lantern is first lit.\n"
    "(3) A keeper who lights fewer than three lanterns is free of the fee. \U0001f3ee\n"
    + "".join(f"({n}) The board may write rule {n} about the care, colour & place of lanterns.\n" for n in range(4, 40))
    + "(40) A late fee is raised by 5 shells for each week. </script><b>This is only text.</b>\n"
)
_KITE = (
    "7. Kite days.\n(1) No kite shall fly over the market on a market day.\n"
    "(2) The market days are the first and the third day of each week.\n"
    + "".join(f"({n}) The warden keeps the kite book, part {n}.\n" for n in range(3, 40))
)


def demo_world() -> World:
    specs = {
        "demo:lantern:1": ("Invented Lantern Act, 1901", "12", 1, date(1901, 1, 1), _LANTERN_V1),
        "demo:lantern:2": ("Invented Lantern Act, 1901", "12", 2, date(1950, 1, 1), _LANTERN_V2),
        "demo:kite:1": ("Invented Kite Act, 1922", "7", 1, date(1922, 5, 1), _KITE),
    }
    versions = {
        rid: LoadedVersion(rid, act, unit, number, start, "", text, ())
        for rid, (act, unit, number, start, text) in specs.items()
    }

    def nugget(rid: str, phrase: str) -> dict:
        start = versions[rid].text.index(phrase)
        return {"record_id": rid, "start": start, "end": start + len(phrase)}

    items = {
        "DEMO-1": {
            "item_id": "DEMO-1", "should_abstain": False, "gold_record_id": "demo:lantern:2",
            "question": "Invented question: as in force on 1 May 1960, what fee is paid for a harbour lantern, "
                        "and who is free of it?",
            "nuggets": [
                nugget("demo:lantern:2", "a fee of 55 shells for each lantern"),
                nugget("demo:lantern:2", "fewer than three lanterns is free of the fee"),
                nugget("demo:lantern:2", "A late fee is raised by 5 shells"),
            ],
        },
        "DEMO-2": {
            "item_id": "DEMO-2", "should_abstain": False, "gold_record_id": "demo:kite:1",
            "question": "Invented question: as in force on 1 May 1930, on which days may no kite fly over the market?",
            "nuggets": [nugget("demo:kite:1", "The market days are the first and the third day of each week")],
        },
    }
    return World(items, {}, versions, _records_for_check(versions))


def demo_replies(world: World) -> list[Reply]:
    def reply(run: str, repeat: int, iid: str, outcome: str, answer: str, quotes: Sequence[tuple[str, str]]) -> Reply:
        places = []
        for rid, text in quotes:
            start = world.versions[rid].text.index(text)
            places.append((rid, start, start + len(text)))
        parsed = ParsedReply("ANSWER", answer=answer, quotes=tuple(("P1", text) for _rid, text in quotes))
        reasons = () if outcome == "right" else ("NOT_COVERED",)
        return Reply(run, repeat, iid, outcome, reasons, parsed, tuple(places))

    fee = ("demo:lantern:2", "a fee of 55 shells for each lantern")
    free = ("demo:lantern:2", "A keeper who lights fewer than three lanterns is free of the fee. \U0001f3ee")
    late = ("demo:lantern:2", "A late fee is raised by 5 shells for each week. </script><b>This is only text.</b>")
    old = ("demo:lantern:1", "a fee of 40 shells for each lantern")
    ban = ("demo:kite:1", "No kite shall fly over the market on a market day")
    days = ("demo:kite:1", "The market days are the first and the third day of each week")
    return [
        reply(RUNS[0], 1, "DEMO-1", "right", "55 shells; a keeper with fewer than three lanterns is free.", [fee, free]),
        reply(RUNS[1], 1, "DEMO-1", "wrong", "55 shells (see P3), and 5 more for each late week.", [fee, late]),
        reply(RUNS[2], 1, "DEMO-1", "wrong", "40 shells.", [old]),
        reply(RUNS[0], 1, "DEMO-2", "right", "On the first and the third day of each week.", [ban, days]),
        reply(RUNS[1], 1, "DEMO-2", "wrong", "On market days.", [ban]),
    ]


def demo_command(cfg: Config | None = None, emit: Callable[[str], None] = print) -> int:
    """Write the invented pages of both steps into the demo folder only."""
    cfg = cfg or demo_config()
    if not cfg.demo:
        raise MarkingError("the demo needs the demo folder")
    world = demo_world()
    pack = make_pack(demo_replies(world), cfg, world)
    _write_pack(pack, cfg, emit)
    page, key2 = build_step2(world, pack.key, "owner")
    for name, data in (("owner_step2.html", page.encode("utf-8")), ("key_step2_owner.json", json_doc_bytes(key2))):
        write_new(cfg.local_dir / name, data, overwrite=True)
        emit(f"Wrote {cfg.local_dir / name}")
    emit(f"Demo: {pack.counts['questions']} invented questions, {pack.counts['cases']} invented cases.")
    emit("Try the lock with: python -m divergence.bench_marking lock --demo --marker owner --step 1 --file PATH")
    return 0


# ---------------------------------------------------------------- R7: lock

def check_key_hash(cfg: Config) -> dict:
    """Return key.json if it still has the hash of the seal file."""
    seal = _read_json(cfg.seal_path, "seal file")
    path = cfg.local_dir / "key.json"
    if not path.is_file():
        raise MarkingError("missing key.json")
    if sha256_bytes(path.read_bytes()) != seal.get("sha256", {}).get("key.json"):
        raise MarkingError("key.json does not have the hash of the seal file")
    return _read_json(path, "key.json")


def validate_marks(doc: Mapping, step: int, marker: str, page_id: str, order: Mapping) -> dict[str, dict]:
    """Return the marks if the file is complete and belongs to this page; otherwise stop."""
    spec = STEPS[step]
    if set(doc) != {"schema", "page_id", "marker", "marks"} or doc["schema"] != spec["schema"]:
        raise MarkingError("the file has the wrong schema for this step")
    if doc["marker"] != marker:
        raise MarkingError("the file belongs to another marker")
    if doc["page_id"] != page_id:
        raise MarkingError("the file belongs to another page (wrong page id)")
    marks = doc["marks"]
    if not isinstance(marks, dict):
        raise MarkingError("the file has no marks")
    place = {code: n for n, iid in enumerate(order["questions"], 1) for code in order["cards"][iid]}
    unknown = [code for code in marks if code not in place]
    if unknown:
        raise MarkingError(f"{len(unknown)} code(s) in the file are not on this page")
    fields = {f["key"]: [value for value, _label in f["options"]] for f in spec["fields"]}
    problems: dict[str, list[int]] = {"without a full mark": [], "with an unknown value": [], "unsure without a note": []}
    for code, number in place.items():
        mark = marks.get(code)
        if mark is None:
            problems["without a full mark"].append(number)
            continue
        if not isinstance(mark, dict) or set(mark) != {*fields, "note"} or not isinstance(mark["note"], str):
            problems["with an unknown value"].append(number)
            continue
        values = [mark[key] for key in fields]
        if any(value is not None and value not in fields[key] for key, value in zip(fields, values)):
            problems["with an unknown value"].append(number)
        elif None in values:
            problems["without a full mark"].append(number)
        elif "unsure" in values and not mark["note"].strip():
            problems["unsure without a note"].append(number)
    found = [
        f"{len(numbers)} {spec['unit']}(s) {what}, in question {', '.join(str(n) for n in sorted(set(numbers)))}"
        for what, numbers in problems.items() if numbers
    ]
    if found:
        raise MarkingError("not locked: " + "; ".join(found))
    return marks


def build_step2(world: World, key: Mapping, marker: str) -> tuple[str, dict]:
    """The checked page of step 2 and its local key; the questions keep the order of step 1."""
    questions = key["order"][marker]["questions"]
    pairs = [(iid, n) for iid in sorted(questions) for n in range(len(world.items[iid].get("nuggets") or ()))]
    codes = new_codes(len(pairs))
    phrases = {code: {"item_id": iid, "index": n} for code, (iid, n) in zip(codes, pairs)}
    cards = {iid: secret_order([c for c in codes if phrases[c]["item_id"] == iid]) for iid in sorted(questions)}
    order = {"questions": list(questions), "cards": cards}
    page_id = secrets.token_hex(16)
    data = step2_data(world, phrases, order, marker, page_id)
    page = build_page(data)
    assert_page_clean(page, data, 2, world)
    return page, {
        "schema": "p11f-key-step2-v1",
        "marker": marker,
        "page_id": page_id,
        "order": order,
        "phrases": dict(sorted(phrases.items())),
    }


def locked_path(cfg: Config, marker: str, step: int) -> Path:
    return cfg.local_dir / f"{marker}_step{step}_locked.json"


def lock_file_path(cfg: Config, marker: str, step: int) -> Path:
    return cfg.lock_dir / f"2026-12-31_p11f_marking_lock_{marker}_step{step}.json"


def is_locked(cfg: Config, marker: str, step: int) -> bool:
    """A lock exists if either its local or its public file exists."""
    return locked_path(cfg, marker, step).exists() or lock_file_path(cfg, marker, step).exists()


def _locked_names(marker: str, step: int) -> list[str]:
    """The local files whose hashes stand in the lock file of this step."""
    names = [f"{marker}_step{step}_locked.json"]
    return names + [f"key_step2_{marker}.json", f"{marker}_step2.html"] if step == 1 else names


def lock_doc(cfg: Config, marker: str, step: int, files: Mapping[str, bytes]) -> dict:
    """The public lock file: hashes only."""
    return {
        "note": PUBLIC_NOTE,
        "schema": "p11f-lock-v1",
        "marker": marker,
        "step": step,
        "sha256": {
            "seal": sha256_lf(cfg.seal_path),
            **{name: sha256_bytes(files[name]) for name in _locked_names(marker, step)},
        },
    }


def check_locks(cfg: Config, pairs: Sequence[tuple[str, int]] = ALL_LOCKS) -> None:
    """Compare the seal and the local files of every existing lock with its public lock file."""
    for marker, step in pairs:
        if not is_locked(cfg, marker, step):
            continue
        what = f"step {step} of marker {marker}"
        doc = _read_json(lock_file_path(cfg, marker, step), f"public lock file of {what}")
        names = _locked_names(marker, step)
        hashes = doc.get("sha256")
        if (doc.get("schema"), doc.get("marker"), doc.get("step")) != ("p11f-lock-v1", marker, step) \
                or not isinstance(hashes, dict) or set(hashes) != {"seal", *names}:
            raise MarkingError(f"the public lock file of {what} has the wrong form")
        if sha256_lf(cfg.seal_path) != hashes["seal"]:
            raise MarkingError(f"the seal file does not have the hash of the lock file of {what}")
        for name in names:
            path = cfg.local_dir / name
            if not path.is_file():
                raise MarkingError(f"missing {name}, which the lock file of {what} names")
            if sha256_bytes(path.read_bytes()) != hashes[name]:
                raise MarkingError(f"{name} does not have the hash of the lock file of {what}")


def write_in_order(files: Sequence[tuple[Path, bytes]], overwrite: bool, emit: Callable[[str], None]) -> None:
    """Write the files one after the other; an error names what was written before it."""
    written: list[str] = []
    for target, data in files:
        try:
            digest = write_new(target, data, overwrite=overwrite)
        except (OSError, MarkingError) as exc:
            raise MarkingError(
                f"writing stopped at {target.name} ({type(exc).__name__}), which may be incomplete; "
                f"already written: {', '.join(written) or 'nothing'}"
            ) from exc
        written.append(target.name)
        emit(f"Wrote {target}  SHA-256 {digest}")


def load_locked(cfg: Config, key: Mapping, marker: str, step: int) -> dict[str, dict]:
    """Read a locked file and check it again in full."""
    doc = _read_json(locked_path(cfg, marker, step), f"locked step {step} of marker {marker}")
    if step == 1:
        return validate_marks(doc, 1, marker, key["page_ids"][marker], key["order"][marker])
    key2 = _read_json(cfg.local_dir / f"key_step2_{marker}.json", f"step 2 key of marker {marker}")
    return validate_marks(doc, 2, marker, key2["page_id"], key2["order"])


def lock_command(
    marker: str,
    step: int,
    file: Path,
    cfg: Config | None = None,
    emit: Callable[[str], None] = print,
) -> int:
    cfg = cfg or Config()
    if marker not in MARKERS or step not in STEPS:
        raise MarkingError("unknown marker or step")
    key = check_key_hash(cfg)
    locked = locked_path(cfg, marker, step)
    if is_locked(cfg, marker, step) and not cfg.demo:
        raise MarkingError(f"step {step} of marker {marker} is already locked; refusing to overwrite")
    if step == 2:
        if not is_locked(cfg, marker, 1):
            raise MarkingError(f"step 1 of marker {marker} is not locked yet")
        check_locks(cfg, ((marker, 1),) if cfg.demo else ALL_LOCKS)
        load_locked(cfg, key, marker, 1)
        key2 = _read_json(cfg.local_dir / f"key_step2_{marker}.json", f"step 2 key of marker {marker}")
        page_id, order = key2["page_id"], key2["order"]
    else:
        page_id, order = key["page_ids"][marker], key["order"][marker]
    path = Path(file)
    doc = _read_json(path, "marks file")
    raw = path.read_bytes()
    validate_marks(doc, step, marker, page_id, order)

    data = {locked.name: raw}
    if step == 1:
        world = demo_world() if cfg.demo else load_world(cfg)
        page, key2 = build_step2(world, key, marker)
        data[f"key_step2_{marker}.json"] = json_doc_bytes(key2)
        data[f"{marker}_step2.html"] = page.encode("utf-8")
    public = lock_doc(cfg, marker, step, data)
    hidden = [*key["cases"], *key2["phrases"]]
    ids = [case["item_id"] for case in key["cases"].values()]
    assert_public_clean(public, hidden, [*ids, *key["page_ids"].values(), key2["page_id"]])
    files = [(cfg.local_dir / name, content) for name, content in data.items()]
    files.insert(1, (lock_file_path(cfg, marker, step), json_doc_bytes(public)))
    if not cfg.demo and any(target.exists() for target, _content in files):
        raise MarkingError("a file of this step exists already; refusing to overwrite")
    write_in_order(files, cfg.demo, emit)
    emit(f"Step {step} of marker {marker} is locked.")
    emit("Commit the lock file before you go on.")
    return 0


# ---------------------------------------------------------------- R8: score

def human_mark(mark: Mapping) -> str:
    """right: both yes; wrong: at least one no; unsure: otherwise."""
    pair = (mark["answer"], mark["quotes"])
    if "no" in pair:
        return "wrong"
    return "right" if pair == ("yes", "yes") else "unsure"


def mistake_kinds(outcome: str, reasons: Sequence[str], mark: Mapping) -> list[tuple[str, str]]:
    """Every (direction, kind) of a case on which scorer and human disagree: each no, each reason."""
    human = human_mark(mark)
    if outcome == "right" and human == "wrong":
        return [("too_soft", name) for name in ("answer", "quotes") if mark[name] == "no"]
    if outcome == "wrong" and human == "right":
        return [("too_strict", reason) for reason in sorted(set(reasons))]
    return []


def _table(pairs: Counter) -> dict:
    return {
        f"scorer_{outcome}": {f"human_{human}": pairs[(outcome, human)] for human in ("right", "wrong", "unsure")}
        for outcome in ("right", "wrong")
    }


def disagreement(pairs: Counter) -> dict:
    """Scorer and human differ, divided by all with a human mark that is not unsure."""
    differ = pairs[("right", "wrong")] + pairs[("wrong", "right")]
    marked = sum(n for (_outcome, human), n in pairs.items() if human != "unsure")
    unsure = sum(n for (_outcome, human), n in pairs.items() if human == "unsure")
    share = Fraction(differ, marked) if marked else None
    return {
        "differ": differ,
        "marked": marked,
        "fraction": None if share is None else f"{share.numerator}/{share.denominator}",
        "decimal": None if share is None else round(float(share), 6),
        "unsure": unsure,
    }


def decide(differ: int, marked: int, kinds: Mapping[str, Mapping[str, Mapping]]) -> str:
    if marked == 0:
        raise MarkingError("every mark is unsure; no decision is possible")
    many = any(row["questions"] >= KIND_QUESTION_LIMIT for group in kinds.values() for row in group.values())
    return STAYS if Fraction(differ, marked) <= MAX_DISAGREEMENT and not many else LOOK


def marker_agreement(owner: Mapping[str, Mapping], second: Mapping[str, Mapping]) -> dict:
    both = sorted(set(owner) & set(second))
    return {
        "cases_seen_by_both": len(both),
        "same_human_mark": sum(human_mark(owner[c]) == human_mark(second[c]) for c in both),
        "same_first_mark": sum(owner[c]["answer"] == second[c]["answer"] for c in both),
        "same_second_mark": sum(owner[c]["quotes"] == second[c]["quotes"] for c in both),
    }


def phrase_counts(marks: Mapping[str, Mapping]) -> dict[str, int]:
    seen = Counter(mark["need"] for mark in marks.values())
    return {**{value: seen[value] for value in PHRASE_VALUES}, "n": len(marks)}


def _phrase_marks(cfg: Config, marks: Mapping[str, Mapping], marker: str) -> dict[tuple[str, int], str]:
    phrases = _read_json(cfg.local_dir / f"key_step2_{marker}.json", f"step 2 key of marker {marker}")["phrases"]
    return {(phrases[code]["item_id"], phrases[code]["index"]): mark["need"] for code, mark in marks.items()}


def _arm_rows(per_arm: Mapping[str, Counter]) -> dict:
    return {arm: {"table": _table(pairs), "disagreement": disagreement(pairs)} for arm, pairs in per_arm.items()}


def compute_result(key: Mapping, owner: Mapping[str, Mapping]) -> tuple[dict, list[str]]:
    """Tables, disagreement, kinds of mistake and the decision, plus the local list of item ids."""
    over_cases: Counter = Counter()
    over_replies: Counter = Counter()
    per_arm: dict[str, Counter] = {RUN_ARMS[run]: Counter() for run in RUNS}
    per_arm_cases: dict[str, Counter] = {RUN_ARMS[run]: Counter() for run in RUNS}
    kinds: dict[str, dict[str, dict]] = {"too_soft": {"answer": [], "quotes": []}, "too_strict": {}}
    for code, case in key["cases"].items():
        pair = (case["outcome"], human_mark(owner[code]))
        over_cases[pair] += 1
        over_replies[pair] += len(case["replies"])
        for run, _repeat in case["replies"]:
            per_arm[RUN_ARMS[run]][pair] += 1
        for arm in {RUN_ARMS[run] for run, _repeat in case["replies"]}:
            per_arm_cases[arm][pair] += 1
        for direction, kind in mistake_kinds(case["outcome"], case["reasons"], owner[code]):
            kinds[direction].setdefault(kind, []).append(case)
    rows = {
        direction: {
            kind: {
                "cases": len(cases),
                "replies": sum(len(c["replies"]) for c in cases),
                "questions": len({c["item_id"] for c in cases}),
            }
            for kind, cases in sorted(group.items())
        }
        for direction, group in kinds.items()
    }
    differ_ids = sorted({c["item_id"] for group in kinds.values() for cases in group.values() for c in cases})
    total = disagreement(over_replies)
    result = {
        "table_cases": _table(over_cases),
        "table_replies": _table(over_replies),
        "arms_replies": _arm_rows(per_arm),
        "arms_cases": _arm_rows(per_arm_cases),
        "disagreement_replies": total,
        "disagreement_cases": disagreement(over_cases),
        "kinds_of_mistake": rows,
        "scorer": decide(total["differ"], total["marked"], rows),
    }
    return result, differ_ids


def check_second_option(cfg: Config, second: str) -> None:
    """Stop unless the locks of the second marker are exactly those that the option names."""
    if second not in SECOND_OPTIONS:
        raise MarkingError("unknown value of --second")
    wanted = {"none": (False, False), "step1": (True, False), "both": (True, True)}[second]
    for step, want in zip((1, 2), wanted):
        if is_locked(cfg, "second", step) != want:
            state = "is not locked yet" if want else "is locked"
            raise MarkingError(f"--second {second} does not fit: step {step} of marker second {state}")


def score_command(write: bool, second: str, cfg: Config | None = None, emit: Callable[[str], None] = print) -> int:
    cfg = cfg or Config()
    check_second_option(cfg, second)
    if write and cfg.result_path.exists():
        raise MarkingError(f"refusing to overwrite existing file: {cfg.result_path}")
    key = check_key_hash(cfg)
    for step in (1, 2):
        if not is_locked(cfg, "owner", step):
            raise MarkingError(f"step {step} of marker owner is not locked yet")
    check_locks(cfg)
    owner1 = load_locked(cfg, key, "owner", 1)
    owner2 = load_locked(cfg, key, "owner", 2)
    names = ["owner_step1_locked.json", "owner_step2_locked.json", "key_step2_owner.json"]
    body, differ_ids = compute_result(key, owner1)

    agreement = None
    second_phrases = None
    same_value = None
    if second != "none":
        agreement = marker_agreement(owner1, load_locked(cfg, key, "second", 1))
        names.append("second_step1_locked.json")
    if second == "both":
        second2 = load_locked(cfg, key, "second", 2)
        names += ["second_step2_locked.json", "key_step2_second.json"]
        second_phrases = phrase_counts(second2)
        mine = _phrase_marks(cfg, owner2, "owner")
        other = _phrase_marks(cfg, second2, "second")
        both = set(mine) & set(other)
        same_value = {"n": len(both), "same": sum(mine[p] == other[p] for p in both)}
    owner_phrases = phrase_counts(owner2)
    seal = _read_json(cfg.seal_path, "seal file")
    if owner_phrases["n"] != seal["counts"]["key_phrases"]:
        raise MarkingError("the number of key phrases differs from the seal file")
    doc = {
        "note": PUBLIC_NOTE,
        "schema": "p11f-result-v1",
        "second_option": second,
        "counts": seal["counts"],
        **body,
        "second marker": "none" if agreement is None else agreement,
        "key_phrases": {
            "owner": owner_phrases,
            "second marker": second_phrases,
            "both_same": same_value,
            "owner_has_3_or_more_helpful_or_not_belong":
                owner_phrases["helpful"] + owner_phrases["not_belong"] >= STRICT_KEYS_LIMIT,
        },
        "sha256": {
            "seal": sha256_lf(cfg.seal_path),
            CODE_NAME: sha256_lf(cfg.code_path),
            **{name: sha256_bytes((cfg.local_dir / name).read_bytes()) for name in names},
        },
    }
    assert_public_clean(doc, list(key["cases"]), [case["item_id"] for case in key["cases"].values()])
    emit(json.dumps(doc, indent=2))
    emit("LOCAL, not in the public file. Items on which scorer and owner differ: " + (", ".join(differ_ids) or "none"))
    if write:
        digest = write_new(cfg.result_path, json_doc_bytes(doc))
        emit(f"Wrote {cfg.result_path}  SHA-256 {digest}")
    return 0


# ---------------------------------------------------------------- command line

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m divergence.bench_marking", description="Blind marking (P11f)")
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("make", help="write both pages of step 1, the local key and the seal file")
    make.add_argument("--dry-run", action="store_true", help="print counts only and write nothing")
    sub.add_parser("demo", help="write pages with invented questions")
    lock = sub.add_parser("lock", help="check and lock the marks of one step")
    lock.add_argument("--marker", choices=MARKERS, required=True)
    lock.add_argument("--step", type=int, choices=sorted(STEPS), required=True)
    lock.add_argument("--file", type=Path, required=True)
    lock.add_argument("--demo", action="store_true", help="use the demo folder")
    score = sub.add_parser("score", help="compare the locked marks with the scorer")
    score.add_argument("--second", choices=SECOND_OPTIONS, required=True, help="which locks of the second marker exist")
    score.add_argument("--write", action="store_true", help="write the public result file")
    args = parser.parse_args(argv)
    try:
        if args.command == "make":
            return make_command(args.dry_run)
        if args.command == "demo":
            return demo_command()
        if args.command == "lock":
            return lock_command(args.marker, args.step, args.file, demo_config() if args.demo else Config())
        return score_command(args.write, args.second)
    except UnicodeDecodeError:
        print("error: a file is not UTF-8", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except (KeyError, TypeError, IndexError, AttributeError) as exc:
        print(f"error: a file has an unexpected form ({type(exc).__name__})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
