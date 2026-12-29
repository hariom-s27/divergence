"""P11b Part C / P11d Part A: prompt builder, single-question runner, run and score CLI.

Fixed settings (D79 amendments, 29 December 2026): arms B, D and E, prompt v1 or v2,
provider azure, model gpt-oss-120b, reasoning effort medium, max_tokens 8192, DEV.jsonl only.
Never prints or writes question text, law text, verdicts, Yes/No answer words, or keys.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Callable, Mapping, Sequence

from divergence import llm_call
from divergence.bench_arms import (
    ARMS,
    decide_e,
    last_days,
    load_records,
    rules_code,
    validate_arm,
)
from divergence.bench_d79_facts import (
    _has_note_tag,
    load_dev_items,
    sha256_lf,
    sha256_records_dir,
)
from divergence.bench_passages import (
    DEFAULT_STATUTES_ROOT,
    Passage,
    PassageIndex,
    build_passages,
    load_printed_versions,
)
from divergence.bench_reader import read_question
from divergence.bench_score import (
    DEFAULT_SEAL,
    DEFAULT_VERDICTS_DEV,
    ParsedReply,
    _cleaned_record,
    check_reply,
    locate_quote,
    parse_reply,
    score_reply,
    summarize,
)
from divergence.bench_verdict import verdict_faults
from divergence.statute_schema import CORPUS_CHECKED_THROUGH

# Fixed benchmark configuration (arm and prompt chosen via CLI).
PROMPT_VERSIONS: tuple[int, ...] = (1, 2)
PROVIDER = "azure"
MODEL = "gpt-oss-120b"
REASONING_EFFORT = "medium"
MAX_TOKENS = 8192
PASSAGE_SIZE = 250
PLACE_K = 5
MAX_PROMPT_EST_TOKENS = 30000
CONTENT_FILTER = "divergence-quotes"

PILOT_IDS: tuple[str, ...] = (
    "D-003-b",
    "D-006-a",
    "D-009-b",
    "D-013-a",
    "D-017-single",
)
EXPECTED_TUNING_COUNT = 30
NAME_RE = re.compile(r"^[a-z0-9_-]{3,60}$")

# Prices (USD per million tokens, INR per USD), dated 2026-12-29.
PRICE_IN_PER_M = 0.15
PRICE_OUT_PER_M = 0.60
USD_TO_INR = 93.5
PRICE_DATE = "2026-12-29"
LIKELY_OUT_TOKENS = 1500

PKG_DIR = Path(__file__).resolve().parent
REPO_ROOT = PKG_DIR.parent
DEV_ITEMS_PATH = PKG_DIR / "bench" / "items" / "DEV.jsonl"
PROMPT_DIR = PKG_DIR / "bench" / "prompts"
AMENDMENT_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29.md"
AMENDMENT_2_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-2.md"
AMENDMENT_3_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-3.md"
AMENDMENT_4_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-4.md"
AMENDMENT_5_PATH = PKG_DIR / "DECISION-D79-AMENDMENT-2026-12-29-5.md"
LOCAL_RUNS_DIR = PKG_DIR / "bench" / "_local" / "dev_runs"
PUBLIC_RUNS_DIR = PKG_DIR / "bench" / "dev_runs"
BENCH_SCORE_PATH = PKG_DIR / "bench_score.py"
BENCH_ARMS_PATH = PKG_DIR / "bench_arms.py"
BENCH_READER_PATH = PKG_DIR / "bench_reader.py"

def validate_prompt_version(version: int) -> int:
    if isinstance(version, bool) or not isinstance(version, int) or version not in PROMPT_VERSIONS:
        raise ValueError(f"unknown prompt version: {version!r}")
    return version


def manifest_hash_paths(prompt_version: int) -> tuple[str, ...]:
    version = validate_prompt_version(prompt_version)
    return (
        "divergence/bench_run.py",
        "divergence/bench_passages.py",
        "divergence/bench_reader.py",
        "divergence/bench_score.py",
        "divergence/llm_call.py",
        f"divergence/bench/prompts/prompt_v{version}.json",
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
    )
DEV_HASH_KEY = "divergence/bench/items/DEV.jsonl"
SCORER_HASH_KEY = "divergence/bench_score.py"
RECORDS_HASH_KEY = "divergence/statutes/records"
AMENDMENT_RELS: tuple[str, ...] = (
    "divergence/DECISION-D79-AMENDMENT-2026-12-29.md",
    "divergence/DECISION-D79-AMENDMENT-2026-12-29-2.md",
    "divergence/DECISION-D79-AMENDMENT-2026-12-29-3.md",
    "divergence/DECISION-D79-AMENDMENT-2026-12-29-4.md",
    "divergence/DECISION-D79-AMENDMENT-2026-12-29-5.md",
)
PUBLIC_NOTE = "DEV, for tuning, not a result"

_MONTH_NAMES: tuple[str, ...] = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def _format_date(value: date | str) -> str:
    """Format a date as '1 April 2024' using a fixed month list (no strftime)."""
    if isinstance(value, date):
        d = value
    elif isinstance(value, str):
        d = date.fromisoformat(value)
    else:
        raise TypeError(f"expected date or ISO string, got {type(value).__name__}")
    return f"{d.day} {_MONTH_NAMES[d.month]} {d.year}"


def _fill_once(template: str, values: Mapping[str, str]) -> str:
    """Replace {key} placeholders in a single pass so braces in values stay literal."""
    pattern = re.compile("|".join(re.escape("{" + k + "}") for k in values))
    return pattern.sub(lambda m: values[m.group(0)[1:-1]], template)


def _record_field(rec: object, name: str):
    if isinstance(rec, Mapping):
        if name == "start" and "start" not in rec:
            return rec["start_date"]
        return rec[name]
    if name == "start":
        return getattr(rec, "start_date")
    return getattr(rec, name)


def _records_for_check(versions: Mapping[str, object]) -> dict[str, dict[str, str]]:
    return {
        rid: {
            "act": str(_record_field(rec, "act")),
            "unit": str(_record_field(rec, "unit")),
            "text": str(_record_field(rec, "text")),
        }
        for rid, rec in versions.items()
    }


def _atomic_write_json(path: Path, obj: dict, *, sort_keys: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(obj, indent=2, sort_keys=sort_keys, ensure_ascii=False) + "\n"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.stem}.",
            suffix=".tmp",
            delete=False,
            newline="\n",
        ) as stream:
            tmp_path = stream.name
            stream.write(payload)
            stream.flush()
        os.replace(tmp_path, str(path))
    except Exception:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def _check_prompt_budget(messages: Sequence[Mapping[str, str]]) -> int:
    total_chars = sum(len(m["content"]) for m in messages)
    if total_chars / 3 > MAX_PROMPT_EST_TOKENS:
        raise ValueError(
            f"prompt too large: {total_chars} chars "
            f"({total_chars / 3:.1f} est tokens > {MAX_PROMPT_EST_TOKENS})"
        )
    return total_chars


# ---------------------------------------------------------------- C3: prompt & Arm B

def load_prompt(version: int, *, prompt_dir: Path = PROMPT_DIR) -> dict:
    """Load prompt_v<N>.json from divergence/bench/prompts/."""
    checked = validate_prompt_version(version)
    path = Path(prompt_dir) / f"prompt_v{checked}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    file_version = data.get("prompt_version")
    if isinstance(file_version, bool) or not isinstance(file_version, int) or file_version != checked:
        raise ValueError(
            f"prompt file {path.name} has prompt_version {file_version!r}, expected {checked}"
        )
    return data


def build_messages(
    question_text: str,
    places: Sequence[Sequence[object]],
    versions: Mapping[str, object],
    prompt: Mapping,
    end_days: Mapping[str, date | None] | None = None,
) -> tuple[list[dict[str, str]], dict[str, list]]:
    """Build chat messages and {passage_id: [record_id, start, end]} from question text only."""
    if not isinstance(question_text, str):
        raise TypeError("build_messages expects question_text as str, never an item dict")

    blocks: list[str] = []
    passage_map: dict[str, list] = {}
    counter = 0
    for place in places:
        for entry in place:
            if isinstance(entry, Passage):
                rid, start, end = entry.record_id, entry.start, entry.end
            else:
                rid, start, end = entry[0], int(entry[1]), int(entry[2])
            counter += 1
            pid = f"P{counter}"
            rec = versions[rid]
            act = str(_record_field(rec, "act"))
            unit = str(_record_field(rec, "unit"))
            start_fmt = _format_date(_record_field(rec, "start"))
            text = str(_record_field(rec, "text"))
            head = _fill_once(
                prompt["passage_head"],
                {"pid": pid, "act": act, "unit": unit, "start": start_fmt},
            )
            if end_days is not None:
                end_day = end_days[rid]
                if end_day is not None:
                    head = f"{head} to {_format_date(end_day)}"
                else:
                    head = f"{head}, no end date known on {_format_date(CORPUS_CHECKED_THROUGH)}"
            blocks.append(f"{head}\n{text[start:end]}")
            passage_map[pid] = [rid, start, end]

    passages_text = "\n\n".join(blocks)
    user_content = _fill_once(
        prompt["message"],
        {"passages": passages_text, "question": question_text},
    )
    messages = [
        {"role": "system", "content": prompt["system"]},
        {"role": "user", "content": user_content},
    ]
    return messages, passage_map


def arm_b_places(
    question_text: str,
    index: PassageIndex,
    visible_record_ids: set[str] | frozenset[str],
) -> list[list[Passage]]:
    """Pick Arm B places using question text only (never the item dict)."""
    if not isinstance(question_text, str):
        raise TypeError("arm_b_places expects question_text as str, never an item dict")
    search_text = read_question(question_text).search_text
    return index.pick(search_text, PLACE_K, visible_record_ids)


# ---------------------------------------------------------------- C4: one question

def _call_summary(res: Mapping) -> dict:
    return {
        "text": res["text"],
        "finish_reason": res.get("finish_reason"),
        "model_requested": res.get("model_requested"),
        "model_returned": res.get("model_returned"),
        "reasoning_effort": res.get("reasoning_effort"),
        "max_tokens": res.get("max_tokens"),
        "in_tokens": res.get("in_tokens", 0) or 0,
        "out_tokens": res.get("out_tokens", 0) or 0,
        "reasoning_tokens": res.get("reasoning_tokens"),
        "system_fingerprint": res.get("system_fingerprint"),
        "called_at": res.get("called_at"),
        "elapsed_s": res.get("elapsed_s"),
        "attempts": res.get("attempts", 1),
        "reasoning_text": res.get("reasoning_text"),
        "cached": bool(res.get("cached", False)),
        "block_label": res.get("block_label"),
        "flagged": list(res.get("flagged") or []),
    }


def run_one_question(
    question_text: str,
    places: Sequence[Sequence[object]],
    versions: Mapping[str, object],
    prompt: Mapping,
    call_fn: Callable[[list[dict[str, str]]], dict],
    end_days: Mapping[str, date | None] | None = None,
) -> dict:
    """Run one question with at most one retry when a check fails."""
    if not isinstance(question_text, str):
        raise TypeError("run_one_question expects question_text as str, never an item dict")

    messages, passage_map = build_messages(question_text, places, versions, prompt, end_days)
    records = _records_for_check(versions)

    _check_prompt_budget(messages)
    res1 = call_fn(messages)
    call_records = [messages]
    calls = [_call_summary(res1)]

    parsed1 = parse_reply(res1["text"])
    first_check = check_reply(parsed1, passage_map, records, question_text)
    final_check = first_check

    if first_check is not None:
        raw_first = res1["text"]
        assistant_content = raw_first if raw_first.strip() else prompt["no_reply"]
        retry_messages = messages + [
            {"role": "assistant", "content": assistant_content},
            {"role": "user", "content": prompt["retry"][first_check]},
        ]
        _check_prompt_budget(retry_messages)
        res2 = call_fn(retry_messages)
        call_records.append(retry_messages)
        calls.append(_call_summary(res2))
        parsed2 = parse_reply(res2["text"])
        final_check = check_reply(parsed2, passage_map, records, question_text)

    failed = final_check in ("FORM", "QUOTE")
    return {
        "passages": passage_map,
        "first_check": first_check,
        "final_check": final_check,
        "failed": failed,
        "calls": calls,
        "final_text": calls[-1]["text"],
        "sent_messages": call_records,
    }


# ---------------------------------------------------------------- C5: locks, estimate, manifest, run

def validate_run_name(name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(
            "run --name must be 3 to 60 characters using lowercase letters, digits, '-' and '_'"
        )
    return name


def validate_repeats(repeats: int) -> int:
    if isinstance(repeats, bool) or not isinstance(repeats, int) or not (1 <= repeats <= 3):
        raise ValueError(f"--repeats must be 1, 2, or 3 (got {repeats!r})")
    return repeats


def load_locked_dev_items(
    *,
    dev_path: Path = DEV_ITEMS_PATH,
    seal_path: Path = DEFAULT_SEAL,
) -> tuple[list[dict], str]:
    """Load DEV.jsonl strictly verified against TEST-SEAL.json, split='dev', and 'D-' ids."""
    seal = json.loads(Path(seal_path).read_text(encoding="utf-8"))
    expected_sha = seal["dev_items_sha256"]
    actual_sha = sha256_lf(dev_path)
    if actual_sha != expected_sha:
        raise ValueError(
            f"DEV items SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
        )
    items = load_dev_items(dev_path)
    for item in items:
        if item.get("split") != "dev":
            raise ValueError(
                f"item {item.get('item_id')!r} has split {item.get('split')!r}, expected 'dev'"
            )
        iid = item.get("item_id")
        if not isinstance(iid, str) or not iid.startswith("D-"):
            raise ValueError(f"item id {iid!r} does not start with 'D-'")
    return items, actual_sha


def select_questions(items: Sequence[dict], which: str) -> list[dict]:
    if which == "pilot":
        by_id = {item["item_id"]: item for item in items}
        missing = [iid for iid in PILOT_IDS if iid not in by_id]
        if missing:
            raise ValueError(f"pilot item(s) missing from DEV.jsonl: {', '.join(missing)}")
        return [by_id[iid] for iid in PILOT_IDS]
    if which == "tuning":
        selected = [item for item in items if not _has_note_tag(item.get("notes"), "not-for-tuning")]
        if len(selected) != EXPECTED_TUNING_COUNT:
            raise ValueError(
                f"expected {EXPECTED_TUNING_COUNT} tuning items, found {len(selected)}"
            )
        return selected
    raise ValueError(f"unknown --questions set: {which!r}")


def _tokens_cost(in_tokens: float, out_tokens: float) -> tuple[float, float]:
    usd = (in_tokens * PRICE_IN_PER_M + out_tokens * PRICE_OUT_PER_M) / 1_000_000.0
    inr = usd * USD_TO_INR
    return usd, inr


def estimate_prompts(char_counts: Sequence[int], repeats: int) -> dict:
    """Compute length, estimated-token, and likely/highest USD+INR cost estimates."""
    n_q = len(char_counts)
    max_chars = max(char_counts) if char_counts else 0
    avg_chars = (sum(char_counts) / n_q) if n_q else 0.0

    likely_in = repeats * sum(c / 4.0 for c in char_counts)
    likely_out = repeats * n_q * LIKELY_OUT_TOKENS
    likely_usd, likely_inr = _tokens_cost(likely_in, likely_out)

    highest_in = repeats * sum(2.0 * (c / 3.0) + MAX_TOKENS for c in char_counts)
    highest_out = repeats * n_q * (2.0 * MAX_TOKENS)
    highest_usd, highest_inr = _tokens_cost(highest_in, highest_out)

    return {
        "questions": n_q,
        "repeats": repeats,
        "max_chars": max_chars,
        "avg_chars": avg_chars,
        "max_tok_4": max_chars / 4.0,
        "max_tok_3": max_chars / 3.0,
        "avg_tok_4": avg_chars / 4.0,
        "avg_tok_3": avg_chars / 3.0,
        "likely_usd": likely_usd,
        "likely_inr": likely_inr,
        "highest_usd": highest_usd,
        "highest_inr": highest_inr,
    }


def format_estimate(
    est: Mapping,
    prompt_version: int,
    *,
    arm: str,
    silent_count: int = 0,
) -> str:
    checked_arm = validate_arm(arm)
    version = validate_prompt_version(prompt_version)
    total_questions = est["questions"] + silent_count
    lines = [
        f"Questions: {total_questions}, repeats: {est['repeats']} "
        f"(total question-repeats: {total_questions * est['repeats']})",
    ]
    if checked_arm == "E":
        lines.append(
            f"Silent by code, no model call: {silent_count} of {total_questions} questions"
        )
    lines.extend([
        f"Settings: arm={checked_arm}, prompt=v{version}, provider={PROVIDER}, "
        f"model={MODEL}, effort={REASONING_EFFORT}, max_tokens={MAX_TOKENS}",
        f"Longest prompt: {est['max_chars']} chars "
        f"(est tokens: {est['max_tok_4']:.1f} at /4, {est['max_tok_3']:.1f} at /3)",
        f"Average prompt: {est['avg_chars']:.1f} chars "
        f"(est tokens: {est['avg_tok_4']:.1f} at /4, {est['avg_tok_3']:.1f} at /3)",
        f"Prices ({PRICE_DATE}): ${PRICE_IN_PER_M:.2f}/M in, ${PRICE_OUT_PER_M:.2f}/M out, "
        f"INR {USD_TO_INR:.2f}/USD",
        f"Likely cost (1 call, /4, {LIKELY_OUT_TOKENS} out): "
        f"${est['likely_usd']:.4f} / Rs. {est['likely_inr']:.2f}",
        f"Highest cost (2 calls, /3, {MAX_TOKENS} out each + first reply as input): "
        f"${est['highest_usd']:.4f} / Rs. {est['highest_inr']:.2f}",
    ])
    return "\n".join(lines)


def _git_run(repo_root: Path, args: Sequence[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _check_git_clean_and_amendment(repo_root: Path) -> str:
    status = _git_run(repo_root, ["status", "--porcelain"])
    if status.returncode != 0:
        raise ValueError("git status failed; refusing --live run")
    if status.stdout.strip():
        raise ValueError("git working tree is not clean; commit or remove changes before --live")
    for rel in AMENDMENT_RELS:
        tracked = _git_run(repo_root, ["ls-files", "--error-unmatch", rel])
        if tracked.returncode != 0:
            raise ValueError(f"amendment file is not committed: {rel}")
    head = _git_run(repo_root, ["rev-parse", "HEAD"])
    if head.returncode != 0 or not head.stdout.strip():
        raise ValueError("could not read git HEAD commit")
    return head.stdout.strip()


def _manifest_hashes(repo_root: Path, prompt_version: int) -> dict[str, str]:
    root = Path(repo_root)
    out: dict[str, str] = {}
    for rel in manifest_hash_paths(prompt_version):
        target = root / rel
        if rel == RECORDS_HASH_KEY:
            out[rel] = sha256_records_dir(target)
        else:
            out[rel] = sha256_lf(target)
    return out


def build_manifest(
    repo_root: Path,
    git_commit: str,
    questions_set: str,
    item_ids: Sequence[str],
    repeats: int,
    *,
    arm: str,
    prompt_version: int,
    started_at: str | None = None,
    hashes: dict[str, str] | None = None,
) -> dict:
    checked_arm = validate_arm(arm)
    version = validate_prompt_version(prompt_version)
    return {
        "git_commit": git_commit,
        "hashes": hashes if hashes is not None else _manifest_hashes(repo_root, version),
        "settings": {
            "arm": checked_arm,
            "prompt_version": version,
            "passage_size": PASSAGE_SIZE,
            "place_k": PLACE_K,
            "provider": PROVIDER,
            "model": MODEL,
            "reasoning_effort": REASONING_EFFORT,
            "max_tokens": MAX_TOKENS,
            "content_filter": CONTENT_FILTER,
            "questions_set": questions_set,
            "item_ids": list(item_ids),
        },
        "prices": {
            "in_per_m": PRICE_IN_PER_M,
            "out_per_m": PRICE_OUT_PER_M,
            "usd_to_inr": USD_TO_INR,
            "price_date": PRICE_DATE,
        },
        "started_at": started_at or datetime.now(timezone.utc).date().isoformat(),
        "repeats": repeats,
    }


def _check_or_create_manifest(manifest_path: Path, candidate: dict) -> dict:
    """Compare hashes, settings, and prices (NOT git_commit); allow larger repeats."""
    if not manifest_path.is_file():
        _atomic_write_json(manifest_path, candidate, sort_keys=False)
        return candidate

    existing = json.loads(manifest_path.read_text(encoding="utf-8"))
    for field in ("hashes", "settings", "prices"):
        if existing.get(field) != candidate.get(field):
            raise ValueError(f"manifest mismatch in {field}; refusing to continue run")

    if candidate["repeats"] > existing.get("repeats", 0):
        existing["repeats"] = candidate["repeats"]
        _atomic_write_json(manifest_path, existing, sort_keys=False)
    return existing


def _build_all_prompts(
    selected_items: Sequence[dict],
    versions: Mapping,
    index: PassageIndex,
    prompt: Mapping,
    *,
    arm: str,
    records: Mapping[str, Mapping] | None = None,
    end_days: Mapping[str, date | None] | None = None,
) -> tuple[list[tuple[list[Sequence[Passage]], str | None]], list[int]]:
    visible_all = frozenset(versions.keys())
    all_plans: list[tuple[list[Sequence[Passage]], str | None]] = []
    char_counts: list[int] = []
    for item in selected_items:
        q_text = item["question"]
        if arm == "E":
            assert records is not None
            visible, e_code = decide_e(q_text, records)
            if e_code is not None:
                all_plans.append(([], e_code))
                continue
            missing = sorted(visible - visible_all)
            if missing:
                raise ValueError(
                    f"arm E record(s) without loaded text: {', '.join(missing)}"
                )
            places = arm_b_places(q_text, index, visible)
        else:
            places = arm_b_places(q_text, index, visible_all)
        msg_end_days = end_days if arm == "D" else None
        messages, _passage_map = build_messages(
            q_text, places, versions, prompt, msg_end_days
        )
        char_counts.append(_check_prompt_budget(messages))
        all_plans.append((places, None))
    return all_plans, char_counts


def run_command(
    name: str,
    questions_set: str,
    repeats: int,
    live: bool,
    *,
    arm: str,
    prompt_version: int,
    dev_path: Path = DEV_ITEMS_PATH,
    seal_path: Path = DEFAULT_SEAL,
    statutes_root: Path = DEFAULT_STATUTES_ROOT,
    prompt_dir: Path = PROMPT_DIR,
    local_runs_dir: Path = LOCAL_RUNS_DIR,
    repo_root: Path = REPO_ROOT,
    input_fn: Callable[[str], str] = input,
    call_text_fn: Callable | None = None,
    emit: Callable[[str], None] = print,
    git_check_fn: Callable[[Path], str] | None = None,
    manifest_hashes_fn: Callable[[Path], dict[str, str]] | None = None,
) -> int:
    """Execute the `run` subcommand (dry run by default, paid run with --live)."""
    validate_run_name(name)
    validate_repeats(repeats)
    checked_arm = validate_arm(arm)
    version = validate_prompt_version(prompt_version)

    all_items, _dev_sha = load_locked_dev_items(dev_path=dev_path, seal_path=seal_path)
    selected_items = select_questions(all_items, questions_set)
    prompt = load_prompt(version, prompt_dir=prompt_dir)
    versions = load_printed_versions(statutes_root=statutes_root, expected_count=None if statutes_root != DEFAULT_STATUTES_ROOT else 26)
    meta_records = load_records(statutes_root) if checked_arm in ("D", "E") else None
    end_days = last_days(meta_records) if checked_arm == "D" and meta_records is not None else None
    passages = build_passages(versions, PASSAGE_SIZE)
    index = PassageIndex(versions, passages)

    all_plans, char_counts = _build_all_prompts(
        selected_items,
        versions,
        index,
        prompt,
        arm=checked_arm,
        records=meta_records,
        end_days=end_days,
    )
    silent_count = sum(1 for _places, code in all_plans if code is not None)
    est = estimate_prompts(char_counts, repeats)

    if not live:
        emit(format_estimate(est, version, arm=checked_arm, silent_count=silent_count))
        emit("Dry run only: nothing written, no model called.")
        return 0

    # --live order: 1) locks above, 2) git clean, 3) amendment committed,
    #               4) key/address set (yes/no only), 5) estimate, 6) owner types YES.
    git_commit = (git_check_fn or _check_git_clean_and_amendment)(repo_root)

    key_cfg = llm_call.TEXT_PROVIDERS[PROVIDER]
    has_key = bool(os.environ.get(key_cfg["key_env"]))
    has_endpoint = bool(os.environ.get(key_cfg["endpoint_env"]))
    emit(f"Key set: {'yes' if has_key else 'no'}")
    emit(f"Endpoint set: {'yes' if has_endpoint else 'no'}")
    if not (has_key and has_endpoint):
        raise ValueError("missing Azure key or endpoint environment variable")

    emit(format_estimate(est, version, arm=checked_arm, silent_count=silent_count))
    try:
        typed = input_fn("Type YES to start live run: ")
    except EOFError:
        typed = ""
    if typed.rstrip("\r\n") != "YES":
        emit("Aborted: YES was not typed. Nothing written, no model called.")
        return 1

    run_dir = Path(local_runs_dir) / name
    manifest_path = run_dir / "manifest.json"
    candidate = build_manifest(
        repo_root,
        git_commit,
        questions_set,
        [item["item_id"] for item in selected_items],
        repeats,
        arm=checked_arm,
        prompt_version=version,
        hashes=manifest_hashes_fn(repo_root) if manifest_hashes_fn is not None else None,
    )
    _check_or_create_manifest(manifest_path, candidate)

    active_call_text = call_text_fn or llm_call.call_text
    total_in = 0
    total_out = 0

    for rep in range(1, repeats + 1):
        rep_dir = run_dir / f"rep{rep}"
        cache_dir = rep_dir / "calls"
        for item, (places, e_code) in zip(selected_items, all_plans):
            iid = item["item_id"]
            result_path = rep_dir / f"{iid}.json"
            finish_code = ""
            if result_path.is_file():
                saved = json.loads(result_path.read_text(encoding="utf-8"))
                calls = saved["calls"]
                first_check = saved["first_check"]
                final_check = saved["final_check"]
                if not calls:
                    finish_code = parse_reply(saved["final_text"]).abstain_code or "NONE"
            elif e_code is not None:
                saved = {
                    "item_id": iid,
                    "repeat": rep,
                    "passages": {},
                    "first_check": None,
                    "final_check": None,
                    "failed": False,
                    "calls": [],
                    "final_text": f"ABSTAIN: {e_code}",
                }
                _atomic_write_json(result_path, saved, sort_keys=False)
                calls = []
                first_check = None
                final_check = None
                finish_code = e_code
            else:
                def _call_one(msgs, _cache=cache_dir):
                    return active_call_text(
                        msgs,
                        provider=PROVIDER,
                        model=MODEL,
                        max_tokens=MAX_TOKENS,
                        reasoning_effort=REASONING_EFFORT,
                        cache_dir=_cache,
                    )

                try:
                    outcome = run_one_question(
                        item["question"], places, versions, prompt, _call_one, end_days
                    )
                except llm_call.LLMError as exc:
                    emit(f"bench_run: LLMError on {iid} rep{rep}: {exc}")
                    return 1

                saved = {
                    "item_id": iid,
                    "repeat": rep,
                    "passages": outcome["passages"],
                    "first_check": outcome["first_check"],
                    "final_check": outcome["final_check"],
                    "failed": outcome["failed"],
                    "calls": outcome["calls"],
                    "final_text": outcome["final_text"],
                }
                _atomic_write_json(result_path, saved, sort_keys=False)
                calls = outcome["calls"]
                first_check = outcome["first_check"]
                final_check = outcome["final_check"]

            q_in = sum(c.get("in_tokens", 0) or 0 for c in calls)
            q_out = sum(c.get("out_tokens", 0) or 0 for c in calls)
            total_in += q_in
            total_out += q_out
            usd, inr = _tokens_cost(total_in, total_out)
            finishes = ",".join(str(c.get("finish_reason")) for c in calls) if calls else finish_code
            checks = f"{first_check or 'OK'}->{final_check or 'OK'}"
            emit(
                f"{iid} rep{rep} calls={len(calls)} checks={checks} "
                f"finish={finishes} tokens={q_in}/{q_out} "
                f"cost=${usd:.4f}/Rs.{inr:.2f}"
            )
    return 0


# ---------------------------------------------------------------- C6: score

def _serialize_fraction(value: Fraction | None) -> dict | None:
    if value is None:
        return None
    return {
        "numerator": value.numerator,
        "denominator": value.denominator,
        "decimal": round(float(value), 6),
    }


def _serialize_summary(summary: Mapping) -> dict:
    out: dict = {}
    for key, val in summary.items():
        if key == "reason_counts":
            out[key] = dict(val)
        else:
            row = dict(val)
            row["value"] = _serialize_fraction(row.get("value"))
            out[key] = row
    return out


def _fmt_frac(value: Fraction | None) -> str:
    if value is None:
        return "None"
    return f"{value.numerator}/{value.denominator} ({float(value):.4f})"


def _quote_provenance(
    parsed: ParsedReply,
    passage_map: Mapping[str, Sequence],
    records: Mapping[str, Mapping],
) -> list[dict]:
    if parsed.kind != "ANSWER":
        return []
    out: list[dict] = []
    cleaned_cache: dict[str, tuple[str, tuple[int, ...]]] = {}
    for pid, q_text in parsed.quotes:
        rid, hits, other_piece = locate_quote(pid, q_text, passage_map, records, cleaned_cache)
        if rid is None or not hits:
            out.append({"found": False})
            continue
        hit_start, hit_end = hits[0]
        orig_text = records[rid]["text"]
        _rec_clean, rec_pos = _cleaned_record(rid, records, cleaned_cache)
        raw_start = rec_pos[hit_start]
        raw_end = rec_pos[hit_end - 1] + 1
        digest = hashlib.sha256(orig_text[raw_start:raw_end].encode("utf-8")).hexdigest()
        out.append({
            "record_id": rid,
            "start": raw_start,
            "end": raw_end,
            "sha256": digest,
            "other_piece": bool(other_piece),
        })
    return out


def _load_verified_verdicts(
    items: Sequence[dict],
    dev_sha: str,
    verdicts_path: Path,
    seal_path: Path,
) -> dict[str, str]:
    seal = json.loads(Path(seal_path).read_text(encoding="utf-8"))
    verdicts_bytes = Path(verdicts_path).read_bytes()
    actual_sha = hashlib.sha256(verdicts_bytes).hexdigest()
    expected_sha = seal["dev_verdicts_sha256"]
    if actual_sha != expected_sha:
        raise ValueError(
            f"DEV verdicts SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
        )
    faults = verdict_faults(verdicts_bytes, list(items), dev_sha, "dev")
    if faults:
        raise ValueError("verdict_faults returned faults: " + ", ".join(faults))
    return json.loads(verdicts_bytes.decode("utf-8"))["verdicts"]


def score_command(
    name: str,
    write: bool,
    *,
    rules: bool = False,
    dev_path: Path = DEV_ITEMS_PATH,
    seal_path: Path = DEFAULT_SEAL,
    verdicts_path: Path = DEFAULT_VERDICTS_DEV,
    statutes_root: Path = DEFAULT_STATUTES_ROOT,
    local_runs_dir: Path = LOCAL_RUNS_DIR,
    public_runs_dir: Path = PUBLIC_RUNS_DIR,
    bench_score_path: Path = BENCH_SCORE_PATH,
    emit: Callable[[str], None] = print,
) -> int:
    """Execute the `score` subcommand (optionally writing the public DEV file)."""
    validate_run_name(name)
    run_dir = Path(local_runs_dir) / name
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"missing manifest for run {name!r}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    arm = validate_arm(manifest.get("settings", {}).get("arm"))
    if rules and arm != "B":
        raise ValueError("--rules is only allowed for runs of arm B")
    prompt_version = validate_prompt_version(manifest.get("settings", {}).get("prompt_version"))

    all_items, dev_sha = load_locked_dev_items(dev_path=dev_path, seal_path=seal_path)
    expected_dev_sha = manifest.get("hashes", {}).get(DEV_HASH_KEY)
    if expected_dev_sha != dev_sha:
        raise ValueError(
            f"DEV.jsonl hash differs from manifest (manifest={expected_dev_sha}, current={dev_sha})"
        )

    scored_with = sha256_lf(bench_score_path)
    verdicts = _load_verified_verdicts(all_items, dev_sha, verdicts_path, seal_path)

    expected_count = 26 if statutes_root == DEFAULT_STATUTES_ROOT else None
    versions = load_printed_versions(statutes_root=statutes_root, expected_count=expected_count)
    records = _records_for_check(versions)
    meta_records = load_records(statutes_root) if arm == "E" else None

    sec_counts: dict[tuple[str, str], int] = {}
    for ver in versions.values():
        key = (ver.act, ver.unit)
        sec_counts[key] = sec_counts.get(key, 0) + 1

    item_by_id = {item["item_id"]: item for item in all_items}
    item_ids: list[str] = list(manifest["settings"]["item_ids"])
    repeats = validate_repeats(manifest["repeats"])
    selected_items = [item_by_id[iid] for iid in item_ids]

    multi_version_ids: set[str] = set()
    for item in selected_items:
        if item.get("should_abstain"):
            continue
        gold_rid = item.get("gold_record_id")
        if gold_rid in versions:
            ver = versions[gold_rid]
            if sec_counts.get((ver.act, ver.unit), 0) > 1:
                multi_version_ids.add(item["item_id"])

    out_path = Path(public_runs_dir) / (f"{name}-rules.json" if rules else f"{name}.json")
    if write and out_path.exists():
        raise FileExistsError(f"refusing to overwrite existing file: {out_path}")

    results_by_id: dict[str, list] = {iid: [] for iid in item_ids}
    replies_out: list[dict] = []
    failed_checks = 0
    second_tries = 0
    blocked = 0
    blocked_by_counts: dict[str, int] = {}
    flagged_counts: dict[str, int] = {}
    cut = 0
    network_retries = 0
    quotes_other_piece = 0
    by_code_count = 0
    total_in = 0
    total_out = 0
    total_reasoning = 0
    reasoning_calls = 0
    models_returned: set[str] = set()

    for rep in range(1, repeats + 1):
        for iid in item_ids:
            result_path = run_dir / f"rep{rep}" / f"{iid}.json"
            if not result_path.is_file():
                raise ValueError(f"missing saved reply for {iid} repeat {rep}")
            saved = json.loads(result_path.read_text(encoding="utf-8"))
            calls = saved["calls"]
            passage_map = saved["passages"]
            item = item_by_id[iid]

            if arm == "E":
                assert meta_records is not None
                _expected_vis, expected_code = decide_e(item["question"], meta_records)
                if not calls:
                    if expected_code is None:
                        raise ValueError(
                            f"saved reply does not fit the arm for {iid} repeat {rep}"
                        )
                    last_text = saved["final_text"]
                    parsed = parse_reply(last_text)
                    if parsed.kind != "ABSTAIN" or parsed.abstain_code != expected_code:
                        raise ValueError(
                            f"saved reply does not fit the arm for {iid} repeat {rep}"
                        )
                else:
                    if expected_code is not None:
                        raise ValueError(
                            f"saved reply does not fit the arm for {iid} repeat {rep}"
                        )
                    last_text = calls[-1]["text"]
                    parsed = parse_reply(last_text)
            else:
                if not calls:
                    raise ValueError(
                        f"saved reply does not fit the arm for {iid} repeat {rep}"
                    )
                last_text = calls[-1]["text"]
                parsed = parse_reply(last_text)

            recomputed_final_check = check_reply(parsed, passage_map, records, item["question"])
            recomputed_failed = recomputed_final_check in ("FORM", "QUOTE")
            if (
                recomputed_final_check != saved.get("final_check")
                or recomputed_failed != saved.get("failed")
            ):
                raise ValueError(f"saved check mismatch for {iid} repeat {rep}")

            by_code = arm == "E" and not calls
            if rules:
                r_code = rules_code(item["question"])
                if r_code is not None:
                    parsed = ParsedReply(kind="ABSTAIN", abstain_code=r_code)
                    recomputed_final_check = None
                    recomputed_failed = False
                    by_code = True
            if by_code:
                by_code_count += 1

            score = score_reply(
                item,
                parsed,
                recomputed_failed,
                passage_map,
                records,
                verdicts.get(iid),
            )
            results_by_id[iid].append(score)

            if recomputed_failed:
                failed_checks += 1
            if len(calls) >= 2:
                second_tries += 1
            rep_in = 0
            rep_out = 0
            rep_reas = 0
            rep_has_reas = False
            finish_reasons: list[str | None] = []
            attempts_list: list[int] = []
            for c in calls:
                fr = c.get("finish_reason")
                finish_reasons.append(fr)
                if fr == "content_filter":
                    blocked += 1
                    label = c.get("block_label") or "unknown"
                    blocked_by_counts[label] = blocked_by_counts.get(label, 0) + 1
                for cat in c.get("flagged") or ():
                    flagged_counts[cat] = flagged_counts.get(cat, 0) + 1
                if fr == "length":
                    cut += 1
                att = int(c.get("attempts", 1) or 1)
                attempts_list.append(att)
                network_retries += max(0, att - 1)
                rep_in += c.get("in_tokens", 0) or 0
                rep_out += c.get("out_tokens", 0) or 0
                rt = c.get("reasoning_tokens")
                if rt is not None:
                    rep_reas += rt
                    rep_has_reas = True
                    reasoning_calls += 1
                mr = c.get("model_returned")
                if mr is not None:
                    models_returned.add(str(mr))

            total_in += rep_in
            total_out += rep_out
            total_reasoning += rep_reas

            quote_prov = _quote_provenance(parsed, passage_map, records)
            quotes_other_piece += sum(1 for q in quote_prov if q.get("other_piece") is True)
            replies_out.append({
                "item_id": iid,
                "repeat": rep,
                "kind": parsed.kind,
                "abstain_code": parsed.abstain_code,
                "first_check": saved.get("first_check"),
                "final_check": recomputed_final_check,
                "failed": recomputed_failed,
                "outcome": score.outcome,
                "reasons": list(score.reasons),
                "version_right": score.version_right,
                "finish_reasons": finish_reasons,
                "tokens": {
                    "in_tokens": rep_in,
                    "out_tokens": rep_out,
                    "reasoning_tokens": rep_reas if rep_has_reas else None,
                },
                "attempts": attempts_list,
                "quotes": quote_prov,
                "by_code": by_code,
            })

    summary = summarize(selected_items, results_by_id, multi_version_ids)
    usd, inr = _tokens_cost(total_in, total_out)
    models_sorted = sorted(models_returned)

    reasoning_total_out = total_reasoning if reasoning_calls > 0 else None
    reasoning_display = (
        f"{total_reasoning} ({reasoning_calls} calls)"
        if reasoning_calls > 0
        else "not reported"
    )
    blocked_by = dict(sorted(blocked_by_counts.items()))
    flagged_not_blocked = dict(sorted(flagged_counts.items()))
    counts = {
        "failed_checks": failed_checks,
        "second_tries": second_tries,
        "blocked": blocked,
        "blocked_by": blocked_by,
        "flagged_not_blocked": flagged_not_blocked,
        "cut": cut,
        "network_retries": network_retries,
        "quotes_other_piece": quotes_other_piece,
        "by_code": by_code_count,
        "in_tokens": total_in,
        "out_tokens": total_out,
        "reasoning_tokens": reasoning_total_out,
        "reasoning_tokens_calls": reasoning_calls,
        "cost_usd": round(usd, 6),
        "cost_inr": round(inr, 4),
    }

    arm_label = "B + rules" if rules else arm
    emit(f"Run: {name} (repeats={repeats}, questions={len(item_ids)})")
    emit(f"Arm: {arm_label}")
    emit(f"Prompt: v{prompt_version}")
    emit(f"Scorer at run: {manifest.get('hashes', {}).get(SCORER_HASH_KEY)}")
    emit(f"Scored with:   {scored_with}")
    for metric in (
        "er",
        "accuracy",
        "right_share",
        "wrong_share",
        "silent_share",
        "version_accuracy",
        "multi_version_accuracy",
        "right_reason",
    ):
        row = summary[metric]
        emit(
            f"  {metric:24s} {_fmt_frac(row['value'])} "
            f"(q={row['n_questions']}, r={row['n_replies']})"
        )
    emit(f"  reason_counts: {json.dumps(summary['reason_counts'], sort_keys=True)}")
    emit(
        f"Counts: failed_checks={failed_checks}, second_tries={second_tries}, "
        f"blocked={blocked}, cut={cut}, network_retries={network_retries}, "
        f"quotes_other_piece={quotes_other_piece}, by_code={by_code_count}"
    )
    emit(
        f"Blocked by: {json.dumps(blocked_by, sort_keys=True)}, "
        f"flagged but not blocked: {json.dumps(flagged_not_blocked, sort_keys=True)}"
    )
    emit(
        f"Tokens: in={total_in}, out={total_out}, reasoning={reasoning_display}, "
        f"cost=${usd:.4f} / Rs.{inr:.2f}"
    )
    emit(f"Models returned: {', '.join(models_sorted) if models_sorted else 'none'}")
    for entry in replies_out:
        reasons_str = ",".join(entry["reasons"]) if entry["reasons"] else "-"
        emit(f"  {entry['item_id']} rep{entry['repeat']}: {entry['outcome']} [{reasons_str}]")

    if write:
        out_manifest = {
            "git_commit": manifest["git_commit"],
            "hashes": manifest["hashes"],
            "scored_with": scored_with,
            "settings": manifest["settings"],
            "prices": manifest["prices"],
            "started_at": manifest["started_at"],
            "repeats": repeats,
        }
        if rules:
            out_manifest["rules"] = {
                "based_on": name,
                "hashes": {
                    "divergence/bench_arms.py": sha256_lf(BENCH_ARMS_PATH),
                    "divergence/bench_reader.py": sha256_lf(BENCH_READER_PATH),
                },
            }
        doc = {
            "note": PUBLIC_NOTE,
            "manifest": out_manifest,
            "summary": _serialize_summary(summary),
            "counts": counts,
            "models_returned": models_sorted,
            "replies": replies_out,
        }
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "xb") as stream:
            stream.write((json.dumps(doc, indent=2, sort_keys=False, ensure_ascii=False) + "\n").encode("utf-8"))
        emit(f"Wrote {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="dry-run estimate or live DEV run for arms B, D, or E")
    p_run.add_argument("--name", required=True)
    p_run.add_argument("--questions", required=True, choices=("pilot", "tuning"))
    p_run.add_argument("--repeats", required=True, type=int)
    p_run.add_argument("--prompt", required=True, type=int, choices=PROMPT_VERSIONS)
    p_run.add_argument("--arm", required=True, choices=ARMS)
    p_run.add_argument("--live", action="store_true")

    p_score = sub.add_parser("score", help="score a completed local DEV run")
    p_score.add_argument("--name", required=True)
    p_score.add_argument("--write", action="store_true")
    p_score.add_argument("--rules", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return run_command(
                args.name,
                args.questions,
                args.repeats,
                args.live,
                arm=args.arm,
                prompt_version=args.prompt,
            )
        return score_command(args.name, args.write, rules=args.rules)
    except (OSError, KeyError, TypeError, ValueError, FileExistsError) as exc:
        print(f"bench_run: ERROR {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
