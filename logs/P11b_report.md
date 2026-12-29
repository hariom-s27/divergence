# P11b report — arm B on DEV, scorer checks, and phase gate

29 December 2026

Tags: **REPO** = in a committed file or prepared here for commit. **LOCAL** = seen only on this machine. **LOCAL, owner report** = stated by the owner, not independently verified. **INFERENCE** = reasoned, not directly observed.

## 1. PLAIN SUMMARY

- **WHAT HAPPENED:** Finished P11b Part G on branch `feat/p11b-arm-b` (HEAD `b33f807`) with 0 model calls. Added 13 missing unit tests (12 in `tests/test_bench_score.py`, 1 in `tests/test_llm_call_text.py`), caught 6 of 6 planted changes in a retained temporary copy, updated `divergence/bench/README.md`, passed all G4 phase-gate checks, and wrote this report.
- **WHAT IT MEANS:** Arm B now runs end to end on DEV with deterministic checking, scoring, and public count-only logs, and every tested blind spot from earlier parts is covered by unit tests.
- **PROBLEMS:** DEV results are weak and noisy: `dev-b3` repeats span `0.32` in ER, arm B answers when silence is right in `17 of 27` replies, search misses `3 of 29` key phrases (`D-002-a`, `D-002-b`), and nothing is frozen yet. See section 5.
- **DECISION NEEDED:** None for Part G; planner reviews before the owner commits `logs/P11b_report.md` and the three add-only files.
- **NEXT MESSAGE:** After review, run the five separate `git add` / `git commit` lines from the hand-off (subject `P11b G: missing tests, report, phase gate`).

## 2. What was built

| Part | Commit | What it added |
|---|---|---|
| A | `d7e0126` | Version-aligned passages, BM25 place search, question reader, and DEV search report (`REPO`). |
| B | `66e57b7` | Deterministic reply parser, checker, scorer, 64-row answer sheet, and unit tests (`REPO`). |
| B2 | `b8826c1` | Post-review fixes for reply parsing, numbers, and long key phrases (`REPO`). |
| C | `f425070` | `call_text` provider wrapper, Arm B prompt/run/score CLI, and D79 amendment 1 (`REPO`). |
| D | `fa045dd` | Pilot of arm B (`pilot-b.json`: 5 DEV questions, 1 repeat, 6 calls) (`REPO`). |
| C2 | `c863c8b` | Escaped double-quote repair (`D79-56`), stronger tests, and D79 amendment 2 (`REPO`). |
| C3 | `58ee600` | Blocked-reply handling (`P11b-67`), filter/version notes, and D79 amendment 3 (`REPO`). |
| E | `e5017e8` | Full DEV run `dev-b2.json` of arm B (prompt 1, 30 questions x 3, Rs. 10.25) (`REPO`). |
| C4 | `f93e7d8` | Fairer quote check and coverage fixes (`D79-59` to `D79-61`), D79 amendment 4 (`REPO`). |
| F | `b33f807` | Full DEV run `dev-b3.json` with amendment 4 rules (prompt 1, 30 questions x 3, Rs. 9.57) (`REPO`). |
| G | pending | This commit: 13 missing tests, planted-change check, README update, phase gate, and this report (`LOCAL`). |

## 3. Rules changed after D79

- `DECISION-D79-AMENDMENT-2026-12-29.md` (`D79-45` to `D79-55`): switched model to Azure `gpt-oss-120b` (medium effort, 8192 max tokens), kept Arm C dropped, updated privacy note, and fixed passage/search/number/touching rules (`REPO`).
- `DECISION-D79-AMENDMENT-2026-12-29-2.md` (`D79-56`): stripped backslashes directly before double quotes in quotes; recorded missing reasoning-token counts as empty instead of 0 (`REPO`).
- `DECISION-D79-AMENDMENT-2026-12-29-3.md` (`D79-57`, `D79-58`, `P11b-67`): set filter `divergence-quotes` (Protected Material Text report-only), pinned `NoAutoUpgrade`, and handled 400 blocked-reply bodies without partial text (`REPO`).
- `DECISION-D79-AMENDMENT-2026-12-29-4.md` (`D79-59` to `D79-61`): allowed exact quotes from other shown pieces of the same version, allowed one listed small word missing at phrase edges (length >= 4), and read escaped `\n`/`\r\n` as spaces (`REPO`).

Open disclosure: `D79-56`, `D79-59`, `D79-60`, and `D79-61` were made after seeing DEV replies, and the effect of `D79-59` to `D79-61` on the score was not computed before they were decided (`REPO`).

## 4. DEV runs of arm B

For tuning, NOT a result.

Source: computed by `<Windows temp>\p11b_part_g_verify\compute_stats.py` from `divergence/bench/dev_runs/{pilot-b,dev-b2,dev-b3}.json` and `divergence/bench/items/DEV.jsonl` (`item_id`, `dated`, `should_abstain`, `abstain_category`) (`REPO`). All runs: arm B, prompt v1, `gpt-oss-120b`, passage size 250, `k=5`. Tuning set: 30 questions (28 dated: 21 answerable, 7 should-abstain; 2 undated should-abstain: `D-016-single`, `D-017-single`). ER and accuracy use the 28 dated questions (`n=84` replies); should-abstain counts use all 9 should-abstain questions (`n=27` replies).

| Metric | `dev-b2` | `dev-b3` |
|---|---|---|
| ER (28 dated, `n=84`) | `-1/84 = -0.012` | `2/21 = 0.095` |
| ER in repeat 1, 2, 3 (`n=28` each) | `0.000`, `0.036`, `-0.071` | `0.250`, `-0.071`, `0.107` |
| Accuracy (28 dated, `n=84`) | `38 of 84` | `46 of 84` |
| Right version (21 answerable, `n=63`) | `16/21` (`48 of 63`) | `17/21` (`51 of 63`) |
| Right version (14 multi-version, `n=42`) | `5/7` (`30 of 42`) | `11/14` (`33 of 42`) |
| Answered although silence was right (9 items, `n=27`) | `15 of 27` | `17 of 27` |
| Silent for the right reason (9 items, `n=27`) | `8 of 27` | `8 of 27` |
| Key phrase not covered (21 answerable, `n=63`) | `22 of 63` | `19 of 63` |
| Quote check failed (all 30, `n=90`) | `10` | `4` |
| Model calls | `108` | `102` |
| Cost (INR, exact in JSON) | `10.25` (`10.2536`) | `9.57` (`9.5655`) |

Pilot (`pilot-b.json`): `5` questions, `1` repeat, `6` calls, `Rs. 0.48` (`USD 0.005134`), technique check only (`REPO`).

## 5. Where it fails / what broke

- `dev-b2` and `dev-b3` differ in the rules AND by chance (`INFERENCE`). The repeats of `dev-b3` alone lie `0.32` apart (`0.250` to `-0.071`). The difference of `0.107` proves nothing.
- It answers when it should be silent: `17 of 27` in `dev-b3`; `3 of 3` for `D-011-b`, `D-015-b`, `D-016-single`, and `D-017-single` (`REPO`). This is the biggest weakness.
- The search does not show `3 of the 29` key phrases (`D-002-a` and `D-002-b`, `audit/2026-12-29_dev_search.json`). These two are wrong in `6 of 6` replies (`REPO`). A prompt cannot repair this (`INFERENCE`).
- `D-006-b` cites the 1961 Act (`act:1961:194S:v2`) instead of the 2025 Act in `3 of 3` replies (`REPO`).
- `D-013-b` does not cover its key phrase in `3 of 3` replies, despite citing the right version (`act:2025:509:v1`) (`REPO`).
- The first full run (`dev-b`) stopped after `14` calls because a filter of the service withheld a reply (amendment 3). Its replies are not used (`REPO` rule; `LOCAL, owner report` call count).
- `30` DEV questions are few, and the rules were repaired on the same questions. DEV numbers are never quoted as results.
- What does not exist yet: every other arm, the side rows, and the owner's blind marking. Nothing is frozen.

## 6. Spend

Total: **230 calls, Rs. 21.87** (`pilot-b` `0.48` + `dev-b` `1.57` + `dev-b2` `10.2536` + `dev-b3` `9.5655` = `21.8691`).

| Run | Calls | Cost (INR) | Source |
|---|---|---|---|
| `pilot-b` | 6 | 0.48 | `REPO` (`dev_runs/pilot-b.json`) |
| `dev-b` (stopped, unused) | 14 | 1.57 | `LOCAL, owner report` (no public file) |
| `dev-b2` | 108 | 10.25 (`10.2536`) | `REPO` (`dev_runs/dev-b2.json`) |
| `dev-b3` | 102 | 9.57 (`9.5655`) | `REPO` (`dev_runs/dev-b3.json`) |
| Part G | 0 | 0 | `LOCAL` |

## 7. Phase gate (G0 and G4, real output, `LOCAL`)

Temporary folder kept intact (nothing deleted): `<Windows temp>\p11b_part_g_verify` (contains `repo_copy`, `p11b_replay_check.json`, `compute_stats.py`, `run_mutations.py`, and `run_gate_checks.py`).

| Command | Real output (summary) | Exit | Time |
|---|---|---|---|
| G0 `python -m pytest tests -p no:cacheprovider -q` | `1428 passed, 14 skipped in 119.12s (0:01:59)` | 0 | 2m4s |
| G4 `python -m pytest tests -p no:cacheprovider -q` | `1441 passed, 14 skipped in 91.28s (0:01:31)` (+13, 0 new skips) | 0 | 1m36s |
| `python -m flake8 . --extend-exclude=_local,_local_text --count --select=E9,F63,F7,F82 --show-source --statistics` | `0` | 0 | 4.37s |
| `python -m divergence.bench_score --selftest-dev` | `23 of 23`, `23 of 23`, `8 of 8`, `9 of 9` | 0 | 5.47s |
| `python -m divergence.bench_d79_facts --check` | `d79 facts: OK (20 facts)` | 0 | 0.39s |
| `python -m divergence.bench_slots --spec divergence/bench/SPEC-v1.json --out divergence/bench/slots/SLOTS-v1.csv --check` | `bench slots: OK SLOTS-v1.csv sha256 aa2b98eef17931d62e2fe43c244eecbb4ded10fda43b6a357360c02386e7ac0f` | 0 | 0.63s |
| `python -m divergence.statute_validate` | `statute_validate: 34 records, 0 errors, 0 warnings` | 0 | 3.16s |
| `python -m divergence.statute_validate --verify` | `statute_validate: 34 records, 0 errors, 0 warnings` | 0 | 3.15s |
| `python -m divergence.statute_census --check` | `golden sweep: OK sweep.json e503aece... D80_TIMELINE.md 9695d8ec...` | 0 | 1.04s |
| `python -m divergence.statute_facts --check divergence/statutes/census/d80_facts.json` | `statute facts: OK` | 0 | 0.22s |
| `python corpus_hash.py --verify` (in `divergence/`) | `17 frozen hash(es), 17 current file(s)`; `[OK] ... No drift.` | 0 | 0.29s |
| `python gate0_check.py` (in `divergence/`) | `0 problem(s) that block Gate 0`, `8 warning(s)`, `GATE 0 CLEAR on everything this script can see.` | 0 | 3.97s |
| `python a11y_check.py --all` (in `divergence/`) | `0 problem(s) across 5 file(s)` | 0 | 0.30s |
| CI replay (`DIVERGENCE_REPLAY=1`, keys unset, `--out` in temp dir) + compare | `schema.json: VALID`; `5 model call(s), 29559 in / 3042 out tokens on replay`; `facts`, `missing`, `attacked` match field by field, D72 `replayed` true throughout | 0 | 0.86s + 0.02s |
| `git diff --stat 0e80731 -- divergence/corpus divergence/replay_cache divergence/runs divergence/DECISION-D79.md divergence/bench/TEST-SEAL.json divergence/bench/items` | empty output | 0 | 0.09s |

`gate0_check.py` is re-run once more after this report is saved (result reported in chat).

## 8. Planted changes (G2, `LOCAL`)

Copy of `855` `git ls-files` entries (no `_local`, no `_local_text`) in `<Windows temp>\p11b_part_g_verify\repo_copy`. Unchanged run of the two test files: `279 passed, 1 skipped in 4.55s` (exit 0). Each pattern stood exactly once in its file. **6 of 6 caught:**

| # | File | Change | Result | Caught by |
|---|---|---|---|---|
| 1 | `bench_score.py` | `if last_clean in EDGE_WORDS:` -> `if True:` | CAUGHT | `test_c4_j2_non_edge_words_missing_at_end_not_covered[not..any]` (8 cases) |
| 2 | `bench_score.py` | `if o_rid == rec_id:` -> `if True:` | CAUGHT | `test_p11b_g_other_version_never_makes_text_count_as_shown` |
| 3 | `bench_score.py` | `and scale > groups[-1][1]` -> `and scale >= groups[-1][1]` | CAUGHT | `test_p11b_g_read_values_extra_amounts[five lakh lakh rupees-exp_money0]` |
| 4 | `bench_score.py` | `if val >= prev_rank:` -> `if val > prev_rank:` | CAUGHT | `test_p11b_g_read_values_extra_amounts[one lakh and 1,00,000 rupees-exp_money1]` |
| 5 | `bench_score.py` | remove `and full_text[end_abs + 1].isdigit()` | CAUGHT | `test_p11b_g_read_values_extra_amounts[Rs 1 lakh and 500- only-exp_money2]` |
| 6 | `llm_call.py` | `if status != 400:` -> `if False:` | CAUGHT | `test_content_filter_403_raises_llm_error_and_does_not_cache` |

A seventh planted change, the first of two locks against overwriting a result file, is still not caught by a test because the second lock stops it (`REPO`/planner note).

## 9. SELF-AUDIT

1. **Steps asked vs done:** Completed G0, G1 (13 new invented tests), G2 (6/6 planted changes in retained temp copy), G3 (`divergence/bench/README.md`, add-only, LF), G4 (all checks against `0e80731` for frozen diff), and G5 (this report). Stopped without committing.
2. **Decisions you made or changed, and why:** Followed all three owner approval points: compared frozen paths directly to `0e80731`, deleted nothing and kept all temp scripts/outputs in `<Windows temp>\p11b_part_g_verify`, and preserved LF line endings on all three existing files with 0 deletions.
3. **Implementation:** Added tests to `tests/test_bench_score.py` (+39 lines) and `tests/test_llm_call_text.py` (+19 lines); added 3 rows + `## Arm B on DEV (P11b)` to `divergence/bench/README.md` (+23 lines); created `logs/P11b_report.md`. Five program file hashes unchanged (verified in G0 and at end, reported in chat).
4. **Checks:** All G0, G2, and G4 commands passed with exit 0; exact outputs, exit codes, and run times appear in sections 7 and 8. All run stats matched the planner's numbers.
5. **Frozen items:** `corpus_hash.py --verify` passed (17/17); replay matched `facts`, `missing`, and `attacked` field by field; `bench_slots --check` passed; `git diff --stat 0e80731` on frozen paths and `TEST-SEAL.json`/`items` was empty; `_local` and `_local_text` never opened.
6. **Assumed or not checked:** `pip-audit` and CI Python 3.10/3.14 were not run here; `dev-b` cost/calls rely on `LOCAL, owner report`; CI for this commit and the merge come after this report.
7. **Errors and retries:** Two commands were typed wrongly at first and repeated with success (gate0_check.py from the wrong folder; quotes inside a python -c line). Harmless PowerShell OneDrive profile `Access is denied` appeared at shell startup; all final runs exited 0.
8. **Safety:** No commit, push, branch change, delete, network call, install, or live model call. No key read, printed, or set. No law text, question text, reply text, or verdict written in chat, tests, or this report.
9. **git status + git diff --stat:** Omitted here; included verbatim in the chat hand-off.
10. **Risks for the next steps:** CI for this commit and the merge come after this report. Arm B still over-answers abstain items (`17/27`), search misses `D-002-a`/`D-002-b`, and no other arm, side row, blind owner marking, or freeze exists yet.
