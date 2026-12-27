"""P10f key check on built bench items: mechanical faults of the answer keys.

    python -m divergence.bench_keycheck --items PATH

Reads the items file and the local law bodies. Prints counts, item ids and codes only, never
question, key or law text. Exit 1 if a blocking code was found, 2 if a body is missing, else 0.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

from divergence.bench_build import NUGGETS, note_tags, read_body, record_paths
from divergence.bench_validate import read_jsonl
from divergence.statute_schema import DEFAULT_ROOT

BLOCKING = ("NO_KEY", "TOO_MANY_KEYS", "KEY_ON_ABSTAIN", "AUTHOR", "NOTES_TEXT", "NOT_EXACT", "BAD_SPAN",
            "CUT_START", "CUT_END")
WARNING = ("SMALL_WORD", "LINE_CUT", "NOT_BEFORE", "REPEATED")
SMALL_WORDS = frozenset("the of a an by or and than to in for any other such during with from on at is are be "
                        "which that as if this under not".split())
NOT_WORDS = frozenset("not no nor never neither unless except without".split())
TRAILING = ",;:.-\u2013\u2014"
LINE_GOES_ON = re.compile(r"[^\S\r\n]*\r?\n\s*[a-z0-9]")
WORD_BEFORE = re.compile(r"(\w+)\s*\Z")


class KeyCheckError(ValueError):
    """A body that the check needs is missing; the message holds the record id only."""


def body_reader(root):
    """record id -> body text (cached); KeyCheckError if the record or its local body is absent."""
    recs, bodies = record_paths(root), {}

    def body_of(record_id):
        if record_id not in bodies:
            if record_id not in recs:
                raise KeyCheckError(f"unknown record {record_id}")
            rec, path = recs[record_id]
            body = read_body(root, rec, path)
            if body is None:
                raise KeyCheckError(f"local body absent for {record_id}")
            bodies[record_id] = body
        return bodies[record_id]
    return body_of


def _gap(body, start, end):
    """True if only white space (or nothing) stands between two positions."""
    return start <= end and not body[start:end].strip()


def _whole_span(start, end, body):
    return type(start) is int and type(end) is int and 0 <= start < end <= len(body)


def _key_codes(key, others, body):
    start, end = key["start"], key["end"]
    text = body[start:end]
    codes = []
    if start > 0 and body[start - 1].isalnum() and body[start].isalnum():
        codes.append("CUT_START")
    if end < len(body) and body[end - 1].isalnum() and body[end].isalnum():
        codes.append("CUT_END")
    if not any(_gap(body, end, o["start"]) or o["start"] < end < o["end"] for o in others):
        words = text.split()
        if words and words[-1].rstrip(TRAILING).lower() in SMALL_WORDS:
            codes.append("SMALL_WORD")
        elif text[-1].isalnum() and LINE_GOES_ON.match(body, end):
            codes.append("LINE_CUT")
    before = WORD_BEFORE.search(body[:start])
    if (before and before.group(1).lower() in NOT_WORDS
            and not any(_gap(body, o["end"], start) for o in others)):
        codes.append("NOT_BEFORE")
    if body.find(text, body.find(text) + 1) != -1:
        codes.append("REPEATED")
    return codes


def check(items, body_of):
    """[(item_id, key number or None, code)]; body_of(record_id) returns the body text."""
    rows = []
    for item in items:
        iid, keys = item["item_id"], item["nuggets"]
        if not item["should_abstain"] and not keys:
            rows.append((iid, None, "NO_KEY"))
        if len(keys) > len(NUGGETS):
            rows.append((iid, None, "TOO_MANY_KEYS"))
        if item["should_abstain"] and keys:
            rows.append((iid, None, "KEY_ON_ABSTAIN"))
        if item["split"] == "test" and item["author"] != "owner":
            rows.append((iid, None, "AUTHOR"))
        if item["notes"] != note_tags(item["notes"]):
            rows.append((iid, None, "NOTES_TEXT"))
        good = [k for k in keys if _whole_span(k["start"], k["end"], body_of(k["record_id"]))]
        for n, key in enumerate(keys, 1):
            if key["match"] != "exact":
                rows.append((iid, n, "NOT_EXACT"))
            if not any(key is g for g in good):
                rows.append((iid, n, "BAD_SPAN"))
                continue
            others = [g for g in good if g is not key and g["record_id"] == key["record_id"]]
            rows += [(iid, n, code) for code in _key_codes(key, others, body_of(key["record_id"]))]
    return rows


def blocking(rows):
    return [r for r in rows if r[2] in BLOCKING]


def row_names(rows):
    """'<item id> key <n>: CODE' for each row, blocking codes first."""
    order = {code: n for n, code in enumerate(BLOCKING + WARNING)}
    return [f"{iid}{f' key {n}' if n else ''}: {code}"
            for iid, n, code in sorted(rows, key=lambda r: (r[2] in WARNING, r[0], r[1] or 0, order[r[2]]))]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--items", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)
    items = read_jsonl(args.items)
    try:
        rows = check(items, body_reader(args.root))
    except KeyCheckError as exc:
        print(f"bench keycheck: ERROR {exc}", file=sys.stderr)
        return 2
    counts, stop = Counter(code for _, _, code in rows), blocking(rows)
    print(f"bench keycheck: {len(items)} item(s), {sum(len(i['nuggets']) for i in items)} key(s); "
          f"blocking {len(stop)}, warnings {len(rows) - len(stop)}")
    for title, codes in (("BLOCK", BLOCKING), ("WARN", WARNING)):
        found = [f"{c} {counts[c]}" for c in codes if counts[c]]
        if found:
            print(f"{title}: {', '.join(found)}")
    for line in row_names(rows):
        print(line)
    return 1 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
