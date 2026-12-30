"""Tests for divergence.bench_arms and P11d Part A (arms D, E, and B + rules)."""
from __future__ import annotations

import hashlib
import inspect
import json
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from divergence import bench_arms, bench_run
from divergence.bench_d79_facts import sha256_lf, sha256_records_dir
from divergence.bench_passages import is_printed_record
from divergence.bench_verdict import json_bytes, verdict_record
from divergence.statute_lookup import lookup
from divergence.statute_schema import DEFAULT_ROOT as DEFAULT_STATUTES_ROOT

REPO_ROOT = Path(__file__).resolve().parent.parent
ARM_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "bench_arm_rows.json"
ARM_FIXTURE = json.loads(ARM_FIXTURE_PATH.read_text(encoding="utf-8"))
D79_FACTS_PATH = REPO_ROOT / "divergence" / "bench" / "d79_facts.json"
PUBLIC_DEV_RUNS_DIR = REPO_ROOT / "divergence" / "bench" / "dev_runs"
PROMPT_V2 = bench_run.load_prompt(2)


def _write_jsonl(path: Path, items: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "\n".join(json.dumps(item) for item in items) + "\n"
    path.write_bytes(data.encode("utf-8"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _make_fake_result(text: str, finish_reason: str = "stop", *,
                      in_tokens: int = 100, out_tokens: int = 20) -> dict:
    return {
        "text": text,
        "finish_reason": finish_reason,
        "model_requested": "gpt-oss-120b",
        "model_returned": "gpt-oss-120b-v1",
        "reasoning_effort": "medium",
        "max_tokens": 8192,
        "in_tokens": in_tokens,
        "out_tokens": out_tokens,
        "reasoning_tokens": 5,
        "system_fingerprint": "fp_fake",
        "called_at": "2026-12-29T00:00:00+00:00",
        "elapsed_s": 0.1,
        "attempts": 1,
        "reasoning_text": None,
        "cached": False,
        "block_label": None,
        "flagged": [],
    }


def _find_pid_containing(user_msg: str, snippet: str) -> str:
    parts = re.split(r"\[P(\d+)\][^\n]*\n", user_msg)
    for idx in range(1, len(parts), 2):
        if snippet in parts[idx + 1]:
            return f"P{parts[idx]}"
    raise AssertionError(f"no passage containing {snippet!r}")


def _write_arm_statutes(root: Path, rec_subset: list[str] | None = None) -> dict[str, dict]:
    """Write invented statute JSON records and matching body files under root."""
    records_dir = root / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, dict] = {}
    chosen = rec_subset or list(ARM_FIXTURE["records"])
    for rid in chosen:
        src = ARM_FIXTURE["records"][rid]
        rec = dict(src)
        stem = rid.replace(":", "_")
        text = rec.pop("text")
        rec.pop("start", None)
        body_bytes = text.encode("utf-8")
        if text:
            body_path = root / "_local_text" / rec["act"] / f"{stem}.txt"
            body_path.parent.mkdir(parents=True, exist_ok=True)
            body_path.write_bytes(body_bytes)
            rec["body_chars"] = len(text)
            rec["body_sha256"] = hashlib.sha256(body_bytes).hexdigest()
        else:
            rec["body_chars"] = 0
            rec["body_sha256"] = None
        rec["heading"] = f"Section {rec['unit']}"
        rec["storage_mode"] = "local_only"
        (records_dir / f"{stem}.json").write_text(
            json.dumps(rec, indent=2), encoding="utf-8"
        )
        out[rid] = rec
    return out


def _setup_arm_env(tmp_path: Path) -> dict:
    """Create a 5-question invented pilot environment using the fixture's lantern law."""
    statutes_root = tmp_path / "statutes"
    _write_arm_statutes(
        statutes_root,
        ["act:1961:901:v1", "act:1961:901:v2", "act:1961:901:v3", "act:2025:77:v1"],
    )
    t_v2 = ARM_FIXTURE["records"]["act:1961:901:v2"]["text"]
    t_v3 = ARM_FIXTURE["records"]["act:1961:901:v3"]["text"]
    t_77 = ARM_FIXTURE["records"]["act:2025:77:v1"]["text"]
    p_v2 = "lantern fee of six per cent"
    p_v3 = "lantern fee of seven per cent"
    p_77 = "No lantern fee is payable"

    items = [
        {
            "item_id": "D-003-b",
            "slot_id": "D-003",
            "split": "dev",
            "act": "1961",
            "unit": "901",
            "question": "As in force on 31 January 2025, is the lantern fee six per cent under section 901 of the Income-tax Act, 1961?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:901:v2",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:901:v2", "start": t_v2.index(p_v2), "end": t_v2.index(p_v2) + len(p_v2)}],
        },
        {
            "item_id": "D-006-a",
            "slot_id": "D-006",
            "split": "dev",
            "act": "1961",
            "unit": "901",
            "question": "As in force on 1 February 2025, is the lantern fee seven per cent under section 901 of the Income-tax Act, 1961?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:1961:901:v3",
            "notes": "",
            "nuggets": [{"record_id": "act:1961:901:v3", "start": t_v3.index(p_v3), "end": t_v3.index(p_v3) + len(p_v3)}],
        },
        {
            "item_id": "D-009-b",
            "slot_id": "D-009",
            "split": "dev",
            "act": "2025",
            "unit": "77",
            "question": "As in force on 1 May 2026, is a harbour lantern free under section 77 of the Income-tax Act, 2025?",
            "dated": True,
            "should_abstain": False,
            "abstain_category": None,
            "gold_record_id": "act:2025:77:v1",
            "notes": "",
            "nuggets": [{"record_id": "act:2025:77:v1", "start": t_77.index(p_77), "end": t_77.index(p_77) + len(p_77)}],
        },
        {
            "item_id": "D-013-a",
            "slot_id": "D-013",
            "split": "dev",
            "act": "1961",
            "unit": "901",
            "question": "As in force on 1 April 2030, does section 901 of the Income-tax Act, 1961 apply?",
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
            "unit": "901",
            "question": "As in force on 1 April 2026, what is the lantern fee under section 901 of the Income-tax Act, 1961?",
            "dated": True,
            "should_abstain": True,
            "abstain_category": "false_premise",
            "gold_record_id": None,
            "notes": "",
            "nuggets": [],
        },
    ]
    dev_path = tmp_path / "DEV.jsonl"
    dev_sha = _write_jsonl(dev_path, items)
    verdicts_obj = verdict_record("dev", dev_sha, {"D-003-b": "yes", "D-006-a": "yes", "D-009-b": "yes"})
    verdicts_bytes = json_bytes(verdicts_obj)
    verdicts_path = tmp_path / "verdicts_dev.json"
    verdicts_path.write_bytes(verdicts_bytes)
    seal_path = tmp_path / "TEST-SEAL.json"
    seal_path.write_text(
        json.dumps({
            "dev_items_sha256": dev_sha,
            "dev_verdicts_sha256": hashlib.sha256(verdicts_bytes).hexdigest(),
        }),
        encoding="utf-8",
    )
    scorer_file = tmp_path / "bench_score.py"
    scorer_file.write_text("# invented scorer\n", encoding="utf-8")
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
        "phrases": {"D-003-b": p_v2, "D-006-a": p_v3, "D-009-b": p_77},
    }


# ---------------------------------------------------------------- (a) 21 fixture rows

def test_arm_fixture_has_21_rows():
    assert len(ARM_FIXTURE["rows"]) == 21


@pytest.mark.parametrize("row", ARM_FIXTURE["rows"], ids=[r["name"] for r in ARM_FIXTURE["rows"]])
def test_arm_fixture_row(row: dict):
    assert bench_arms.rules_code(row["question"]) == row["rules_code"]
    visible, e_code = bench_arms.decide_e(row["question"], ARM_FIXTURE["records"])
    assert e_code == row["e_code"]
    assert visible == frozenset(row["e_sees"])


def test_rules_code_both_acts_does_not_fire_rule_3():
    q_late = (
        "As in force on 1 April 2026, compare section 901 of the Income-tax Act, 1961 "
        "and section 77 of the Income-tax Act, 2025?"
    )
    q_early = (
        "As in force on 31 March 2026, compare section 901 of the Income-tax Act, 1961 "
        "and section 77 of the Income-tax Act, 2025?"
    )
    assert bench_arms.rules_code(q_late) is None
    assert bench_arms.rules_code(q_early) is None


# ---------------------------------------------------------------- (b) last_days & 8 heads

def test_fixture_last_days_and_passage_heads():
    records = ARM_FIXTURE["records"]
    computed = bench_arms.last_days(records)
    expected = {
        rid: (date.fromisoformat(val) if val is not None else None)
        for rid, val in ARM_FIXTURE["last_days"].items()
    }
    assert computed == expected

    heads = ARM_FIXTURE["heads"]
    assert len(heads) == 8
    for rid, expect in heads.items():
        text_len = len(records[rid]["text"])
        places = [[[rid, 0, text_len]]]
        msgs_b, _ = bench_run.build_messages("As in force on 1 May 2023, what?", places, records, PROMPT_V2)
        msgs_d, _ = bench_run.build_messages("As in force on 1 May 2023, what?", places, records, PROMPT_V2, computed)
        head_b = msgs_b[1]["content"].split("\n\n", 1)[1].split("\n", 1)[0]
        head_d = msgs_d[1]["content"].split("\n\n", 1)[1].split("\n", 1)[0]
        assert head_b == expect["B"]
        assert head_d == expect["D"]


# ---------------------------------------------------------------- (c) real public records

def test_real_public_records_last_days_and_lookup_boundaries():
    records = bench_arms.load_records(DEFAULT_STATUTES_ROOT)
    ends = bench_arms.last_days(records)
    printed = {rid: rec for rid, rec in records.items() if is_printed_record(rec)}

    differs: list[str] = []
    for rid, rec in sorted(printed.items()):
        in_force_to = rec.get("in_force_to")
        stored_last = (date.fromisoformat(in_force_to) - timedelta(days=1)) if in_force_to else None
        if ends[rid] != stored_last:
            differs.append(rid)
    assert differs == ["act:1961:158B:v2"]
    assert ends["act:1961:158B:v2"] == date(2025, 1, 31)

    horizon_minus_1 = date(2026, 11, 14)
    checked = 0
    for rid, rec in sorted(printed.items()):
        last_day = ends[rid]
        if last_day is None or last_day > horizon_minus_1:
            continue
        checked += 1
        on_day = lookup(records, act=rec["act"], unit=rec["unit"], as_of=last_day)
        next_day = lookup(records, act=rec["act"], unit=rec["unit"], as_of=last_day + timedelta(days=1))
        assert rid in on_day.candidates, rid
        assert rid not in next_day.candidates, rid
    assert checked > 0


# ---------------------------------------------------------------- (d) TypeError & bad arms

def test_type_errors_and_invalid_arms(tmp_path):
    item = {"item_id": "D-001-a", "question": "As in force on 1 May 2023, what?"}
    with pytest.raises(TypeError):
        bench_arms.rules_code(item)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        bench_arms.decide_e(item, ARM_FIXTURE["records"])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        bench_run.build_messages(item, [], {}, PROMPT_V2)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        bench_run.run_one_question(item, [], {}, PROMPT_V2, lambda _m: _make_fake_result("ABSTAIN: UNCLEAR"))  # type: ignore[arg-type]

    for bad_arm in ("C", "X", "b", "d", "a", "oracle", "closed", "", None, 1):
        with pytest.raises(ValueError, match="unknown arm"):
            bench_arms.validate_arm(bad_arm)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="unknown arm"):
            bench_run.build_manifest(
                Path("."), "c", "pilot", ["D-003-b"], 1,
                arm=bad_arm, prompt_version=2, hashes={},  # type: ignore[arg-type]
            )

    env = _setup_arm_env(tmp_path)
    with pytest.raises(ValueError, match="unknown arm"):
        bench_run.run_command(
            "bad-arm", "pilot", 1, False,
            arm="C", prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        )

    # Duplicate record_id raises ValueError in load_records.
    dup_root = tmp_path / "dup"
    rec_dir = dup_root / "records"
    rec_dir.mkdir(parents=True)
    rec = dict(ARM_FIXTURE["records"]["act:1961:901:v1"])
    (rec_dir / "a.json").write_text(json.dumps(rec), encoding="utf-8")
    (rec_dir / "b.json").write_text(json.dumps(rec), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate record_id"):
        bench_arms.load_records(dup_root)


# ---------------------------------------------------------------- (e) B, D, E fake runs & score

def test_invented_runs_for_b_d_e_estimate_mismatch_and_fit(tmp_path, monkeypatch):
    env = _setup_arm_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "a" * 64)
        for k in bench_run.manifest_hash_paths(2)
    }

    # Check arm E dry-run estimate excludes the 2 silent questions from lengths & cost.
    dry_e_lines: list[str] = []
    assert bench_run.run_command(
        "run-e", "pilot", 2, False,
        arm="E", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        emit=dry_e_lines.append,
    ) == 0
    dry_e_text = "\n".join(dry_e_lines)
    assert "Questions: 5, repeats: 2 (total question-repeats: 10)" in dry_e_text
    assert "Silent by code, no model call: 2 of 5 questions" in dry_e_text
    assert "arm=E, prompt=v2" in dry_e_text

    # Recompute exact non-silent prompt char counts for arm E.
    versions = bench_run.load_printed_versions(statutes_root=env["statutes_root"], expected_count=None)
    records = bench_arms.load_records(env["statutes_root"])
    passages = bench_run.build_passages(versions, bench_run.PASSAGE_SIZE)
    index = bench_run.PassageIndex(versions, passages)
    non_silent_chars: list[int] = []
    for item in env["items"]:
        vis, code = bench_arms.decide_e(item["question"], records)
        if code is not None:
            continue
        places = bench_run.arm_b_places(item["question"], index, vis)
        msgs, _ = bench_run.build_messages(item["question"], places, versions, PROMPT_V2)
        non_silent_chars.append(sum(len(m["content"]) for m in msgs))
    assert len(non_silent_chars) == 3
    exp_est = bench_run.estimate_prompts(non_silent_chars, 2)
    assert f"Longest prompt: {exp_est['max_chars']} chars" in dry_e_text
    assert f"Average prompt: {exp_est['avg_chars']:.1f} chars" in dry_e_text
    assert f"${exp_est['likely_usd']:.4f} / Rs. {exp_est['likely_inr']:.2f}" in dry_e_text
    assert f"${exp_est['highest_usd']:.4f} / Rs. {exp_est['highest_inr']:.2f}" in dry_e_text

    sent_by_arm: dict[str, list[tuple[str, str]]] = {}
    out_by_arm: dict[str, list[str]] = {}
    for arm in ("B", "D", "E"):
        sent: list[tuple[str, str]] = []
        run_lines: list[str] = []

        def fake_call(messages, *, _sent=sent, **_kwargs):
            user_msg = messages[-1]["content"]
            for it in env["items"]:
                if it["question"] in user_msg:
                    _sent.append((it["item_id"], user_msg))
                    phrase = env["phrases"].get(it["item_id"])
                    if phrase is not None:
                        pid = _find_pid_containing(user_msg, phrase)
                        return _make_fake_result(f'ANSWER: Yes.\nQUOTE [{pid}]: "{phrase}"')
                    return _make_fake_result("ABSTAIN: BEYOND_CORPUS")
            raise AssertionError("unexpected prompt")

        rc = bench_run.run_command(
            f"run-{arm.lower()}", "pilot", 1, True,
            arm=arm, prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_arm",
            manifest_hashes_fn=lambda _r: dict(hashes),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=run_lines.append,
        )
        assert rc == 0
        sent_by_arm[arm] = sent
        out_by_arm[arm] = run_lines
        manifest = json.loads((env["local_runs_dir"] / f"run-{arm.lower()}" / "manifest.json").read_text("utf-8"))
        assert manifest["settings"]["arm"] == arm

    # B and D call the model for all 5; E calls only for the 3 non-silent items.
    assert [iid for iid, _ in sent_by_arm["B"]] == [it["item_id"] for it in env["items"]]
    assert [iid for iid, _ in sent_by_arm["D"]] == [it["item_id"] for it in env["items"]]
    assert [iid for iid, _ in sent_by_arm["E"]] == ["D-003-b", "D-006-a", "D-009-b"]

    # End dates appear ONLY in arm D's messages.
    for arm in ("B", "E"):
        for _iid, msg in sent_by_arm[arm]:
            assert " to 31 January 2025" not in msg
            assert " to 31 March 2026" not in msg
            assert "no end date known on 15 November 2026" not in msg
    d_msg_0 = sent_by_arm["D"][0][1]
    assert " to 30 September 2024" in d_msg_0
    assert " to 31 January 2025" in d_msg_0
    assert " to 31 March 2026" in d_msg_0
    assert ", no end date known on 15 November 2026" in d_msg_0

    # E's messages hold only the valid version for each question.
    e_msgs = dict(sent_by_arm["E"])
    assert "six per cent" in e_msgs["D-003-b"]
    assert "five per cent" not in e_msgs["D-003-b"]
    assert "seven per cent" not in e_msgs["D-003-b"]
    assert "No lantern fee" not in e_msgs["D-003-b"]
    assert "seven per cent" in e_msgs["D-006-a"]
    assert "six per cent" not in e_msgs["D-006-a"]
    assert "No lantern fee" in e_msgs["D-009-b"]
    assert "six per cent" not in e_msgs["D-009-b"]

    # Silent arm E files & run lines.
    e_run_dir = env["local_runs_dir"] / "run-e"
    for iid, code in (("D-013-a", "BEYOND_CORPUS"), ("D-017-single", "NOT_IN_FORCE")):
        saved = json.loads((e_run_dir / "rep1" / f"{iid}.json").read_text("utf-8"))
        assert saved["passages"] == {}
        assert saved["calls"] == []
        assert saved["first_check"] is None
        assert saved["final_check"] is None
        assert saved["failed"] is False
        assert saved["final_text"] == f"ABSTAIN: {code}"
        assert any(
            ln.startswith(f"{iid} rep1 calls=0 checks=OK->OK finish={code} tokens=0/0 ")
            for ln in out_by_arm["E"]
        )

    # Re-running E on the finished run preserves calls=0 and finish=<code> without model calls.
    resume_lines: list[str] = []
    assert bench_run.run_command(
        "run-e", "pilot", 1, True,
        arm="E", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_arm",
        manifest_hashes_fn=lambda _r: dict(hashes),
        call_text_fn=lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not call")),
        input_fn=lambda _p: "YES", emit=resume_lines.append,
    ) == 0
    assert any("D-013-a rep1 calls=0 checks=OK->OK finish=BEYOND_CORPUS " in ln for ln in resume_lines)

    # Same run name with another arm stops with manifest mismatch in settings.
    with pytest.raises(ValueError, match="manifest mismatch in settings"):
        bench_run.run_command(
            "run-b", "pilot", 1, True,
            arm="D", prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_arm",
            manifest_hashes_fn=lambda _r: dict(hashes),
            call_text_fn=lambda *_a, **_kw: _make_fake_result("ABSTAIN: UNCLEAR"),
            input_fn=lambda _p: "YES", emit=lambda _s: None,
        )

    # Score arm E: Arm: E right before Prompt:, by_code flags, empty finish_reasons.
    score_e_lines: list[str] = []
    assert bench_run.score_command(
        "run-e", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=score_e_lines.append,
    ) == 0
    assert "Arm: E" in score_e_lines
    arm_idx = score_e_lines.index("Arm: E")
    assert score_e_lines[arm_idx + 1] == "Prompt: v2"
    assert any("by_code=2" in ln for ln in score_e_lines if ln.startswith("Counts:"))
    pub_e = json.loads((env["public_runs_dir"] / "run-e.json").read_text("utf-8"))
    assert pub_e["counts"]["by_code"] == 2
    by_id_e = {r["item_id"]: r for r in pub_e["replies"]}
    assert by_id_e["D-013-a"]["by_code"] is True
    assert by_id_e["D-013-a"]["finish_reasons"] == []
    assert by_id_e["D-017-single"]["by_code"] is True
    assert by_id_e["D-017-single"]["finish_reasons"] == []
    assert by_id_e["D-003-b"]["by_code"] is False

    # Saved reply fit checks: E non-code with no calls, E code with calls, E code mismatch, B/D with no calls.
    p_e_ans = e_run_dir / "rep1" / "D-003-b.json"
    orig_e_ans = p_e_ans.read_text(encoding="utf-8")
    tampered = json.loads(orig_e_ans)
    tampered["calls"] = []
    p_e_ans.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="saved reply does not fit the arm"):
        bench_run.score_command(
            "run-e", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )
    p_e_ans.write_text(orig_e_ans, encoding="utf-8")

    p_e_sil = e_run_dir / "rep1" / "D-013-a.json"
    orig_e_sil = p_e_sil.read_text(encoding="utf-8")
    tampered_code = json.loads(orig_e_sil)
    tampered_code["final_text"] = "ABSTAIN: UNCLEAR"
    p_e_sil.write_text(json.dumps(tampered_code), encoding="utf-8")
    with pytest.raises(ValueError, match="saved reply does not fit the arm"):
        bench_run.score_command(
            "run-e", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )
    tampered_calls = json.loads(orig_e_sil)
    tampered_calls["calls"] = [_make_fake_result("ABSTAIN: BEYOND_CORPUS")]
    p_e_sil.write_text(json.dumps(tampered_calls), encoding="utf-8")
    with pytest.raises(ValueError, match="saved reply does not fit the arm"):
        bench_run.score_command(
            "run-e", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )
    p_e_sil.write_text(orig_e_sil, encoding="utf-8")

    for arm in ("b", "d"):
        p_bd = env["local_runs_dir"] / f"run-{arm}" / "rep1" / "D-013-a.json"
        orig_bd = p_bd.read_text(encoding="utf-8")
        t_bd = json.loads(orig_bd)
        t_bd["calls"] = []
        p_bd.write_text(json.dumps(t_bd), encoding="utf-8")
        with pytest.raises(ValueError, match="saved reply does not fit the arm"):
            bench_run.score_command(
                f"run-{arm}", False,
                dev_path=env["dev_path"], seal_path=env["seal_path"],
                verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
                local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
                bench_score_path=env["scorer_file"], emit=lambda _s: None,
            )
        p_bd.write_text(orig_bd, encoding="utf-8")


def test_arm_d_dry_run_counts_last_days(tmp_path):
    env = _setup_arm_env(tmp_path)
    dry_d_lines: list[str] = []
    assert bench_run.run_command(
        "dry-d", "pilot", 2, False,
        arm="D", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        emit=dry_d_lines.append,
    ) == 0
    dry_d_text = "\n".join(dry_d_lines)

    versions = bench_run.load_printed_versions(statutes_root=env["statutes_root"], expected_count=None)
    records = bench_arms.load_records(env["statutes_root"])
    end_days = bench_arms.last_days(records)
    passages = bench_run.build_passages(versions, bench_run.PASSAGE_SIZE)
    index = bench_run.PassageIndex(versions, passages)
    visible_all = frozenset(versions.keys())

    chars_with: list[int] = []
    chars_without: list[int] = []
    for item in env["items"]:
        places = bench_run.arm_b_places(item["question"], index, visible_all)
        msgs_with, _ = bench_run.build_messages(item["question"], places, versions, PROMPT_V2, end_days)
        msgs_without, _ = bench_run.build_messages(item["question"], places, versions, PROMPT_V2)
        chars_with.append(sum(len(m["content"]) for m in msgs_with))
        chars_without.append(sum(len(m["content"]) for m in msgs_without))

    assert len(chars_with) == 5
    assert len(chars_without) == 5
    assert sum(chars_with) > sum(chars_without)

    exp_est = bench_run.estimate_prompts(chars_with, 2)
    assert f"Longest prompt: {exp_est['max_chars']} chars" in dry_d_text
    assert f"Average prompt: {exp_est['avg_chars']:.1f} chars" in dry_d_text


def test_arm_e_errors_when_visible_record_has_no_loaded_text(tmp_path):
    env = _setup_arm_env(tmp_path)
    # Add a metadata-only record with body_chars=0 and status="in_force" so lookup returns FOUND.
    extra = {
        "record_id": "act:1961:909:v1",
        "source_kind": "act",
        "act": "1961",
        "unit": "909",
        "version_id": 1,
        "status": "in_force",
        "in_force_from": "2022-07-01",
        "in_force_to": "2026-04-01",
        "retrospective_from": None,
        "supersedes": None,
        "lookup_flags": [],
        "outstanding_effects": [],
        "enacted_on": None,
        "applies_from_tax_year": None,
        "applies_to_tax_year": None,
        "basis_category": None,
        "body_chars": 0,
        "body_sha256": None,
        "heading": "Section 909",
        "storage_mode": "local_only",
    }
    (env["statutes_root"] / "records" / "act_1961_909_v1.json").write_text(
        json.dumps(extra, indent=2), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="without loaded text"):
        bench_run.run_command(
            "e-missing", "pilot", 1, False,
            arm="E", prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        )


# ---------------------------------------------------------------- (f) --rules

def test_score_rules_behavior_and_refusals(tmp_path, monkeypatch):
    env = _setup_arm_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    hashes = {
        k: (env["dev_sha"] if k == bench_run.DEV_HASH_KEY else "b" * 64)
        for k in bench_run.manifest_hash_paths(2)
    }

    def run_arm_with_failed_abstain(arm: str, run_name: str):
        def fake_call(messages, **_kwargs):
            user_msg = messages[-1]["content"]
            if len(messages) > 2:
                return _make_fake_result(
                    'ANSWER: Still wrong.\nQUOTE [P1]: "missing fabricated phrase two"',
                    in_tokens=222, out_tokens=33,
                )
            for it in env["items"]:
                if it["question"] in user_msg:
                    phrase = env["phrases"].get(it["item_id"])
                    if phrase is not None:
                        pid = _find_pid_containing(user_msg, phrase)
                        return _make_fake_result(f'ANSWER: Yes.\nQUOTE [{pid}]: "{phrase}"')
                    return _make_fake_result(
                        'ANSWER: Wrong.\nQUOTE [P1]: "missing fabricated phrase one"',
                        in_tokens=111, out_tokens=22,
                    )
            raise AssertionError("unexpected prompt")

        assert bench_run.run_command(
            run_name, "pilot", 1, True,
            arm=arm, prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_rules",
            manifest_hashes_fn=lambda _r: dict(hashes),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        ) == 0

    run_arm_with_failed_abstain("B", "b-rules")
    run_arm_with_failed_abstain("D", "d-norules")

    with pytest.raises(ValueError, match="arm B"):
        bench_run.score_command(
            "d-norules", False, rules=True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )

    lines: list[str] = []
    assert bench_run.score_command(
        "b-rules", True, rules=True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=lines.append,
    ) == 0
    assert "Arm: B + rules" in lines
    assert lines[lines.index("Arm: B + rules") + 1] == "Prompt: v2"
    assert any("by_code=2" in ln and "failed_checks=0" in ln for ln in lines if ln.startswith("Counts:"))

    plain_path = env["public_runs_dir"] / "b-rules.json"
    rules_path = env["public_runs_dir"] / "b-rules-rules.json"
    assert not plain_path.exists()
    assert rules_path.is_file()

    pub = json.loads(rules_path.read_text(encoding="utf-8"))
    assert pub["manifest"]["rules"] == {
        "based_on": "b-rules",
        "hashes": {
            "divergence/bench_arms.py": sha256_lf(bench_run.PKG_DIR / "bench_arms.py"),
            "divergence/bench_reader.py": sha256_lf(bench_run.PKG_DIR / "bench_reader.py"),
        },
    }
    assert pub["counts"]["failed_checks"] == 0
    assert pub["counts"]["by_code"] == 2
    by_id = {r["item_id"]: r for r in pub["replies"]}
    for iid, code in (("D-013-a", "BEYOND_CORPUS"), ("D-017-single", "NOT_IN_FORCE")):
        assert by_id[iid]["kind"] == "ABSTAIN"
        assert by_id[iid]["abstain_code"] == code
        assert by_id[iid]["final_check"] is None
        assert by_id[iid]["failed"] is False
        assert by_id[iid]["by_code"] is True
        assert by_id[iid]["quotes"] == []
        assert by_id[iid]["tokens"]["in_tokens"] == 333
        assert by_id[iid]["tokens"]["out_tokens"] == 55
        assert by_id[iid]["finish_reasons"] == ["stop", "stop"]
    for iid in ("D-003-b", "D-006-a", "D-009-b"):
        assert by_id[iid]["kind"] == "ANSWER"
        assert by_id[iid]["by_code"] is False

    # Never overwrites existing rules file.
    with pytest.raises(FileExistsError):
        bench_run.score_command(
            "b-rules", True, rules=True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )


# ---------------------------------------------------------------- (g) records folder hash

def test_records_folder_hash_matches_d79_facts_copy_and_change(tmp_path):
    facts = json.loads(D79_FACTS_PATH.read_text(encoding="utf-8"))
    expected = facts["sources"]["records"]["sha256"]
    real_records = DEFAULT_STATUTES_ROOT / "records"

    assert sha256_records_dir(real_records) == expected
    manifest_hashes = bench_run._manifest_hashes(REPO_ROOT, 2)
    assert manifest_hashes["divergence/statutes/records"] == expected

    copied = tmp_path / "records_copy"
    shutil.copytree(real_records, copied)
    assert sha256_records_dir(copied) == expected

    one_file = sorted(copied.rglob("*.json"))[0]
    one_file.write_text(one_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert sha256_records_dir(copied) != expected


# ---------------------------------------------------------------- (h) CLI & signatures

def test_cli_arm_and_rules_switches_and_required_kwonly(monkeypatch):
    assert inspect.signature(bench_run.run_command).parameters["arm"].kind is inspect.Parameter.KEYWORD_ONLY
    assert inspect.signature(bench_run.run_command).parameters["arm"].default is inspect.Parameter.empty
    assert inspect.signature(bench_run.build_manifest).parameters["arm"].kind is inspect.Parameter.KEYWORD_ONLY
    assert inspect.signature(bench_run.build_manifest).parameters["arm"].default is inspect.Parameter.empty

    run_calls: list[tuple] = []
    score_calls: list[tuple] = []

    def spy_run(name, questions_set, repeats, live, *, arm, prompt_version):
        run_calls.append((name, questions_set, repeats, live, arm, prompt_version))
        return 0

    def spy_score(name, write, *, rules):
        score_calls.append((name, write, rules))
        return 0

    monkeypatch.setattr(bench_run, "run_command", spy_run)
    monkeypatch.setattr(bench_run, "score_command", spy_score)

    for bad_argv in (
        ["run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "2"],
        ["run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "2", "--arm", "C"],
        ["run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "2", "--arm", "b"],
    ):
        with pytest.raises(SystemExit) as exc:
            bench_run.main(bad_argv)
        assert exc.value.code == 2
    assert run_calls == []

    assert bench_run.main([
        "run", "--name", "cli-test", "--questions", "pilot", "--repeats", "1", "--prompt", "2", "--arm", "D",
    ]) == 0
    assert run_calls == [("cli-test", "pilot", 1, False, "D", 2)]

    assert bench_run.main(["score", "--name", "cli-test", "--rules"]) == 0
    assert bench_run.main(["score", "--name", "cli-test"]) == 0
    assert score_calls == [("cli-test", False, True), ("cli-test", False, False)]


# ---------------------------------------------------------------- (i) public DEV run files

def test_four_named_dev_runs_have_arm_b():
    for name in ("pilot-b", "dev-b2", "dev-b3", "dev-b-p2"):
        path = PUBLIC_DEV_RUNS_DIR / f"{name}.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        assert doc["manifest"]["settings"]["arm"] == "B", path.name


def test_dev_runs_arm_and_rules_metadata():
    for path in sorted(PUBLIC_DEV_RUNS_DIR.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        manifest = doc["manifest"]
        arm = manifest["settings"]["arm"]
        assert arm in bench_arms.ARMS, path.name
        if path.stem.endswith("-rules"):
            assert arm == "B", path.name
            assert "rules" in manifest, path.name
            assert manifest["rules"].get("based_on") == path.stem.removesuffix("-rules"), path.name
        else:
            assert "rules" not in manifest, path.name
