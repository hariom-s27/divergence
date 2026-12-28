"""Deterministic power and equivalence-interval simulation for D79 (P11a Part B).

Reuses divergence.bench_d79_facts for active TEST questions, dated groups and version pairs.
Standard library plus bench_d79_facts only. Never prints which TEST question belongs to
which group, section or version pair.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from divergence import bench_d79_facts as d79_facts

SIM_VERSION = 1
SEED = 20261228
DEFAULT_ROUNDS = 10000

REPEATS = 3
BASE_LOGIT = 0.4
SECTION_SD = 0.5
QUESTION_SD = 0.7
WRONG_PROB = 0.75

SD_ARMS: tuple[float, ...] = (0.7, 1.2)
SD_SECTIONS: tuple[float, ...] = (0.0, 0.5, 1.0)
SD_PAIRS: tuple[float, ...] = (0.0, 0.5, 1.0)
GAIN_STEPS: tuple[float, ...] = (0.0, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
TARGET_GAIN = 0.36

SHARES: tuple[float, ...] = (0.05, 0.10, 0.20, 0.30, 0.50)
INTERVAL_SD_ARMS: tuple[float, ...] = (0.7, 1.2)

# Units of 1/60: one third = 20 units, 0.15 = 9 units.
UNITS_PER_THIRD = 20
MARGIN_UNITS = 9
MARGIN_SCORE = 0.15

PACKAGE_DIR = Path(__file__).resolve().parent
AUDIT_DIR = PACKAGE_DIR / "bench" / "audit"
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def logistic(x: float) -> float:
    """Overflow-safe logistic function."""
    if x >= 0.0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def sign_flip_p(sums: Sequence[int]) -> tuple[int, int]:
    """Exact two-sided sign-flip p-value as (count, 2**n) over all sign patterns.

    Uses a {possible_sum: pattern_count} table, adding one unit at a time.
    """
    values = [int(v) for v in sums]
    total = 1 << len(values)
    obs = abs(sum(values))
    if obs == 0:
        return total, total
    zeros = 0
    table: dict[int, int] = {0: 1}
    for value in values:
        if value == 0:
            zeros += 1
            continue
        step = abs(value)
        next_table: dict[int, int] = {}
        for current_sum, count in table.items():
            hi = current_sum + step
            lo = current_sum - step
            next_table[hi] = next_table.get(hi, 0) + count
            next_table[lo] = next_table.get(lo, 0) + count
        table = next_table
    extreme = sum(count for possible_sum, count in table.items() if abs(possible_sum) >= obs)
    if zeros:
        extreme <<= zeros
    return extreme, total


def rejects_5(count: int, total: int) -> bool:
    """Integer check for p <= 5%."""
    return 20 * count <= total


def rejects_holm(count: int, total: int) -> bool:
    """Integer check for p <= 5% / 3."""
    return 60 * count <= total


def load_structure(
    slots_path: Path = d79_facts.DEFAULT_SLOTS,
    spec_path: Path = d79_facts.DEFAULT_SPEC,
    mapping_path: Path = d79_facts.DEFAULT_MAPPING,
    records_dir: Path = d79_facts.DEFAULT_RECORDS,
    retired: set[str] | frozenset[str] = d79_facts.RETIRED,
) -> dict:
    """Load integer-indexed group, section and version-pair structures via bench_d79_facts."""
    test_qs = d79_facts.load_active_test_questions(slots_path, spec_path, retired)
    records = d79_facts.load_records_metadata(records_dir)
    mapping_links = d79_facts.load_mapping_links(mapping_path)
    version_counts = d79_facts.printed_version_counts(records)

    dated_qs = [q for q in test_qs if d79_facts.is_dated(q)]
    groups = d79_facts.dated_groups(dated_qs, mapping_links)
    dated_is_abstain = tuple(d79_facts.is_abstain(q) for q in dated_qs)

    dated_section_keys = sorted({(q["act"], q["unit"]) for q in dated_qs})
    dated_sec_lookup = {sec: idx for idx, sec in enumerate(dated_section_keys)}
    dated_sec_ids = tuple(dated_sec_lookup[(q["act"], q["unit"])] for q in dated_qs)

    pair_dict = d79_facts.version_pair_groups(dated_qs, version_counts, include_single=False)
    mv_dated_indices = sorted({idx for idxs in pair_dict.values() for idx in idxs})
    mv_local_lookup = {dated_idx: local_idx for local_idx, dated_idx in enumerate(mv_dated_indices)}

    mv_section_keys = sorted({(dated_qs[i]["act"], dated_qs[i]["unit"]) for i in mv_dated_indices})
    mv_sec_lookup = {sec: idx for idx, sec in enumerate(mv_section_keys)}
    mv_sec_ids = tuple(mv_sec_lookup[(dated_qs[i]["act"], dated_qs[i]["unit"])] for i in mv_dated_indices)

    mv_pair_ids_list = [0] * len(mv_dated_indices)
    mv_pair_members: list[tuple[int, ...]] = []
    for pair_id, (_pair_key, idxs) in enumerate(sorted(pair_dict.items())):
        local_idxs = tuple(mv_local_lookup[i] for i in idxs)
        mv_pair_members.append(local_idxs)
        for local_idx in local_idxs:
            mv_pair_ids_list[local_idx] = pair_id

    return {
        "slots_sha256": d79_facts.sha256_lf(slots_path),
        "n_dated": len(dated_qs),
        "groups": tuple(tuple(g) for g in groups),
        "dated_is_abstain": dated_is_abstain,
        "dated_sec_ids": dated_sec_ids,
        "n_dated_sections": len(dated_section_keys),
        "n_mv": len(mv_dated_indices),
        "mv_sec_ids": mv_sec_ids,
        "n_mv_sections": len(mv_section_keys),
        "mv_pair_ids": tuple(mv_pair_ids_list),
        "mv_pair_members": tuple(mv_pair_members),
        "n_pairs": len(mv_pair_members),
    }


def draw_answerable_score_thirds(rng: random.Random, prob: float) -> int:
    """Sum of 3 repeats in {-1, 0, +1}: good=+1 with prob; else wrong=-1 (75%), silent=0 (25%)."""
    total = 0
    for _ in range(REPEATS):
        if rng.random() < prob:
            total += 1
        elif rng.random() < WRONG_PROB:
            total -= 1
    return total


def draw_abstain_score_thirds(rng: random.Random, prob: float) -> int:
    """Sum of 3 repeats on an abstain question: good=0 with prob, else -1."""
    total = 0
    for _ in range(REPEATS):
        if rng.random() >= prob:
            total -= 1
    return total


def simulate_power_step(
    structure: dict,
    sd_arm: float,
    sd_section: float,
    sd_pair: float,
    gain_step: float,
    rounds: int,
    seed_text: str,
) -> dict:
    """Simulate one (sd_arm, sd_section, sd_pair, gain_step) cell on the multi-version questions."""
    rng = random.Random(seed_text)
    gauss = rng.gauss
    n_mv = structure["n_mv"]
    n_sec = structure["n_mv_sections"]
    n_pairs = structure["n_pairs"]
    mv_sec_ids = structure["mv_sec_ids"]
    mv_pair_ids = structure["mv_pair_ids"]

    total_diff_thirds = 0
    rej_5 = 0
    rej_holm = 0

    for _ in range(rounds):
        sec_eff = [gauss(0.0, SECTION_SD) for _ in range(n_sec)]
        sec_gain = [gauss(0.0, sd_section) for _ in range(n_sec)] if sd_section > 0.0 else [0.0] * n_sec
        pair_gain = [gauss(0.0, sd_pair) for _ in range(n_pairs)] if sd_pair > 0.0 else [0.0] * n_pairs
        pair_sums = [0] * n_pairs
        round_sum = 0

        for q in range(n_mv):
            s_id = mv_sec_ids[q]
            p_id = mv_pair_ids[q]
            base = BASE_LOGIT + sec_eff[s_id] + gauss(0.0, QUESTION_SD)
            prob_d = logistic(base + gauss(0.0, sd_arm))
            prob_e = logistic(base + gauss(0.0, sd_arm) + gain_step + sec_gain[s_id] + pair_gain[p_id])
            diff = draw_answerable_score_thirds(rng, prob_e) - draw_answerable_score_thirds(rng, prob_d)
            pair_sums[p_id] += diff
            round_sum += diff

        total_diff_thirds += round_sum
        if round_sum != 0:
            count, total = sign_flip_p(pair_sums)
            if rejects_5(count, total):
                rej_5 += 1
                if rejects_holm(count, total):
                    rej_holm += 1

    mean_diff = total_diff_thirds / (REPEATS * n_mv * rounds)
    return {
        "gain_step": gain_step,
        "mean_diff": mean_diff,
        "reject_5": rej_5 / rounds,
        "reject_holm": rej_holm / rounds,
    }


def interpolate_detection(
    step_results: Sequence[dict],
    target: float = TARGET_GAIN,
) -> tuple[float, float, list[float]]:
    """Interpolate reject_5 and reject_holm linearly at target mean gain.

    Uses the last step whose mean_diff is strictly below target and the next step.
    Raises ValueError if no step reaches target or if all steps are already >= target.
    """
    below_indices = [i for i, row in enumerate(step_results) if row["mean_diff"] < target]
    if not below_indices:
        raise ValueError(f"all gain steps already have mean >= {target}; cannot interpolate")
    idx = below_indices[-1]
    if idx >= len(step_results) - 1:
        raise ValueError(f"no gain step reaches target gain {target}")
    lo = step_results[idx]
    hi = step_results[idx + 1]
    span = hi["mean_diff"] - lo["mean_diff"]
    if span == 0.0:
        raise ValueError(f"zero mean difference span between steps {lo['gain_step']} and {hi['gain_step']}")
    frac = (target - lo["mean_diff"]) / span
    det_5 = lo["reject_5"] + frac * (hi["reject_5"] - lo["reject_5"])
    det_holm = lo["reject_holm"] + frac * (hi["reject_holm"] - lo["reject_holm"])
    return det_5, det_holm, [lo["gain_step"], hi["gain_step"]]


def simulate_power_setting(
    structure: dict,
    sd_arm: float,
    sd_section: float,
    sd_pair: float,
    rounds: int,
    seed: int = SEED,
) -> dict:
    """Run all gain steps for one (sd_arm, sd_section, sd_pair) setting."""
    steps = []
    for gain in GAIN_STEPS:
        seed_text = f"{seed}|power|sd_arm={sd_arm}|sd_section={sd_section}|sd_pair={sd_pair}|gain={gain}"
        steps.append(simulate_power_step(structure, sd_arm, sd_section, sd_pair, gain, rounds, seed_text))
    det_5, det_holm, bracket = interpolate_detection(steps, TARGET_GAIN)
    step0 = steps[0]
    return {
        "sd_arm": sd_arm,
        "sd_section": sd_section,
        "sd_pair": sd_pair,
        "steps": steps,
        "false_alarm_5": step0["reject_5"],
        "false_alarm_holm": step0["reject_holm"],
        "detect_5": det_5,
        "detect_holm": det_holm,
        "detect_bracket": bracket,
    }


def draw_small_diff_thirds(
    rng: random.Random,
    sec_effect: float,
    sd_arm: float,
    abstain: bool,
) -> int:
    """Draw question effect, separate arm noises and 3 repeats (no gain) until scores differ."""
    draw_fn = draw_abstain_score_thirds if abstain else draw_answerable_score_thirds
    gauss = rng.gauss
    while True:
        base = BASE_LOGIT + sec_effect + gauss(0.0, QUESTION_SD)
        prob_d = logistic(base + gauss(0.0, sd_arm))
        prob_e = logistic(base + gauss(0.0, sd_arm))
        diff = draw_fn(rng, prob_e) - draw_fn(rng, prob_d)
        if diff != 0:
            return diff


def draw_full_diff_thirds(rng: random.Random, abstain: bool) -> int:
    """Full difference: +-2 (+-6 thirds) if answerable, +-1 (+-3 thirds) if abstain."""
    mag = REPEATS if abstain else 2 * REPEATS
    return mag if rng.random() < 0.5 else -mag


def interval_inside_margin(
    diffs_thirds: Sequence[int],
    groups: Sequence[Sequence[int]],
) -> bool:
    """True iff mean diff is strictly inside (-0.15, +0.15) and both +-0.15 are rejected at 5%.

    Uses exact integers in units of 1/60: one third = 20 units, 0.15 = 9 units.
    """
    n = len(diffs_thirds)
    total_60 = UNITS_PER_THIRD * sum(diffs_thirds)
    bound = MARGIN_UNITS * n
    if not (-bound < total_60 < bound):
        return False
    plus_sums = [
        UNITS_PER_THIRD * sum(diffs_thirds[i] for i in group) - MARGIN_UNITS * len(group)
        for group in groups
    ]
    c_pos, t_pos = sign_flip_p(plus_sums)
    if not rejects_5(c_pos, t_pos):
        return False
    minus_sums = [
        UNITS_PER_THIRD * sum(diffs_thirds[i] for i in group) + MARGIN_UNITS * len(group)
        for group in groups
    ]
    c_neg, t_neg = sign_flip_p(minus_sums)
    return rejects_5(c_neg, t_neg)


def simulate_interval_cell(
    structure: dict,
    kind: str,
    share: float,
    rounds: int,
    seed_text: str,
    sd_arm: float | None = None,
) -> dict:
    """Simulate one cell of the +-0.15 equivalence-interval table on the dated questions."""
    rng = random.Random(seed_text)
    gauss = rng.gauss
    n_dated = structure["n_dated"]
    n_diff = round(share * n_dated)
    groups = structure["groups"]
    is_abs = structure["dated_is_abstain"]
    sec_ids = structure["dated_sec_ids"]
    n_sec = structure["n_dated_sections"]
    q_indices = range(n_dated)

    inside_count = 0
    if kind == "small":
        if sd_arm is None:
            raise ValueError("sd_arm is required for kind='small'")
        for _ in range(rounds):
            sec_eff = [gauss(0.0, SECTION_SD) for _ in range(n_sec)]
            diffs = [0] * n_dated
            for q in rng.sample(q_indices, n_diff):
                diffs[q] = draw_small_diff_thirds(rng, sec_eff[sec_ids[q]], sd_arm, is_abs[q])
            if interval_inside_margin(diffs, groups):
                inside_count += 1
        return {"sd_arm": sd_arm, "share": share, "n_diff": n_diff, "inside_share": inside_count / rounds}

    if kind == "full":
        for _ in range(rounds):
            diffs = [0] * n_dated
            for q in rng.sample(q_indices, n_diff):
                diffs[q] = draw_full_diff_thirds(rng, is_abs[q])
            if interval_inside_margin(diffs, groups):
                inside_count += 1
        return {"share": share, "n_diff": n_diff, "inside_share": inside_count / rounds}

    raise ValueError(f"unknown interval kind: {kind!r}")


def build_summary(settings_results: Sequence[dict], interval_table: dict) -> dict:
    """Compute min/max summary across settings and interval table cells."""
    def _range(field: str) -> dict[str, float]:
        vals = [row[field] for row in settings_results]
        return {"min": min(vals), "max": max(vals)}

    inside_small = []
    for share in SHARES:
        vals = [cell["inside_share"] for cell in interval_table["small"] if cell["share"] == share]
        inside_small.append({"share": share, "min": min(vals), "max": max(vals)})

    inside_full = []
    for share in SHARES:
        val = next(cell["inside_share"] for cell in interval_table["full"] if cell["share"] == share)
        inside_full.append({"share": share, "value": val})

    return {
        "false_alarm_5": _range("false_alarm_5"),
        "false_alarm_holm": _range("false_alarm_holm"),
        "detect_5": _range("detect_5"),
        "detect_holm": _range("detect_holm"),
        "inside_small": inside_small,
        "inside_full": inside_full,
    }


def run_simulation(
    rounds: int = DEFAULT_ROUNDS,
    seed: int = SEED,
    structure: dict | None = None,
    print_progress: bool = True,
) -> dict:
    """Run all 18 power settings and the full interval table."""
    if rounds < 1:
        raise ValueError("rounds must be >= 1")
    if structure is None:
        structure = load_structure()

    settings_results = []
    combos = [(a, s, p) for a in SD_ARMS for s in SD_SECTIONS for p in SD_PAIRS]
    for idx, (sd_arm, sd_section, sd_pair) in enumerate(combos, start=1):
        t0 = time.perf_counter()
        result = simulate_power_setting(structure, sd_arm, sd_section, sd_pair, rounds, seed=seed)
        dt = time.perf_counter() - t0
        settings_results.append(result)
        if print_progress:
            print(
                f"setting {idx}/{len(combos)} sd_arm={sd_arm} sd_section={sd_section} sd_pair={sd_pair} "
                f"fa5={result['false_alarm_5']:.4f} fa_holm={result['false_alarm_holm']:.4f} "
                f"det5={result['detect_5']:.4f} det_holm={result['detect_holm']:.4f} elapsed={dt:.2f}s",
                flush=True,
            )

    small_cells = []
    for sd_arm in INTERVAL_SD_ARMS:
        for share in SHARES:
            seed_text = f"{seed}|interval|small|sd_arm={sd_arm}|share={share}"
            small_cells.append(simulate_interval_cell(structure, "small", share, rounds, seed_text, sd_arm=sd_arm))

    full_cells = []
    for share in SHARES:
        seed_text = f"{seed}|interval|full|share={share}"
        full_cells.append(simulate_interval_cell(structure, "full", share, rounds, seed_text))

    interval_table = {"small": small_cells, "full": full_cells}
    summary = build_summary(settings_results, interval_table)
    constants = {
        "base_logit": BASE_LOGIT,
        "gain_steps": list(GAIN_STEPS),
        "interval_sd_arms": list(INTERVAL_SD_ARMS),
        "margin": MARGIN_SCORE,
        "margin_units": MARGIN_UNITS,
        "n_dated": structure["n_dated"],
        "n_groups": len(structure["groups"]),
        "n_multiversion": structure["n_mv"],
        "n_multiversion_sections": structure["n_mv_sections"],
        "n_version_pairs": structure["n_pairs"],
        "question_sd": QUESTION_SD,
        "repeats": REPEATS,
        "sd_arms": list(SD_ARMS),
        "sd_pairs": list(SD_PAIRS),
        "sd_sections": list(SD_SECTIONS),
        "section_sd": SECTION_SD,
        "shares": list(SHARES),
        "target_gain": TARGET_GAIN,
        "units_per_third": UNITS_PER_THIRD,
        "wrong_prob": WRONG_PROB,
    }
    return {
        "version": SIM_VERSION,
        "seed": seed,
        "rounds": rounds,
        "constants": constants,
        "slots_sha256": structure["slots_sha256"],
        "settings": settings_results,
        "interval_table": interval_table,
        "summary": summary,
    }


def sim_bytes(doc: dict) -> bytes:
    """Canonical JSON serialization: sorted keys, indent 2, LF terminator."""
    return (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _print_summary(summary: dict) -> None:
    print("summary:")
    print(f"  false_alarm_5:    {summary['false_alarm_5']['min']:.4f} - {summary['false_alarm_5']['max']:.4f}")
    print(f"  false_alarm_holm: {summary['false_alarm_holm']['min']:.4f} - {summary['false_alarm_holm']['max']:.4f}")
    print(f"  detect_5:         {summary['detect_5']['min']:.4f} - {summary['detect_5']['max']:.4f}")
    print(f"  detect_holm:      {summary['detect_holm']['min']:.4f} - {summary['detect_holm']['max']:.4f}")
    print("  inside_small:")
    for row in summary["inside_small"]:
        print(f"    {round(row['share'] * 100)}%: {row['min']:.4f} - {row['max']:.4f}")
    print("  inside_full:")
    for row in summary["inside_full"]:
        print(f"    {round(row['share'] * 100)}%: {row['value']:.4f}")


def _valid_iso_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_under_audit_dir(path: Path) -> bool:
    resolved = path.resolve()
    audit = AUDIT_DIR.resolve()
    return resolved == audit or audit in resolved.parents


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write simulation JSON into audit dir")
    parser.add_argument("--date", dest="sim_date", help="YYYY-MM-DD date for audit filename")
    parser.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS, help="rounds per setting and step / cell")
    parser.add_argument("--out", type=Path, default=None, help="output path override (tests only)")
    args = parser.parse_args(argv)

    if args.rounds < 1:
        print("d79 sim: ERROR --rounds must be >= 1")
        return 2

    out_path: Path | None = None
    if args.write:
        if not args.sim_date or not _valid_iso_date(args.sim_date):
            print("d79 sim: ERROR --write requires --date YYYY-MM-DD")
            return 2
        out_path = args.out if args.out is not None else AUDIT_DIR / f"{args.sim_date}_d79_simulation.json"
        if args.rounds != DEFAULT_ROUNDS and _is_under_audit_dir(out_path):
            print(
                f"d79 sim: ERROR refusing to write to {out_path} with --rounds {args.rounds} "
                f"(must be {DEFAULT_ROUNDS})"
            )
            return 2
        if out_path.exists():
            print(f"d79 sim: ERROR {out_path} exists; refusing to overwrite")
            return 1

    t_start = time.perf_counter()
    try:
        doc = run_simulation(rounds=args.rounds, seed=SEED, print_progress=True)
    except (OSError, KeyError, ValueError) as exc:
        print(f"d79 sim: ERROR {exc}")
        return 1
    elapsed = time.perf_counter() - t_start

    _print_summary(doc["summary"])
    print(f"elapsed_s: {elapsed:.2f}")

    if args.write and out_path is not None:
        if out_path.exists():
            print(f"d79 sim: ERROR {out_path} exists; refusing to overwrite")
            return 1
        payload = sim_bytes(doc)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "xb") as stream:
            stream.write(payload)
        digest = hashlib.sha256(payload).hexdigest()
        print(f"wrote: {out_path}")
        print(f"sha256: {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
