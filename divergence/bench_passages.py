"""P11b Part A: version-aligned passages, BM25 place search, and DEV search report.

Reads local statute body files strictly through code and never prints, returns, or
writes law text or question text in reports or audit JSON output.
"""
from __future__ import annotations

import argparse
import bisect
import difflib
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from divergence.bench_d79_facts import (
    DEFAULT_DEV,
    _has_note_tag,
    load_dev_items,
    sha256_lf,
    sha256_records_dir,
)
from divergence.bench_reader import read_question
from divergence.statute_lookup import _effective_start
from divergence.statute_schema import DEFAULT_ROOT as DEFAULT_STATUTES_ROOT
from divergence.statute_validate import body_path

REPORT_VERSION = 1
EXPECTED_PRINTED_VERSIONS = 26
PASSAGE_SIZES = (150, 250)
PLACE_KS = (5, 8, 12)
BM25_K1 = 1.2
BM25_B = 0.75
MIN_BEST_FOUND = 24
MAX_GOLD_PHRASE_WORDS = 180
CONTEXT_CHARS = 40
WEAK_MATCH_THRESHOLD = 0.5
ARM_NAME = "B"

DEFAULT_AUDIT_DIR = Path(__file__).resolve().parent / "bench" / "audit"

WORD_RE = re.compile(r"\S+")
SEARCH_TOKEN_RE = re.compile(r"[a-z0-9]+")
WHITESPACE_RE = re.compile(r"\s+")
DATE_ARG_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

_NORM_TRANSLATE = str.maketrans({
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2033": '"',
    "\u2036": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u2032": "'",
    "\u2035": "'",
    "\u02bc": "'",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
})


@dataclass(frozen=True)
class WordSpan:
    text: str
    norm: str
    start: int
    end: int


@dataclass(frozen=True)
class LoadedVersion:
    record_id: str
    act: str
    unit: str
    version_id: int
    start_date: date
    heading: str
    text: str
    words: tuple[WordSpan, ...]


@dataclass(frozen=True)
class Passage:
    record_id: str
    place: tuple[str, str, int]
    first_word: int
    last_word: int
    start: int
    end: int


def norm(text: str) -> str:
    """NFKC, straight quotes/apostrophes, ASCII hyphen for dashes/minus, lowercase."""
    return unicodedata.normalize("NFKC", text).translate(_NORM_TRANSLATE).lower()


def norm_nospace(text: str) -> str:
    """Apply norm() and remove all whitespace."""
    return WHITESPACE_RE.sub("", norm(text))


def norm_nospace_with_map(text: str) -> tuple[str, list[int]]:
    """Return (cleaned_text, positions) mapping each cleaned char to its index in text."""
    out_chars: list[str] = []
    positions: list[int] = []
    for idx, ch in enumerate(text):
        cleaned = WHITESPACE_RE.sub("", norm(ch))
        for out_ch in cleaned:
            out_chars.append(out_ch)
            positions.append(idx)
    return "".join(out_chars), positions


def _find_matching_spans_precomputed(
    gold_cleaned: str,
    gold_pos: list[int],
    g_start: int,
    g_end: int,
    cand_cleaned: str,
    cand_pos: list[int],
    context_chars: int = CONTEXT_CHARS,
) -> list[tuple[int, int]]:
    c_start = bisect.bisect_left(gold_pos, g_start)
    c_end = bisect.bisect_left(gold_pos, g_end)
    needle = gold_cleaned[c_start:c_end]
    if not needle:
        raise ValueError("gold phrase is empty after normalization")
    gold_before = gold_cleaned[max(0, c_start - context_chars):c_start]
    gold_after = gold_cleaned[c_end:c_end + context_chars]

    hits: list[tuple[int, int]] = []
    search_from = 0
    needle_len = len(needle)
    while True:
        hit = cand_cleaned.find(needle, search_from)
        if hit == -1:
            break
        hit_end = hit + needle_len
        cand_before = cand_cleaned[max(0, hit - context_chars):hit]
        cand_after = cand_cleaned[hit_end:hit_end + context_chars]
        if cand_before == gold_before and cand_after == gold_after:
            raw_start = cand_pos[hit]
            raw_end = cand_pos[hit_end - 1] + 1
            hits.append((raw_start, raw_end))
        search_from = hit + 1
    return hits


def find_matching_spans(
    target_text: str,
    target_start: int,
    target_end: int,
    candidate_text: str,
    context_chars: int = CONTEXT_CHARS,
) -> list[tuple[int, int]]:
    """Find [start, end) spans in candidate_text matching target_text[target_start:target_end].

    Matches through norm() with whitespace removed plus up to context_chars cleaned
    characters before and after (near an edge only the characters that exist).
    Returns real character offsets in candidate_text.
    """
    t_cleaned, t_pos = norm_nospace_with_map(target_text)
    c_cleaned, c_pos = norm_nospace_with_map(candidate_text)
    return _find_matching_spans_precomputed(
        t_cleaned, t_pos, target_start, target_end, c_cleaned, c_pos, context_chars
    )


def tokenize_words(text: str) -> tuple[WordSpan, ...]:
    """Split text into non-whitespace word runs with raw [start, end) positions."""
    return tuple(
        WordSpan(text=m.group(0), norm=norm(m.group(0)), start=m.start(), end=m.end())
        for m in WORD_RE.finditer(text)
    )


def search_words(text: str) -> list[str]:
    """Return all [a-z0-9]+ tokens in norm(text)."""
    return SEARCH_TOKEN_RE.findall(norm(text))


def is_printed_record(rec: dict) -> bool:
    return rec.get("status") != "never_operative" and (rec.get("body_chars") or 0) > 0


def load_printed_versions(
    statutes_root: Path = DEFAULT_STATUTES_ROOT,
    expected_count: int | None = EXPECTED_PRINTED_VERSIONS,
) -> dict[str, LoadedVersion]:
    """Load all printed statute versions, verifying SHA-256 and UTF-8 for every body file."""
    root = Path(statutes_root)
    records_dir = root / "records"
    json_paths = sorted(records_dir.rglob("*.json"), key=lambda p: p.relative_to(records_dir).as_posix())
    versions: dict[str, LoadedVersion] = {}
    for json_path in json_paths:
        rec = json.loads(json_path.read_text(encoding="utf-8"))
        if not is_printed_record(rec):
            continue
        rid = rec["record_id"]
        bp = body_path(root, rec, json_path)
        if not bp.is_file():
            raise FileNotFoundError(f"missing body file for {rid}: {bp}")
        raw = bp.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != rec.get("body_sha256"):
            raise ValueError(f"body_sha256 mismatch for {rid}: expected {rec.get('body_sha256')}, got {digest}")
        text = raw.decode("utf-8")
        start_date = _effective_start(rec)
        if start_date is None:
            raise ValueError(f"printed record {rid} has no start date")
        if rid in versions:
            raise ValueError(f"duplicate record_id: {rid}")
        versions[rid] = LoadedVersion(
            record_id=rid,
            act=str(rec["act"]),
            unit=str(rec["unit"]),
            version_id=int(rec["version_id"]),
            start_date=start_date,
            heading=str(rec.get("heading") or ""),
            text=text,
            words=tokenize_words(text),
        )
    if expected_count is not None and len(versions) != expected_count:
        raise ValueError(f"expected {expected_count} printed versions, found {len(versions)}")
    return versions


def group_versions_by_section(versions: dict[str, LoadedVersion]) -> dict[tuple[str, str], list[LoadedVersion]]:
    """Group printed versions by (act, unit), ordered by (start_date, version_id)."""
    grouped: dict[tuple[str, str], list[LoadedVersion]] = {}
    for ver in versions.values():
        grouped.setdefault((ver.act, ver.unit), []).append(ver)
    return {
        key: sorted(items, key=lambda v: (v.start_date, v.version_id))
        for key, items in sorted(grouped.items())
    }


def cut(n: int, size: int) -> list[int]:
    """Return piece start indices for n words of target size S."""
    if size <= 0:
        raise ValueError(f"passage size must be positive: {size}")
    if n <= 0:
        return []
    starts = list(range(0, n, size))
    if len(starts) > 1 and 3 * (n - starts[-1]) < size:
        starts.pop()
    return starts


def _pieces_to_passages(ver: LoadedVersion, pieces: list[tuple[int, int, int]]) -> list[Passage]:
    out: list[Passage] = []
    for place_num, w_start, w_end in pieces:
        if w_start >= w_end:
            continue
        out.append(Passage(
            record_id=ver.record_id,
            place=(ver.act, ver.unit, place_num),
            first_word=w_start,
            last_word=w_end - 1,
            start=ver.words[w_start].start,
            end=ver.words[w_end - 1].end,
        ))
    return out


def align_word_versions(
    version_words: list[list[str]],
    size: int,
) -> list[list[tuple[int, int, int]]]:
    """Align versions ordered oldest to newest; returns [(place, start, end), ...] per version."""
    if not version_words:
        return []
    norm_lists = [[norm(w) for w in words] for words in version_words]
    results: list[list[tuple[int, int, int]]] = [[] for _ in version_words]

    newest_idx = len(norm_lists) - 1
    newest_starts = cut(len(norm_lists[newest_idx]), size)
    newest_len = len(norm_lists[newest_idx])
    cur_pieces: list[tuple[int, int, int]] = [
        (i, newest_starts[i], newest_starts[i + 1] if i + 1 < len(newest_starts) else newest_len)
        for i in range(len(newest_starts))
    ]
    results[newest_idx] = cur_pieces
    next_place = len(cur_pieces)

    for idx in range(newest_idx - 1, -1, -1):
        newer_norm = norm_lists[idx + 1]
        older_norm = norm_lists[idx]
        older_len = len(older_norm)
        blocks = difflib.SequenceMatcher(None, newer_norm, older_norm, autojunk=False).get_matching_blocks()
        partner: dict[int, int] = {}
        older_partnered: set[int] = set()
        for a, b, length in blocks:
            for offset in range(length):
                partner[a + offset] = b + offset
                older_partnered.add(b + offset)

        next_partner = [older_len] * (len(newer_norm) + 1)
        for w_i in range(len(newer_norm) - 1, -1, -1):
            next_partner[w_i] = partner[w_i] if w_i in partner else next_partner[w_i + 1]

        mapped_starts = [0 if p_start == 0 else next_partner[p_start] for _place, p_start, _p_end in cur_pieces]
        older_pieces: list[tuple[int, int, int]] = []
        for j, (place_num, _p_start, _p_end) in enumerate(cur_pieces):
            o_start = mapped_starts[j]
            o_end = mapped_starts[j + 1] if j + 1 < len(cur_pieces) else older_len
            if o_start >= o_end:
                continue
            length = o_end - o_start
            if 2 * length > 3 * size:
                rel_starts = cut(length, size)
                parts = [
                    (
                        o_start + rel_starts[k],
                        o_start + (rel_starts[k + 1] if k + 1 < len(rel_starts) else length),
                    )
                    for k in range(len(rel_starts))
                ]
                counts = [sum(1 for w_i in range(ps, pe) if w_i in older_partnered) for ps, pe in parts]
                keep_k = max(range(len(parts)), key=lambda k: counts[k])
                for k, (ps, pe) in enumerate(parts):
                    if k == keep_k:
                        assigned = place_num
                    else:
                        assigned = next_place
                        next_place += 1
                    older_pieces.append((assigned, ps, pe))
            else:
                older_pieces.append((place_num, o_start, o_end))
        results[idx] = older_pieces
        cur_pieces = older_pieces
    return results


def build_passages(versions: dict[str, LoadedVersion], size: int) -> list[Passage]:
    """Build all aligned passages across all sections for passage size S."""
    grouped = group_versions_by_section(versions)
    all_passages: list[Passage] = []
    for _key, sec_versions in grouped.items():
        raw_words = [[w.text for w in ver.words] for ver in sec_versions]
        aligned = align_word_versions(raw_words, size)
        for ver, pieces in zip(sec_versions, aligned):
            all_passages.extend(_pieces_to_passages(ver, pieces))
    return all_passages


def bm25_scores(
    doc_tokens: list[list[str]],
    query_tokens: list[str],
    k1: float = BM25_K1,
    b: float = BM25_B,
) -> list[float]:
    """Compute BM25 scores rounded to 9 decimals, summing distinct terms alphabetically."""
    n_docs = len(doc_tokens)
    if n_docs == 0:
        return []
    counts = [Counter(tokens) for tokens in doc_tokens]
    lengths = [len(tokens) for tokens in doc_tokens]
    avg_len = sum(lengths) / n_docs
    df: Counter[str] = Counter()
    for cnt in counts:
        for term in cnt:
            df[term] += 1
    terms = sorted(set(query_tokens))
    totals = [0.0] * n_docs
    for term in terms:
        doc_freq = df.get(term, 0)
        if doc_freq == 0:
            continue
        idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
        for i, cnt in enumerate(counts):
            tf = cnt.get(term, 0)
            if tf == 0:
                continue
            denom = tf + k1 * (1.0 - b + b * (lengths[i] / avg_len))
            totals[i] += idf * tf * (k1 + 1.0) / denom
    return [round(val, 9) for val in totals]


class PassageIndex:
    """BM25 index over all passages of all printed versions."""

    def __init__(
        self,
        versions: dict[str, LoadedVersion],
        passages: list[Passage],
        k1: float = BM25_K1,
        b: float = BM25_B,
    ) -> None:
        self.versions = versions
        self.passages = list(passages)
        self.k1 = k1
        self.b = b
        self.n_docs = len(self.passages)
        self.lengths: list[int] = []
        self.postings: dict[str, list[tuple[int, int]]] = {}
        place_map: dict[tuple[str, str, int], list[Passage]] = {}
        self.place_to_indices: dict[tuple[str, str, int], list[int]] = {}

        for idx, passage in enumerate(self.passages):
            ver = versions[passage.record_id]
            searched_text = (
                f"Income-tax Act, {ver.act} section {ver.unit} {ver.heading} "
                f"{ver.text[passage.start:passage.end]}"
            )
            tokens = search_words(searched_text)
            self.lengths.append(len(tokens))
            cnt = Counter(tokens)
            for term, tf in cnt.items():
                self.postings.setdefault(term, []).append((idx, tf))
            place_map.setdefault(passage.place, []).append(passage)
            self.place_to_indices.setdefault(passage.place, []).append(idx)

        self.avg_len = (sum(self.lengths) / self.n_docs) if self.n_docs else 0.0
        self.idf: dict[str, float] = {
            term: math.log(1.0 + (self.n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in self.postings.items()
        }
        self.place_passages: dict[tuple[str, str, int], list[Passage]] = {
            place: sorted(
                plist,
                key=lambda p: (versions[p.record_id].start_date, versions[p.record_id].version_id),
            )
            for place, plist in place_map.items()
        }

    def score_passages(self, query_text: str) -> list[float]:
        if self.n_docs == 0:
            return []
        terms = sorted(set(search_words(query_text)))
        totals = [0.0] * self.n_docs
        k1 = self.k1
        b = self.b
        avg_len = self.avg_len
        for term in terms:
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = self.idf[term]
            for idx, tf in plist:
                denom = tf + k1 * (1.0 - b + b * (self.lengths[idx] / avg_len))
                totals[idx] += idf * tf * (k1 + 1.0) / denom
        return [round(val, 9) for val in totals]

    def rank_places(self, query_text: str) -> list[tuple[tuple[str, str, int], float]]:
        scores = self.score_passages(query_text)
        ranked = [
            (place, max(scores[i] for i in indices))
            for place, indices in self.place_to_indices.items()
        ]
        ranked.sort(key=lambda item: (-item[1], item[0][0], item[0][1], item[0][2]))
        return ranked

    def pick(
        self,
        query_text: str,
        k: int,
        visible_record_ids: set[str] | frozenset[str],
    ) -> list[list[Passage]]:
        """Pick up to k places in global rank order, returning visible passages oldest-first."""
        if k <= 0:
            return []
        selected: list[list[Passage]] = []
        for place, _score in self.rank_places(query_text):
            visible = [p for p in self.place_passages[place] if p.record_id in visible_record_ids]
            if not visible:
                continue
            selected.append(visible)
            if len(selected) >= k:
                break
        return selected


def merge_record_ranges(passages: list[Passage], body: str) -> list[tuple[int, int]]:
    """Merge [start, end) ranges of one record when only whitespace stands between them."""
    if not passages:
        return []
    ordered = sorted((p.start, p.end) for p in passages)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        cur_start, cur_end = merged[-1]
        if start <= cur_end or body[cur_end:start].strip() == "":
            merged[-1] = (cur_start, max(cur_end, end))
        else:
            merged.append((start, end))
    return merged


def _is_nugget_covered(
    nugget: dict,
    shown_by_rec: dict[str, list[Passage]],
    versions: dict[str, LoadedVersion],
) -> bool:
    rid = nugget["record_id"]
    rec_passages = shown_by_rec.get(rid)
    if not rec_passages:
        return False
    merged = merge_record_ranges(rec_passages, versions[rid].text)
    n_start = nugget["start"]
    n_end = nugget["end"]
    return any(ms <= n_start and n_end <= me for ms, me in merged)


def passage_hash(passages: list[Passage]) -> str:
    """SHA-256 over the sorted list of (record_id, place_number, start, end)."""
    rows = sorted((p.record_id, p.place[2], p.start, p.end) for p in passages)
    payload = json.dumps(rows, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _validate_dev_items(dev_items: list[dict]) -> None:
    for item in dev_items:
        if item.get("split") != "dev":
            raise ValueError(f"DEV item {item.get('item_id')!r} has split {item.get('split')!r}, expected 'dev'")


def _longest_gold_phrase(dev_items: list[dict], versions: dict[str, LoadedVersion]) -> dict:
    best = {"words": 0, "item_id": None, "record_id": None, "start": None, "end": None}
    for item in dev_items:
        for nugget in item.get("nuggets") or ():
            rid = nugget["record_id"]
            start, end = nugget["start"], nugget["end"]
            words = len(versions[rid].text[start:end].split())
            if words > best["words"]:
                best = {
                    "words": words,
                    "item_id": item["item_id"],
                    "record_id": rid,
                    "start": start,
                    "end": end,
                }
    best["exceeds_limit"] = best["words"] > MAX_GOLD_PHRASE_WORDS
    return best


def _same_place_check(
    dev_items: list[dict],
    versions: dict[str, LoadedVersion],
    grouped_sections: dict[tuple[str, str], list[LoadedVersion]],
    passages: list[Passage],
    cleaned_cache: dict[str, tuple[str, list[int]]],
) -> dict:
    by_record: dict[str, list[Passage]] = {}
    for p in passages:
        by_record.setdefault(p.record_id, []).append(p)

    copies_found = 0
    same_place = 0
    different_place: list[dict] = []
    for item in dev_items:
        for nugget in item.get("nuggets") or ():
            gold_rid = nugget["record_id"]
            g_start, g_end = nugget["start"], nugget["end"]
            gold_ver = versions[gold_rid]
            gold_places = {p.place[2] for p in by_record.get(gold_rid, ()) if p.start < g_end and g_start < p.end}
            gold_cleaned, gold_pos = cleaned_cache[gold_rid]
            for other_ver in grouped_sections[(gold_ver.act, gold_ver.unit)]:
                if other_ver.record_id == gold_rid:
                    continue
                other_cleaned, other_pos = cleaned_cache[other_ver.record_id]
                hits = _find_matching_spans_precomputed(
                    gold_cleaned, gold_pos, g_start, g_end, other_cleaned, other_pos, CONTEXT_CHARS
                )
                if not hits:
                    continue
                copies_found += 1
                other_rec_passages = by_record.get(other_ver.record_id, ())
                hit_place_sets = [
                    {p.place[2] for p in other_rec_passages if p.start < h_end and h_start < p.end}
                    for h_start, h_end in hits
                ]
                if any(ps == gold_places for ps in hit_place_sets):
                    same_place += 1
                else:
                    different_place.append({
                        "item_id": item["item_id"],
                        "gold_record_id": gold_rid,
                        "other_record_id": other_ver.record_id,
                        "gold_start": g_start,
                        "gold_end": g_end,
                        "gold_places": sorted(gold_places),
                        "other_places": [sorted(ps) for ps in hit_place_sets],
                    })
    return {
        "copies_found": copies_found,
        "same_place": same_place,
        "different_place": different_place,
    }


def _weak_matches(
    grouped_sections: dict[tuple[str, str], list[LoadedVersion]],
    passages: list[Passage],
) -> dict:
    by_record: dict[str, dict[int, Passage]] = {}
    for p in passages:
        by_record.setdefault(p.record_id, {})[p.place[2]] = p

    items: list[dict] = []
    for (act, unit), sec_versions in grouped_sections.items():
        for older, newer in zip(sec_versions, sec_versions[1:]):
            o_map = by_record.get(older.record_id, {})
            n_map = by_record.get(newer.record_id, {})
            for place_num in sorted(set(o_map) & set(n_map)):
                op = o_map[place_num]
                np = n_map[place_num]
                o_words = [w.norm for w in older.words[op.first_word:op.last_word + 1]]
                n_words = [w.norm for w in newer.words[np.first_word:np.last_word + 1]]
                shared = sum((Counter(o_words) & Counter(n_words)).values())
                denom = max(len(o_words), len(n_words))
                ratio = (shared / denom) if denom else 0.0
                if ratio < WEAK_MATCH_THRESHOLD:
                    items.append({
                        "act": act,
                        "unit": unit,
                        "older_record_id": older.record_id,
                        "newer_record_id": newer.record_id,
                        "place": place_num,
                        "ratio": round(ratio, 6),
                    })
    return {
        "below_threshold_count": len(items),
        "items": items,
    }


def _section_counts(
    grouped_sections: dict[tuple[str, str], list[LoadedVersion]],
    passages: list[Passage],
) -> dict:
    by_sec_passages: dict[tuple[str, str], int] = Counter()
    by_sec_places: dict[tuple[str, str], set[int]] = {}
    for p in passages:
        key = (p.place[0], p.place[1])
        by_sec_passages[key] += 1
        by_sec_places.setdefault(key, set()).add(p.place[2])

    by_section = []
    total_places = 0
    for (act, unit), sec_versions in grouped_sections.items():
        n_places = len(by_sec_places.get((act, unit), set()))
        total_places += n_places
        by_section.append({
            "act": act,
            "unit": unit,
            "versions": len(sec_versions),
            "passages": by_sec_passages.get((act, unit), 0),
            "places": n_places,
        })
    return {
        "total_passages": len(passages),
        "total_places": total_places,
        "sha256": passage_hash(passages),
        "by_section": by_section,
    }


def choose_setting(settings_rows: list[dict]) -> dict:
    """Pick the best setting: most found, fewer avg_words, smaller size, smaller k."""
    return min(settings_rows, key=lambda row: (-row["found"], row["avg_words"], row["size"], row["k"]))


def stop_flag_for_found(found: int, min_best_found: int = MIN_BEST_FOUND) -> str | None:
    """Return STOP_SEARCH_TOO_WEAK when best found is below min_best_found."""
    return "STOP_SEARCH_TOO_WEAK" if found < min_best_found else None


def evaluate_dev(
    statutes_root: Path = DEFAULT_STATUTES_ROOT,
    dev_path: Path = DEFAULT_DEV,
    expected_printed_count: int | None = EXPECTED_PRINTED_VERSIONS,
) -> dict:
    """Compute the full A6 DEV search evaluation document (no law text, no question text)."""
    dev_items = load_dev_items(dev_path)
    _validate_dev_items(dev_items)

    tuning_items = [item for item in dev_items if not _has_note_tag(item.get("notes"), "not-for-tuning")]
    total_phrases = sum(len(item.get("nuggets") or ()) for item in tuning_items)

    versions = load_printed_versions(statutes_root=statutes_root, expected_count=expected_printed_count)
    grouped_sections = group_versions_by_section(versions)
    visible_all = frozenset(versions.keys())

    longest = _longest_gold_phrase(dev_items, versions)
    if longest["exceeds_limit"]:
        raise ValueError(
            f"STOP: longest gold phrase has {longest['words']} words (> {MAX_GOLD_PHRASE_WORDS}) "
            f"at {longest['item_id']} {longest['record_id']} [{longest['start']}:{longest['end']}]"
        )

    cleaned_cache = {rid: norm_nospace_with_map(ver.text) for rid, ver in versions.items()}
    records_dir = Path(statutes_root) / "records"
    record_file_count = sum(1 for _ in records_dir.rglob("*.json"))

    queries_search = [read_question(item["question"]).search_text for item in tuning_items]
    queries_full = [item["question"] for item in tuning_items]

    settings_rows: list[dict] = []
    same_place_report: dict[str, dict] = {}
    weak_matches_report: dict[str, dict] = {}
    passages_report: dict[str, dict] = {}

    for size in PASSAGE_SIZES:
        passages = build_passages(versions, size)
        index = PassageIndex(versions, passages)
        passages_report[str(size)] = _section_counts(grouped_sections, passages)
        same_place_report[str(size)] = _same_place_check(
            dev_items, versions, grouped_sections, passages, cleaned_cache
        )
        weak_matches_report[str(size)] = _weak_matches(grouped_sections, passages)

        for k in PLACE_KS:
            found = 0
            found_full = 0
            total_words = 0
            max_chars = 0
            missed_ids: list[str] = []

            for item, q_search, q_full in zip(tuning_items, queries_search, queries_full):
                groups = index.pick(q_search, k, visible_all)
                shown_flat = [p for group in groups for p in group]
                shown_by_rec: dict[str, list[Passage]] = {}
                for p in shown_flat:
                    shown_by_rec.setdefault(p.record_id, []).append(p)
                total_words += sum(p.last_word - p.first_word + 1 for p in shown_flat)
                q_chars = sum(p.end - p.start for p in shown_flat)
                if q_chars > max_chars:
                    max_chars = q_chars

                item_missed = False
                for nugget in item.get("nuggets") or ():
                    if _is_nugget_covered(nugget, shown_by_rec, versions):
                        found += 1
                    else:
                        item_missed = True
                if item_missed:
                    missed_ids.append(item["item_id"])

                groups_full = index.pick(q_full, k, visible_all)
                shown_full_by_rec: dict[str, list[Passage]] = {}
                for group in groups_full:
                    for p in group:
                        shown_full_by_rec.setdefault(p.record_id, []).append(p)
                for nugget in item.get("nuggets") or ():
                    if _is_nugget_covered(nugget, shown_full_by_rec, versions):
                        found_full += 1

            avg_words = round(total_words / len(tuning_items), 2) if tuning_items else 0.0
            settings_rows.append({
                "size": size,
                "k": k,
                "found": found,
                "found_full_question": found_full,
                "total_phrases": total_phrases,
                "avg_words": avg_words,
                "max_chars": max_chars,
                "missed_item_ids": sorted(missed_ids),
            })

    best = choose_setting(settings_rows)
    stop_flag = stop_flag_for_found(best["found"])

    return {
        "version": REPORT_VERSION,
        "constants": {
            "arm": ARM_NAME,
            "bm25_b": BM25_B,
            "bm25_k1": BM25_K1,
            "context_chars": CONTEXT_CHARS,
            "ks": list(PLACE_KS),
            "max_gold_phrase_words": MAX_GOLD_PHRASE_WORDS,
            "min_best_found": MIN_BEST_FOUND,
            "sizes": list(PASSAGE_SIZES),
            "weak_match_threshold": WEAK_MATCH_THRESHOLD,
        },
        "sources": {
            "dev_items": len(dev_items),
            "dev_sha256": sha256_lf(dev_path),
            "dev_tuning_items": len(tuning_items),
            "dev_tuning_phrases": total_phrases,
            "printed_versions": len(versions),
            "record_files": record_file_count,
            "records_sha256": sha256_records_dir(records_dir),
        },
        "settings": settings_rows,
        "choice": {
            "size": best["size"],
            "k": best["k"],
            "found": best["found"],
            "avg_words": best["avg_words"],
            "stop_flag": stop_flag,
        },
        "longest_gold_phrase": longest,
        "same_place_check": same_place_report,
        "weak_matches": weak_matches_report,
        "passages": passages_report,
    }


def serialize_report(doc: dict) -> bytes:
    """Canonical LF JSON serialization: sorted keys, indent 2, UTF-8."""
    return (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def write_report(doc: dict, out_path: Path) -> None:
    """Write audit JSON exclusively without overwriting an existing file."""
    target = Path(out_path)
    if target.exists():
        raise FileExistsError(f"refusing to overwrite existing file: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "xb") as stream:
        stream.write(serialize_report(doc))


def format_report(doc: dict) -> str:
    """Format A6 DEV report text (no law text, no question text)."""
    lines: list[str] = []
    src = doc["sources"]
    lines.append(
        f"DEV items: {src['dev_items']} (tuning: {src['dev_tuning_items']}, "
        f"gold phrases: {src['dev_tuning_phrases']}), printed versions: {src['printed_versions']}"
    )
    lines.append(f"DEV sha256 (LF): {src['dev_sha256']}")
    lines.append(f"Records sha256:  {src['records_sha256']}")
    lines.append("")
    lines.append("Settings (Arm B):")
    lines.append("  S    K  found   full  avg_words  max_chars  missed_ids")
    for row in doc["settings"]:
        missed = ",".join(row["missed_item_ids"]) if row["missed_item_ids"] else "-"
        lines.append(
            f"{row['size']:3d}  {row['k']:2d}  {row['found']:2d}/{row['total_phrases']:2d}  "
            f"{row['found_full_question']:2d}/{row['total_phrases']:2d}  "
            f"{row['avg_words']:9.2f}  {row['max_chars']:9d}  {missed}"
        )
    choice = doc["choice"]
    lines.append("")
    lines.append(
        f"Choice: S={choice['size']}, K={choice['k']} "
        f"(found={choice['found']}/{src['dev_tuning_phrases']}, avg_words={choice['avg_words']})"
    )
    if choice["stop_flag"]:
        lines.append(choice["stop_flag"])

    lg = doc["longest_gold_phrase"]
    lines.append("")
    lines.append(
        f"Longest gold phrase (all DEV): {lg['words']} words "
        f"({lg['item_id']} {lg['record_id']} [{lg['start']}:{lg['end']}])"
    )

    for size in PASSAGE_SIZES:
        key = str(size)
        sp = doc["same_place_check"][key]
        lines.append("")
        lines.append(
            f"Same-place check (S={size}): copies_found={sp['copies_found']}, "
            f"same_place={sp['same_place']}, different_place={len(sp['different_place'])}"
        )
        for diff in sp["different_place"]:
            lines.append(
                f"  DIFF {diff['item_id']}: {diff['gold_record_id']} {diff['gold_places']} "
                f"vs {diff['other_record_id']} {diff['other_places']}"
            )

        wm = doc["weak_matches"][key]
        lines.append(f"Weak matches < {WEAK_MATCH_THRESHOLD} (S={size}): {wm['below_threshold_count']}")
        for item in wm["items"]:
            lines.append(
                f"  WEAK {item['act']}:{item['unit']} place {item['place']} "
                f"{item['older_record_id']} <-> {item['newer_record_id']}: {item['ratio']:.6f}"
            )

        pr = doc["passages"][key]
        lines.append(
            f"Passages (S={size}): total_passages={pr['total_passages']}, "
            f"total_places={pr['total_places']}, sha256={pr['sha256']}"
        )
        for sec in pr["by_section"]:
            lines.append(
                f"  {sec['act']}:{sec['unit']} versions={sec['versions']} "
                f"passages={sec['passages']} places={sec['places']}"
            )
    return "\n".join(lines)


def _validate_date_arg(value: str) -> str:
    if not DATE_ARG_RE.match(value):
        raise ValueError(f"invalid --date (expected YYYY-MM-DD): {value!r}")
    date.fromisoformat(value)
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--report", action="store_true", help="print A6 DEV search report without writing")
    mode.add_argument("--write", action="store_true", help="print A6 report and write audit JSON")
    parser.add_argument("--date", dest="run_date", default=None, help="YYYY-MM-DD date (required with --write)")
    parser.add_argument("--statutes-root", type=Path, default=DEFAULT_STATUTES_ROOT)
    parser.add_argument("--dev", type=Path, default=DEFAULT_DEV)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_AUDIT_DIR)
    args = parser.parse_args(argv)

    out_path: Path | None = None
    if args.write:
        if not args.run_date:
            print("bench_passages: ERROR --write requires --date YYYY-MM-DD", file=sys.stderr)
            return 2
        try:
            clean_date = _validate_date_arg(args.run_date)
        except ValueError as exc:
            print(f"bench_passages: ERROR {exc}", file=sys.stderr)
            return 2
        out_path = args.out_dir / f"{clean_date}_dev_search.json"
        if out_path.exists():
            print(f"bench_passages: ERROR refusing to overwrite {out_path}", file=sys.stderr)
            return 1

    try:
        doc = evaluate_dev(statutes_root=args.statutes_root, dev_path=args.dev)
    except (OSError, KeyError, ValueError) as exc:
        print(f"bench_passages: ERROR {exc}", file=sys.stderr)
        return 1

    print(format_report(doc))

    if args.write and out_path is not None:
        try:
            write_report(doc, out_path)
        except (OSError, FileExistsError) as exc:
            print(f"bench_passages: ERROR {exc}", file=sys.stderr)
            return 1
        digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
        print(f"\nWrote {out_path} (sha256={digest})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
