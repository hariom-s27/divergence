"""P10f TEST seal (P10-07): eight locks first, then the hashes of the local TEST and verdict files.

    python -m divergence.bench_seal --seal TEST NUGGETS --draft TEST_CSV --test-verdicts FILE \
        --dev-items DEV_JSONL --dev-verdicts FILE [--dry-run]
    python -m divergence.bench_seal --check TEST NUGGETS [--test-verdicts FILE] [--dev-verdicts FILE] \
        [--dev-items DEV_JSONL]

--seal evaluates and prints every lock. Only if all are OK it writes <bench>/TEST-SEAL.json; it never
overwrites. --check compares every given file with the stored values and names the differing fields.
Prints ids, codes, counts and fingerprints only: never question, key or law text, and never how many
verdicts are yes, no or not_yes_no.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from functools import cached_property
from pathlib import Path

from divergence import bench_keycheck, bench_verdict
from divergence.bench_build import NUGGETS, build, jsonl_bytes, read_draft
from divergence.bench_slots import BENCH_DIR, DEFAULT_OUT, DEFAULT_SPEC, load_spec, read_slots, spec_sha256
from divergence.bench_validate import RULES, default_status_path, read_csv_rows, validate
from divergence.statute_schema import DEFAULT_ROOT, parse_date

SEAL_VERSION = 2
TEST_ITEMS = 100
DEFAULT_SEAL = BENCH_DIR / "TEST-SEAL.json"
MAX_NAMES = 20
OPTIONAL_FIELDS = {"test_verdicts": "test_verdicts_sha256", "dev_verdicts": "dev_verdicts_sha256",
                   "dev_items": "dev_items_sha256"}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def line_count(data):
    return sum(1 for line in data.split(b"\n") if line.strip())


class Inputs:
    """Every sealed file is read once: the bytes that are checked are the bytes that are hashed."""

    def __init__(self, files, draft, *, spec=DEFAULT_SPEC, slots=DEFAULT_OUT, root=DEFAULT_ROOT, caveats=None,
                 status=None):
        self.names = {k: Path(v).name for k, v in files.items()}
        self.data = {k: Path(v).read_bytes() for k, v in files.items()}
        self.draft_path, self.root = Path(draft), Path(root)
        self.spec, self.slot_rows = load_spec(spec), read_slots(slots)
        self.caveats = Path(caveats) if caveats else self.root / "census" / "BODY-CAVEATS.csv"
        self.status = Path(status) if status else default_status_path(files["items"])

    @cached_property
    def items(self):
        return bench_verdict.parse_items(self.data["items"])

    @cached_property
    def dev_items(self):
        return bench_verdict.parse_items(self.data["dev_items"])

    @cached_property
    def nuggets(self):
        return bench_verdict.parse_items(self.data["nuggets"])

    @cached_property
    def key_rows(self):
        return bench_keycheck.check(self.items, bench_keycheck.body_reader(self.root))


# ---------------------------------------------------------------- locks: each returns its faults, [] = OK

def lock_count(inp):
    faults = [] if len(inp.items) == TEST_ITEMS else [f"{len(inp.items)} items, not {TEST_ITEMS}"]
    faults += [f"SPLIT {i['item_id']}" for i in inp.items if i["split"] != "test"]
    return faults + [f"REPEATED {i}" for i, n in Counter(i["item_id"] for i in inp.items).items() if n > 1]


def lock_rules(inp):
    if not inp.caveats.is_file():
        return [f"{inp.caveats.name} missing"]
    status_rows = read_csv_rows(inp.status) if inp.status.is_file() else []
    out, _ = validate(inp.items, inp.slot_rows, inp.spec, inp.root, read_csv_rows(inp.caveats), status_rows, False)
    faults = []
    for rid, _ in RULES:
        entry = out[rid]
        if entry["status"] != "PASS":
            faults.append(f"{rid} {entry['status']}")
            faults += [f"{rid} {i}" for i in entry["ids"]]
        elif "no local bod" in entry["note"]:
            faults.append(f"{rid} skipped key(s)")
    return faults


def lock_keys(inp):
    faults, lines = [], {}
    for line in inp.nuggets:
        lines.setdefault(line["item_id"], []).append(line)
    for item in inp.items:
        iid, keys = item["item_id"], item["nuggets"]
        if not item["should_abstain"] and not 1 <= len(keys) <= len(NUGGETS):
            faults.append(f"KEYS {iid}")
        mine = sorted(lines.pop(iid, []), key=lambda n: n["n"])
        spans = [[(k["record_id"], k["start"], k["end"]) for k in group] for group in (keys, mine)]
        if spans[0] != spans[1] or len({n["n"] for n in mine}) != len(mine):
            faults.append(f"NUGGET_LINES {iid}")
    return faults + (["NUGGET_LINES without an item"] if lines else [])


def lock_keycheck(inp):
    return bench_keycheck.row_names(bench_keycheck.blocking(inp.key_rows))


def lock_rebuild(inp):
    created = {i["created"] for i in inp.items}
    if len(created) != 1:
        return [f"{len(created)} created dates, not 1"]
    created = created.pop()
    if parse_date(created) is None:
        return ["created date missing"]
    split, items, nuggets, _, errors, missing = build(read_draft(inp.draft_path), inp.slot_rows, inp.spec, inp.root,
                                                      created)
    faults = [] if split == "test" else ["the draft is not a test draft"]
    if errors:
        faults.append(f"{len(errors)} build error(s): run bench_build to see them")
    faults += [f"MISSING {i}" for i in missing]
    for name, rebuilt, rows, given in (("ITEM", items, inp.items, inp.data["items"]),
                                       ("NUGGET", nuggets, inp.nuggets, inp.data["nuggets"])):
        if jsonl_bytes(rebuilt) != given:
            faults.append(f"{name}S not byte-identical")
            old, new = ({(r["item_id"], r.get("n")): r for r in group} for group in (rows, rebuilt))
            faults += [f"{name} {iid}" for iid in sorted({k[0] for k in set(old) | set(new) if old.get(k) != new.get(k)})]
    return faults


def lock_test_verdicts(inp):
    return bench_verdict.verdict_faults(inp.data["test_verdicts"], inp.items, sha256(inp.data["items"]), "test")


def lock_dev_verdicts(inp):
    return bench_verdict.verdict_faults(inp.data["dev_verdicts"], inp.dev_items, sha256(inp.data["dev_items"]), "dev")


def lock_different_secrets(inp):
    test, dev = (json.loads(inp.data[k].decode("utf-8"))["secret"] for k in ("test_verdicts", "dev_verdicts"))
    return ["SAME_SECRET"] if test == dev else []


LOCKS = (("count", lock_count), ("rules", lock_rules), ("keys", lock_keys), ("keycheck", lock_keycheck),
         ("rebuild", lock_rebuild), ("test_verdicts", lock_test_verdicts), ("dev_verdicts", lock_dev_verdicts),
         ("different_secrets", lock_different_secrets))


def run_locks(inp):
    """[(lock name, faults)]; a lock that cannot be evaluated has failed."""
    out = []
    for name, lock in LOCKS:
        try:
            faults = lock(inp)
        except bench_keycheck.KeyCheckError as exc:  # names the record id only
            faults = [str(exc)]
        except Exception as exc:  # the message could hold text: show the type only
            faults = [f"could not be evaluated ({type(exc).__name__})"]
        out.append((name, faults))
    return out


def _names(faults):
    return ", ".join(faults[:MAX_NAMES]) + (f" ... ({len(faults)} in all)" if len(faults) > MAX_NAMES else "")


# ---------------------------------------------------------------- seal file

def seal_record(names, data, spec):
    """data: {items, nuggets and any of test_verdicts, dev_verdicts, dev_items: bytes}."""
    record = {"seal_version": SEAL_VERSION, "spec_sha256": spec_sha256(spec), "verdict_rule": bench_verdict.RULE,
              "items_file": names["items"], "items_sha256": sha256(data["items"]),
              "item_count": line_count(data["items"]), "nuggets_file": names["nuggets"],
              "nuggets_sha256": sha256(data["nuggets"]), "key_count": line_count(data["nuggets"])}
    record.update({field: sha256(data[key]) for key, field in OPTIONAL_FIELDS.items() if key in data})
    return record


def seal_bytes(record):
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def check(files, spec_path, seal_path):
    """Names of the fields that differ; the hash of a file that was not given is not compared."""
    stored = json.loads(Path(seal_path).read_text(encoding="utf-8"))
    now = seal_record({k: Path(v).name for k, v in files.items()}, {k: Path(v).read_bytes() for k, v in files.items()},
                      load_spec(spec_path))
    skipped = {field for key, field in OPTIONAL_FIELDS.items() if key not in files}
    return sorted(k for k in (set(stored) | set(now)) - skipped if stored.get(k) != now.get(k))


# ---------------------------------------------------------------- CLI

def _seal(args, files):
    if args.seal_file.exists():
        print(f"bench seal: ERROR {args.seal_file.name} exists; refusing to overwrite")
        return 2
    inp = Inputs(files, args.draft, spec=args.spec, slots=args.slots, root=args.root, caveats=args.caveats,
                 status=args.status)
    results = run_locks(inp)
    for name, faults in results:
        print(f"lock {name}: " + (f"FAILED {_names(faults)}" if faults else "OK"))
        if name == "keycheck" and "key_rows" in vars(inp):
            warnings = [r for r in inp.key_rows if r[2] in bench_keycheck.WARNING]
            if warnings:
                print(f"  {len(warnings)} warning(s), not blocking: {_names(bench_keycheck.row_names(warnings))}")
    failed = [name for name, faults in results if faults]
    if failed:
        print(f"bench seal: {len(failed)} lock(s) failed; nothing written")
        return 1
    if args.dry_run:
        print("bench seal: dry run, all locks OK; nothing written")
        return 0
    record = seal_record(inp.names, inp.data, inp.spec)
    args.seal_file.parent.mkdir(parents=True, exist_ok=True)
    with open(args.seal_file, "xb") as stream:
        stream.write(seal_bytes(record))
    print(f"bench seal: sealed {record['item_count']} item(s), {record['key_count']} key(s) in {args.seal_file.name}")
    for field in ("items_sha256", "nuggets_sha256", *OPTIONAL_FIELDS.values()):
        print(f"  {field} {record[field]}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seal", nargs=2, metavar=("TEST", "NUGGETS"), type=Path)
    mode.add_argument("--check", nargs=2, metavar=("TEST", "NUGGETS"), type=Path)
    for name in ("draft", "test-verdicts", "dev-items", "dev-verdicts"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="evaluate the locks, write nothing")
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--slots", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--caveats", type=Path, default=None)
    parser.add_argument("--status", type=Path, default=None)
    parser.add_argument("--seal-file", type=Path, default=DEFAULT_SEAL)
    args = parser.parse_args(argv)
    if args.check and (args.draft or args.dry_run):
        parser.error("--draft and --dry-run belong to --seal")
    files = dict(zip(("items", "nuggets"), args.seal or args.check))
    files.update({k: getattr(args, k) for k in OPTIONAL_FIELDS if getattr(args, k)})
    if args.seal and (len(files) != 5 or not args.draft):
        parser.error("--seal needs --draft, --test-verdicts, --dev-items and --dev-verdicts")
    try:
        if args.seal:
            return _seal(args, files)
        if not args.seal_file.is_file():
            print(f"bench seal: ERROR {args.seal_file.name} missing")
            return 2
        bad = check(files, args.spec, args.seal_file)
    except OSError as exc:
        print(f"bench seal: ERROR {type(exc).__name__} {Path(exc.filename or '').name}")
        return 2
    if bad:
        print(f"bench seal: MISMATCH fields {', '.join(bad)}")
        return 1
    print(f"bench seal: OK ({len(files)} file(s) compared)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
