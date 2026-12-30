"""Tests for divergence.bench_run (12 prompt rows, locks, manifest, score, privacy)."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from divergence import bench_run, bench_score, llm_call
from divergence.bench_d79_facts import sha256_lf
from divergence.bench_passages import PassageIndex, build_passages, load_printed_versions
from divergence.bench_reader import read_question
from divergence.bench_score import DEFAULT_STATUTES_ROOT, DEFAULT_VERDICTS_DEV
from divergence.bench_verdict import json_bytes, verdict_record

PROMPT_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "bench_prompt_rows.json"
PROMPT_FIXTURE = json.loads(PROMPT_FIXTURE_PATH.read_text(encoding="utf-8"))
PROMPT_V1 = bench_run.load_prompt(1)
PROMPT_FIXTURE_V2_PATH = Path(__file__).resolve().parent / "fixtures" / "bench_prompt_rows_v2.json"
PROMPT_FIXTURE_V2 = json.loads(PROMPT_FIXTURE_V2_PATH.read_text(encoding="utf-8"))
PROMPT_V2 = bench_run.load_prompt(2)


def _write_invented_statutes(root: Path, texts: dict[str, tuple[str, str, int, str, str]]) -> None:
    """Create minimal statute record JSONs and body files under root."""
    records_dir = root / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    for rid, (act, unit, version_id, start, text) in texts.items():
        stem = rid.replace(":", "_")
        body_path = root / "_local_text" / act / f"{stem}.txt"
        body_path.parent.mkdir(parents=True, exist_ok=True)
        raw = text.encode("utf-8")
        body_path.write_bytes(raw)
        rec = {
            "record_id": rid,
            "act": act,
            "unit": unit,
            "version_id": version_id,
            "status": "amended",
            "in_force_from": start,
            "heading": f"Section {unit}",
            "storage_mode": "local_only",
            "body_chars": len(text),
            "body_sha256": hashlib.sha256(raw).hexdigest(),
        }
        (records_dir / f"{stem}.json").write_text(
            json.dumps(rec, indent=2), encoding="utf-8"
        )


def _write_jsonl(path: Path, items: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "\n".join(json.dumps(item) for item in items) + "\n"
    path.write_bytes(data.encode("utf-8"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _make_fake_result(text: str, finish_reason: str = "stop", *, model_returned: str = "gpt-oss-120b-v1",
                      in_tokens: int = 100, out_tokens: int = 20, reasoning_tokens: int | None = 5,
                      attempts: int = 1, cached: bool = False, block_label: str | None = None,
                      flagged: list[str] | None = None) -> dict:
    return {
        "text": text,
        "finish_reason": finish_reason,
        "model_requested": "gpt-oss-120b",
        "model_returned": model_returned,
        "reasoning_effort": "medium",
        "max_tokens": 8192,
        "in_tokens": in_tokens,
        "out_tokens": out_tokens,
        "reasoning_tokens": reasoning_tokens,
        "system_fingerprint": "fp_fake",
        "called_at": "2026-12-29T00:00:00+00:00",
        "elapsed_s": 0.1,
        "attempts": attempts,
        "reasoning_text": "invented internal thought",
        "cached": cached,
        "block_label": block_label,
        "flagged": list(flagged or []),
    }


def _five_word_grams(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i:i + 5]) for i in range(max(0, len(words) - 4))}


# ---------------------------------------------------------------- C3/C4: 12 prompt rows

@pytest.mark.parametrize("row", PROMPT_FIXTURE["rows"], ids=[r["name"] for r in PROMPT_FIXTURE["rows"]])
def test_prompt_fixture_row(row: dict):
    replies = list(row["replies"])
    sent: list[list[dict[str, str]]] = []

    def fake_call(messages):
        sent.append(messages)
        rep = replies.pop(0)
        return _make_fake_result(rep["text"], rep["finish_reason"])

    outcome = bench_run.run_one_question(
        row["question"],
        PROMPT_FIXTURE["places"],
        PROMPT_FIXTURE["records"],
        PROMPT_V1,
        fake_call,
    )
    expect = row["expect"]
    assert len(sent) == len(expect["calls"])
    assert sent == expect["calls"]
    assert outcome["first_check"] == expect["first_check"]
    assert outcome["final_check"] == expect["final_check"]
    assert outcome["failed"] == expect["failed"]
    assert outcome["passages"] == expect["passages"]


def test_prompt_fixture_has_12_rows():
    assert len(PROMPT_FIXTURE["rows"]) == 12


def test_arm_and_prompt_use_question_text_only(tmp_path):
    statutes_root = tmp_path / "statutes"
    _write_invented_statutes(statutes_root, {
        "act:1961:901:v1": (
            "1961", "901", 1, "2020-04-01",
            "A harbour keeper shall pay a lantern fee of five per cent on each sale {question}.",
        ),
        "act:1961:901:v2": (
            "1961", "901", 2, "2024-07-01",
            "A harbour keeper shall pay a lantern fee of seven per cent on each sale {passages}.",
        ),
    })
    versions = load_printed_versions(statutes_root=statutes_root, expected_count=2)
    index = PassageIndex(versions, build_passages(versions, 250))
    visible = frozenset(versions)
    q = "As in force on 1 April 2024, what was the lantern fee under section 901?"

    item_a = {"item_id": "D-001-a", "question": q, "gold_record_id": "act:1961:901:v1", "nuggets": [1]}
    item_b = {"item_id": "Z-999-z", "question": q, "gold_record_id": "scrambled", "notes": "secret", "nuggets": []}

    places_a = bench_run.arm_b_places(item_a["question"], index, visible)
    places_b = bench_run.arm_b_places(item_b["question"], index, visible)
    msgs_a, pmap_a = bench_run.build_messages(item_a["question"], places_a, versions, PROMPT_V1)
    msgs_b, pmap_b = bench_run.build_messages(item_b["question"], places_b, versions, PROMPT_V1)
    assert msgs_a == msgs_b
    assert pmap_a == pmap_b
    assert "{question}" in msgs_a[1]["content"]
    assert "{passages}" in msgs_a[1]["content"]
    assert "in force from 1 April 2020" in msgs_a[1]["content"]
    assert "in force from 1 July 2024" in msgs_a[1]["content"]

    with pytest.raises(TypeError):
        bench_run.arm_b_places(item_a, index, visible)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        bench_run.build_messages(item_a, places_a, versions, PROMPT_V1)  # type: ignore[arg-type]


def test_prompt_token_guard_stops_before_call():
    big_text = "x" * 90_000
    versions = {"r1": {"act": "1961", "unit": "1", "start": "2020-04-01", "text": big_text}}
    places = [[["r1", 0, len(big_text)]]]
    called = False

    def fake_call(_msgs):
        nonlocal called
        called = True
        return _make_fake_result("ABSTAIN: UNCLEAR")

    with pytest.raises(ValueError, match="prompt too large"):
        bench_run.run_one_question("What?", places, versions, PROMPT_V1, fake_call)
    assert called is False


# ---------------------------------------------------------------- C5: locks, dry run, live, manifest

def _setup_mini_env(tmp_path: Path):
    statutes_root = tmp_path / "statutes"
    body1 = "901. (1) A keeper shall pay a lantern fee of five per cent on each sale."
    body2 = "901. (1) A keeper shall pay a lantern fee of seven per cent on each sale."
    body3 = "902. (1) A boat master shall file a harbour slip within thirty days."
    _write_invented_statutes(statutes_root, {
        "act:1961:901:v1": ("1961", "901", 1, "2020-04-01", body1),
        "act:1961:901:v2": ("1961", "901", 2, "2024-07-01", body2),
        "act:1961:902:v1": ("1961", "902", 1, "2020-04-01", body3),
    })
    items = [
        {
            "item_id": "D-003-b",
            "slot_id": "D-003",
            "split": "dev",
            "act": "1961",
            "unit": "901",
            "question": "As in force on 1 April 2023, is the lantern fee five per cent under section 901?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:901:v1",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:901:v1", "start": body1.index("lantern fee of five per cent"), "end": body1.index("lantern fee of five per cent") + len("lantern fee of five per cent")}],
        },
        {
            "item_id": "D-006-a",
            "slot_id": "D-006",
            "split": "dev",
            "act": "1961",
            "unit": "901",
            "question": "As in force on 1 August 2024, does section 901 fix a lantern fee of seven per cent?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:901:v2",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:901:v2", "start": body2.index("lantern fee of seven per cent"), "end": body2.index("lantern fee of seven per cent") + len("lantern fee of seven per cent")}],
        },
        {
            "item_id": "D-009-b",
            "slot_id": "D-009",
            "split": "dev",
            "act": "1961",
            "unit": "902",
            "question": "As in force on 1 April 2023, is a harbour slip required under section 902?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:902:v1",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:902:v1", "start": 28, "end": 68}],
        },
        {
            "item_id": "D-013-a",
            "slot_id": "D-013",
            "split": "dev",
            "act": "1961",
            "unit": "902",
            "question": "As in force on 1 April 2030, does section 902 apply to harbour slips?",
            "dated": True,
            "should_abstain": True,
            "abstain_category": "stale",
            "gold_record_id": None,
            "notes": "",
            "nuggets": [],
        },
        {
            "item_id": "D-017-single",
            "slot_id": "D-017",
            "split": "dev",
            "act": "1961",
            "unit": "902",
            "question": "As in force on 1 April 2023, what must a boat master file under section 902?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:902:v1",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:902:v1", "start": body3.index("boat master shall file"), "end": body3.index("boat master shall file") + len("boat master shall file")}],
        },
    ]
    dev_path = tmp_path / "DEV.jsonl"
    dev_sha = _write_jsonl(dev_path, items)
    verdicts_obj = verdict_record(
        "dev",
        dev_sha,
        {"D-003-b": "yes", "D-006-a": "no", "D-009-b": "yes"},
    )
    verdicts_bytes = json_bytes(verdicts_obj)
    verdicts_path = tmp_path / "verdicts_dev.json"
    verdicts_path.write_bytes(verdicts_bytes)
    verdicts_sha = hashlib.sha256(verdicts_bytes).hexdigest()
    seal_path = tmp_path / "TEST-SEAL.json"
    seal_path.write_text(
        json.dumps({"dev_items_sha256": dev_sha, "dev_verdicts_sha256": verdicts_sha}),
        encoding="utf-8",
    )
    scorer_file = tmp_path / "bench_score.py"
    scorer_file.write_text("# scorer v1\n", encoding="utf-8")
    return {
        "statutes_root": statutes_root,
        "dev_path": dev_path,
        "dev_sha": dev_sha,
        "verdicts_path": verdicts_path,
        "seal_path": seal_path,
        "items": items,
        "scorer_file": scorer_file,
        "local_runs_dir": tmp_path / "local_runs",
        "public_runs_dir": tmp_path / "public_runs",
    }


def test_dev_lock_rejects_bad_split_id_and_hash(tmp_path):
    bad_split = tmp_path / "bad_split.jsonl"
    sha1 = _write_jsonl(bad_split, [{"item_id": "D-001-a", "split": "test", "question": "q"}])
    seal1 = tmp_path / "seal1.json"
    seal1.write_text(json.dumps({"dev_items_sha256": sha1}), encoding="utf-8")
    with pytest.raises(ValueError, match="split"):
        bench_run.load_locked_dev_items(dev_path=bad_split, seal_path=seal1)

    bad_id = tmp_path / "bad_id.jsonl"
    sha2 = _write_jsonl(bad_id, [{"item_id": "T-001-a", "split": "dev", "question": "q"}])
    seal2 = tmp_path / "seal2.json"
    seal2.write_text(json.dumps({"dev_items_sha256": sha2}), encoding="utf-8")
    with pytest.raises(ValueError, match="D-"):
        bench_run.load_locked_dev_items(dev_path=bad_id, seal_path=seal2)

    seal_bad = tmp_path / "seal_bad.json"
    seal_bad.write_text(json.dumps({"dev_items_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        bench_run.load_locked_dev_items(dev_path=bad_id, seal_path=seal_bad)


@pytest.mark.parametrize("bad_name", ["ab", "A-bc", "bad name", "x" * 61, "a/b"])
def test_validate_run_name_rejects_bad(bad_name):
    with pytest.raises(ValueError):
        bench_run.validate_run_name(bad_name)


@pytest.mark.parametrize("bad_rep", [0, 4, -1, True])
def test_validate_repeats_rejects_bad(bad_rep):
    with pytest.raises(ValueError):
        bench_run.validate_repeats(bad_rep)


def test_dry_run_prints_counts_only_and_writes_nothing(tmp_path):
    env = _setup_mini_env(tmp_path)
    lines: list[str] = []
    rc = bench_run.run_command(
        "pilot-test",
        "pilot",
        2,
        False,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"],
        seal_path=env["seal_path"],
        statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"],
        emit=lines.append,
    )
    assert rc == 0
    assert not env["local_runs_dir"].exists()
    out = "\n".join(lines)
    assert "Questions: 5, repeats: 2" in out
    assert "Likely cost" in out and "Highest cost" in out
    assert "lantern fee" not in out.lower()
    assert "harbour slip" not in out.lower()


def test_estimate_formulas():
    est = bench_run.estimate_prompts([4000, 6000], repeats=2)
    assert est["max_chars"] == 6000
    assert est["avg_chars"] == 5000.0
    likely_in = 2 * (1000.0 + 1500.0)
    likely_out = 2 * 2 * 1500
    exp_likely_usd = (likely_in * 0.15 + likely_out * 0.60) / 1_000_000.0
    assert est["likely_usd"] == pytest.approx(exp_likely_usd)
    assert est["likely_inr"] == pytest.approx(exp_likely_usd * 93.5)

    high_in = 2 * ((2 * 4000 / 3.0 + 8192) + (2 * 6000 / 3.0 + 8192))
    high_out = 2 * 2 * (2 * 8192)
    exp_high_usd = (high_in * 0.15 + high_out * 0.60) / 1_000_000.0
    assert est["highest_usd"] == pytest.approx(exp_high_usd)
    assert est["highest_inr"] == pytest.approx(exp_high_usd * 93.5)


def test_live_order_git_env_and_yes_confirmation(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    called = False

    def fake_call(*_args, **_kwargs):
        nonlocal called
        called = True
        return _make_fake_result("ABSTAIN: UNCLEAR")

    # 1. Dirty git stops before asking for YES.
    def dirty_git(_root):
        raise ValueError("git working tree is not clean")

    with pytest.raises(ValueError, match="not clean"):
        bench_run.run_command(
            "live-test", "pilot", 1, True,
            arm="B",
            prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=dirty_git, call_text_fn=fake_call, input_fn=lambda _p: "YES",
        )
    assert not called

    # 2. Missing env prints yes/no only and stops.
    monkeypatch.delenv("DIVERGENCE_AZURE_KEY", raising=False)
    monkeypatch.delenv("DIVERGENCE_AZURE_ENDPOINT", raising=False)
    lines: list[str] = []
    with pytest.raises(ValueError, match="missing Azure"):
        bench_run.run_command(
            "live-test", "pilot", 1, True,
            arm="B",
            prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit1", call_text_fn=fake_call,
            input_fn=lambda _p: "YES", emit=lines.append,
        )
    assert "Key set: no" in lines
    assert "Endpoint set: no" in lines
    assert not called

    # 3. Not typing exact YES aborts cleanly without writing or calling.
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key-never-printed")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    lines2: list[str] = []
    rc = bench_run.run_command(
        "live-test", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit1", call_text_fn=fake_call,
        input_fn=lambda _p: "yes", emit=lines2.append,
    )
    assert rc == 1
    assert "invented-key-never-printed" not in "\n".join(lines2)
    assert not called
    assert not env["local_runs_dir"].exists()


def test_live_separate_caches_manifest_resume_commit_and_llm_error(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    seen_cache_dirs: list[Path] = []
    call_count = 0

    def fake_call(messages, *, provider, model, max_tokens, reasoning_effort, cache_dir):
        nonlocal call_count
        call_count += 1
        seen_cache_dirs.append(Path(cache_dir))
        # Fail once on repeat 2, item 1 to test exit 1 + resume.
        if call_count == 6:
            raise llm_call.LLMError("simulated network failure")
        return _make_fake_result("ABSTAIN: NOT_FOUND")

    hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "a" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }

    lines1: list[str] = []
    rc1 = bench_run.run_command(
        "resume-test", "pilot", 2, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_one",
        manifest_hashes_fn=lambda _r: dict(hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lines1.append,
    )
    assert rc1 == 1
    assert call_count == 6
    assert "ABSTAIN: NOT_FOUND" not in "\n".join(lines1)
    assert any("LLMError" in line for line in lines1)

    # Resume with a DIFFERENT git commit and SAME hashes, larger N=3 -> goes on!
    rc2 = bench_run.run_command(
        "resume-test", "pilot", 3, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_two_different",
        manifest_hashes_fn=lambda _r: dict(hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    )
    assert rc2 == 0
    # 5 finished from rep1 skipped + 1 failed on rep2 + 9 remaining (rep2: 5, rep3: 5) = 6 + 10 = 16.
    assert call_count == 16
    assert (env["local_runs_dir"] / "resume-test" / "rep1" / "calls") in seen_cache_dirs
    assert (env["local_runs_dir"] / "resume-test" / "rep2" / "calls") in seen_cache_dirs
    assert (env["local_runs_dir"] / "resume-test" / "rep3" / "calls") in seen_cache_dirs
    manifest = json.loads((env["local_runs_dir"] / "resume-test" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["repeats"] == 3
    assert manifest["git_commit"] == "commit_one"

    # Changed hash refuses to continue.
    bad_hashes = dict(hashes)
    bad_hashes["divergence/bench_passages.py"] = "b" * 64
    with pytest.raises(ValueError, match="manifest mismatch"):
        bench_run.run_command(
            "resume-test", "pilot", 3, True,
            arm="B",
            prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_one",
            manifest_hashes_fn=lambda _r: bad_hashes,
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        )


# ---------------------------------------------------------------- C6: score & public file privacy

def test_score_public_file_privacy_scored_with_and_checks(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    # Replies include: right Yes, WRONG Yes (verdict is no), right Yes, abstain, and failed check!
    scripted = {
        "D-003-b": [
            'ANSWER: Yes, lantern fee applies.\nQUOTE [P1]: "lantern fee of five per cent"',
        ],
        "D-006-a": [
            # Wrong Yes/No word (verdict is "no") + a quote that passes check.
            'ANSWER: Yes, wrong polarity lantern answer.\nQUOTE [P2]: "lantern fee of seven per cent"',
        ],
        "D-009-b": [
            # Fails check both tries (invented Yes answer + bad quote).
            'ANSWER: No, fabricated harbour text.\nQUOTE [P1]: "not present in this passage at all"',
            'ANSWER: Yes, fabricated harbour text.\nQUOTE [P1]: "still not present in this passage"',
        ],
        "D-013-a": [
            "ABSTAIN: BEYOND_CORPUS",
        ],
        "D-017-single": [
            'ANSWER: Harbour slip.\nQUOTE [P1]: "boat master shall file"',
        ],
    }

    def fake_call(messages, *, provider, model, max_tokens, reasoning_effort, cache_dir):
        user_msg = messages[-1]["content"]
        # Pick scripted reply by matching item question or retry turn.
        if len(messages) > 2:
            # Second try for D-009-b.
            return _make_fake_result(scripted["D-009-b"][1], finish_reason="stop", attempts=2)
        for iid, item in ((it["item_id"], it) for it in env["items"]):
            if item["question"] in user_msg:
                fr = "length" if iid == "D-017-single" else "stop"
                return _make_fake_result(scripted[iid][0], finish_reason=fr)
        raise AssertionError("unexpected prompt")

    run_hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "c" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }
    rc = bench_run.run_command(
        "score-test", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_abc",
        manifest_hashes_fn=lambda _r: dict(run_hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    )
    assert rc == 0

    # Different scorer hash MUST NOT stop scoring; saved as scored_with next to run hashes.
    new_scorer_sha = sha256_lf(env["scorer_file"])
    assert new_scorer_sha != run_hashes[bench_run.SCORER_HASH_KEY]

    lines: list[str] = []
    rc_s = bench_run.score_command(
        "score-test", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=lines.append,
    )
    assert rc_s == 0

    pub_path = env["public_runs_dir"] / "score-test.json"
    raw_pub = pub_path.read_text(encoding="utf-8")
    pub = json.loads(raw_pub)
    assert list(pub.keys())[0] == "note"
    assert pub["note"] == "DEV, for tuning, not a result"
    assert pub["manifest"]["scored_with"] == new_scorer_sha
    assert pub["manifest"]["hashes"][bench_run.SCORER_HASH_KEY] == "c" * 64

    # No standalone yes/no word anywhere in the public file or console output.
    assert re.search(r"\b(?:yes|no)\b", raw_pub, re.IGNORECASE) is None
    console = "\n".join(lines)
    assert re.search(r"\b(?:yes|no)\b", console, re.IGNORECASE) is None

    # No 5-word run from any passage, question, or reply appears in the public file.
    pub_grams = _five_word_grams(raw_pub)
    texts_to_check = [item["question"] for item in env["items"]]
    for reps in scripted.values():
        texts_to_check.extend(reps)
    for body_file in (env["statutes_root"] / "_local_text").rglob("*.txt"):
        texts_to_check.append(body_file.read_text(encoding="utf-8"))
    for txt in texts_to_check:
        assert pub_grams.isdisjoint(_five_word_grams(txt))

    # Failed quote recorded as {"found": false}; passed quotes have record_id/start/end/sha256.
    by_id = {r["item_id"]: r for r in pub["replies"]}
    assert by_id["D-009-b"]["failed"] is True
    assert by_id["D-009-b"]["quotes"] == [{"found": False}]
    assert by_id["D-003-b"]["quotes"][0]["record_id"] == "act:1961:901:v1"
    assert by_id["D-003-b"]["quotes"][0]["other_piece"] is False
    assert set(by_id["D-003-b"]["quotes"][0]) == {"record_id", "start", "end", "sha256", "other_piece"}
    assert by_id["D-006-a"]["outcome"] == "wrong"
    assert "VERDICT" in by_id["D-006-a"]["reasons"]
    assert pub["counts"]["second_tries"] == 1
    assert pub["counts"]["failed_checks"] == 1
    assert pub["counts"]["cut"] == 1
    assert pub["counts"]["network_retries"] == 1
    assert pub["counts"]["quotes_other_piece"] == 0

    # Refuse to overwrite existing public file.
    with pytest.raises(FileExistsError):
        bench_run.score_command(
            "score-test", True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )

    # Different DEV.jsonl hash in manifest STOPS scoring.
    mpath = env["local_runs_dir"] / "score-test" / "manifest.json"
    orig_manifest = json.loads(mpath.read_text(encoding="utf-8"))
    bad_manifest = json.loads(json.dumps(orig_manifest))
    bad_manifest["hashes"][bench_run.DEV_HASH_KEY] = "0" * 64
    mpath.write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="DEV.jsonl"):
        bench_run.score_command(
            "score-test", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )
    mpath.write_text(json.dumps(orig_manifest), encoding="utf-8")

    # Tampered saved final_check stops and names ONLY item_id and repeat.
    rpath = env["local_runs_dir"] / "score-test" / "rep1" / "D-003-b.json"
    saved = json.loads(rpath.read_text(encoding="utf-8"))
    orig_saved = json.loads(json.dumps(saved))
    saved["failed"] = True
    rpath.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(ValueError) as exc_info:
        bench_run.score_command(
            "score-test", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )
    assert "D-003-b" in str(exc_info.value)
    assert "repeat 1" in str(exc_info.value)
    assert "lantern" not in str(exc_info.value).lower()
    rpath.write_text(json.dumps(orig_saved), encoding="utf-8")

    # Missing reply file stops scoring.
    rpath.unlink()
    with pytest.raises(ValueError, match="missing saved reply"):
        bench_run.score_command(
            "score-test", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )


def _real_dev_inputs_present() -> bool:
    local_dir = DEFAULT_STATUTES_ROOT / "_local_text"
    return local_dir.is_dir() and any(local_dir.rglob("*.txt")) and DEFAULT_VERDICTS_DEV.is_file()


@pytest.mark.skipif(not _real_dev_inputs_present(), reason="local statute texts or DEV verdicts absent")
def test_real_dev_dry_run_pilot_and_tuning_counts_only():
    lines_p: list[str] = []
    assert bench_run.run_command("pilot-b", "pilot", 1, False, arm="B", prompt_version=1, emit=lines_p.append) == 0
    assert any("Questions: 5, repeats: 1" in ln for ln in lines_p)
    lines_t: list[str] = []
    assert bench_run.run_command("dev-b", "tuning", 3, False, arm="B", prompt_version=1, emit=lines_t.append) == 0
    assert any("Questions: 30, repeats: 3" in ln for ln in lines_t)


# ---------------------------------------------------------------- C2 E6 stronger tests

def test_fixed_settings():
    assert bench_run.ARMS == ("B", "D", "E", "A", "ORACLE", "CLOSED")
    assert bench_run.PROMPT_VERSIONS == (1, 2)
    assert bench_run.PROVIDER == "azure"
    assert bench_run.MODEL == "gpt-oss-120b"
    assert bench_run.REASONING_EFFORT == "medium"
    assert bench_run.MAX_TOKENS == 8192
    assert bench_run.PASSAGE_SIZE == 250
    assert bench_run.PLACE_K == 5
    assert bench_run.MAX_PROMPT_EST_TOKENS == 30000
    assert bench_run.CONTENT_FILTER == "divergence-quotes"
    assert bench_run.EXPECTED_TUNING_COUNT == 30
    assert bench_run.PRICE_IN_PER_M == 0.15
    assert bench_run.PRICE_OUT_PER_M == 0.60
    assert bench_run.USD_TO_INR == 93.5
    assert bench_run.PRICE_DATE == "2026-12-29"
    assert bench_run.LIKELY_OUT_TOKENS == 1500
    assert bench_run.PILOT_IDS == (
        "D-003-b",
        "D-006-a",
        "D-009-b",
        "D-013-a",
        "D-017-single",
    )
    assert bench_run.AMENDMENT_4_PATH == (
        bench_run.PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-4.md"
    )
    assert bench_run.AMENDMENT_5_PATH == (
        bench_run.PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-5.md"
    )
    assert bench_run.AMENDMENT_6_PATH == (
        bench_run.PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-30.md"
    )
    assert bench_run.manifest_hash_paths(1) == (
        "divergence/bench_run.py",
        "divergence/bench_passages.py",
        "divergence/bench_reader.py",
        "divergence/bench_score.py",
        "divergence/llm_call.py",
        "divergence/bench/prompts/prompt_v1.json",
        "divergence/bench/items/DEV.jsonl",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-2.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-3.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-4.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-5.md",
        "divergence/bench_arms.py",
        "divergence/statute_lookup.py",
        "divergence/statute_schema.py",
        "divergence/statutes/records",
        "divergence/bench_oracle.py",
        "divergence/bench/prompts/prompt_v2_closed.json",
        "divergence/DECISION-D79-AMENDMENT-2026-12-30.md",
    )
    assert bench_run.AMENDMENT_RELS == (
        "divergence/DECISION-D79-AMENDMENT-2026-12-29.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-2.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-3.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-4.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-29-5.md",
        "divergence/DECISION-D79-AMENDMENT-2026-12-30.md",
    )
    assert bench_score.EDGE_WORDS == frozenset({
        "a", "an", "the", "and", "or", "of", "by", "in", "for", "with",
    })
    assert bench_score.EDGE_MIN_WORDS == 4
    manifest = bench_run.build_manifest(
        Path("."),
        "commit_test",
        "pilot",
        ["D-003-b"],
        1,
        arm="B",
        prompt_version=1,
        started_at="2026-12-29",
        hashes={k: "a" * 64 for k in bench_run.manifest_hash_paths(1)},
    )
    assert manifest["settings"]["content_filter"] == "divergence-quotes"


def test_arm_b_places_uses_search_text_not_whole_question():
    q = "As in force on 1 April 2024, what was the lantern fee under section 901?"
    expected_search = read_question(q).search_text
    assert expected_search != q

    seen: list[tuple[str, int, frozenset[str]]] = []

    class SpyIndex:
        def pick(self, query_text, k, visible_ids):
            seen.append((query_text, k, frozenset(visible_ids)))
            return []

    visible = frozenset({"act:1961:901:v1"})
    bench_run.arm_b_places(q, SpyIndex(), visible)  # type: ignore[arg-type]
    assert seen == [(expected_search, 5, visible)]


def test_select_questions_tuning_count_and_not_for_tuning_note():
    items_30 = [{"item_id": f"D-{i:03d}-a", "notes": ""} for i in range(1, 31)]
    with pytest.raises(ValueError, match="30"):
        bench_run.select_questions(items_30[:29], "tuning")
    with pytest.raises(ValueError, match="30"):
        bench_run.select_questions(items_30 + [{"item_id": "D-031-a", "notes": ""}], "tuning")

    extra = [
        {"item_id": "D-098-a", "notes": "not-for-tuning"},
        {"item_id": "D-099-a", "notes": "pilot; not-for-tuning"},
    ]
    selected = bench_run.select_questions(items_30 + extra, "tuning")
    assert len(selected) == 30
    assert [it["item_id"] for it in selected] == [it["item_id"] for it in items_30]


def _git_cmd(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_temp_git_repo(repo: Path, files: dict[str, str]) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git_cmd(repo, "init")
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git_cmd(repo, "add", *sorted(files))
    _git_cmd(repo, "commit", "-m", "initial")
    return _git_cmd(repo, "rev-parse", "HEAD")


def test_git_clean_and_all_four_amendments_real_repo(tmp_path):
    am1, am2, am3, am4, am5, am6 = bench_run.AMENDMENT_RELS

    # 1. Missing all six amendments.
    repo_none = tmp_path / "repo_none"
    _init_temp_git_repo(repo_none, {"README.md": "placeholder\n"})
    with pytest.raises(ValueError, match="amendment file is not committed"):
        bench_run._check_git_clean_and_amendment(repo_none)

    # 2. Missing first amendment only.
    repo_m1 = tmp_path / "repo_m1"
    _init_temp_git_repo(repo_m1, {am2: "second\n", am3: "third\n", am4: "fourth\n", am5: "fifth\n", am6: "sixth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-29.md"):
        bench_run._check_git_clean_and_amendment(repo_m1)

    # 3. Missing second amendment only.
    repo_m2 = tmp_path / "repo_m2"
    _init_temp_git_repo(repo_m2, {am1: "first\n", am3: "third\n", am4: "fourth\n", am5: "fifth\n", am6: "sixth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-29-2.md"):
        bench_run._check_git_clean_and_amendment(repo_m2)

    # 4. Missing third amendment only.
    repo_m3 = tmp_path / "repo_m3"
    _init_temp_git_repo(repo_m3, {am1: "first\n", am2: "second\n", am4: "fourth\n", am5: "fifth\n", am6: "sixth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-29-3.md"):
        bench_run._check_git_clean_and_amendment(repo_m3)

    # 5. Missing fourth amendment only.
    repo_m4 = tmp_path / "repo_m4"
    _init_temp_git_repo(repo_m4, {am1: "first\n", am2: "second\n", am3: "third\n", am5: "fifth\n", am6: "sixth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-29-4.md"):
        bench_run._check_git_clean_and_amendment(repo_m4)

    # 6. Missing fifth amendment only.
    repo_m5 = tmp_path / "repo_m5"
    _init_temp_git_repo(repo_m5, {am1: "first\n", am2: "second\n", am3: "third\n", am4: "fourth\n", am6: "sixth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-29-5.md"):
        bench_run._check_git_clean_and_amendment(repo_m5)

    # 7. Missing sixth amendment only.
    repo_m6 = tmp_path / "repo_m6"
    _init_temp_git_repo(repo_m6, {am1: "first\n", am2: "second\n", am3: "third\n", am4: "fourth\n", am5: "fifth\n"})
    with pytest.raises(ValueError, match="DECISION-D79-AMENDMENT-2026-12-30.md"):
        bench_run._check_git_clean_and_amendment(repo_m6)

    # 8. All six committed and clean -> returns exact HEAD hash.
    repo_ok = tmp_path / "repo_ok"
    head = _init_temp_git_repo(
        repo_ok,
        {am1: "first\n", am2: "second\n", am3: "third\n", am4: "fourth\n", am5: "fifth\n", am6: "sixth\n"},
    )
    assert bench_run._check_git_clean_and_amendment(repo_ok) == head

    # 8. One new untracked file -> refused as not clean.
    (repo_ok / "new_file.txt").write_text("untracked\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not clean"):
        bench_run._check_git_clean_and_amendment(repo_ok)


def test_run_preserves_outer_whitespace_in_saved_reply(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    raw_reply = "  \nABSTAIN: NOT_FOUND  \n"

    def fake_call(_msgs, **_kwargs):
        return _make_fake_result(raw_reply, finish_reason="stop")

    run_hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "d" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }
    rc = bench_run.run_command(
        "ws-test", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_ws",
        manifest_hashes_fn=lambda _r: dict(run_hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    )
    assert rc == 0
    saved = json.loads(
        (env["local_runs_dir"] / "ws-test" / "rep1" / "D-003-b.json").read_text(encoding="utf-8")
    )
    assert saved["final_text"] == raw_reply
    assert saved["calls"][-1]["text"] == raw_reply


def _find_pid_containing(user_msg: str, snippet: str) -> str:
    parts = re.split(r"\[P(\d+)\][^\n]*\n", user_msg)
    for idx in range(1, len(parts), 2):
        if snippet in parts[idx + 1]:
            return f"P{parts[idx]}"
    raise AssertionError(f"no passage containing {snippet!r}")


def test_score_blocked_thinking_tokens_multiversion_and_quote_end(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    # Replace act:1961:901:v1 with a body holding a gap inside a word ("lan tern").
    gap_body = "901. (1) A keeper shall pay a lan tern fee of five per cent on each sale."
    stem = "act_1961_901_v1"
    body_path = env["statutes_root"] / "_local_text" / "1961" / f"{stem}.txt"
    raw = gap_body.encode("utf-8")
    body_path.write_bytes(raw)
    rec_path = env["statutes_root"] / "records" / f"{stem}.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    rec["body_chars"] = len(gap_body)
    rec["body_sha256"] = hashlib.sha256(raw).hexdigest()
    rec_path.write_text(json.dumps(rec, indent=2), encoding="utf-8")

    # Update D-003-b nugget to match gap_body.
    gap_phrase = "lan tern fee of five per cent"
    items = json.loads(json.dumps(env["items"]))
    items[0]["nuggets"] = [{
        "record_id": "act:1961:901:v1",
        "start": gap_body.index(gap_phrase),
        "end": gap_body.index(gap_phrase) + len(gap_phrase),
    }]
    dev_sha = _write_jsonl(env["dev_path"], items)
    verdicts_obj = verdict_record("dev", dev_sha, {"D-003-b": "yes", "D-006-a": "no", "D-009-b": "yes"})
    vbytes = json_bytes(verdicts_obj)
    env["verdicts_path"].write_bytes(vbytes)
    env["seal_path"].write_text(
        json.dumps({"dev_items_sha256": dev_sha, "dev_verdicts_sha256": hashlib.sha256(vbytes).hexdigest()}),
        encoding="utf-8",
    )

    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    thought_marker = "invented-secret-thought-marker-91"

    def _run_and_score(run_name: str, reasoning_by_call: list[int | None]):
        idx_holder = {"i": 0}

        def fake_call(messages, **_kwargs):
            user_msg = messages[-1]["content"]
            rt = reasoning_by_call[idx_holder["i"]]
            idx_holder["i"] += 1
            if len(messages) > 2:
                res = _make_fake_result("ABSTAIN: UNCLEAR", finish_reason="stop", reasoning_tokens=rt)
            elif items[0]["question"] in user_msg:
                pid = _find_pid_containing(user_msg, gap_phrase)
                reply = f'ANSWER: Yes.\nQUOTE [{pid}]: "lantern fee of five per cent"'
                res = _make_fake_result(reply, finish_reason="stop", reasoning_tokens=rt)
            elif items[1]["question"] in user_msg:
                res = _make_fake_result("", finish_reason="content_filter", reasoning_tokens=rt)
            elif items[2]["question"] in user_msg:
                pid = _find_pid_containing(user_msg, "harbour slip within thirty days")
                reply = f'ANSWER: Yes.\nQUOTE [{pid}]: "harbour slip within thirty days"'
                res = _make_fake_result(reply, finish_reason="stop", reasoning_tokens=rt)
            elif items[3]["question"] in user_msg:
                res = _make_fake_result("ABSTAIN: BEYOND_CORPUS", finish_reason="stop", reasoning_tokens=rt)
            else:
                res = _make_fake_result("ABSTAIN: UNCLEAR", finish_reason="stop", reasoning_tokens=rt)
            res["reasoning_text"] = thought_marker
            return res

        run_hashes = {
            k: (dev_sha if k == bench_run.DEV_HASH_KEY else "e" * 64)
            for k in bench_run.manifest_hash_paths(1)
        }
        assert bench_run.run_command(
            run_name, "pilot", 1, True,
            arm="B",
            prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_c2",
            manifest_hashes_fn=lambda _r: dict(run_hashes),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        ) == 0
        out_lines: list[str] = []
        assert bench_run.score_command(
            run_name, True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=out_lines.append,
        ) == 0
        raw_pub = (env["public_runs_dir"] / f"{run_name}.json").read_text(encoding="utf-8")
        return json.loads(raw_pub), raw_pub, "\n".join(out_lines)

    # Case 1: no call reports reasoning tokens (6 calls total: D-006-a retries after content_filter).
    pub1, raw1, con1 = _run_and_score("c2-none", [None, None, None, None, None, None])
    assert pub1["counts"]["blocked"] == 1
    assert "blocked=1" in con1
    assert thought_marker not in raw1
    assert thought_marker not in con1
    assert "reasoning_text" not in raw1
    assert "reasoning=not reported" in con1
    assert pub1["counts"]["reasoning_tokens"] is None
    assert pub1["counts"]["reasoning_tokens_calls"] == 0
    assert pub1["summary"]["version_accuracy"]["n_questions"] == 4
    assert pub1["summary"]["multi_version_accuracy"]["n_questions"] == 2
    assert pub1["summary"]["multi_version_accuracy"]["n_replies"] == 2
    by_id1 = {r["item_id"]: r for r in pub1["replies"]}
    q1 = by_id1["D-003-b"]["quotes"][0]
    assert gap_body[q1["start"]:q1["end"]] == gap_phrase
    assert q1["sha256"] == hashlib.sha256(gap_body[q1["start"]:q1["end"]].encode("utf-8")).hexdigest()

    # Case 2: some calls report reasoning tokens (12 + 0 + 28 = 40 across 3 calls).
    pub2, _raw2, con2 = _run_and_score("c2-some", [12, 0, None, None, 28, None])
    assert "reasoning=40 (3 calls)" in con2
    assert pub2["counts"]["reasoning_tokens"] == 40
    assert pub2["counts"]["reasoning_tokens_calls"] == 3


# ---------------------------------------------------------------- C3 blocked replies & flags

class _ScriptedStatusError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str | None = None, body=None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.body = body


class _ScriptedClient:
    def __init__(self, handler):
        from types import SimpleNamespace

        self._handler = handler
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        return self._handler(kwargs["messages"])


def _sdk_like_resp(content: str, finish_reason: str = "stop", *, prompt_tokens: int = 100,
                   completion_tokens: int = 20, model: str = "gpt-oss-120b",
                   cfr: dict | None = None):
    from types import SimpleNamespace

    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, reasoning_content=None),
                finish_reason=finish_reason,
                content_filter_results=cfr,
            )
        ],
        model=model,
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            completion_tokens_details=None,
        ),
        system_fingerprint="fp_c3",
    )


def _blocked_400_exc(partial_text: str, label: str | None, in_tokens: int, out_tokens: int):
    err_msg = f"Response content blocked by label '{label}'." if label else "Blocked."
    body = {
        "model": "gpt-oss-120b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": partial_text},
                "finish_reason": "content_filter",
                "content_filter_results": {"error": {"code": "content_filter", "message": err_msg}},
            }
        ],
        "usage": {"prompt_tokens": in_tokens, "completion_tokens": out_tokens},
    }
    return _ScriptedStatusError("Error code: 400", status_code=400, code=None, body=body)


def test_run_and_score_blocked_retry_partial_dropped_and_counts(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    partial_marker = "invented-partial-reply-c3-marker"
    items = env["items"]
    seen_calls: dict[str, int] = {}

    def handler(messages):
        user_msg = messages[1]["content"]
        if items[0]["question"] in user_msg:
            n = seen_calls.get("D-003-b", 0)
            seen_calls["D-003-b"] = n + 1
            if n == 0:
                raise _blocked_400_exc(partial_marker, "IPNLCitations", 500, 40)
            pid = _find_pid_containing(user_msg, "lantern fee of five per cent")
            reply = f'ANSWER: Yes.\nQUOTE [{pid}]: "lantern fee of five per cent"'
            return _sdk_like_resp(
                reply, prompt_tokens=600, completion_tokens=50,
                cfr={"hate": {"detected": True, "filtered": False}},
            )
        if items[1]["question"] in user_msg:
            # Flag the same category on BOTH calls of one question (counts 2, not 1).
            n = seen_calls.get("D-006-a", 0)
            seen_calls["D-006-a"] = n + 1
            if n == 0:
                return _sdk_like_resp(
                    "not formatted properly", prompt_tokens=10, completion_tokens=5,
                    cfr={"alpha": {"detected": True, "filtered": False}},
                )
            return _sdk_like_resp(
                "ABSTAIN: UNCLEAR", prompt_tokens=12, completion_tokens=6,
                cfr={
                    "alpha": {"detected": True, "filtered": False},
                    "beta": {"detected": True, "filtered": False},
                    "gamma": {"detected": True, "filtered": True},
                },
            )
        return _sdk_like_resp("ABSTAIN: UNCLEAR", prompt_tokens=20, completion_tokens=5)

    client = _ScriptedClient(handler)

    def call_via_real_call_text(messages, *, provider, model, max_tokens, reasoning_effort, cache_dir):
        return llm_call.call_text(
            messages,
            provider=provider,
            model=model,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            cache_dir=cache_dir,
            client=client,
        )

    run_hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "f" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }
    assert bench_run.run_command(
        "c3-retry", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_c3",
        manifest_hashes_fn=lambda _r: dict(run_hashes),
        call_text_fn=call_via_real_call_text, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    assert seen_calls["D-003-b"] == 2
    for saved_file in (env["local_runs_dir"] / "c3-retry").rglob("*.json"):
        assert partial_marker not in saved_file.read_text(encoding="utf-8")

    out_lines: list[str] = []
    assert bench_run.score_command(
        "c3-retry", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=out_lines.append,
    ) == 0

    raw_pub = (env["public_runs_dir"] / "c3-retry.json").read_text(encoding="utf-8")
    pub = json.loads(raw_pub)
    con = "\n".join(out_lines)
    by_id = {r["item_id"]: r for r in pub["replies"]}
    assert by_id["D-003-b"]["outcome"] == "right"
    assert by_id["D-003-b"]["finish_reasons"] == ["content_filter", "stop"]
    assert by_id["D-003-b"]["tokens"]["in_tokens"] == 1100
    assert by_id["D-003-b"]["tokens"]["out_tokens"] == 90
    assert pub["counts"]["blocked"] == 1
    assert pub["counts"]["blocked_by"] == {"IPNLCitations": 1}
    assert pub["counts"]["flagged_not_blocked"] == {"alpha": 2, "beta": 1, "hate": 1}
    assert (
        'Blocked by: {"IPNLCitations": 1}, '
        'flagged but not blocked: {"alpha": 2, "beta": 1, "hate": 1}'
    ) in con
    assert partial_marker not in raw_pub
    assert "lantern fee of five per cent" not in raw_pub
    assert pub["manifest"]["settings"]["content_filter"] == "divergence-quotes"
    # Verify older saved reply missing block_label and flagged still scores.
    old_path = env["local_runs_dir"] / "c3-retry" / "rep1" / "D-003-b.json"
    old_saved = json.loads(old_path.read_text(encoding="utf-8"))
    for call in old_saved["calls"]:
        call.pop("block_label", None)
        call.pop("flagged", None)
    old_path.write_text(json.dumps(old_saved), encoding="utf-8")
    old_lines: list[str] = []
    assert bench_run.score_command(
        "c3-retry", False,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=old_lines.append,
    ) == 0
    assert (
        'Blocked by: {"unknown": 1}, '
        'flagged but not blocked: {"alpha": 2, "beta": 1}'
    ) in "\n".join(old_lines)


def test_run_and_score_blocked_twice_fails_silent_check_failed(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    items = env["items"]
    partial_marker = "invented-twice-partial-marker"
    calls_for_target = {"n": 0}

    def handler(messages):
        user_msg = messages[1]["content"]
        if items[0]["question"] in user_msg:
            calls_for_target["n"] += 1
            if calls_for_target["n"] == 1:
                raise _blocked_400_exc(partial_marker, "LabelB", 300, 25)
            raise _blocked_400_exc(partial_marker, "LabelA", 310, 30)
        return _sdk_like_resp("ABSTAIN: UNCLEAR", prompt_tokens=10, completion_tokens=5)

    client = _ScriptedClient(handler)

    def call_via_real_call_text(messages, *, provider, model, max_tokens, reasoning_effort, cache_dir):
        return llm_call.call_text(
            messages,
            provider=provider,
            model=model,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            cache_dir=cache_dir,
            client=client,
        )

    run_hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "1" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }
    assert bench_run.run_command(
        "c3-twice", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_c3_twice",
        manifest_hashes_fn=lambda _r: dict(run_hashes),
        call_text_fn=call_via_real_call_text, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    for saved_file in (env["local_runs_dir"] / "c3-twice").rglob("*.json"):
        assert partial_marker not in saved_file.read_text(encoding="utf-8")

    out_lines: list[str] = []
    assert bench_run.score_command(
        "c3-twice", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=out_lines.append,
    ) == 0

    raw_pub = (env["public_runs_dir"] / "c3-twice.json").read_text(encoding="utf-8")
    pub = json.loads(raw_pub)
    by_id = {r["item_id"]: r for r in pub["replies"]}
    target = by_id["D-003-b"]
    assert target["failed"] is True
    assert target["outcome"] == "silent"
    assert target["reasons"] == ["CHECK_FAILED"]
    assert target["finish_reasons"] == ["content_filter", "content_filter"]
    assert target["tokens"]["in_tokens"] == 610
    assert target["tokens"]["out_tokens"] == 55
    assert pub["counts"]["blocked"] == 2
    assert pub["counts"]["blocked_by"] == {"LabelA": 1, "LabelB": 1}
    assert list(pub["counts"]["blocked_by"]) == ["LabelA", "LabelB"]
    assert pub["counts"]["flagged_not_blocked"] == {}
    assert 'Blocked by: {"LabelA": 1, "LabelB": 1}, flagged but not blocked: {}' in "\n".join(out_lines)
    assert partial_marker not in raw_pub
    assert "lantern fee" not in raw_pub.lower()


# ---------------------------------------------------------------- C4 J4: other_piece provenance & count

def test_score_quote_from_other_piece_provenance_and_count(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    # Build a long v1 body (> 400 words) so build_passages creates at least two pieces.
    filler = " ".join(f"fillerword{i}" for i in range(1, 420))
    target_phrase = "lantern fee of five per cent"
    long_body = f"901. (1) Harbour rule {filler} {target_phrase} payable monthly."
    stem = "act_1961_901_v1"
    body_path = env["statutes_root"] / "_local_text" / "1961" / f"{stem}.txt"
    raw = long_body.encode("utf-8")
    body_path.write_bytes(raw)
    rec_path = env["statutes_root"] / "records" / f"{stem}.json"
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    rec["body_chars"] = len(long_body)
    rec["body_sha256"] = hashlib.sha256(raw).hexdigest()
    rec_path.write_text(json.dumps(rec, indent=2), encoding="utf-8")

    items = json.loads(json.dumps(env["items"]))
    items[0]["nuggets"] = [{
        "record_id": "act:1961:901:v1",
        "start": long_body.index(target_phrase),
        "end": long_body.index(target_phrase) + len(target_phrase),
    }]
    dev_sha = _write_jsonl(env["dev_path"], items)
    verdicts_obj = verdict_record("dev", dev_sha, {"D-003-b": "yes", "D-006-a": "no", "D-009-b": "yes"})
    vbytes = json_bytes(verdicts_obj)
    env["verdicts_path"].write_bytes(vbytes)
    env["seal_path"].write_text(
        json.dumps({"dev_items_sha256": dev_sha, "dev_verdicts_sha256": hashlib.sha256(vbytes).hexdigest()}),
        encoding="utf-8",
    )

    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    def fake_call(messages, **_kwargs):
        user_msg = messages[-1]["content"]
        if items[0]["question"] in user_msg:
            first_pid = _find_pid_containing(user_msg, "fillerword1 ")
            target_pid = _find_pid_containing(user_msg, target_phrase)
            assert first_pid != target_pid
            return _make_fake_result(f'ANSWER: Yes.\nQUOTE [{first_pid}]: "{target_phrase}"')
        if items[2]["question"] in user_msg:
            pid = _find_pid_containing(user_msg, "harbour slip within thirty days")
            return _make_fake_result(f'ANSWER: Yes.\nQUOTE [{pid}]: "harbour slip within thirty days"')
        return _make_fake_result("ABSTAIN: UNCLEAR")

    run_hashes = {
        k: (dev_sha if k == bench_run.DEV_HASH_KEY else "2" * 64)
        for k in bench_run.manifest_hash_paths(1)
    }
    assert bench_run.run_command(
        "c4-other", "pilot", 1, True,
        arm="B",
        prompt_version=1,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_c4",
        manifest_hashes_fn=lambda _r: dict(run_hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    out_lines: list[str] = []
    assert bench_run.score_command(
        "c4-other", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=out_lines.append,
    ) == 0

    pub = json.loads((env["public_runs_dir"] / "c4-other.json").read_text(encoding="utf-8"))
    by_id = {r["item_id"]: r for r in pub["replies"]}
    q_other = by_id["D-003-b"]["quotes"][0]
    exp_start = long_body.index(target_phrase)
    exp_end = exp_start + len(target_phrase)
    assert by_id["D-003-b"]["outcome"] == "right"
    assert q_other["record_id"] == "act:1961:901:v1"
    assert q_other["other_piece"] is True
    assert q_other["start"] == exp_start
    assert q_other["end"] == exp_end
    assert q_other["sha256"] == hashlib.sha256(long_body[exp_start:exp_end].encode("utf-8")).hexdigest()
    assert by_id["D-009-b"]["quotes"][0]["other_piece"] is False
    assert pub["counts"]["quotes_other_piece"] == 1
    assert "quotes_other_piece=1" in "\n".join(out_lines)


# ---------------------------------------------------------------- P11c Part A: prompt v2 & --prompt

@pytest.mark.parametrize(
    "row",
    PROMPT_FIXTURE_V2["rows"],
    ids=[r["name"] for r in PROMPT_FIXTURE_V2["rows"]],
)
def test_prompt_v2_fixture_row(row: dict):
    replies = list(row["replies"])
    sent: list[list[dict[str, str]]] = []

    def fake_call(messages):
        sent.append(messages)
        rep = replies.pop(0)
        return _make_fake_result(rep["text"], rep["finish_reason"])

    outcome = bench_run.run_one_question(
        row["question"],
        PROMPT_FIXTURE_V2["places"],
        PROMPT_FIXTURE_V2["records"],
        PROMPT_V2,
        fake_call,
    )
    expect = row["expect"]
    assert len(sent) == len(expect["calls"])
    assert sent == expect["calls"]
    assert outcome["first_check"] == expect["first_check"]
    assert outcome["final_check"] == expect["final_check"]
    assert outcome["failed"] == expect["failed"]
    assert outcome["passages"] == expect["passages"]


def test_prompt_v2_fixture_and_diff_from_v1():
    assert len(PROMPT_FIXTURE_V2["rows"]) == 12
    assert PROMPT_FIXTURE_V2["prompt_version"] == 2
    assert set(PROMPT_V1.keys()) == set(PROMPT_V2.keys())
    diff_keys = {k for k in PROMPT_V1 if PROMPT_V1[k] != PROMPT_V2[k]}
    assert diff_keys == {"prompt_version", "message"}
    assert PROMPT_V1["prompt_version"] == 1
    assert PROMPT_V2["prompt_version"] == 2
    expected_sentence = (
        "The law text was checked up to 15 November 2026. "
        "If the question is about a later date, write ABSTAIN: BEYOND_CORPUS."
    )
    assert expected_sentence in PROMPT_V2["message"]


@pytest.mark.parametrize("bad_version", [0, 3, True, "1", None])
def test_invalid_prompt_version_refused(bad_version):
    with pytest.raises(ValueError, match="unknown prompt version"):
        bench_run.load_prompt(bad_version)
    with pytest.raises(ValueError, match="unknown prompt version"):
        bench_run.manifest_hash_paths(bad_version)


def test_load_prompt_refuses_mismatched_file_version(tmp_path):
    bad_prompt = dict(PROMPT_V2)
    bad_prompt["prompt_version"] = 1
    (tmp_path / "prompt_v2.json").write_text(
        json.dumps(bad_prompt, indent=2), encoding="utf-8"
    )
    with pytest.raises(ValueError):
        bench_run.load_prompt(2, prompt_dir=tmp_path)


def test_manifest_hash_paths_and_build_manifest_v2():
    paths1 = bench_run.manifest_hash_paths(1)
    paths2 = bench_run.manifest_hash_paths(2)
    assert len(paths1) == 19
    assert len(paths2) == 19
    assert paths1[5] == "divergence/bench/prompts/prompt_v1.json"
    assert paths2[5] == "divergence/bench/prompts/prompt_v2.json"
    assert "divergence/bench/prompts/prompt_v2.json" not in paths1
    assert "divergence/bench/prompts/prompt_v1.json" not in paths2
    assert tuple(p for i, p in enumerate(paths1) if i != 5) == tuple(
        p for i, p in enumerate(paths2) if i != 5
    )

    manifest = bench_run.build_manifest(
        bench_run.REPO_ROOT,
        "commit_v2",
        "pilot",
        ["D-003-b"],
        1,
        arm="B",
        prompt_version=2,
        started_at="2026-12-29",
    )
    assert tuple(manifest["hashes"].keys()) == paths2
    assert manifest["hashes"]["divergence/bench/prompts/prompt_v2.json"] == sha256_lf(
        bench_run.PROMPT_DIR / "prompt_v2.json"
    )
    assert manifest["settings"]["prompt_version"] == 2


def test_cli_prompt_switch(monkeypatch):
    calls: list[tuple] = []

    def spy_run(name, questions_set, repeats, live, *, arm, prompt_version):
        calls.append((name, questions_set, repeats, live, arm, prompt_version))
        return 0

    monkeypatch.setattr(bench_run, "run_command", spy_run)

    with pytest.raises(SystemExit) as exc_missing:
        bench_run.main(["run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--arm", "B"])
    assert exc_missing.value.code == 2
    assert calls == []

    with pytest.raises(SystemExit) as exc_bad:
        bench_run.main([
            "run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "3", "--arm", "B",
        ])
    assert exc_bad.value.code == 2
    assert calls == []

    rc = bench_run.main([
        "run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "2", "--arm", "B",
    ])
    assert rc == 0
    assert calls == [("cli-test", "pilot", 1, False, "B", 2)]


def test_prompt_v2_run_mismatch_and_score(tmp_path, monkeypatch):
    env = _setup_mini_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    dry_lines: list[str] = []
    assert bench_run.run_command(
        "p2-test", "pilot", 1, False,
        arm="B",
        prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        emit=dry_lines.append,
    ) == 0
    assert any("prompt=v2" in ln for ln in dry_lines)

    seen_user_messages: list[str] = []

    def fake_call(messages, **_kwargs):
        seen_user_messages.append(messages[1]["content"])
        return _make_fake_result("ABSTAIN: UNCLEAR")

    same_hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "a" * 64)
        for k in bench_run.manifest_hash_paths(2)
    }
    live_lines: list[str] = []
    assert bench_run.run_command(
        "p2-test", "pilot", 1, True,
        arm="B",
        prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_p2",
        manifest_hashes_fn=lambda _r: dict(same_hashes),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=live_lines.append,
    ) == 0
    assert any("prompt=v2" in ln for ln in live_lines)
    assert len(seen_user_messages) == 5
    assert all("CHECKS BEFORE YOU ANSWER" in msg for msg in seen_user_messages)

    with pytest.raises(ValueError, match="manifest mismatch in settings"):
        bench_run.run_command(
            "p2-test", "pilot", 1, True,
            arm="B",
            prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_p2",
            manifest_hashes_fn=lambda _r: dict(same_hashes),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        )
    assert len(seen_user_messages) == 5

    score_lines: list[str] = []
    assert bench_run.score_command(
        "p2-test", False,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=score_lines.append,
    ) == 0
    assert "Prompt: v2" in score_lines
    prompt_idx = score_lines.index("Prompt: v2")
    assert score_lines[prompt_idx + 1].startswith("Scorer at run:")
