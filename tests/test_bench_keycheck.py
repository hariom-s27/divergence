"""P10f bench_keycheck: one test per code on invented bodies (placeholder words, no law text)."""
import json

import pytest

from divergence import bench_keycheck as kc

RID = "act:1961:X:v1"
BODY = ("Alpha clause holds. The gamma person shall not carry the delta badge in\n"
        "epsilon halls, unless zeta guards agree. Alpha clause ends (a) here.")


def key(phrase, body=BODY, **kw):
    start = body.index(phrase)
    return dict({"record_id": RID, "start": start, "end": start + len(phrase), "sha16": "0" * 16,
                 "match": "exact", "quotes_gazette": False}, **kw)


def item(*keys, **kw):
    return dict({"item_id": "T-001-a", "split": "test", "should_abstain": False, "author": "owner",
                 "notes": "", "nuggets": list(keys)}, **kw)


def codes(it, body=BODY):
    return [(n, code) for _, n, code in kc.check([it], lambda rid: body)]


def test_clean_item_has_no_code():
    assert codes(item(key("gamma person"), key("guards agree"), notes="no-change")) == []
    assert codes(item(should_abstain=True)) == []
    assert codes(item(key("ends (a)"))) == []          # "(a)" is a label, not the small word "a"
    assert codes(item(key("gamma person"), split="dev", author="claude-draft")) == []


@pytest.mark.parametrize("it, want", [
    (item(), (None, "NO_KEY")),
    (item(key("gamma"), key("person"), key("delta"), key("badge")), (None, "TOO_MANY_KEYS")),
    (item(key("gamma person"), should_abstain=True), (None, "KEY_ON_ABSTAIN")),
    (item(key("gamma person"), author="claude-draft"), (None, "AUTHOR")),
    (item(key("gamma person"), notes="no-change; took 5 minutes"), (None, "NOTES_TEXT")),
    (item(key("gamma person", match="regex")), (1, "NOT_EXACT")),
    (item(key("gamma person", end=len(BODY) + 1)), (1, "BAD_SPAN")),
    (item(key("amma person")), (1, "CUT_START")),
    (item(key("gamma perso")), (1, "CUT_END")),
], ids=lambda v: v[1] if isinstance(v, tuple) else "")
def test_blocking_code(it, want):
    assert codes(it) == [want]
    assert want[1] in kc.BLOCKING


@pytest.mark.parametrize("start, end", [(5, 5), (9, 4), (-1, 4), (None, 4), (True, 4)])
def test_bad_span_forms(start, end):
    assert codes(item(key("gamma person", start=start, end=end))) == [(1, "BAD_SPAN")]


@pytest.mark.parametrize("it, want", [
    (item(key("gamma person shall not")), "SMALL_WORD"),
    (item(key("delta badge in")), "SMALL_WORD"),
    (item(key("carry the delta")), "NOT_BEFORE"),
    (item(key("Alpha clause")), "REPEATED"),
], ids=lambda v: v if isinstance(v, str) else "")
def test_warning_code(it, want):
    assert codes(it) == [(1, want)]
    assert want in kc.WARNING


def test_warning_line_cut():
    body = "The gamma person keeps the delta\n  badge. The eta person keeps the theta\nBadge."
    assert codes(item(key("keeps the delta", body)), body) == [(1, "LINE_CUT")]
    assert codes(item(key("keeps the theta", body)), body) == []      # a capital letter starts a new line


def test_joined_keys_give_no_small_word_or_line_cut():
    assert codes(item(key("delta badge in"), key("epsilon halls"))) == []
    longer = key("badge in\nepsilon halls")                           # reaches beyond the end of the first
    assert codes(item(key("delta badge in"), longer)) == []
    body = "The gamma person keeps the delta\nbadge of honour."
    assert codes(item(key("keeps the delta", body), key("badge of honour", body)), body) == []


def test_not_before_skipped_after_adjoining_key():
    assert codes(item(key("gamma person shall not"), key("carry the delta"))) == []


def test_missing_body_exits_2(tmp_path, capsys):
    items, root = _files(tmp_path, body=None)
    assert kc.main(["--items", str(items), "--root", str(root)]) == 2
    err = capsys.readouterr().err
    assert RID in err and "gamma" not in err


def test_cli_exit_codes_and_no_text(tmp_path, capsys):
    items, root = _files(tmp_path, item(key("Alpha clause"), question="Is the gamma person here?"))
    args = ["--items", str(items), "--root", str(root)]
    assert kc.main(args) == 0
    out = capsys.readouterr().out
    assert "T-001-a key 1: REPEATED" in out and "blocking 0, warnings 1" in out
    _files(tmp_path, item(key("Alpha clause"), key("gamma perso"), question="Is the gamma person here?"))
    assert kc.main(args) == 1
    out += capsys.readouterr().out
    lines = out.splitlines()
    assert lines.index("T-001-a key 2: CUT_END") < len(lines) - 1     # blocking codes come first
    assert not any(word in out for word in ("Alpha", "gamma", "person"))


def _files(tmp_path, *items, body=BODY):
    root = tmp_path / "statutes"
    rec = root / "records" / "1961" / "x-v1.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"record_id": RID, "act": "1961", "storage_mode": "local_only"}), encoding="utf-8")
    if body is not None:
        text = root / "_local_text" / "1961" / "x-v1.txt"
        text.parent.mkdir(parents=True, exist_ok=True)
        text.write_bytes(body.encode("utf-8"))
    path = tmp_path / "items.jsonl"
    path.write_text("".join(json.dumps(i) + "\n" for i in items or (item(key("gamma person")),)), encoding="utf-8")
    return path, root
