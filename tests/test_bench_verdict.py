"""P10f bench_verdict on invented items and bodies in tmp_path (placeholder words, no law text)."""
import csv
import hashlib
import io
import json
from pathlib import Path

import pytest

from divergence import bench_verdict as vd
from divergence.statute_schema import body_sha256

DEV = Path(__file__).resolve().parents[1] / "divergence" / "bench" / "items" / "DEV.jsonl"
RID = "act:1961:X:v1"
BODY = "Zeta placeholder one. Omicron marker words here. Upsilon badge follows.\n"
QUESTIONS = {  # five candidates, one other question
    "T-001-a": "As in force on 1 May 2025, does the zorp count?",
    "T-001-b": "As in force on 2 May 2025, does the zorp count?",
    "T-002-a": "As in force on 3 June 2025, is the zorp\u2019s badge \u201cvalid\u201d?",
    "T-002-b": "As in force on 4 June 2025, must the zorp wait?",
    "T-003-a": "As in force on 5 June 2025, may the zorp leave?",
    "T-003-b": "As in force on 6 May 2025, what must the zorp do?",
}
CANDIDATES = ["T-001-a", "T-001-b", "T-002-a", "T-002-b", "T-003-a"]
HIDDEN = ("zorp", "Zeta", "Omicron", "Upsilon", "private remark")
A = {"T-001-a": "yes", "T-001-b": "no", "T-002-a": "yes", "T-002-b": "depends", "T-003-a": "not_yes_no"}
B = {"T-001-a": " YES ", "T-001-b": "no", "T-002-a": "no", "T-002-b": "yes", "T-003-a": "not_yes_no"}
FINAL = {"T-002-a": "no", "T-002-b": "Yes"}


def _item(iid, question, abstain=False, phrase="Omicron marker"):
    start = BODY.index(phrase)
    keys = [] if abstain else [{"record_id": RID, "start": start, "end": start + len(phrase), "sha16": "0" * 16,
                                "match": "exact", "quotes_gazette": False}]
    return {"item_id": iid, "split": "test", "slot_id": iid.rsplit("-", 1)[0], "question": question, "act": "1961",
            "unit": "X", "as_of": "2025-05-01", "tax_year": None, "dated": True,
            "gold_status": "NO_APPLICABLE_VERSION" if abstain else "FOUND",
            "gold_record_id": None if abstain else RID, "gold_reasons": ["after_repeal"] if abstain else [],
            "should_abstain": abstain, "abstain_category": "false_premise" if abstain else None, "nuggets": keys}


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "statutes"
    for path, text in ((root / "records" / "1961" / "x-v1.json",
                        json.dumps({"record_id": RID, "act": "1961", "storage_mode": "local_only",
                                    "body_sha256": body_sha256(BODY)})),
                       (root / "_local_text" / "1961" / "x-v1.txt", BODY)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    out = {"root": root, "local": tmp_path / "_local", "items": tmp_path / "items.jsonl", "tmp": tmp_path}
    write_items(out, items())
    return out


def items():
    return [_item(i, q) for i, q in QUESTIONS.items()] + [_item("T-004-a", "Is the zorp here?", abstain=True)]


def write_items(env, rows):
    env["items"].write_bytes("".join(json.dumps(r) + "\n" for r in rows).encode("utf-8"))


def run(env, mode, *args):
    return vd.main([f"--{mode}", "--items", str(env["items"]), "--root", str(env["root"]), *map(str, args)],
                   local_root=env["local"])


def make(env, *args):
    assert run(env, "make", "--out", env["local"] / "pack", *args) == 0
    return env["local"] / "pack"


def read(path):
    return list(csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8"), newline="")))


def fill(src, dst, encoding="utf-8", **columns):
    """Copy a sheet and set columns from {column: {item_id: value}}."""
    rows = read(src)
    for row in rows:
        for column, values in columns.items():
            row[column] = values.get(row["item_id"], "")
    buf = io.StringIO()
    writer = csv.DictWriter(buf, list(rows[0]), lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    dst.write_bytes(buf.getvalue().encode(encoding))
    return dst


def answered(env, a=A, b=B):
    sheet, why = make(env) / "verdict.csv", dict.fromkeys(QUESTIONS, "private remark")
    return (fill(sheet, env["tmp"] / "a.csv", verdict=a, reason=why),
            fill(sheet, env["tmp"] / "b.csv", verdict=b, reason=why))


def settled(env, final=FINAL):
    a, b = answered(env)
    settle = env["local"] / "settle.csv"
    assert run(env, "compare", "--a", a, "--b", b, "--out", settle) == 0
    done = fill(settle, env["tmp"] / "settled.csv", final=final, final_reason=dict.fromkeys(FINAL, "private remark"))
    return ["--a", a, "--b", b, "--settle", done]


def refused(capsys, code, *words):
    out = capsys.readouterr()
    assert code == 2
    assert all(w in out.err for w in words), out.err
    assert not any(w in out.out + out.err for w in HIDDEN), out.err
    return True


# ---------------------------------------------------------------- rule

def test_may_date_is_no_candidate():
    assert not vd.is_candidate(_item("T-001-a", "As in force on 1 May 2025, what is owed?"))
    assert vd.is_candidate(_item("T-001-a", "As in force on 1 May 2025, may a zorp ask what is owed?"))


def test_does_after_act_year_is_candidate():
    assert vd.is_candidate(_item("T-001-a", "As in force on 1 June 2025, under section 9 of the Act, 1961, does it?"))


def test_at_what_rate_is_not():
    assert not vd.is_candidate(_item("T-001-a", "At what rate must the zorp pay?"))
    assert not vd.is_candidate(_item("T-001-a", "Name the zorp."))


def test_abstain_item_never():
    assert not vd.is_candidate(_item("T-001-a", "Is the zorp here?", abstain=True))


def test_dev_gives_the_ten_ids():
    rows = vd.parse_items(DEV.read_bytes())
    assert [i["item_id"] for i in vd.candidates(rows)] == [
        "D-001-a", "D-001-b", "D-002-a", "D-002-b", "D-003-a", "D-003-b", "D-008-a", "D-008-b", "D-011-a", "D-012-b"]


# ---------------------------------------------------------------- make

def test_make_verdict_sheet_has_no_key(env, capsys):
    pack = make(env, "--keycheck-ids", "T-003-b,T-001-a")
    raw = (pack / "verdict.csv").read_bytes()
    rows = read(pack / "verdict.csv")
    assert [r["item_id"] for r in rows] == CANDIDATES
    assert tuple(rows[0]) == vd.VERDICT_SHEET and not any(r["verdict"] or r["reason"] for r in rows)
    assert b"Omicron" not in raw and RID.encode() not in raw
    want = hashlib.sha256((QUESTIONS["T-001-a"] + "\n" + body_sha256(BODY)).encode("utf-8")).hexdigest()[:16]
    assert rows[0]["row_code"] == "r" + want
    checks = read(pack / "keycheck.csv")
    assert [r["item_id"] for r in checks] == ["T-001-a", "T-003-b"]
    assert tuple(checks[0]) == vd.KEYCHECK_SHEET and checks[0]["key_phrases"] == "[1] Omicron marker"
    assert RID in checks[0]["gold_summary"] and not checks[0]["key_ok"]
    assert sorted(p.stem for p in (pack / "texts").iterdir()) == sorted(QUESTIONS)
    assert (pack / checks[1]["text_file"]).read_bytes() == BODY.encode("utf-8")
    out = capsys.readouterr().out
    assert hashlib.sha256(raw).hexdigest() in out and "rows 5" in out and "rows 2" in out
    assert not any(w in out for w in HIDDEN)


def test_make_without_keycheck_ids_writes_no_keycheck(env):
    pack = make(env)
    assert sorted(p.name for p in pack.iterdir()) == ["texts", "verdict.csv"]


def test_make_refuses_outside_local_or_existing(env, capsys):
    assert refused(capsys, run(env, "make", "--out", env["tmp"] / "elsewhere"), "inside")
    assert not (env["tmp"] / "elsewhere").exists()
    (env["local"] / "pack").mkdir(parents=True)
    assert refused(capsys, run(env, "make", "--out", env["local"] / "pack"), "overwrite")


def test_make_refuses_body_hash_mismatch(env, capsys):
    (env["root"] / "_local_text" / "1961" / "x-v1.txt").write_bytes(BODY.replace("one", "two").encode("utf-8"))
    assert refused(capsys, run(env, "make", "--out", env["local"] / "pack"), "T-001-a", "sha256 differs")
    assert not (env["local"] / "pack").exists()


@pytest.mark.parametrize("ids, word", [("T-009-a", "T-009-a"), ("T-004-a", "no key"), ("T-001-a,T-001-a", "repeated"),
                                       (" , ", "empty")])
def test_make_refuses_bad_keycheck_ids(env, capsys, ids, word):
    assert refused(capsys, run(env, "make", "--out", env["local"] / "pack", "--keycheck-ids", ids), word)


# ---------------------------------------------------------------- returned sheets

def _compare(env, a, b):
    return run(env, "compare", "--a", a, "--b", b, "--out", env["local"] / "settle.csv")


@pytest.mark.parametrize("encoding", ["cp1252", "utf-8-sig"])
def test_windows_1252_sheet_is_read(env, encoding):
    a, b = answered(env)
    again = fill(a, env["tmp"] / "again.csv", encoding, reason=dict.fromkeys(CANDIDATES, "caf\u00e9 \u201cok\u201d"),
                 verdict=A)
    assert _compare(env, again, b) == 0
    assert read(env["local"] / "settle.csv")[0]["a_reason"] == "caf\u00e9 \u201cok\u201d"


def test_changed_question_refused(env, capsys):
    a, b = answered(env)
    rows = items()
    rows[1]["question"] = rows[1]["question"].replace("count", "matter")
    write_items(env, rows)
    capsys.readouterr()
    assert refused(capsys, _compare(env, a, b), "T-001-b", "row_code differs")


@pytest.mark.parametrize("value", ["", "maybe", "y"])
def test_blank_or_unknown_verdict_refused(env, capsys, value):
    a, b = answered(env, b=dict(B, **{"T-002-a": value}))
    capsys.readouterr()
    assert refused(capsys, _compare(env, a, b), "b.csv", "T-002-a")
    assert not (env["local"] / "settle.csv").exists()


def test_missing_repeated_or_unknown_ids_refused(env, capsys):
    a, b = answered(env)
    lines = b.read_bytes().split(b"\r\n")
    cases = {"missing item ids: T-001-a": lines[:1] + lines[2:], "repeated item id T-001-a": lines[:2] + lines[1:],
             "unexpected item id at T-009-a": lines[:1] + [lines[1].replace(b"T-001-a", b"T-009-a")] + lines[2:],
             "unexpected item id at row 2": lines[:1] + [lines[1].replace(b"T-001-a", b"the zorp")] + lines[2:],
             "columns missing or repeated: verdict": [lines[0].replace(b"verdict", b"answer")] + lines[1:]}
    capsys.readouterr()
    for word, content in cases.items():
        b.write_bytes(b"\r\n".join(content))
        assert refused(capsys, _compare(env, a, b), word)


def test_extra_columns_and_blank_rows_are_ignored(env):
    a, b = answered(env)
    lines = b.read_bytes().split(b"\r\n")
    b.write_bytes(b"\r\n".join([b"extra," + lines[0]] + [b"x," + ln for ln in lines[1:-1]] + [b",,,", b""]))
    assert _compare(env, a, b) == 0


def test_depends_needs_reason(env, capsys):
    a, b = answered(env)
    fill(a, a, reason={})
    capsys.readouterr()
    assert refused(capsys, _compare(env, a, b), "T-002-b", "needs a reason")


# ---------------------------------------------------------------- compare and final

def test_compare_settles_and_lists(env, capsys):
    a, b = answered(env)
    capsys.readouterr()
    assert _compare(env, a, b) == 0
    out = capsys.readouterr().out
    assert "candidates 5, settled alone 3" in out and "to settle 2: T-002-a, T-002-b" in out
    assert "at least one depends 1: T-002-b" in out
    rows = read(env["local"] / "settle.csv")
    assert tuple(rows[0]) == vd.SETTLE_SHEET and not any(r["final"] or r["final_reason"] for r in rows)
    assert [(r["a_verdict"], r["b_verdict"]) for r in rows] == [("yes", "no"), ("depends", "yes")]
    assert refused(capsys, _compare(env, a, b), "overwrite")


def test_final_file_is_valid_for_its_items(env):
    args = settled(env)
    out = env["local"] / "verdicts.json"
    assert run(env, "final", *args, "--out", out) == 0
    data, raw = out.read_bytes(), env["items"].read_bytes()
    obj = json.loads(data)
    assert obj["verdicts"] == {"T-001-a": "yes", "T-001-b": "no", "T-002-a": "no", "T-002-b": "yes"}
    assert obj["not_yes_no"] == ["T-003-a"] and data == vd.json_bytes(obj) and data.endswith(b"}\n")
    assert vd.verdict_faults(data, items(), hashlib.sha256(raw).hexdigest(), "test") == []
    assert vd.verdict_faults(data, items(), hashlib.sha256(raw).hexdigest(), "dev") == ["WRONG_SPLIT"]


@pytest.mark.parametrize("value, word", [("depends", "unclear question: rewrite it before the seal"),
                                         ("", "answer must be"), ("maybe", "answer must be")])
def test_depends_as_final_refused(env, capsys, value, word):
    args = settled(env, dict(FINAL, **{"T-002-b": value}))
    capsys.readouterr()
    assert refused(capsys, run(env, "final", *args, "--out", env["local"] / "v.json"), "T-002-b", word)
    assert not (env["local"] / "v.json").exists()


def test_final_needs_a_reason(env, capsys):
    args = settled(env)
    fill(args[-1], args[-1], final_reason={"T-002-a": "private remark"})
    capsys.readouterr()
    assert refused(capsys, run(env, "final", *args, "--out", env["local"] / "v.json"), "T-002-b", "final_reason")


def test_console_and_audit_hide_split_and_text(env, capsys):
    """Swapping every yes and no must leave the console (without the fingerprint) and the audit unchanged."""
    swap = {"yes": "no", "no": "yes"}
    seen = []
    for turn, flip in (("one", False), ("two", True)):
        sub = dict(env, local=env["local"] / turn, tmp=env["tmp"] / turn)
        sub["tmp"].mkdir()

        def turned(values):
            return {i: swap.get(v.strip().lower(), v) if flip else v for i, v in values.items()}
        a, b = answered(sub, turned(A), turned(B))
        capsys.readouterr()
        assert _compare(sub, a, b) == 0
        done = fill(sub["local"] / "settle.csv", sub["tmp"] / "s.csv", final=turned(FINAL),
                    final_reason=dict.fromkeys(FINAL, "private remark"))
        out, audit = sub["local"] / "v.json", sub["tmp"] / "audit.json"
        assert run(sub, "final", "--a", a, "--b", b, "--settle", done, "--out", out, "--audit", audit) == 0
        console = capsys.readouterr().out
        assert not any(w in console for w in HIDDEN)
        for sheet in (a, b, done):
            assert hashlib.sha256(sheet.read_bytes()).hexdigest() not in console + audit.read_text(encoding="utf-8")
        sha = hashlib.sha256(out.read_bytes()).hexdigest()
        assert sha in console
        seen.append((console.replace(sha, ""), audit.read_bytes()))
    assert seen[0] == seen[1]
    assert json.loads(seen[0][1]) == {"candidates": 5, "same_alone": 3, "settled_together": 2, "any_depends": 1,
                                      "final_verdicts": 4, "final_not_yes_no": 1}


def test_two_finals_have_different_secrets(env):
    args, objs = settled(env), []
    for name in ("one.json", "two.json"):
        assert run(env, "final", *args, "--out", env["local"] / name) == 0
        objs.append(json.loads((env["local"] / name).read_bytes()))
    assert objs[0].pop("secret") != objs[1].pop("secret")
    assert objs[0] == objs[1]


# ---------------------------------------------------------------- key-check score

def _score(env, sheet, ids="T-001-a,T-003-b", out="score.json"):
    return run(env, "keycheck-score", "--sheet", sheet, "--keycheck-ids", ids, "--out", env["tmp"] / out)


def _keysheet(env, answers, reason="private remark"):
    pack = make(env, "--keycheck-ids", "T-001-a,T-003-b")
    return fill(pack / "keycheck.csv", env["tmp"] / "k.csv", key_ok=answers, reason={"T-003-b": reason})


def test_keycheck_score(env, capsys):
    sheet = _keysheet(env, {"T-001-a": "yes", "T-003-b": "No"})
    capsys.readouterr()
    assert _score(env, sheet) == 0
    out = capsys.readouterr().out
    assert "n 2, n_yes 1, n_no 1, ids_no: T-003-b" in out and not any(w in out for w in HIDDEN)
    assert json.loads((env["tmp"] / "score.json").read_bytes()) == {"n": 2, "n_yes": 1, "n_no": 1,
                                                                    "ids_no": ["T-003-b"]}
    assert refused(capsys, _score(env, sheet), "overwrite")
    assert refused(capsys, _score(env, sheet, ids="T-001-a,T-001-b,T-003-b", out="x.json"), "missing item ids: T-001-b")


@pytest.mark.parametrize("answer, reason, word", [("", "x", "answer must be"), ("depends", "x", "answer must be"),
                                                  ("no", "", "needs a reason")])
def test_keycheck_score_refuses_bad_answers(env, capsys, answer, reason, word):
    sheet = _keysheet(env, {"T-001-a": "yes", "T-003-b": answer}, reason)
    capsys.readouterr()
    assert refused(capsys, _score(env, sheet), "T-003-b", word)


def test_changed_key_refused_in_keycheck(env, capsys):
    sheet = _keysheet(env, {"T-001-a": "yes", "T-003-b": "yes"})
    rows = items()
    rows[0] = _item("T-001-a", QUESTIONS["T-001-a"], phrase="Upsilon badge")
    write_items(env, rows)
    capsys.readouterr()
    assert refused(capsys, _score(env, sheet), "T-001-a", "row_code differs")


def test_cli_needs_the_options_of_its_mode(env, capsys):
    for args in (["compare", "--a", "x", "--out", "y"], ["make", "--out", "y", "--audit", "z"],
                 ["keycheck-score", "--sheet", "x", "--out", "y"]):
        with pytest.raises(SystemExit) as stop:
            run(env, *args)
        assert stop.value.code == 2
    assert refused(capsys, run(env, "compare", "--a", env["tmp"] / "no.csv", "--b", "x", "--out",
                               env["local"] / "s.csv"), "FileNotFoundError no.csv")
