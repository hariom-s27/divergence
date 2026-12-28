"""Unit tests for divergence.bench_d79_sim (P11a Part B)."""
from __future__ import annotations

import itertools
import random
from pathlib import Path

import pytest

from divergence import bench_d79_sim as sim


def _brute_sign_flip_p(sums: list[int]) -> tuple[int, int]:
    obs = abs(sum(sums))
    count = 0
    total = 0
    for signs in itertools.product((-1, 1), repeat=len(sums)):
        total += 1
        if abs(sum(s * v for s, v in zip(signs, sums))) >= obs:
            count += 1
    return count, total


def test_sign_flip_p_known_values() -> None:
    assert sim.sign_flip_p([3, 3, 3, 3]) == (2, 16)
    assert sim.sign_flip_p([1] * 10) == (2, 1024)
    assert sim.sign_flip_p([0, 0]) == (4, 4)


def test_sign_flip_p_matches_bruteforce_50_random_lists() -> None:
    rng = random.Random(12345)
    for _ in range(50):
        length = rng.randint(0, 10)
        values = [rng.randint(-12, 12) for _ in range(length)]
        assert sim.sign_flip_p(values) == _brute_sign_flip_p(values)


def test_same_seed_100_rounds_equal() -> None:
    structure = sim.load_structure()
    a = sim.run_simulation(rounds=100, seed=sim.SEED, structure=structure, print_progress=False)
    b = sim.run_simulation(rounds=100, seed=sim.SEED, structure=structure, print_progress=False)
    assert a == b


def test_gain_step_2_clearly_higher_than_0() -> None:
    structure = sim.load_structure()
    r0 = sim.simulate_power_step(structure, 0.7, 0.0, 0.0, 0.0, 100, "test|gain0")
    r2 = sim.simulate_power_step(structure, 0.7, 0.0, 0.0, 2.0, 100, "test|gain2")
    assert r2["mean_diff"] > r0["mean_diff"] + 0.2


def test_interval_inside_margin_cases() -> None:
    # (a) 4 groups with 1 question each, all diffs 0 -> False (2/16 is not <= 5%)
    assert sim.interval_inside_margin([0] * 4, [[i] for i in range(4)]) is False
    # (b) 10 groups with 1 question each, all diffs 0 -> True (2/1024 <= 5%)
    assert sim.interval_inside_margin([0] * 10, [[i] for i in range(10)]) is True
    # (c) 10 groups with 1 question each, every diff +1 third -> False (mean > 0.15)
    assert sim.interval_inside_margin([1] * 10, [[i] for i in range(10)]) is False
    # Real structure with 0 differing questions -> True
    structure = sim.load_structure()
    assert sim.interval_inside_margin([0] * structure["n_dated"], structure["groups"]) is True


def test_full_diff_sizes_answerable_and_abstain() -> None:
    rng = random.Random(999)
    ans = {sim.draw_full_diff_thirds(rng, abstain=False) for _ in range(200)}
    abs_ = {sim.draw_full_diff_thirds(rng, abstain=True) for _ in range(200)}
    assert ans == {-6, 6}
    assert abs_ == {-3, 3}


def test_interpolate_detection_hand_checked_and_unreached() -> None:
    steps = [
        {"gain_step": 0.0, "mean_diff": 0.00, "reject_5": 0.05, "reject_holm": 0.02},
        {"gain_step": 1.0, "mean_diff": 0.26, "reject_5": 0.40, "reject_holm": 0.20},
        {"gain_step": 1.5, "mean_diff": 0.46, "reject_5": 0.80, "reject_holm": 0.60},
    ]
    # (0.36 - 0.26) / (0.46 - 0.26) = 0.5 -> reject_5 = 0.60, reject_holm = 0.40
    det_5, det_holm, bracket = sim.interpolate_detection(steps, target=0.36)
    assert det_5 == pytest.approx(0.60)
    assert det_holm == pytest.approx(0.40)
    assert bracket == [1.0, 1.5]

    too_low = [
        {"gain_step": 0.0, "mean_diff": 0.00, "reject_5": 0.05, "reject_holm": 0.02},
        {"gain_step": 1.0, "mean_diff": 0.35, "reject_5": 0.50, "reject_holm": 0.30},
    ]
    with pytest.raises(ValueError):
        sim.interpolate_detection(too_low, target=0.36)


def test_write_refuses_non_10000_in_audit_and_refuses_overwrite(tmp_path: Path) -> None:
    # Default audit path with non-10000 rounds must be refused
    audit_target = sim.AUDIT_DIR / "2099-01-01_d79_simulation.json"
    assert not audit_target.exists()
    rc = sim.main(["--write", "--date", "2099-01-01", "--rounds", "5"])
    assert rc == 2
    assert not audit_target.exists()

    # Explicit path inside audit dir with non-10000 rounds must also be refused
    explicit_audit = sim.AUDIT_DIR / "test_should_not_exist.json"
    rc = sim.main(["--write", "--date", "2026-12-28", "--rounds", "5", "--out", str(explicit_audit)])
    assert rc == 2
    assert not explicit_audit.exists()

    # Writing outside audit dir with 5 rounds works once, refuses second overwrite
    out_file = tmp_path / "sim.json"
    rc1 = sim.main(["--write", "--date", "2026-12-28", "--rounds", "5", "--out", str(out_file)])
    assert rc1 == 0
    original = out_file.read_bytes()
    assert b"\r\n" not in original
    rc2 = sim.main(["--write", "--date", "2026-12-28", "--rounds", "5", "--out", str(out_file)])
    assert rc2 == 1
    assert out_file.read_bytes() == original


def test_interval_inside_margin_border() -> None:
    groups = [list(range(g * 20, (g + 1) * 20)) for g in range(10)]
    diffs_8 = [1 if i % 20 < 8 else 0 for i in range(200)]
    diffs_9 = [1 if i % 20 < 9 else 0 for i in range(200)]
    assert sim.interval_inside_margin(diffs_8, groups) is True
    assert sim.interval_inside_margin(diffs_9, groups) is False


def test_rejection_borders() -> None:
    assert sim.rejects_5(51, 1024) is True
    assert sim.rejects_5(52, 1024) is False
    assert sim.rejects_holm(17, 1024) is True
    assert sim.rejects_holm(18, 1024) is False


def test_draw_functions_ranges_and_rates() -> None:
    rng = random.Random(20261228)
    # 4000 draws * 3 repeats = 12000 repeats at prob=0.0
    ans_zero = [sim.draw_answerable_score_thirds(rng, 0.0) for _ in range(4000)]
    assert all(-3 <= s <= 0 for s in ans_zero)
    wrong_share = -sum(ans_zero) / (4000 * 3)
    assert 0.73 <= wrong_share <= 0.77

    ans_mid = [sim.draw_answerable_score_thirds(rng, 0.5) for _ in range(500)]
    assert all(-3 <= s <= 3 for s in ans_mid)

    abs_scores = [sim.draw_abstain_score_thirds(rng, 0.5) for _ in range(1000)]
    assert all(-3 <= s <= 0 for s in abs_scores)

    for abstain in (False, True):
        for sd_arm in sim.INTERVAL_SD_ARMS:
            diffs = [sim.draw_small_diff_thirds(rng, 0.2, sd_arm, abstain) for _ in range(200)]
            assert all(d != 0 for d in diffs)
