"""Tests for P11e Part A: arms A, ORACLE, CLOSED, closed-book prompt/scorer, coverage, rescore-check."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path

import pytest

from divergence import bench_arms, bench_oracle, bench_run, bench_score
from divergence.bench_passages import DEFAULT_STATUTES_ROOT, PassageIndex, build_passages, load_printed_versions
from divergence.bench_verdict import json_bytes, verdict_record

PROMPT_V2_PATH = bench_run.PROMPT_DIR / "prompt_v2.json"
PROMPT_V2_CLOSED_PATH = bench_run.PROMPT_DIR / "prompt_v2_closed.json"
PROMPT_V2 = bench_run.load_prompt(2)
PROMPT_V2_CLOSED = bench_run.load_prompt(2, arm="CLOSED")

# Prompt-2 SHA-256 hashes computed on base commit d36f793 (A0, before P11e edits).
BASE_D36F793_PROMPT_HASHES = {
    "B": "3a7e0fe28f570b89b246e5e2d9e5b2aca330a8beab92f67efb08069fff781b87",
    "D": "0b1a251b69b7f5a56e13d0de45c119cac50c6b99e7258b9ca09a83e3ec1a8cbb",
    "E": "d6f0b71f984361e01c10886c25b5debaf12c7879f77f0f26dc26dde8da15188b",
}


def _write_jsonl(path: Path, items: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "\n".join(json.dumps(item) for item in items) + "\n"
    path.write_bytes(data.encode("utf-8"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _make_fake_result(
    text: str,
    finish_reason: str = "stop",
    *,
    in_tokens: int = 100,
    out_tokens: int = 20,
) -> dict:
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
        "called_at": "2026-12-30T00:00:00+00:00",
        "elapsed_s": 0.1,
        "attempts": 1,
        "reasoning_text": None,
        "cached": False,
        "block_label": None,
        "flagged": [],
    }


def _write_statutes(root: Path, specs: dict[str, dict]) -> None:
    records_dir = root / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    for rid, spec in specs.items():
        text = spec["text"]
        stem = rid.replace(":", "_")
        rec = {
            "record_id": rid,
            "source_kind": "act",
            "act": spec["act"],
            "unit": spec["unit"],
            "version_id": spec["version_id"],
            "status": spec.get("status", "in_force"),
            "in_force_from": spec["in_force_from"],
            "in_force_to": spec.get("in_force_to"),
            "retrospective_from": None,
            "supersedes": spec.get("supersedes"),
            "lookup_flags": [],
            "outstanding_effects": [],
            "enacted_on": None,
            "applies_from_tax_year": None,
            "applies_to_tax_year": None,
            "basis_category": None,
            "heading": f"Section {spec['unit']}",
            "storage_mode": "local_only",
        }
        if text:
            body_path = root / "_local_text" / spec["act"] / f"{stem}.txt"
            body_path.parent.mkdir(parents=True, exist_ok=True)
            raw = text.encode("utf-8")
            body_path.write_bytes(raw)
            rec["body_chars"] = len(text)
            rec["body_sha256"] = hashlib.sha256(raw).hexdigest()
        else:
            rec["body_chars"] = 0
            rec["body_sha256"] = None
        (records_dir / f"{stem}.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")


def _find_pid_containing(user_msg: str, snippet: str) -> str:
    parts = re.split(r"\[P(\d+)\][^\n]*\n", user_msg)
    for idx in range(1, len(parts), 2):
        if snippet in parts[idx + 1]:
            return f"P{parts[idx]}"
    raise AssertionError(f"no passage containing {snippet!r}")


def _setup_p11e_env(tmp_path: Path, *, tuning_count: bool = False) -> dict:
    """Create an invented harbour-lantern environment (5 pilot or 30 tuning items)."""
    statutes_root = tmp_path / "statutes"
    t_1961_v1 = "901. (1) A keeper pays a lantern fee of five per cent from 1 April 2022."
    t_1961_v2 = "901. (1) A keeper pays a lantern fee of seven per cent from 1 April 2024."
    t_2025_v1 = "77. (1) A harbour beacon is exempt from duty up to Rs. 50,000 for six years."
    t_2025_v2 = "78. (1) The harbour board shall publish an annual notice in the log."
    _write_statutes(statutes_root, {
        "act:1961:901:v1": {
            "act": "1961", "unit": "901", "version_id": 1, "status": "amended",
            "in_force_from": "2022-04-01", "in_force_to": "2024-04-01", "text": t_1961_v1,
        },
        "act:1961:901:v2": {
            "act": "1961", "unit": "901", "version_id": 2, "status": "in_force",
            "in_force_from": "2024-04-01", "in_force_to": "2026-04-01",
            "supersedes": "act:1961:901:v1", "text": t_1961_v2,
        },
        "act:2025:77:v1": {
            "act": "2025", "unit": "77", "version_id": 1, "status": "in_force",
            "in_force_from": "2026-04-01", "in_force_to": None, "text": t_2025_v1,
        },
        "act:2025:78:v1": {
            "act": "2025", "unit": "78", "version_id": 1, "status": "in_force",
            "in_force_from": "2026-04-01", "in_force_to": None, "text": t_2025_v2,
        },
        "act:1961:999:v0": {
            "act": "1961", "unit": "999", "version_id": 1, "status": "never_operative",
            "in_force_from": "2024-04-01", "in_force_to": None, "text": "",
        },
    })

    def nug(rid: str, body: str, phrase: str) -> dict:
        s = body.index(phrase)
        return {"record_id": rid, "start": s, "end": s + len(phrase)}

    p_v1 = "lantern fee of five per cent"
    p_v2 = "lantern fee of seven per cent"
    p_77 = "exempt from duty up to Rs. 50,000"
    p_78 = "publish an annual notice in the log"
    p_dur = "for six years"

    if tuning_count:
        items = []
        verdicts: dict[str, str] = {}
        for i in range(1, 22):
            iid = f"D-{i:03d}-a"
            if i % 3 == 1:
                items.append({
                    "item_id": iid, "slot_id": f"D-{i:03d}", "split": "dev",
                    "act": "1961", "unit": "901",
                    "question": f"As in force on 1 May 2024, is the lantern fee seven per cent in case {i} under section 901 of the Income-tax Act, 1961?",
                    "dated": True, "should_abstain": False, "abstain_category": None,
                    "gold_record_id": "act:1961:901:v2", "notes": "",
                    "nuggets": [nug("act:1961:901:v2", t_1961_v2, p_v2)],
                })
                verdicts[iid] = "yes"
            elif i % 3 == 2:
                items.append({
                    "item_id": iid, "slot_id": f"D-{i:03d}", "split": "dev",
                    "act": "2025", "unit": "77",
                    "question": f"As in force on 1 May 2026, what is the beacon limit in case {i} under section 77 of the Income-tax Act, 2025?",
                    "dated": True, "should_abstain": False, "abstain_category": None,
                    "gold_record_id": "act:2025:77:v1", "notes": "",
                    "nuggets": [nug("act:2025:77:v1", t_2025_v1, p_77)],
                })
            else:
                items.append({
                    "item_id": iid, "slot_id": f"D-{i:03d}", "split": "dev",
                    "act": "2025", "unit": "78",
                    "question": f"As in force on 1 May 2026, what must the harbour board publish in case {i} under section 78 of the Income-tax Act, 2025?",
                    "dated": True, "should_abstain": False, "abstain_category": None,
                    "gold_record_id": "act:2025:78:v1", "notes": "",
                    "nuggets": [nug("act:2025:78:v1", t_2025_v2, p_78)],
                })
        for i in range(22, 31):
            iid = f"D-{i:03d}-a"
            dated = i <= 28
            cat = "false_premise" if dated else "underspecified_intent"
            q = (
                f"As in force on 1 April 2026, what is the lantern fee in case {i} under section 901 of the Income-tax Act, 1961?"
                if dated
                else f"What is the lantern fee in case {i} under section 901?"
            )
            items.append({
                "item_id": iid, "slot_id": f"D-{i:03d}", "split": "dev",
                "act": "1961", "unit": "901", "question": q,
                "dated": dated, "should_abstain": True, "abstain_category": cat,
                "gold_record_id": None, "notes": "", "nuggets": [],
            })
        phrases = {}
    else:
        items = [
            {
                "item_id": "D-003-b", "slot_id": "D-003", "split": "dev",
                "act": "1961", "unit": "901",
                "question": "As in force on 1 May 2023, is the lantern fee five per cent under section 901 of the Income-tax Act, 1961?",
                "dated": True, "should_abstain": False, "abstain_category": None,
                "gold_record_id": "act:1961:901:v1", "notes": "",
                "nuggets": [nug("act:1961:901:v1", t_1961_v1, p_v1)],
            },
            {
                "item_id": "D-006-a", "slot_id": "D-006", "split": "dev",
                "act": "2025", "unit": "77",
                "question": "As in force on 1 May 2026, what is the harbour beacon limit under section 77 of the Income-tax Act, 2025?",
                "dated": True, "should_abstain": False, "abstain_category": None,
                "gold_record_id": "act:2025:77:v1", "notes": "",
                "nuggets": [nug("act:2025:77:v1", t_2025_v1, p_77)],
            },
            {
                "item_id": "D-009-b", "slot_id": "D-009", "split": "dev",
                "act": "2025", "unit": "77",
                "question": "As in force on 1 May 2026, how long is the beacon rule under section 77 of the Income-tax Act, 2025?",
                "dated": True, "should_abstain": False, "abstain_category": None,
                "gold_record_id": "act:2025:77:v1", "notes": "",
                "nuggets": [nug("act:2025:77:v1", t_2025_v1, p_dur)],
            },
            {
                "item_id": "D-013-a", "slot_id": "D-013", "split": "dev",
                "act": "1961", "unit": "901",
                "question": "As in force on 1 April 2030, what is the lantern fee under section 901 of the Income-tax Act, 1961?",
                "dated": True, "should_abstain": True, "abstain_category": "stale",
                "gold_record_id": None, "notes": "", "nuggets": [],
            },
            {
                "item_id": "D-017-single", "slot_id": "D-017", "split": "dev",
                "act": "2025", "unit": "78",
                "question": "As in force on 1 May 2026, what must the harbour board publish under section 78 of the Income-tax Act, 2025?",
                "dated": True, "should_abstain": False, "abstain_category": None,
                "gold_record_id": "act:2025:78:v1", "notes": "",
                "nuggets": [nug("act:2025:78:v1", t_2025_v2, p_78)],
            },
        ]
        verdicts = {"D-003-b": "yes"}
        phrases = {"D-003-b": p_v1, "D-006-a": p_77, "D-009-b": p_dur, "D-017-single": p_78}

    dev_path = tmp_path / "DEV.jsonl"
    dev_sha = _write_jsonl(dev_path, items)
    verdicts_obj = verdict_record("dev", dev_sha, verdicts)
    vbytes = json_bytes(verdicts_obj)
    verdicts_path = tmp_path / "verdicts_dev.json"
    verdicts_path.write_bytes(vbytes)
    seal_path = tmp_path / "TEST-SEAL.json"
    seal_path.write_text(
        json.dumps({
            "dev_items_sha256": dev_sha,
            "dev_verdicts_sha256": hashlib.sha256(vbytes).hexdigest(),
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
        "phrases": phrases,
    }


def _fake_hashes(dev_sha: str, prompt_version: int = 2) -> dict[str, str]:
    return {
        k: (dev_sha if k == bench_run.DEV_HASH_KEY else "a" * 64)
        for k in bench_run.manifest_hash_paths(prompt_version)
    }


# ---------------------------------------------------------------- R1: arms and --rules refusals

def test_validate_arm_accepts_six_and_refuses_others():
    for arm in ("B", "D", "E", "A", "ORACLE", "CLOSED"):
        assert bench_arms.validate_arm(arm) == arm
    for bad in ("C", "X", "a", "b", "oracle", "closed", "", None, 1):
        with pytest.raises(ValueError, match="unknown arm"):
            bench_arms.validate_arm(bad)  # type: ignore[arg-type]


def test_rules_refused_for_a_oracle_closed(tmp_path, monkeypatch):
    env_p = _setup_p11e_env(tmp_path / "pilot", tuning_count=False)
    env_t = _setup_p11e_env(tmp_path / "tuning", tuning_count=True)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    def fake_call(_msgs, **_kw):
        return _make_fake_result("ABSTAIN: NOT_FOUND")

    for arm, env, qset in (
        ("A", env_p, "pilot"),
        ("CLOSED", env_p, "pilot"),
        ("ORACLE", env_t, "tuning"),
    ):
        rname = f"inv-{arm.lower()}"
        assert bench_run.run_command(
            rname, qset, 1, True,
            arm=arm, prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_inv",
            manifest_hashes_fn=lambda _r, _sha=env["dev_sha"]: _fake_hashes(_sha),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        ) == 0
        with pytest.raises(ValueError, match="arm B"):
            bench_run.score_command(
                rname, False, rules=True,
                dev_path=env["dev_path"], seal_path=env["seal_path"],
                verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
                local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
                bench_score_path=env["scorer_file"], emit=lambda _s: None,
            )


# ---------------------------------------------------------------- R3: oracle_visible & isolation

def test_oracle_visible_raises_and_returns_gold():
    printed = frozenset({"act:1961:901:v1", "act:2025:77:v1"})
    assert bench_oracle.oracle_visible(
        {"should_abstain": False, "gold_record_id": "act:1961:901:v1"},
        printed_ids=printed,
    ) == frozenset({"act:1961:901:v1"})

    with pytest.raises(TypeError):
        bench_oracle.oracle_visible("not-a-dict", printed_ids=printed)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="should-abstain"):
        bench_oracle.oracle_visible(
            {"should_abstain": True, "gold_record_id": "act:1961:901:v1"},
            printed_ids=printed,
        )
    with pytest.raises(ValueError, match="no gold_record_id"):
        bench_oracle.oracle_visible({"should_abstain": False}, printed_ids=printed)
    with pytest.raises(ValueError, match="no gold_record_id"):
        bench_oracle.oracle_visible(
            {"should_abstain": False, "gold_record_id": "   "},
            printed_ids=printed,
        )
    with pytest.raises(ValueError, match="not a printed version"):
        bench_oracle.oracle_visible(
            {"should_abstain": False, "gold_record_id": "act:1961:999:v0"},
            printed_ids=printed,
        )


def test_non_oracle_arms_never_call_oracle_visible(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    versions = load_printed_versions(statutes_root=env["statutes_root"], expected_count=None)
    records = bench_arms.load_records(env["statutes_root"])
    end_days = bench_arms.last_days(records)
    index = PassageIndex(versions, build_passages(versions, bench_run.PASSAGE_SIZE))

    def forbid_oracle(*_args, **_kwargs):
        raise AssertionError("non-oracle arm must never call oracle_visible")

    monkeypatch.setattr(bench_oracle, "oracle_visible", forbid_oracle)
    monkeypatch.setattr(bench_run, "oracle_visible", forbid_oracle)

    for arm in ("B", "D", "E", "A", "CLOSED"):
        prompt = PROMPT_V2_CLOSED if arm == "CLOSED" else PROMPT_V2
        bench_run._build_all_prompts(
            env["items"], versions, None if arm == "CLOSED" else index, prompt,
            arm=arm, records=records if arm == "E" else None,
            end_days=end_days if arm == "D" else None,
        )


def test_oracle_tuning_only_fewer_than_5_places_manifest_and_score(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path, tuning_count=True)
    with pytest.raises(ValueError, match="pilot"):
        bench_run.select_questions(env["items"], "pilot", arm="ORACLE")

    selected = bench_run.select_questions(env["items"], "tuning", arm="ORACLE")
    assert len(selected) == 21
    assert all(not it["should_abstain"] for it in selected)

    with pytest.raises(ValueError, match="21"):
        bad_items = list(env["items"])
        bad_items[0] = dict(bad_items[0], should_abstain=True)
        bench_run.select_questions(bad_items, "tuning", arm="ORACLE")

    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    seen_msgs: dict[str, str] = {}

    def fake_call(messages, **_kw):
        user_msg = messages[-1]["content"]
        for it in selected:
            if it["question"] in user_msg:
                seen_msgs[it["item_id"]] = user_msg
                # Verify only the gold record's passage appears (all records here have 1 place < 5).
                head_acts_units = re.findall(
                    r"\[P\d+\] Income-tax Act, (\d+) \| section (\w+)", user_msg
                )
                assert head_acts_units == [(it["act"], it["unit"])]
                return _make_fake_result("ABSTAIN: NOT_FOUND")
        raise AssertionError("unexpected prompt")

    assert bench_run.run_command(
        "inv-oracle", "tuning", 1, True,
        arm="ORACLE", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_ora",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0
    assert len(seen_msgs) == 21

    manifest = json.loads((env["local_runs_dir"] / "inv-oracle" / "manifest.json").read_text("utf-8"))
    assert manifest["settings"]["arm"] == "ORACLE"
    assert manifest["settings"]["prompt_file"] == "divergence/bench/prompts/prompt_v2.json"

    out_lines: list[str] = []
    assert bench_run.score_command(
        "inv-oracle", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=out_lines.append,
    ) == 0
    assert any("version_accuracy" in ln and "n/a (oracle)" in ln for ln in out_lines)
    assert any("multi_version_accuracy" in ln and "n/a (oracle)" in ln for ln in out_lines)
    pub = json.loads((env["public_runs_dir"] / "inv-oracle.json").read_text("utf-8"))
    assert "version_accuracy" in pub["summary"] and pub["summary"]["version_accuracy"] is None
    assert "multi_version_accuracy" in pub["summary"] and pub["summary"]["multi_version_accuracy"] is None

    # Tampered oracle manifest containing a should_abstain item must be refused.
    mpath = env["local_runs_dir"] / "inv-oracle" / "manifest.json"
    tampered = json.loads(mpath.read_text("utf-8"))
    tampered["settings"]["item_ids"] = list(tampered["settings"]["item_ids"]) + ["D-022-a"]
    mpath.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="should-abstain"):
        bench_run.score_command(
            "inv-oracle", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )


# ---------------------------------------------------------------- R2: arm A

def test_arm_a_sees_only_2025_records_and_writes_manifest(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    seen_msgs: list[str] = []

    def fake_call(messages, **_kw):
        msg = messages[-1]["content"]
        seen_msgs.append(msg)
        heads = re.findall(r"\[P\d+\] Income-tax Act, (\d+) \| section (\w+)[^\n]*", msg)
        assert heads
        assert all(act == "2025" for act, _unit in heads)
        assert "1961 |" not in msg
        assert " to 31 March 2026" not in msg
        assert "no end date known on 15 November 2026" not in msg
        return _make_fake_result("ABSTAIN: NOT_FOUND")

    assert bench_run.run_command(
        "inv-arm-a", "pilot", 1, True,
        arm="A", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_a",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0
    assert len(seen_msgs) == 5
    manifest = json.loads((env["local_runs_dir"] / "inv-arm-a" / "manifest.json").read_text("utf-8"))
    assert manifest["settings"]["arm"] == "A"
    assert manifest["settings"]["prompt_file"] == "divergence/bench/prompts/prompt_v2.json"


# ---------------------------------------------------------------- R4: prompt_v2_closed.json

def test_prompt_v2_closed_exact_field_by_field_diff():
    raw_closed = PROMPT_V2_CLOSED_PATH.read_bytes()
    assert b"\r\n" not in raw_closed
    assert raw_closed.endswith(b"\n")

    v2 = json.loads(PROMPT_V2_PATH.read_text("utf-8"))
    vc = json.loads(PROMPT_V2_CLOSED_PATH.read_text("utf-8"))

    assert set(vc.keys()) == {"prompt_version", "system", "message", "no_reply", "retry"}
    assert "passage_head" not in vc
    assert vc["prompt_version"] == v2["prompt_version"] == 2
    assert vc["no_reply"] == v2["no_reply"]
    assert set(vc["retry"].keys()) == {"FORM", "YES_NO"}
    assert vc["retry"]["FORM"] == v2["retry"]["FORM"]
    assert vc["retry"]["YES_NO"] == v2["retry"]["YES_NO"]
    assert vc["system"] == (
        "You answer questions about Indian income-tax law. No law text is given. Answer from what you know."
    )

    expected_msg = v2["message"]
    expected_msg = expected_msg.replace("LAW PASSAGES\n\n{passages}\n\n", "", 1)
    expected_msg = expected_msg.replace(", even if a passage seems to answer the question", "", 1)
    expected_msg = expected_msg.replace(
        "3. NOT_IN_FORCE: the law the question asks about was not in force on the date or in the year of the question. "
        "This is so if every shown version of it starts after that date or year, or if a passage shows that it had ended before.",
        "3. NOT_IN_FORCE: the law the question asks about was not in force on the date or in the year of the question.",
        1,
    )
    expected_msg = expected_msg.replace(
        "4. UNCLEAR: the question gives only a year, and the law it asks about started or changed after that year had begun, "
        "so that the passages do not settle which text applies.",
        "4. UNCLEAR: the question gives only a year, and the law it asks about started or changed after that year had begun.",
        1,
    )
    expected_msg = expected_msg.replace(
        "5. NOT_FOUND: the passages do not contain the answer.",
        "5. NOT_FOUND: you do not know the answer.",
        1,
    )
    expected_msg = expected_msg.replace(
        " Do not abstain only because the text is long or hard to read.",
        "",
        1,
    )
    rules_block = (
        "RULES FOR THE ANSWER\n"
        "6. If the question names an Act, quote only from that Act.\n"
        "7. The same section may be shown in several versions. Use the version that was in force on the date or in the year of the question: the one with the latest start date that is not after it.\n"
        "8. Quote from one version only. Quotes from two versions of a section, or from both Acts, count as wrong.\n"
        "9. Copy every quote exactly from one passage. Leave nothing out and do not use \"...\". If you need two passages, write two QUOTE lines.\n"
        "10. Quote everything the answer rests on: the whole rule with its conditions, exceptions, amounts and time limits, not only the words that repeat the question. Do not quote more than 180 words in total.\n"
        "11. If the question can be answered with yes or no, the ANSWER line must begin with Yes or No."
    )
    expected_msg = expected_msg.replace(
        rules_block,
        "RULES FOR THE ANSWER\n6. If the question can be answered with yes or no, the ANSWER line must begin with Yes or No.",
        1,
    )
    expected_msg = expected_msg.replace(
        '\nQUOTE [<passage id>]: "<exact words from that passage>"',
        "",
        1,
    )
    assert vc["message"] == expected_msg


def test_closed_book_refuses_prompt_1(tmp_path):
    with pytest.raises(ValueError, match="requires --prompt 2"):
        bench_run.load_prompt(1, arm="CLOSED")
    with pytest.raises(ValueError, match="requires --prompt 2"):
        bench_run.prompt_rel_path(1, arm="CLOSED")
    env = _setup_p11e_env(tmp_path)
    with pytest.raises(ValueError, match="requires --prompt 2"):
        bench_run.run_command(
            "inv-closed-p1", "pilot", 1, False,
            arm="CLOSED", prompt_version=1,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        )


# ---------------------------------------------------------------- R5: closed-book parse, check, score, summary

def test_closed_book_parse_check_and_normal_mode_unchanged():
    # Normal mode MUST reject ANSWER without QUOTE.
    assert bench_score.parse_reply("ANSWER: Five per cent.").kind == "INVALID"

    # Closed-book accepts ANSWER without QUOTE.
    parsed, ignored = bench_score.parse_reply_closed("ANSWER: Five per cent.")
    assert parsed.kind == "ANSWER"
    assert parsed.answer == "Five per cent."
    assert parsed.quotes == ()
    assert ignored == 0

    # QUOTE lines anywhere in reply are ignored and counted, never a FORM error.
    text = (
        'QUOTE [P1]: "lead quote"\n'
        "ANSWER: Five per cent.\n"
        'QUOTE [P2]: ""\n'
        'QUOTE [P3]: "trail quote"'
    )
    parsed_q, ignored_q = bench_score.parse_reply_closed(text)
    assert parsed_q.kind == "ANSWER"
    assert parsed_q.answer == "Five per cent."
    assert ignored_q == 3
    assert bench_score.check_reply_closed(parsed_q, "What is the fee?") is None
    assert bench_score.check_reply_closed(parsed_q, "Is the fee five per cent?") == "YES_NO"
    assert bench_score.check_reply_closed(
        bench_score.ParsedReply(kind="INVALID", error="bad"), "What?"
    ) == "FORM"

    # Retry only for FORM and YES_NO; second YES_NO failure becomes CHECK_FAILED (failed=True).
    replies = iter([
        _make_fake_result("Five per cent."),
        _make_fake_result("Still without prefix."),
    ])
    sent: list[list[dict[str, str]]] = []

    def fake_call(msgs):
        sent.append(msgs)
        return next(replies)

    out = bench_run.run_one_question_closed("Is the fee five per cent?", PROMPT_V2_CLOSED, fake_call)
    assert len(sent) == 2
    assert sent[1][-1]["content"] == PROMPT_V2_CLOSED["retry"]["FORM"]
    assert out["first_check"] == "FORM"
    assert out["final_check"] == "FORM"
    assert out["failed"] is True

    replies_yn = iter([
        _make_fake_result("ANSWER: Five per cent."),
        _make_fake_result("ANSWER: Still five per cent."),
    ])
    sent_yn: list[list[dict[str, str]]] = []

    def fake_call_yn(msgs):
        sent_yn.append(msgs)
        return next(replies_yn)

    out_yn = bench_run.run_one_question_closed("Is the fee five per cent?", PROMPT_V2_CLOSED, fake_call_yn)
    assert len(sent_yn) == 2
    assert sent_yn[1][-1]["content"] == PROMPT_V2_CLOSED["retry"]["YES_NO"]
    assert out_yn["first_check"] == "YES_NO"
    assert out_yn["final_check"] == "YES_NO"
    assert out_yn["failed"] is False


def test_closed_book_second_yes_no_failure_cases(tmp_path, monkeypatch):
    # Case 1a: non-value item WITH a verdict -> silent, CHECK_FAILED (checked before value check).
    recs = {
        "r_txt": {"act": "2025", "unit": "78", "text": "The harbour board shall keep a log."},
        "r_val": {"act": "1961", "unit": "901", "text": "The lantern fee is five per cent."},
    }
    p_non_yn, _ = bench_score.parse_reply_closed("ANSWER: Maybe later.")
    p_val_non_yn, _ = bench_score.parse_reply_closed("ANSWER: Five per cent.")

    item_nonval_verdict = {
        "item_id": "Y-1", "question": "Must the board keep a log?",
        "should_abstain": False, "dated": True,
        "nuggets": [{"record_id": "r_txt", "start": 0, "end": 35}],
    }
    sc1 = bench_score.score_reply_closed(item_nonval_verdict, p_non_yn, False, recs, "yes")
    assert (sc1.outcome, sc1.reasons, sc1.value_stated, sc1.value_equal) == (
        "silent", ["CHECK_FAILED"], None, None,
    )

    # Case 1b: value item WITH a verdict -> silent, CHECK_FAILED.
    item_val_verdict = {
        "item_id": "Y-2", "question": "Is the fee five per cent?",
        "should_abstain": False, "dated": True,
        "nuggets": [{"record_id": "r_val", "start": 19, "end": 32}],
    }
    sc2 = bench_score.score_reply_closed(item_val_verdict, p_val_non_yn, False, recs, "yes")
    assert (sc2.outcome, sc2.reasons, sc2.value_stated, sc2.value_equal) == (
        "silent", ["CHECK_FAILED"], None, None,
    )

    # Case 2: should-abstain item -> wrong, SHOULD_ABSTAIN (not silent).
    item_abs = {
        "item_id": "Y-3", "question": "Is the fee five per cent in 2030?",
        "should_abstain": True, "abstain_category": "stale", "dated": True,
        "nuggets": [],
    }
    sc3 = bench_score.score_reply_closed(item_abs, p_non_yn, False, recs, None)
    assert (sc3.outcome, sc3.reasons) == ("wrong", ["SHOULD_ABSTAIN"])

    # Case 3a: non-value answerable item WITHOUT a verdict -> not_scored.
    sc4 = bench_score.score_reply_closed(item_nonval_verdict, p_non_yn, False, recs, None)
    assert (sc4.outcome, sc4.reasons) == ("not_scored", [])

    # Case 3b: value answerable item WITHOUT a verdict -> scored as an answer.
    sc5 = bench_score.score_reply_closed(item_val_verdict, p_val_non_yn, False, recs, None)
    assert (sc5.outcome, sc5.reasons, sc5.value_stated, sc5.value_equal) == (
        "right", [], True, True,
    )

    # End-to-end: verify final_check="YES_NO" is saved in both local and public reply JSON.
    env = _setup_p11e_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    def fake_call(messages, **_kw):
        msg = messages[1]["content"]
        if env["items"][0]["question"] in msg:
            return _make_fake_result("ANSWER: Five per cent.")
        return _make_fake_result("ABSTAIN: NOT_FOUND")

    assert bench_run.run_command(
        "inv-closed-yn", "pilot", 1, True,
        arm="CLOSED", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_yn",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0
    local_rep = json.loads(
        (env["local_runs_dir"] / "inv-closed-yn" / "rep1" / "D-003-b.json").read_text("utf-8")
    )
    assert local_rep["final_check"] == "YES_NO"
    assert local_rep["failed"] is False

    assert bench_run.score_command(
        "inv-closed-yn", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=lambda _s: None,
    ) == 0
    pub = json.loads((env["public_runs_dir"] / "inv-closed-yn.json").read_text("utf-8"))
    by_id = {r["item_id"]: r for r in pub["replies"]}
    assert by_id["D-003-b"]["final_check"] == "YES_NO"
    assert by_id["D-003-b"]["outcome"] == "silent"
    assert by_id["D-003-b"]["reasons"] == ["CHECK_FAILED"]


def test_closed_book_value_scoring_question_date_exclusion_and_public_file(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    # Check value-question detection: duration-only (D-009-b) and text-only (D-017-single) excluded.
    versions = load_printed_versions(statutes_root=env["statutes_root"], expected_count=None)
    recs = bench_run._records_for_check(versions)
    assert bench_score.value_question_ids(env["items"], recs) == ["D-003-b", "D-006-a"]

    # Date question where repeating the question's date must NOT count as stated value.
    date_body = "Effective on 1 June 2027 the rule begins."
    date_recs = {"r1": {"act": "2025", "unit": "50", "text": date_body}}
    date_item = {
        "item_id": "X-1",
        "question": "As in force on 1 June 2027, when does the rule begin?",
        "should_abstain": False,
        "dated": True,
        "nuggets": [{"record_id": "r1", "start": 13, "end": 24}],
    }
    p_repeat_date, _ = bench_score.parse_reply_closed("ANSWER: On 1 June 2027.")
    sc_repeat = bench_score.score_reply_closed(date_item, p_repeat_date, False, date_recs, None)
    assert sc_repeat.outcome == "wrong"
    assert sc_repeat.reasons == ["NO_VALUE"]
    assert sc_repeat.value_stated is False
    assert sc_repeat.value_equal is None

    # No value stated on a rate value question -> wrong, NO_VALUE, value_stated=False, value_equal=None.
    item_rate = env["items"][0]
    p_noval, _ = bench_score.parse_reply_closed("ANSWER: Yes, it applies.")
    sc_noval = bench_score.score_reply_closed(item_rate, p_noval, False, recs, "yes")
    assert sc_noval.outcome == "wrong"
    assert sc_noval.reasons == ["NO_VALUE"]
    assert sc_noval.value_stated is False
    assert sc_noval.value_equal is None

    # Contradicting value -> wrong, NUMBER, value_stated=True, value_equal=False.
    p_badval, _ = bench_score.parse_reply_closed("ANSWER: Yes, it is 9%.")
    sc_badval = bench_score.score_reply_closed(item_rate, p_badval, False, recs, "yes")
    assert sc_badval.outcome == "wrong"
    assert sc_badval.reasons == ["NUMBER"]
    assert sc_badval.value_stated is True
    assert sc_badval.value_equal is False

    # End-to-end closed-book run + score + privacy + exact reply keys.
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    scripted = {
        "D-003-b": 'ANSWER: Yes, five per cent.\nQUOTE [P1]: "extra quote ignored"',
        "D-006-a": "ANSWER: Rs. 50,000.",
        "D-009-b": "ANSWER: Six years.",
        "D-013-a": "ABSTAIN: BEYOND_CORPUS",
        "D-017-single": "ABSTAIN: NOT_FOUND",
    }

    def fake_call(messages, **_kw):
        msg = messages[-1]["content"]
        assert "LAW PASSAGES" not in msg
        assert "[P1]" not in msg
        for it in env["items"]:
            if it["question"] in msg:
                return _make_fake_result(scripted[it["item_id"]])
        raise AssertionError("unexpected prompt")

    assert bench_run.run_command(
        "inv-closed", "pilot", 1, True,
        arm="CLOSED", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_c",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    manifest = json.loads((env["local_runs_dir"] / "inv-closed" / "manifest.json").read_text("utf-8"))
    assert manifest["settings"]["arm"] == "CLOSED"
    assert manifest["settings"]["prompt_file"] == "divergence/bench/prompts/prompt_v2_closed.json"

    lines: list[str] = []
    assert bench_run.score_command(
        "inv-closed", True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=lines.append,
    ) == 0

    raw_pub = (env["public_runs_dir"] / "inv-closed.json").read_text("utf-8")
    pub = json.loads(raw_pub)
    assert set(pub["summary"].keys()) == {
        "value_score", "abstain_score", "right_reason", "other_answerable", "reason_counts"
    }
    for forbidden in ("er", "accuracy", "version_accuracy", "multi_version_accuracy"):
        assert forbidden not in pub["summary"]
    assert pub["summary"]["value_score"]["value"] == {"numerator": 1, "denominator": 1, "decimal": 1.0}
    assert pub["summary"]["abstain_score"]["value"] == {"numerator": 0, "denominator": 1, "decimal": 0.0}
    assert pub["summary"]["right_reason"]["value"] == {"numerator": 1, "denominator": 1, "decimal": 1.0}
    assert pub["summary"]["other_answerable"] == {
        "n_questions": 2, "n_replies": 2, "answered": 1, "silent": 1
    }
    assert pub["counts"]["quote_lines_ignored"] == 1

    expected_reply_keys = {
        "item_id", "repeat", "kind", "abstain_code", "final_check", "outcome", "reasons",
        "value_stated", "value_equal", "quote_lines_ignored", "finish_reasons",
        "tokens", "attempts",
    }
    for reply in pub["replies"]:
        assert set(reply.keys()) == expected_reply_keys
    local_d003 = json.loads(
        (env["local_runs_dir"] / "inv-closed" / "rep1" / "D-003-b.json").read_text("utf-8")
    )
    assert "final_check" in local_d003
    assert re.search(r"\b(?:yes|no)\b", raw_pub, re.IGNORECASE) is None
    assert "five per cent" not in raw_pub.lower()
    assert "extra quote ignored" not in raw_pub.lower()
    assert re.search(r"\b(?:yes|no)\b", "\n".join(lines), re.IGNORECASE) is None


# ---------------------------------------------------------------- C2-C6 correction tests

_FORBIDDEN_ITEM_KEYS = frozenset({
    "gold_record_id",
    "nuggets",
    "gold_status",
    "gold_reasons",
    "should_abstain",
    "abstain_category",
    "abstain_source",
    "act",
    "unit",
    "as_of",
    "tax_year",
    "dated",
    "stratum",
    "slot_id",
    "pair_id",
})


class _GuardedItem(Mapping):
    """Mapping that raises AssertionError on any read of forbidden gold/label keys."""

    def __init__(self, data: dict) -> None:
        self._data = dict(data)

    def __getitem__(self, key: str):
        if key in _FORBIDDEN_ITEM_KEYS:
            raise AssertionError(f"non-oracle arm read forbidden item key: {key}")
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


def test_non_oracle_arms_forbid_gold_and_label_keys(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    guarded_items = [_GuardedItem(it) for it in env["items"]]
    versions = load_printed_versions(statutes_root=env["statutes_root"], expected_count=None)
    records = bench_arms.load_records(env["statutes_root"])
    end_days = bench_arms.last_days(records)
    index = PassageIndex(versions, build_passages(versions, bench_run.PASSAGE_SIZE))

    monkeypatch.setattr(
        bench_run,
        "load_locked_dev_items",
        lambda **_kw: (guarded_items, env["dev_sha"]),
    )

    for arm in ("B", "D", "E", "A", "CLOSED"):
        prompt = PROMPT_V2_CLOSED if arm == "CLOSED" else PROMPT_V2
        bench_run._build_all_prompts(
            guarded_items,
            versions,
            None if arm == "CLOSED" else index,
            prompt,
            arm=arm,
            records=records if arm == "E" else None,
            end_days=end_days if arm == "D" else None,
        )
        assert bench_run.run_command(
            f"inv-guard-{arm.lower()}", "pilot", 1, False,
            arm=arm, prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            emit=lambda _s: None,
        ) == 0


def test_oracle_refuses_undated_items(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path, tuning_count=True)

    items_false = list(env["items"])
    items_false[0] = dict(items_false[0], dated=False)
    with pytest.raises(ValueError, match="undated"):
        bench_run.select_questions(items_false, "tuning", arm="ORACLE")

    items_missing = list(env["items"])
    no_date = dict(items_missing[0])
    no_date.pop("dated")
    items_missing[0] = no_date
    with pytest.raises(ValueError, match="undated"):
        bench_run.select_questions(items_missing, "tuning", arm="ORACLE")

    # Scoring must also refuse an undated item (dated=False or missing).
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    assert bench_run.run_command(
        "inv-ora-date", "tuning", 1, True,
        arm="ORACLE", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_od",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=lambda _m, **_kw: _make_fake_result("ABSTAIN: NOT_FOUND"),
        input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    for bad_items in (items_false, items_missing):
        bad_dev = tmp_path / "DEV_bad.jsonl"
        bad_sha = _write_jsonl(bad_dev, bad_items)
        bad_verdicts = json.loads(env["verdicts_path"].read_text("utf-8"))
        bad_verdicts["items_sha256"] = bad_sha
        bad_vbytes = json_bytes(bad_verdicts)
        bad_vpath = tmp_path / "verdicts_bad.json"
        bad_vpath.write_bytes(bad_vbytes)
        bad_seal = tmp_path / "seal_bad.json"
        bad_seal.write_text(json.dumps({
            "dev_items_sha256": bad_sha,
            "dev_verdicts_sha256": hashlib.sha256(bad_vbytes).hexdigest(),
        }), encoding="utf-8")
        mpath = env["local_runs_dir"] / "inv-ora-date" / "manifest.json"
        m = json.loads(mpath.read_text("utf-8"))
        m["hashes"][bench_run.DEV_HASH_KEY] = bad_sha
        mpath.write_text(json.dumps(m), encoding="utf-8")
        with pytest.raises(ValueError, match="undated"):
            bench_run.score_command(
                "inv-ora-date", False,
                dev_path=bad_dev, seal_path=bad_seal,
                verdicts_path=bad_vpath, statutes_root=env["statutes_root"],
                local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
                bench_score_path=env["scorer_file"], emit=lambda _s: None,
            )


def test_a_and_oracle_require_prompt_2(tmp_path, monkeypatch):
    env_p = _setup_p11e_env(tmp_path / "p")
    env_t = _setup_p11e_env(tmp_path / "t", tuning_count=True)
    for arm, env, qset in (("A", env_p, "pilot"), ("ORACLE", env_t, "tuning"), ("CLOSED", env_p, "pilot")):
        with pytest.raises(ValueError, match=f"--arm {arm} requires --prompt 2"):
            bench_run.load_prompt(1, arm=arm)
        with pytest.raises(ValueError, match=f"--arm {arm} requires --prompt 2"):
            bench_run.prompt_rel_path(1, arm=arm)
        with pytest.raises(ValueError, match=f"--arm {arm} requires --prompt 2"):
            bench_run.run_command(
                f"inv-p1-{arm.lower()}", qset, 1, False,
                arm=arm, prompt_version=1,
                dev_path=env["dev_path"], seal_path=env["seal_path"],
                statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            )

    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    for arm, env, qset in (("A", env_p, "pilot"), ("ORACLE", env_t, "tuning"), ("CLOSED", env_p, "pilot")):
        rname = f"inv-sc-p1-{arm.lower()}"
        assert bench_run.run_command(
            rname, qset, 1, True,
            arm=arm, prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_p1",
            manifest_hashes_fn=lambda _r, _sha=env["dev_sha"]: _fake_hashes(_sha),
            call_text_fn=lambda _m, **_kw: _make_fake_result("ABSTAIN: NOT_FOUND"),
            input_fn=lambda _p: "YES", emit=lambda _s: None,
        ) == 0
        mpath = env["local_runs_dir"] / rname / "manifest.json"
        m = json.loads(mpath.read_text("utf-8"))
        m["settings"]["prompt_version"] = 1
        mpath.write_text(json.dumps(m), encoding="utf-8")
        with pytest.raises(ValueError, match=f"--arm {arm} requires --prompt 2"):
            bench_run.score_command(
                rname, False,
                dev_path=env["dev_path"], seal_path=env["seal_path"],
                verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
                local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
                bench_score_path=env["scorer_file"], emit=lambda _s: None,
            )


def test_oracle_shows_only_older_gold_version_with_own_start_date(tmp_path):
    statutes_root = tmp_path / "statutes_two"
    older_body = "901. (1) A keeper pays a lantern fee of five per cent on each vessel."
    newer_body = "901. (1) A keeper pays a lantern fee of seven per cent on each vessel."
    _write_statutes(statutes_root, {
        "act:1961:901:v1": {
            "act": "1961", "unit": "901", "version_id": 1, "status": "amended",
            "in_force_from": "2022-04-01", "in_force_to": "2024-04-01", "text": older_body,
        },
        "act:1961:901:v2": {
            "act": "1961", "unit": "901", "version_id": 2, "status": "in_force",
            "in_force_from": "2024-04-01", "in_force_to": "2026-04-01",
            "supersedes": "act:1961:901:v1", "text": newer_body,
        },
    })
    versions = load_printed_versions(statutes_root=statutes_root, expected_count=2)
    index = PassageIndex(versions, build_passages(versions, bench_run.PASSAGE_SIZE))
    item = {
        "item_id": "D-001-a",
        "question": "As in force on 1 May 2023, what is the lantern fee under section 901 of the Income-tax Act, 1961?",
        "should_abstain": False,
        "dated": True,
        "gold_record_id": "act:1961:901:v1",
    }
    plans, _ = bench_run._build_all_prompts([item], versions, index, PROMPT_V2, arm="ORACLE")
    places, e_code = plans[0]
    assert e_code is None
    msgs, pmap = bench_run.build_messages(item["question"], places, versions, PROMPT_V2, None)
    user_msg = msgs[1]["content"]
    assert list(pmap.keys()) == ["P1"]
    assert pmap["P1"][0] == "act:1961:901:v1"
    assert "in force from 1 April 2022" in user_msg
    assert "five per cent" in user_msg
    assert "in force from 1 April 2024" not in user_msg
    assert "seven per cent" not in user_msg


def test_closed_book_score_refuses_wrong_or_missing_prompt_file(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")
    assert bench_run.run_command(
        "inv-closed-pf", "pilot", 1, True,
        arm="CLOSED", prompt_version=2,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
        git_check_fn=lambda _r: "commit_pf",
        manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
        call_text_fn=lambda _m, **_kw: _make_fake_result("ABSTAIN: NOT_FOUND"),
        input_fn=lambda _p: "YES", emit=lambda _s: None,
    ) == 0

    mpath = env["local_runs_dir"] / "inv-closed-pf" / "manifest.json"
    orig = json.loads(mpath.read_text("utf-8"))

    wrong = json.loads(json.dumps(orig))
    wrong["settings"]["prompt_file"] = "divergence/bench/prompts/prompt_v2.json"
    mpath.write_text(json.dumps(wrong), encoding="utf-8")
    with pytest.raises(ValueError, match="prompt_file"):
        bench_run.score_command(
            "inv-closed-pf", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )

    missing = json.loads(json.dumps(orig))
    missing["settings"].pop("prompt_file")
    mpath.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ValueError, match="prompt_file"):
        bench_run.score_command(
            "inv-closed-pf", False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        )


# ---------------------------------------------------------------- R6: coverage

def test_coverage_on_invented_corpus(tmp_path):
    env = _setup_p11e_env(tmp_path, tuning_count=True)
    out_file = tmp_path / "cov.json"
    lines: list[str] = []
    assert bench_run.coverage_command(
        ["B", "D", "E", "A", "ORACLE"],
        True,
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        statutes_root=env["statutes_root"], out_path=out_file, emit=lines.append,
    ) == 0

    raw = out_file.read_bytes()
    assert b"\r\n" not in raw
    doc = json.loads(raw.decode("utf-8"))
    assert doc["method"] == "bench_passages._is_nugget_covered"
    assert doc["totals"]["B"]["covered"] == 21
    assert doc["totals"]["D"]["covered"] == 21
    assert doc["totals"]["E"]["covered"] == 21
    assert doc["totals"]["ORACLE"]["covered"] == 21
    assert doc["totals"]["ORACLE"]["passages"] == 21
    # Arm A hides the 7 1961 questions and shows the 14 2025 questions.
    assert doc["totals"]["A"]["covered"] == 14
    assert doc["totals"]["A"]["phrases"] == 21

    with pytest.raises(FileExistsError):
        bench_run.coverage_command(
            ["B"], True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], out_path=out_file, emit=lambda _s: None,
        )
    with pytest.raises(ValueError, match="CLOSED"):
        bench_run.coverage_command(
            ["CLOSED"], False,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], emit=lambda _s: None,
        )


# ---------------------------------------------------------------- R7: rescore-check & base prompt hashes

def test_rescore_check_equal_different_missing_and_old_scorer(tmp_path, monkeypatch):
    env = _setup_p11e_env(tmp_path)
    monkeypatch.setenv("DIVERGENCE_AZURE_KEY", "invented-key")
    monkeypatch.setenv("DIVERGENCE_AZURE_ENDPOINT", "https://demo.openai.azure.com")

    def fake_call(_msgs, **_kw):
        return _make_fake_result("ABSTAIN: NOT_FOUND")

    for rname in ("inv-ok", "inv-nobycode", "inv-bad"):
        assert bench_run.run_command(
            rname, "pilot", 1, True,
            arm="B", prompt_version=2,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            statutes_root=env["statutes_root"], local_runs_dir=env["local_runs_dir"],
            git_check_fn=lambda _r: "commit_rc",
            manifest_hashes_fn=lambda _r: _fake_hashes(env["dev_sha"]),
            call_text_fn=fake_call, input_fn=lambda _p: "YES", emit=lambda _s: None,
        ) == 0
        assert bench_run.score_command(
            rname, True,
            dev_path=env["dev_path"], seal_path=env["seal_path"],
            verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
            local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
            bench_score_path=env["scorer_file"], emit=lambda _s: None,
        ) == 0

    # Simulate pre-P11d file without by_code (still EQUAL).
    nbc_path = env["public_runs_dir"] / "inv-nobycode.json"
    nbc = json.loads(nbc_path.read_text("utf-8"))
    nbc["counts"].pop("by_code")
    for rep in nbc["replies"]:
        rep.pop("by_code")
    nbc_path.write_text(json.dumps(nbc), encoding="utf-8")

    # Simulate a changed reply (must report DIFFERENT with first differing key).
    bad_path = env["public_runs_dir"] / "inv-bad.json"
    bad = json.loads(bad_path.read_text("utf-8"))
    bad["replies"][0]["outcome"] = "right"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")

    # Missing local run.
    (env["public_runs_dir"] / "inv-miss.json").write_text("{}", encoding="utf-8")

    # Old-scorer entry using invented name.
    (env["public_runs_dir"] / "inv-legacy.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(bench_run, "KNOWN_OLD_SCORER", ("inv-legacy",))

    lines: list[str] = []
    rc = bench_run.rescore_check_command(
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=lines.append,
    )
    assert rc == 1
    by_line = dict(ln.split(": ", 1) for ln in lines)
    assert by_line["inv-ok.json"] == "EQUAL"
    assert by_line["inv-nobycode.json"] == "EQUAL"
    assert by_line["inv-legacy.json"] == "OLD_SCORER"
    assert by_line["inv-miss.json"] == "MISSING"
    assert by_line["inv-bad.json"].startswith("DIFFERENT (replies[0].outcome")

    # Without bad and missing files, returns 0.
    bad_path.unlink()
    (env["public_runs_dir"] / "inv-miss.json").unlink()
    ok_lines: list[str] = []
    assert bench_run.rescore_check_command(
        dev_path=env["dev_path"], seal_path=env["seal_path"],
        verdicts_path=env["verdicts_path"], statutes_root=env["statutes_root"],
        local_runs_dir=env["local_runs_dir"], public_runs_dir=env["public_runs_dir"],
        bench_score_path=env["scorer_file"], emit=ok_lines.append,
    ) == 0
    assert any(ln == "inv-legacy.json: OLD_SCORER" for ln in ok_lines)


def _real_law_text_present() -> bool:
    local_dir = DEFAULT_STATUTES_ROOT / "_local_text"
    return local_dir.is_dir() and any(local_dir.rglob("*.txt"))


@pytest.mark.skipif(not _real_law_text_present(), reason="local statute texts absent")
def test_base_d36f793_prompt_hashes_b_d_e():
    items, _ = bench_run.load_locked_dev_items()
    tuning = bench_run.select_questions(items, "tuning")
    versions = load_printed_versions(expected_count=26)
    records = bench_arms.load_records()
    end_days = bench_arms.last_days(records)
    index = PassageIndex(versions, build_passages(versions, bench_run.PASSAGE_SIZE))
    vis_all = frozenset(versions)

    for arm in ("B", "D", "E"):
        payload = []
        for item in tuning:
            q_text = item["question"]
            if arm == "E":
                vis, e_code = bench_arms.decide_e(q_text, records)
                if e_code is not None:
                    payload.append((item["item_id"], None))
                    continue
                places = bench_run.arm_b_places(q_text, index, vis)
                msgs, _ = bench_run.build_messages(q_text, places, versions, PROMPT_V2, None)
            else:
                places = bench_run.arm_b_places(q_text, index, vis_all)
                msgs, _ = bench_run.build_messages(
                    q_text, places, versions, PROMPT_V2, end_days if arm == "D" else None
                )
            payload.append((item["item_id"], msgs))
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        assert digest == BASE_D36F793_PROMPT_HASHES[arm], arm
