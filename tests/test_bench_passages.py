"""Tests for divergence.bench_passages (offline synthetic tests + guarded corpus check)."""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

import pytest

from divergence.bench_passages import (
    LoadedVersion,
    Passage,
    PassageIndex,
    align_word_versions,
    bm25_scores,
    build_passages,
    cut,
    evaluate_dev,
    find_matching_spans,
    load_printed_versions,
    main as passages_main,
    merge_record_ranges,
    norm,
    norm_nospace_with_map,
    tokenize_words,
    write_report,
)
from divergence.statute_schema import DEFAULT_ROOT as DEFAULT_STATUTES_ROOT, record_filename


def _write_synthetic_corpus(root: Path, dev_path: Path, split: str = "dev") -> None:
    records_dir = root / "records" / "1961"
    body_dir = root / "_local_text" / "1961"
    records_dir.mkdir(parents=True, exist_ok=True)
    body_dir.mkdir(parents=True, exist_ok=True)

    text_v1 = "alpha beta gamma delta epsilon zeta widget clause omega"
    text_v2 = "alpha beta gamma delta epsilon zeta revised widget clause omega"

    for vid, start, end, body, sup in (
        (1, "2023-04-01", "2024-04-01", text_v1, None),
        (2, "2024-04-01", None, text_v2, "act:1961:99:v1"),
    ):
        rid = f"act:1961:99:v{vid}"
        raw = body.encode("utf-8")
        sha = hashlib.sha256(raw).hexdigest()
        rec = {
            "act": "1961",
            "body_chars": len(body),
            "body_sha256": sha,
            "heading": "Sample widgets.",
            "in_force_from": start,
            "in_force_to": end,
            "record_id": rid,
            "retrospective_from": None,
            "source_kind": "act",
            "status": "in_force",
            "storage_mode": "local_only",
            "supersedes": sup,
            "unit": "99",
            "version_id": vid,
        }
        (records_dir / record_filename(rid)).write_text(json.dumps(rec), encoding="utf-8")
        (body_dir / (record_filename(rid).replace(".json", ".txt"))).write_bytes(raw)

    item_start = text_v1.index("widget clause")
    item_end = item_start + len("widget clause")
    dev_item = {
        "act": "1961",
        "as_of": "2023-06-01",
        "item_id": "D-900-a",
        "notes": "",
        "nuggets": [
            {
                "end": item_end,
                "record_id": "act:1961:99:v1",
                "start": item_start,
            }
        ],
        "question": "As in force on 1 June 2023, what does widget clause under the Income-tax Act, 1961 say?",
        "split": split,
        "tax_year": None,
        "unit": "99",
    }
    dev_path.write_text(json.dumps(dev_item) + "\n", encoding="utf-8")


def test_cut_worked_examples():
    assert cut(10, 4) == [0, 4, 8]
    assert cut(9, 4) == [0, 4]
    assert cut(12, 4) == [0, 4, 8]
    assert cut(3, 4) == [0]


def test_norm_variants():
    assert norm("“ﬁle’s”—A\u2212B\u2013C") == "\"file's\"-a-b-c"


def test_align_worked_examples():
    newest = "a b c d e f g h".split()

    ex1 = align_word_versions(["a b x c d e f g h".split(), newest], 4)
    assert ex1[0] == [(0, 0, 5), (1, 5, 9)]
    assert ex1[1] == [(0, 0, 4), (1, 4, 8)]

    ex2 = align_word_versions(["a b c d f g h".split(), newest], 4)
    assert ex2[0] == [(0, 0, 4), (1, 4, 7)]

    v_mid = "a b c d n1 n2 n3 n4 n5 n6 n7 n8 e f g h".split()
    v_old = "z a b c d n1 n2 n3 n4 n5 n6 n7 n8 e f g h".split()
    ex3 = align_word_versions([v_old, v_mid, newest], 4)
    assert ex3[1] == [(0, 0, 4), (2, 4, 8), (3, 8, 12), (1, 12, 16)]
    assert ex3[0] == [(0, 0, 5), (2, 5, 9), (3, 9, 13), (1, 13, 17)]


def test_align_random_invariants():
    for seed in (11, 23, 47):
        rng = random.Random(seed)
        vocab = [f"w{i}" for i in range(600)]
        cur = [rng.choice(vocab) for _ in range(2000)]
        versions = [cur]
        for _step in range(3):
            nxt = list(cur)
            for _edit in range(25):
                op = rng.choice(("ins", "del", "sub"))
                pos = rng.randrange(0, len(nxt))
                if op == "ins":
                    chunk_len = rng.randint(1, 220) if rng.random() < 0.25 else rng.randint(1, 8)
                    nxt[pos:pos] = [rng.choice(vocab) for _ in range(chunk_len)]
                elif op == "del" and len(nxt) > 50:
                    del_len = rng.randint(1, min(15, len(nxt) - pos))
                    del nxt[pos:pos + del_len]
                else:
                    nxt[pos] = rng.choice(vocab)
            versions.append(nxt)
            cur = nxt

        aligned = align_word_versions(versions, 150)
        for words, pieces in zip(versions, aligned):
            seen_places: set[int] = set()
            word_hits = [0] * len(words)
            for place_num, start, end in pieces:
                assert place_num not in seen_places
                seen_places.add(place_num)
                assert 0 <= start < end <= len(words)
                for idx in range(start, end):
                    word_hits[idx] += 1
            assert all(h == 1 for h in word_hits)


def test_bm25_worked_example():
    docs = [["red", "tax"], ["blue", "tax", "tax"], ["green"]]
    scores = bm25_scores(docs, ["tax", "red"])
    assert scores == [1.450832882, 0.566579717, 0]


def _make_version(rid: str, unit: str, vid: int, start_iso: str, text: str) -> LoadedVersion:
    from datetime import date

    return LoadedVersion(
        record_id=rid,
        act="1961",
        unit=unit,
        version_id=vid,
        start_date=date.fromisoformat(start_iso),
        heading="Test heading.",
        text=text,
        words=tokenize_words(text),
    )


def test_place_order_invariant_skip_missing_and_ties():
    v1 = _make_version("act:1961:10:v1", "10", 1, "2020-04-01", "apple alpha")
    v2 = _make_version("act:1961:10:v2", "10", 2, "2022-04-01", "apple beta")
    v3 = _make_version("act:1961:20:v1", "20", 1, "2021-04-01", "apple gamma")
    versions = {v.record_id: v for v in (v1, v2, v3)}
    passages = [
        Passage(v1.record_id, ("1961", "10", 0), 0, 1, 0, len(v1.text)),
        Passage(v2.record_id, ("1961", "10", 0), 0, 1, 0, len(v2.text)),
        Passage(v3.record_id, ("1961", "20", 0), 0, 1, 0, len(v3.text)),
    ]
    index = PassageIndex(versions, passages)

    rank_before = index.rank_places("beta")
    # Place ("1961", "10", 0) beats ("1961", "20", 0) because v2 has "beta" even if v2 is hidden.
    assert rank_before[0][0] == ("1961", "10", 0)
    assert rank_before[1][0] == ("1961", "20", 0)

    # Picking with only v1 visible still yields place 10:0 first (oldest visible = v1).
    picked_v1 = index.pick("beta", 1, {"act:1961:10:v1"})
    assert len(picked_v1) == 1
    assert [p.record_id for p in picked_v1[0]] == ["act:1961:10:v1"]

    # Picking with both v1 and v2 returns oldest start date first.
    picked_both = index.pick("beta", 2, {"act:1961:10:v1", "act:1961:10:v2", "act:1961:20:v1"})
    assert [p.record_id for p in picked_both[0]] == ["act:1961:10:v1", "act:1961:10:v2"]

    # Place without any visible version is skipped and the next place is taken.
    picked_skip = index.pick("beta", 1, {"act:1961:20:v1"})
    assert len(picked_skip) == 1
    assert picked_skip[0][0].place == ("1961", "20", 0)

    # Tie-breaking: zero score ties go by (act, unit, place_num).
    tied = index.rank_places("nonexistentword")
    assert [item[0] for item in tied] == [("1961", "10", 0), ("1961", "20", 0)]
    assert [item[1] for item in tied] == [0.0, 0.0]


def test_norm_nospace_with_map_and_find_matching_spans():
    phrase = "sample target phrase"
    target = f"lead text {phrase} tail text"
    t_start = target.index(phrase)
    t_end = t_start + len(phrase)

    # Ligature "ﬁ", double space, line break inside a word, and em-dash stand before the phrase.
    candidate = f"ﬁle  bro\nken \u2014 lead text {phrase} tail text"
    cleaned, positions = norm_nospace_with_map(candidate)
    assert cleaned.startswith("filebroken-leadtext")
    assert positions[0] == 0
    assert positions[1] == 0  # "ﬁ" expands to "fi" at original index 0

    hits = find_matching_spans(target, t_start, t_end, candidate, context_chars=8)
    assert len(hits) == 1
    raw_start, raw_end = hits[0]
    assert candidate[raw_start:raw_end] == phrase


def test_merge_record_ranges_whitespace_only():
    body = "aaa   bbb\nccc   ddd"
    p1 = Passage("r", ("1961", "1", 0), 0, 0, 0, 3)
    p2 = Passage("r", ("1961", "1", 1), 1, 1, 6, 9)
    p3 = Passage("r", ("1961", "1", 2), 3, 3, 16, 19)
    assert merge_record_ranges([p3, p1, p2], body) == [(0, 9), (16, 19)]


def test_load_errors_missing_and_sha_mismatch(tmp_path: Path):
    root = tmp_path / "statutes"
    dev_path = tmp_path / "DEV.jsonl"
    _write_synthetic_corpus(root, dev_path)

    body_file = root / "_local_text" / "1961" / "act__1961__99__v1.txt"
    body_file.write_text("tampered text", encoding="utf-8")
    with pytest.raises(ValueError, match="body_sha256 mismatch"):
        load_printed_versions(root, expected_count=None)

    body_file.unlink()
    with pytest.raises(FileNotFoundError, match="missing body file"):
        load_printed_versions(root, expected_count=None)


def test_writer_determinism_no_overwrite_and_bad_split(tmp_path: Path):
    root = tmp_path / "statutes"
    dev_path = tmp_path / "DEV.jsonl"
    _write_synthetic_corpus(root, dev_path, split="dev")

    doc1 = evaluate_dev(statutes_root=root, dev_path=dev_path, expected_printed_count=None)
    doc2 = evaluate_dev(statutes_root=root, dev_path=dev_path, expected_printed_count=None)
    out_dir1 = tmp_path / "out1"
    out_dir2 = tmp_path / "out2"
    p1 = out_dir1 / "2026-12-29_dev_search.json"
    p2 = out_dir2 / "2026-12-29_dev_search.json"
    write_report(doc1, p1)
    write_report(doc2, p2)
    b1 = p1.read_bytes()
    b2 = p2.read_bytes()
    assert b1 == b2
    assert b"\r\n" not in b1
    # Neither law text nor question text may appear in audit JSON.
    text_out = b1.decode("utf-8")
    assert "alpha beta gamma" not in text_out
    assert "what does widget clause" not in text_out

    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        write_report(doc1, p1)

    rc = passages_main([
        "--write",
        "--date", "2026-12-29",
        "--statutes-root", str(root),
        "--dev", str(dev_path),
        "--out-dir", str(out_dir1),
    ])
    assert rc == 1

    bad_root = tmp_path / "bad_statutes"
    bad_dev = tmp_path / "BAD_DEV.jsonl"
    _write_synthetic_corpus(bad_root, bad_dev, split="test")
    with pytest.raises(ValueError, match="expected 'dev'"):
        evaluate_dev(statutes_root=bad_root, dev_path=bad_dev, expected_printed_count=None)


def _real_local_text_present() -> bool:
    local_dir = DEFAULT_STATUTES_ROOT / "_local_text"
    return local_dir.is_dir() and any(local_dir.rglob("*.txt"))


@pytest.mark.skipif(not _real_local_text_present(), reason="local statute body files absent")
def test_real_corpus_loads_26_and_covers_all_words():
    versions = load_printed_versions(DEFAULT_STATUTES_ROOT, expected_count=26)
    assert len(versions) == 26
    for size in (150, 250):
        passages = build_passages(versions, size)
        by_rec: dict[str, list[Passage]] = {}
        for p in passages:
            by_rec.setdefault(p.record_id, []).append(p)
        for rid, ver in versions.items():
            rec_passages = by_rec[rid]
            seen_places = set()
            hits = [0] * len(ver.words)
            for p in rec_passages:
                assert p.place[2] not in seen_places
                seen_places.add(p.place[2])
                for idx in range(p.first_word, p.last_word + 1):
                    hits[idx] += 1
            assert all(h == 1 for h in hits)
