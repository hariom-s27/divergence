"""P10f yes/no verdicts for bench items: sheets, comparison, verdict file, key-check score.

    python -m divergence.bench_verdict --make --items PATH --out DIR [--keycheck-ids id,id,...]
    python -m divergence.bench_verdict --compare --items PATH --a CSV --b CSV --out settle.csv
    python -m divergence.bench_verdict --final --items PATH --a CSV --b CSV --settle settle.csv --out FILE \
        [--audit JSON]
    python -m divergence.bench_verdict --keycheck-score --items PATH --sheet CSV --keycheck-ids id,id,... \
        --out JSON

Candidates (rule first-asking-word-v1, P10f-28): answerable items whose first asking word is a yes/no word.
Sheets, settle.csv and the verdict file are written only under divergence/bench/_local/. Nothing is
overwritten. The console shows ids, counts and fingerprints only: never question, key or law text, and
never how many verdicts are yes or no. The verdict file holds a random secret, so that its published
SHA-256 cannot be used to guess the answers. Refusal: message on stderr, exit 2.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import secrets
import sys
from pathlib import Path

from divergence.bench_build import read_body, record_paths
from divergence.bench_label_sheets import (LOCAL_ROOT, LabelError, csv_bytes, date_or_ty, gold_summary, inside,
                                           lookup_note, phrases_text, slot_order)
from divergence.bench_slots import DEFAULT_SPEC, load_spec
from divergence.statute_schema import DEFAULT_ROOT, body_sha256

VERDICT_VERSION = 1
RULE = "first-asking-word-v1"
YES_WORDS = frozenset("is are was were does do did has have had can could may must shall should will would".split())
ASK_WORDS = frozenset("what which who whom whose when where why how".split())
MAY_DATE = re.compile(r"\b[0-9]{1,2} may [0-9]{4}\b")
WORD = re.compile(r"[a-z]+")
ITEM_ID = re.compile(r"[A-Z]-R?[0-9]{2,3}-(?:a|b|single)")
SECRET = re.compile(r"[0-9a-f]{64}")
ANSWERS = ("yes", "no", "depends", "not_yes_no")
FINALS = ("yes", "no", "not_yes_no")
VERDICT_SHEET = ("item_id", "row_code", "question", "date_or_ty", "text_file", "verdict", "reason")
KEYCHECK_SHEET = ("item_id", "row_code", "question", "date_or_ty", "text_file", "gold_summary", "key_phrases",
                  "key_ok", "reason")
SETTLE_SHEET = ("item_id", "row_code", "question", "a_verdict", "b_verdict", "a_reason", "b_reason", "final",
                "final_reason")
FILE_KEYS = {"verdict_version", "rule", "split", "items_sha256", "secret", "verdicts", "not_yes_no"}


# ---------------------------------------------------------------- items, rule, row codes

def parse_items(data):
    return [json.loads(line) for line in data.decode("utf-8").replace("\r\n", "\n").split("\n") if line.strip()]


def load_items(path):
    """(items of one split, sha256 of the file)."""
    data = Path(path).read_bytes()
    try:
        items = parse_items(data)
        splits = {i["split"] for i in items}
    except (ValueError, KeyError, TypeError):
        raise LabelError(f"{Path(path).name} is not a valid items file") from None
    if len(splits) != 1:
        raise LabelError(f"{Path(path).name} must hold items of exactly one split")
    return items, hashlib.sha256(data).hexdigest()


def is_candidate(item):
    if item["should_abstain"]:
        return False
    for word in WORD.findall(MAY_DATE.sub(" ", item["question"].lower())):
        if word in YES_WORDS:
            return True
        if word in ASK_WORDS:
            return False
    return False


def candidates(items):
    return [i for i in slot_order(items) if is_candidate(i)]


def _code(*parts):
    """Leading "r": a spreadsheet must not read the code as a number."""
    return "r" + hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def _gold_hash(item, recs):
    rid = item["gold_record_id"]
    if rid not in recs or not recs[rid][0].get("body_sha256"):
        raise LabelError(f"{item['item_id']}: no body_sha256 for its gold record")
    return recs[rid][0]["body_sha256"]


def row_code(item, recs):
    return _code(item["question"], _gold_hash(item, recs))


def keycheck_code(item, recs):
    """Also covers the key positions: an answer about an old key must not count for a new one."""
    spans = ";".join(f"{k['start']}-{k['end']}" for k in item["nuggets"])
    return _code(item["question"], _gold_hash(item, recs), spans)


def keycheck_items(items, ids_arg):
    wanted = [s.strip() for s in ids_arg.split(",") if s.strip()]
    by_id = {i["item_id"]: i for i in items}
    if not wanted:
        raise LabelError("--keycheck-ids is empty")
    if len(set(wanted)) != len(wanted):
        raise LabelError("repeated ids in --keycheck-ids")
    for iid in wanted:
        if iid not in by_id:
            raise LabelError(f"unknown item id in --keycheck-ids: {iid}")
        if by_id[iid]["should_abstain"] or not by_id[iid]["nuggets"]:
            raise LabelError(f"{iid}: has no key to check")
    return slot_order([by_id[iid] for iid in wanted])


# ---------------------------------------------------------------- files

def _new_local(path, local_root, option):
    path = Path(path)
    if not inside(path, local_root):
        raise LabelError(f"{option} must be inside {local_root}")
    return _new(path)


def _new(path):
    if Path(path).exists():
        raise LabelError(f"refusing to overwrite existing {Path(path).name}")
    return Path(path)


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as stream:
        stream.write(data)


def json_bytes(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _name(row_number, item_id):
    """An id only if it looks like one: a shifted column could hold question text."""
    return item_id if ITEM_ID.fullmatch(item_id) else f"row {row_number}"


def read_sheet(path, expected, columns):
    """{item_id: {column: stripped text}}; expected = {item_id: row_code}. UTF-8 or Windows-1252."""
    name, data = Path(path).name, Path(path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise LabelError(f"{name}: neither UTF-8 nor Windows-1252") from None
    try:
        table = [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text, newline=""))]
    except csv.Error:
        raise LabelError(f"{name}: not a readable CSV file") from None
    header, needed = table[0] if table else [], ("item_id", "row_code") + tuple(columns)
    bad = [c for c in needed if header.count(c) != 1]
    if bad:
        raise LabelError(f"{name}: columns missing or repeated: {', '.join(bad)}")
    at, out = {c: header.index(c) for c in needed}, {}
    for number, cells in enumerate(table[1:], 2):
        if not any(cells):
            continue
        row = {c: cells[i] if i < len(cells) else "" for c, i in at.items()}
        iid = row["item_id"]
        if iid not in expected:
            raise LabelError(f"{name}: unexpected item id at {_name(number, iid)}")
        if iid in out:
            raise LabelError(f"{name}: repeated item id {iid}")
        if row["row_code"] != expected[iid]:
            raise LabelError(f"{name}: {iid}: row_code differs from the current item")
        out[iid] = {c: row[c] for c in columns}
    missing = [iid for iid in expected if iid not in out]
    if missing:
        raise LabelError(f"{name}: missing item ids: {', '.join(missing)}")
    return out


def _answer(name, iid, value, allowed):
    value = value.lower()
    if value not in allowed:
        raise LabelError(f"{name}: {iid}: answer must be one of {' | '.join(allowed)}")
    return value


def read_verdicts(path, expected):
    """{item_id: (verdict, reason)}"""
    name, out = Path(path).name, {}
    for iid, row in read_sheet(path, expected, ("verdict", "reason")).items():
        verdict = _answer(name, iid, row["verdict"], ANSWERS)
        if verdict == "depends" and not row["reason"]:
            raise LabelError(f"{name}: {iid}: depends needs a reason")
        out[iid] = (verdict, row["reason"])
    return out


# ---------------------------------------------------------------- modes

def make(items_path, out, keycheck_ids=None, *, root=DEFAULT_ROOT, spec_path=DEFAULT_SPEC, local_root=LOCAL_ROOT,
         emit=print):
    out = _new_local(out, local_root, "--out")
    items, _ = load_items(items_path)
    asked = candidates(items)
    checked = keycheck_items(items, keycheck_ids) if keycheck_ids is not None else []
    recs, spec, texts = record_paths(root), load_spec(spec_path), {}
    for item in slot_order({i["item_id"]: i for i in asked + checked}.values()):
        iid, want = item["item_id"], _gold_hash(item, recs)
        body = read_body(root, *recs[item["gold_record_id"]])
        if body is None:
            raise LabelError(f"{iid}: local body absent for {item['gold_record_id']}")
        if body_sha256(body) != want:
            raise LabelError(f"{iid}: body sha256 differs from record {item['gold_record_id']}")
        texts[iid] = body

    def common(item, code):
        return {"item_id": item["item_id"], "row_code": code(item, recs), "question": item["question"],
                "date_or_ty": date_or_ty(item), "text_file": f"texts/{item['item_id']}.txt"}
    sheets = [("verdict.csv", VERDICT_SHEET, [common(i, row_code) for i in asked])]
    if checked:
        rows = []
        for item in checked:
            body, keys = texts[item["item_id"]], []
            for n, key in enumerate(item["nuggets"], 1):
                if key["record_id"] != item["gold_record_id"] or not 0 <= key["start"] < key["end"] <= len(body):
                    raise LabelError(f"{item['item_id']}: key {n} does not lie in the gold body")
                keys.append({"n": n, "phrase": body[key["start"]:key["end"]]})
            rows.append(dict(common(item, keycheck_code), gold_summary=gold_summary(item, lookup_note(item, spec)),
                             key_phrases=phrases_text(keys)))
        sheets.append(("keycheck.csv", KEYCHECK_SHEET, rows))
    for name, fields, rows in sheets:
        data = csv_bytes(fields, rows)
        _write(out / name, data)
        emit(f"wrote {name}: rows {len(rows)}, sha256 {hashlib.sha256(data).hexdigest()}")
    for iid, body in texts.items():
        _write(out / "texts" / f"{iid}.txt", body.encode("utf-8"))
    emit(f"wrote texts/: {len(texts)} file(s)")


def _compare(items, a_path, b_path, recs):
    """(expected codes, a, b, settled {id: verdict}, ids to settle, ids with a depends)"""
    expected = {i["item_id"]: row_code(i, recs) for i in candidates(items)}
    a, b = read_verdicts(a_path, expected), read_verdicts(b_path, expected)
    settled = {i: a[i][0] for i in expected if a[i][0] == b[i][0] and a[i][0] in FINALS}
    to_settle = [i for i in expected if i not in settled]
    depends = [i for i in expected if "depends" in (a[i][0], b[i][0])]
    return expected, a, b, settled, to_settle, depends


def compare(items_path, a_path, b_path, out, *, root=DEFAULT_ROOT, local_root=LOCAL_ROOT, emit=print):
    out = _new_local(out, local_root, "--out")
    items, _ = load_items(items_path)
    expected, a, b, settled, to_settle, depends = _compare(items, a_path, b_path, record_paths(root))
    question = {i["item_id"]: i["question"] for i in items}
    _write(out, csv_bytes(SETTLE_SHEET, [
        {"item_id": i, "row_code": expected[i], "question": question[i], "a_verdict": a[i][0], "b_verdict": b[i][0],
         "a_reason": a[i][1], "b_reason": b[i][1]} for i in to_settle]))
    emit(f"candidates {len(expected)}, settled alone {len(settled)}")
    emit(f"to settle {len(to_settle)}: {', '.join(to_settle) or 'none'}")
    emit(f"rows with at least one depends {len(depends)}: {', '.join(depends) or 'none'}")
    emit(f"wrote {out.name}: rows {len(to_settle)}")


def verdict_record(split, items_sha256, final):
    """final = {item_id: yes | no | not_yes_no}; a new random secret on every call."""
    return {"verdict_version": VERDICT_VERSION, "rule": RULE, "split": split, "items_sha256": items_sha256,
            "secret": secrets.token_hex(32), "verdicts": {i: v for i, v in final.items() if v != "not_yes_no"},
            "not_yes_no": sorted(i for i, v in final.items() if v == "not_yes_no")}


def verdict_faults(data, items, items_sha256, split):
    """Codes and ids of everything wrong with a verdict file; [] if it is valid for these items."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except ValueError:
        return ["NOT_JSON"]
    if not isinstance(obj, dict) or set(obj) != FILE_KEYS:
        return ["WRONG_FIELDS"]
    verdicts, other = obj["verdicts"], obj["not_yes_no"]
    if not isinstance(verdicts, dict) or not isinstance(other, list) or not all(isinstance(i, str) for i in other):
        return ["WRONG_FIELDS"]
    faults = []
    if json_bytes(obj) != data:
        faults.append("NOT_AS_WRITTEN")
    if obj["verdict_version"] != VERDICT_VERSION or obj["rule"] != RULE:
        faults.append("WRONG_VERSION_OR_RULE")
    if obj["split"] != split or {i["split"] for i in items} != {split}:
        faults.append("WRONG_SPLIT")
    if obj["items_sha256"] != items_sha256:
        faults.append("OTHER_ITEMS_FILE")
    if not isinstance(obj["secret"], str) or not SECRET.fullmatch(obj["secret"]):
        faults.append("BAD_SECRET")
    expected, given = {i["item_id"] for i in candidates(items)}, set(verdicts) | set(other)
    faults += [f"NO_VERDICT {i}" for i in sorted(expected - given)]
    faults += [f"NO_CANDIDATE {i if ITEM_ID.fullmatch(i) else '(no id)'}" for i in sorted(given - expected)]
    faults += [f"TWICE {i}" for i in sorted(expected & (set(verdicts) & set(other)))]
    if len(set(other)) != len(other):
        faults.append("REPEATED_ID")
    faults += [f"NOT_YES_OR_NO {i}" for i in sorted(expected & set(verdicts)) if verdicts[i] not in ("yes", "no")]
    return faults


def final(items_path, a_path, b_path, settle_path, out, audit=None, *, root=DEFAULT_ROOT, local_root=LOCAL_ROOT,
          emit=print):
    out = _new_local(out, local_root, "--out")
    if audit is not None:
        audit = _new(audit)
        if audit.resolve() == out.resolve():
            raise LabelError("--audit and --out must be different files")
    items, items_sha = load_items(items_path)
    expected, _, _, verdicts, to_settle, depends = _compare(items, a_path, b_path, record_paths(root))
    alone, name = len(verdicts), Path(settle_path).name
    settle = read_sheet(settle_path, {i: expected[i] for i in to_settle}, ("final", "final_reason"))
    for iid in to_settle:
        if settle[iid]["final"].lower() == "depends":
            raise LabelError(f"{iid}: unclear question: rewrite it before the seal")
        verdicts[iid] = _answer(name, iid, settle[iid]["final"], FINALS)
        if not settle[iid]["final_reason"]:
            raise LabelError(f"{name}: {iid}: final_reason is empty")
    record = verdict_record(items[0]["split"], items_sha, verdicts)
    data = json_bytes(record)
    totals = {"candidates": len(expected), "same_alone": alone, "settled_together": len(to_settle),
              "any_depends": len(depends), "final_verdicts": len(record["verdicts"]),
              "final_not_yes_no": len(record["not_yes_no"])}
    _write(out, data)
    if audit is not None:
        _write(audit, json_bytes(totals))
    emit(", ".join(f"{k} {v}" for k, v in totals.items()))
    emit(f"wrote {out.name}: sha256 {hashlib.sha256(data).hexdigest()}")


def keycheck_score(items_path, sheet, keycheck_ids, out, *, root=DEFAULT_ROOT, emit=print):
    out = _new(out)
    items, _ = load_items(items_path)
    recs, name, answers = record_paths(root), Path(sheet).name, {}
    expected = {i["item_id"]: keycheck_code(i, recs) for i in keycheck_items(items, keycheck_ids)}
    rows = read_sheet(sheet, expected, ("key_ok", "reason"))
    for iid in expected:
        answers[iid] = _answer(name, iid, rows[iid]["key_ok"], ("yes", "no"))
        if answers[iid] == "no" and not rows[iid]["reason"]:
            raise LabelError(f"{name}: {iid}: no needs a reason")
    ids_no = [i for i, v in answers.items() if v == "no"]
    _write(out, json_bytes({"n": len(answers), "n_yes": len(answers) - len(ids_no), "n_no": len(ids_no),
                            "ids_no": ids_no}))
    emit(f"n {len(answers)}, n_yes {len(answers) - len(ids_no)}, n_no {len(ids_no)}, "
         f"ids_no: {', '.join(ids_no) or 'none'}")


# ---------------------------------------------------------------- CLI

MODES = {"make": (("out",), ("keycheck_ids",)), "compare": (("a", "b", "out"), ()),
         "final": (("a", "b", "settle", "out"), ("audit",)), "keycheck_score": (("sheet", "keycheck_ids", "out"), ())}


def main(argv=None, **overrides):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in MODES:
        mode.add_argument("--" + name.replace("_", "-"), action="store_const", const=name, dest="mode")
    parser.add_argument("--items", type=Path, required=True)
    for name in ("a", "b", "settle", "sheet", "out", "audit"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--keycheck-ids", help="comma list of item ids")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    args = parser.parse_args(argv)
    needed, optional = MODES[args.mode]
    for name in ("a", "b", "settle", "sheet", "out", "audit", "keycheck_ids"):
        given, option = getattr(args, name) is not None, "--" + name.replace("_", "-")
        if name in needed and not given:
            parser.error(f"--{args.mode.replace('_', '-')} needs {option}")
        if given and name not in needed + optional:
            parser.error(f"{option} does not belong to --{args.mode.replace('_', '-')}")
    try:
        if args.mode == "make":
            make(args.items, args.out, args.keycheck_ids, root=args.root, spec_path=args.spec, **overrides)
        elif args.mode == "compare":
            compare(args.items, args.a, args.b, args.out, root=args.root, **overrides)
        elif args.mode == "final":
            final(args.items, args.a, args.b, args.settle, args.out, args.audit, root=args.root, **overrides)
        else:
            keycheck_score(args.items, args.sheet, args.keycheck_ids, args.out, root=args.root)
    except LabelError as exc:
        print(f"bench verdict: ERROR {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"bench verdict: ERROR {type(exc).__name__} {Path(exc.filename or '').name}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
