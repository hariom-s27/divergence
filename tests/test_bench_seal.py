"""P10f bench_seal: one valid invented TEST of 100 items, then one broken copy per lock (no law text)."""
import json
import re
import shutil

import pytest

from divergence import bench_build as bb
from divergence import bench_seal
from divergence import bench_slots as bs
from divergence import bench_verdict as vd
from divergence.statute_schema import body_sha256

from test_bench_build import _write_draft, draft_rows
from test_bench_slots import BODIES, PHRASES, _rows, make_corpus

STRATA = {"version_lookup": 0.4, "proviso_condition": 0.1, "cross_act_counterpart": 0.2, "cross_year_change": 0.02,
          "abstain_boundary": 0.28}  # the invented Acts have few tax-year changes
LOCKS = ["count", "rules", "keys", "keycheck", "rebuild", "test_verdicts", "dev_verdicts", "different_secrets"]
SEALED = {"items": "items_sha256", "nuggets": "nuggets_sha256", "test_verdicts": "test_verdicts_sha256",
          "dev_verdicts": "dev_verdicts_sha256", "dev_items": "dev_items_sha256"}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Built once, never changed by a test: every test works on its own copy."""
    base = tmp_path_factory.mktemp("sealworld")
    root, spec, _ = make_corpus(base, test={"pairs": 46, "undated": 8}, dev={"pairs": 3, "undated": 1},
                                max_test_items_per_unit=100, strata=STRATA)
    for path in (root / "records").glob("*/*.json"):
        rec = json.loads(path.read_text(encoding="utf-8"))
        rec["body_sha256"] = body_sha256(BODIES.get(rec["record_id"], ""))
        path.write_text(json.dumps(rec), encoding="utf-8")
    slot_rows = _rows(bs.generate(spec, root)[0])
    (base / "SLOTS.csv").write_bytes(bs.csv_bytes(slot_rows))
    for split in ("test", "dev"):
        rows = draft_rows(slot_rows, split)
        for n, row in enumerate(rows):
            if n % 3 == 0:
                row["question"] = row["question"].replace("which version applies?", "does the zorp apply?")
        rows[0]["notes"] = "no-change; private remark"
        _write_draft(base / f"{split}.csv", rows)
        assert bb.main(["--draft", str(base / f"{split}.csv"), "--created", "2026-11-21", "--slots",
                        str(base / "SLOTS.csv"), "--spec", str(base / "spec.json"), "--root", str(root),
                        "--bench-dir", str(base / "bench")]) == 0
    return base


@pytest.fixture
def case(world, tmp_path):
    local = world / "bench" / "_local"
    files = {"items": local / "items" / "TEST.jsonl", "status": local / "items" / "TEST.status.csv",
             "nuggets": local / "nuggets" / "test.jsonl", "dev_items": world / "bench" / "items" / "DEV.jsonl",
             "draft": world / "test.csv"}
    out = {}
    for key, src in files.items():
        out[key] = tmp_path / key / src.name      # own folders: TEST.jsonl and test.jsonl clash on Windows
        out[key].parent.mkdir()
        shutil.copyfile(src, out[key])
    out.update(test_verdicts=tmp_path / "v_test.json", dev_verdicts=tmp_path / "v_dev.json", root=world / "statutes",
               seal=tmp_path / "out" / "TEST-SEAL.json", world=world, tmp=tmp_path)
    write_verdicts(out, "test")
    write_verdicts(out, "dev")
    return out


def write_verdicts(case, split, change=None):
    items, sha = vd.load_items(case["items" if split == "test" else "dev_items"])
    ids = [i["item_id"] for i in vd.candidates(items)]
    assert len(ids) >= 2
    values = {iid: ("yes", "no", "not_yes_no")[n % 3] for n, iid in enumerate(ids)}
    record = vd.verdict_record(split, sha, values)
    if change:
        change(record)
    case[f"{split}_verdicts"].write_bytes(vd.json_bytes(record))


def seal(case, *extra):
    return bench_seal.main(["--seal", str(case["items"]), str(case["nuggets"]), "--draft", str(case["draft"]),
                            "--test-verdicts", str(case["test_verdicts"]), "--dev-items", str(case["dev_items"]),
                            "--dev-verdicts", str(case["dev_verdicts"]), "--slots", str(case["world"] / "SLOTS.csv"),
                            "--spec", str(case["world"] / "spec.json"), "--root", str(case["root"]),
                            "--status", str(case["status"]), "--seal-file", str(case["seal"]), *extra])


def check(case, *keys):
    args = ["--check", str(case["items"]), str(case["nuggets"]), "--spec", str(case["world"] / "spec.json"),
            "--seal-file", str(case["seal"])]
    for key in keys:
        args += ["--" + key.replace("_", "-"), str(case[key])]
    return bench_seal.main(args)


def lock_lines(out):
    return dict(re.findall(r"^lock (\w+): (OK|FAILED)", out, re.M))


def no_text(out):
    return not any(w in out for w in ("zorp", "version applies", "As in force", "private remark", *PHRASES.values()))


def edit_items(case, change):
    items = vd.parse_items(case["items"].read_bytes())
    items = change(items) or items
    case["items"].write_bytes(bb.jsonl_bytes(items))
    write_verdicts(case, "test")       # valid for the changed items, so that only the wanted locks fail


# ---------------------------------------------------------------- the valid example

def test_valid_100_items_seal_and_check(case, capsys):
    assert seal(case) == 0
    out = capsys.readouterr().out
    assert lock_lines(out) == dict.fromkeys(LOCKS, "OK") and list(lock_lines(out)) == LOCKS
    assert no_text(out)
    assert check(case) == 0
    assert check(case, "test_verdicts", "dev_verdicts", "dev_items") == 0
    assert "OK (5 file(s) compared)" in capsys.readouterr().out


def test_seal_has_no_verdict_counts(case):
    assert seal(case) == 0
    raw = case["seal"].read_bytes()
    record = json.loads(raw)
    assert set(record) == {"seal_version", "spec_sha256", "items_file", "items_sha256", "item_count", "nuggets_file",
                           "nuggets_sha256", "key_count", "test_verdicts_sha256", "dev_verdicts_sha256",
                           "dev_items_sha256", "verdict_rule"}
    assert record["seal_version"] == 2 and record["item_count"] == 100
    assert record["key_count"] == len(case["nuggets"].read_bytes().splitlines())
    assert record["verdict_rule"] == vd.RULE and raw.endswith(b"}\n") and b"\r" not in raw
    for key in ("test_verdicts", "dev_verdicts"):
        assert json.loads(case[key].read_bytes())["secret"].encode() not in raw


def test_dry_run_never_writes(case, capsys):
    assert seal(case, "--dry-run") == 0
    case["nuggets"].write_bytes(b"")
    assert seal(case, "--dry-run") == 1
    assert not case["seal"].parent.exists()
    assert "dry run, all locks OK" in capsys.readouterr().out


def test_existing_seal_refused(case, capsys):
    assert seal(case) == 0
    before = case["seal"].read_bytes()
    assert seal(case) == 2 and seal(case, "--dry-run") == 2
    assert case["seal"].read_bytes() == before
    assert "refusing to overwrite" in capsys.readouterr().out


# ---------------------------------------------------------------- one broken copy per lock

def drop_last_item(case):
    edit_items(case, lambda items: items[:-1])


def wrong_split(case):
    def change(items):
        items[0]["split"] = "dev"
    items = vd.parse_items(case["items"].read_bytes())
    change(items)
    case["items"].write_bytes(bb.jsonl_bytes(items))


def repeated_id(case):
    items = vd.parse_items(case["items"].read_bytes())
    case["items"].write_bytes(bb.jsonl_bytes(items[:-1] + [items[0]]))


def body_absent(case):
    root = case["tmp"] / "statutes"
    shutil.copytree(case["root"], root)
    (root / "_local_text" / "2025" / "W-v1.txt").unlink()
    case["root"] = root


def caveats_absent(case):
    root = case["tmp"] / "statutes"
    shutil.copytree(case["root"], root)
    (root / "census" / "BODY-CAVEATS.csv").unlink()
    case["root"] = root


def rule_fails(case):
    def change(items):
        next(i for i in items if i["nuggets"])["nuggets"][0]["sha16"] = "0" * 16
    edit_items(case, change)


def three_without_key(case):
    ids = set()

    def change(items):
        for item in [i for i in items if not i["should_abstain"]][:3]:
            item["nuggets"] = []
            ids.add(item["item_id"])
    edit_items(case, change)
    lines = [n for n in vd.parse_items(case["nuggets"].read_bytes()) if n["item_id"] not in ids]
    case["nuggets"].write_bytes(bb.jsonl_bytes(lines))


def empty_nuggets(case):
    case["nuggets"].write_bytes(b"")


def moved_nugget_line(case):
    lines = vd.parse_items(case["nuggets"].read_bytes())
    lines[0]["start"] += 1
    case["nuggets"].write_bytes(bb.jsonl_bytes(lines))


def doubled_nugget_line(case):
    data = case["nuggets"].read_bytes()
    case["nuggets"].write_bytes(data + data.splitlines(keepends=True)[0])


def not_the_owner(case):
    def change(items):
        items[0]["author"] = "claude-draft"
    edit_items(case, change)


def one_letter_in_draft(case):
    data = case["draft"].read_bytes()
    assert data.count(b"zorp") > 1
    case["draft"].write_bytes(data.replace(b"zorp", b"zorq", 1))


def two_created_dates(case):
    def change(items):
        items[0]["created"] = "2026-11-22"
    edit_items(case, change)


def verdicts_for_other_items(case):
    shutil.copyfile(case["dev_verdicts"], case["test_verdicts"])


def other_items_hash(split):
    return lambda case: write_verdicts(case, split, lambda r: r.update(items_sha256="0" * 64))


def missing_verdict(split):
    return lambda case: write_verdicts(case, split, lambda r: r["verdicts"].pop(min(r["verdicts"])))


def bad_value(case):
    write_verdicts(case, "test", lambda r: r["verdicts"].update({min(r["verdicts"]): "depends"}))


def id_in_both(case):
    write_verdicts(case, "test", lambda r: r["not_yes_no"].append(max(r["verdicts"])))


def extra_id(case):
    write_verdicts(case, "test", lambda r: r["verdicts"].update({"T-999-a": "yes"}))


def short_secret(case):
    write_verdicts(case, "test", lambda r: r.update(secret="abc"))


def same_secret(case):
    secret = json.loads(case["dev_verdicts"].read_bytes())["secret"]
    write_verdicts(case, "test", lambda r: r.update(secret=secret))


BROKEN = [
    (drop_last_item, {"count", "rules", "rebuild"}),
    (wrong_split, {"count", "rules", "rebuild", "test_verdicts"}),
    (repeated_id, {"count", "rules", "keys", "rebuild", "test_verdicts"}),
    (body_absent, {"rules", "keycheck", "rebuild"}),
    (caveats_absent, {"rules"}),
    (rule_fails, {"rules", "rebuild"}),
    (three_without_key, {"keys", "keycheck", "rebuild"}),
    (empty_nuggets, {"keys", "rebuild"}),
    (moved_nugget_line, {"keys", "rebuild"}),
    (doubled_nugget_line, {"keys", "rebuild"}),
    (not_the_owner, {"keycheck", "rebuild"}),
    (one_letter_in_draft, {"rebuild"}),
    (two_created_dates, {"rebuild"}),
    (verdicts_for_other_items, {"test_verdicts", "different_secrets"}),
    (other_items_hash("test"), {"test_verdicts"}),
    (missing_verdict("test"), {"test_verdicts"}),
    (bad_value, {"test_verdicts"}),
    (id_in_both, {"test_verdicts"}),
    (extra_id, {"test_verdicts"}),
    (short_secret, {"test_verdicts"}),
    (other_items_hash("dev"), {"dev_verdicts"}),
    (missing_verdict("dev"), {"dev_verdicts"}),
    (same_secret, {"different_secrets"}),
]


@pytest.mark.parametrize("break_it, want", BROKEN,
                         ids=[f"{n:02d}-{f.__qualname__.split('.')[0]}" for n, (f, _) in enumerate(BROKEN, 1)])
def test_broken_copy_fails_and_writes_nothing(case, capsys, break_it, want):
    break_it(case)
    assert seal(case) == 1
    out = capsys.readouterr().out
    assert {name for name, state in lock_lines(out).items() if state == "FAILED"} == want, out
    assert len(lock_lines(out)) == 8 and "nothing written" in out
    assert not case["seal"].exists() and no_text(out)


def test_every_lock_has_a_broken_copy():
    assert set().union(*(want for _, want in BROKEN)) == set(LOCKS)


# ---------------------------------------------------------------- after the seal

@pytest.mark.parametrize("key", list(SEALED))
def test_changed_byte_found(case, capsys, key):
    assert seal(case) == 0
    data = bytearray(case[key].read_bytes())
    data[len(data) // 2] ^= 1
    case[key].write_bytes(bytes(data))
    capsys.readouterr()
    assert check(case, "test_verdicts", "dev_verdicts", "dev_items") == 1
    out = capsys.readouterr().out
    assert f"MISMATCH fields {SEALED[key]}" in out and no_text(out)


def test_check_names_a_missing_file_or_seal(case, capsys):
    assert check(case) == 2
    assert seal(case) == 0
    case["dev_verdicts"].unlink()
    assert check(case) == 0
    assert check(case, "dev_verdicts") == 2
    assert "FileNotFoundError v_dev.json" in capsys.readouterr().out


def test_seal_needs_all_files(case):
    with pytest.raises(SystemExit) as stop:
        bench_seal.main(["--seal", str(case["items"]), str(case["nuggets"]), "--draft", str(case["draft"])])
    assert stop.value.code == 2
