# P10f report

28 Dec 2026

Tags: **REPO** = in a committed file, or in an audit file committed with this report. **LOCAL** = seen only on the owner's machine. **LOCAL, owner report** = stated by the owner; the agent did not check it.

## PLAIN SUMMARY

- **WHAT HAPPENED:** The TEST set of the benchmark is sealed: 100 items with 97 keys (REPO, `TEST-SEAL.json`). Before that, every key was checked by code, and two people answered the yes/no questions separately. All checks of the phase gate pass.
- **WHAT IT MEANS:** The questions, keys and yes/no answers were fixed before any system was run on them. The public hashes let anyone check this once TEST is published.
- **PROBLEMS:** The checks found many incomplete keys, and one repair made keys worse before it was undone. The yes/no round was not blind. An AI tool had some exposure to TEST; see the owner statement.
- **DECISION NEEDED:** none.
- **NEXT MESSAGE:** `Part B committed, CI green. Start Part C.`

## What was built

| File | What it does |
|---|---|
| `divergence/bench_keycheck.py` (new) | Checks every key by code. Real faults block; open endings only warn. |
| `divergence/bench_verdict.py` (new) | Finds the yes/no questions, makes the answer sheets, compares two sets of answers and writes the final verdict file. |
| `divergence/bench_seal.py` (rewritten) | Seals only when all eight locks are OK. Has `--dry-run` and `--check`. |
| `divergence/bench_build.py` | Only fixed tags from the notes reach the item files. |
| `divergence/gate0_check.py` | Skips the private folder `_local`. |
| `divergence/bench/README.md`, `divergence/statutes/README.md` | Describe the new steps, what becomes public and when, and the pypdf versions. |
| `tests/test_bench_*.py` | New tests for all of the above, on invented rows. |

The eight locks are `count`, `rules`, `keys`, `keycheck`, `rebuild`, `test_verdicts`, `dev_verdicts` and `different_secrets` (REPO).

## Decisions

Source: LOCAL, owner report. Numbers are P10f numbers unless marked CI.

**Key check before the seal**
- 01: keys are checked by code.
- 13: the seal has locks.
- 27, 29: keys cut at a line end are completed unless they end naturally.
- 30: damaged rows were restored from the backup and repaired with a window that can only extend.
- 35: real faults block, open endings only warn.
- 38: dry run first.

**Notes and private data**
- 02, 31: only fixed tags reach the item files.
- 20: public label data holds ids, codes and counts.
- 23: the phase gate skips `_local`.
- 37: tools never print how many answers are yes.

**Yes/no answers**
- 04: done with a tool in the repo.
- 05, replaced by 28: the first-word rule became the first-asking-word rule.
- 06: the sheet shows no key, and the round is disclosed as not blind.
- 07: both people answer alone without AI, then settle.
- 08: "depends" means the question must be rewritten.
- 32: the second labeller gets one pack.
- 33, 34: CSV sheets with row codes.

**Seal**
- 11: items, keys and verdicts are sealed.
- 12: each verdict file has a random secret line.
- 14, 36: fixed order of steps, one seal file.
- 15: sealed files never change; mistakes found later are handled by a dated amendment.
- 16: dates are shown by push, pull request and GitHub release, with a merge commit.
- 17: read-only files and backups (the USB drive was replaced by 49).
- 18: TEST becomes public after the results.

**Later scoring, to be fixed in D79**
- 03: a phrase that stands twice counts at the other place if the 40 characters around it are equal.
- 09: yes/no answers must begin with Yes or No.
- 10: the share of yes is reported after the run.

**Records**
- 19: all check rounds are reported, without an error estimate.
- 21: owner statement.
- 22: confidence values 7, 9 and 10 are kept but unused; the DEV notes on D-005 and D-012 were worded with AI help.
- 24: one prompt with three parts.
- 25: merge after gate, seal and green CI.
- 26: planning files are kept outside the repo.
- 39: the pypdf sentence is in `divergence/statutes/README.md`.
- 40: old version numbers in `SECURITY.md` and `divergence/START-HERE.md` are logged only.

**Made after the plan**
- 41: row codes start with "r", key-check codes cover key positions, and `--keycheck-score` needs the id list.
- 42: `--check` accepts `--dev-items`.
- 43, 47: DEV D-002 was reworded twice and is no longer a yes/no question, so DEV has 8 of them instead of 10.
- 44: the key of D-008-a is now the whole definition, because short phrases cannot prove that something is not mentioned.
- 45: T-013 and T-015 stay; their exposure is disclosed, and results are also shown without them.
- 46: the law text stays as printed; when quotes are compared later, all spaces and line breaks are ignored.
- 48: sealed on 28 Dec 2026.
- 49: the second backup is a password-protected 7z file in the owner's Google Drive instead of a USB drive.

**CI**
- CI-01: pypdf is pinned to 7.2.0 (CVE-2026-150312).
- CI-02: rebuilding the law text needs pypdf 6.21.4.

## The seal

Copied from `divergence/bench/TEST-SEAL.json` (REPO, commit `bcd2282`). Items: 100. Keys: 97. Yes/no rule: `first-asking-word-v1`. Seal version: 2.

| Sealed file | SHA-256 |
|---|---|
| TEST items | `115c1f23f9d8a79e92add0c28b47b5164ad1bd292208ece89706508fdfacb02d` |
| TEST nuggets (key phrases) | `24d7a4033d86a002d33f317641168fa6ad7d284e669dcdc686f1c7c534ce8379` |
| TEST verdicts | `06ba857222b31d3356feaafc232a6b4939b49f6034578f4c6b52ca492c55ee34` |
| DEV verdicts | `9c00561da8a13f4cf1eed45408b456de7d173ff92f66c26bf28b4a0bbb4c0041` |
| DEV items | `7e0aca1ab6da9e826acf17f8838d5f22fc9f6d44dba41bebc3dac6f57e01cb85` |

The seal also names the spec: `7ce2c86544fcf2f9370a6e4583b6ef079b268d522d63ed1e25a294268c4348a7`. This is the hash of the spec's canonical JSON, not of the file's bytes.

The agent recomputed the DEV items hash and the spec hash from the public files, and both match (LOCAL). The dry run showed all eight locks OK, and `--check` after sealing said `bench seal: OK (5 file(s) compared)` (LOCAL, owner report).

## Test counts

| When | Result | Tag |
|---|---|---|
| Before P10f | 968 passed, 1 skipped | LOCAL |
| After Part A | 1065 passed, 1 skipped | LOCAL |
| Phase gate, on `bcd2282` plus the new audit files | 1065 passed, 1 skipped | LOCAL |

The skipped test is marked "explicit local evidence run only". CI was green on Python 3.10 and 3.14 for `efbbb5f` (#139), `e03d450` (#140) and `bcd2282` (#141) (LOCAL, owner report).

## Label rounds

Every number in this section is read from the named file in `divergence/bench/audit/` (REPO).

### First labelling of 121 items (100 TEST and 21 DEV)

The other 11 DEV items were used in an earlier practice round (LOCAL, owner report).

| Measure | Result | 95% interval | File |
|---|---|---|---|
| Same answer: is the question answerable? | 95 of 95; alpha 1.0 | 1.0 to 1.0 (bootstrap) | `2026-12-25_label_agreement.json` |
| Same answer: does the key support the answer? | 97 of 105; alpha 0.625 | 0.327 to 0.827 (bootstrap) | `2026-12-25_label_agreement.json` |
| Planted wrong keys found by the second labeller | 12 of 12 | 0.735 to 1.0 (Clopper-Pearson) | `2026-12-25_label_agreement.json` |
| Keys judged wrong when the flagged keys were reviewed | 19 of 121 (15.7%) | 9.7% to 23.4% (Clopper-Pearson) | `2026-12-25_key_error_rate.json` |

"Alpha" is Krippendorff's alpha, which corrects agreement for chance. The bootstrap used 2000 resamples with seed 20261121. The planted rows are left out of the key agreement; the answerability numbers use all rows, because that sheet was the same on planted rows. Of the 19 wrong keys, 18 were incomplete and 1 was wrong. 23 flagged items were reviewed in total.

### Key check rounds after the repairs

| Date | Round | Checked | Wrong | Ids marked wrong | File |
|---|---|---|---|---|---|
| 26 Dec 2026 | recheck 1 | 38 | 6 | D-005-a, D-005-b, D-012-a, T-005-a, T-005-b, T-R02-b | `2026-12-28_label_rounds.json` |
| 27 Dec 2026 | recheck 2 | 7 | 0 | none | `2026-12-28_label_rounds.json` |
| 28 Dec 2026 | check of completed keys | 15 | 4 | D-008-a, T-013-a, T-013-b, T-015-a | `2026-12-28_label_rounds.json` |
| 28 Dec 2026 | check after settling | 7 | 1 | D-002-b | `2026-12-28_label_rounds.json` |
| 28 Dec 2026 | D-002 after rewording (answered by message) | 2 | 0 | none | `2026-12-28_label_rounds.json` |

In recheck 1, 5 of the 29 rewritten items and 1 of the 9 items checked again were wrong. These rounds looked at chosen items, not at a random sample, so no error rate for the final keys is given (P10f-19).

### Yes/no rounds

| Round | Questions | Same answer when working alone | Settled together | Not a yes/no question after all | File |
|---|---|---|---|---|---|
| DEV, first round | 10 | 8 | not used; D-002-a and D-002-b were reworded | not recorded | `2026-12-28_label_rounds.json` |
| DEV, final | 8 | 8 | 0 | 0 | `2026-12-28_verdicts_dev.json` |
| TEST, final | 20 | 20 | 0 | 2 | `2026-12-28_verdicts_test.json` |

The DEV result "8 of 8" must not be quoted alone. The first round settled 8 of 10. On D-002-a both people answered "depends", and on D-002-b their answers differed (LOCAL, owner report). Both questions were then reworded and left the list.

## Owner statement on TEST

Confirmed by the owner on 28 Dec 2026 (LOCAL, owner report), copied word for word:

> The owner wrote the current wording of all 100 TEST questions and marked their key phrases himself, without any AI tool. Three keys were completed together with the second labeller. Scripts written with AI help pointed out, by question number only, which key phrases looked cut off. Two slots were retired before the seal because an AI tool had drafted them. One slot was rewritten because an AI tool had seen one of its questions. The planning assistant, an AI, learned the topic of four more slots, and a cropped screenshot showed it a few letters of a question from T-013 or T-015. Results are also shown without these seven slots.

Two notes on this statement:
- No arm (a system to be compared) has run on DEV or TEST yet, so there are no results. The last sentence says how they will be reported.
- P10f-45 names only T-013 and T-015. The wider promise in the statement, seven slots, is the one that applies.

## Where it fails / what broke

Source: LOCAL, owner report, unless another tag is given.

**Keys**
- Keys were cut at line ends. The first repair window replaced keys instead of extending them, and 14 TEST rows went from 274 to 126 key words. The rows were restored from the backup, checked by fingerprint, and repaired with a window that can only extend a key.
- Three of the five check rounds still found wrong or incomplete keys: 6 of 38, 4 of 15 and 1 of 7. The other two found none: 0 of 7 and 0 of 2 (REPO, `2026-12-28_label_rounds.json`).
- The final wording of D-002 was confirmed by message, not in a sheet.
- Three key warnings remain and do not block: T-023-b key 2 `LINE_CUT`, T-037-a key 2 `SMALL_WORD`, T-045-b key 1 `SMALL_WORD`. The owner left these keys as they are because they end naturally.

**Yes/no questions**
- The first rule for finding them, the first word after the opening, found 0 in TEST. The final rule found 20. Both labellers marked 2 of these 20 as not a yes/no question.
- The labellers had seen the keys in earlier rounds, so the yes/no round was not blind.

**Source text**
- The official PDF text has stray gaps inside words, for example "busi ness" in section 2 of the 1961 Act, version 4. The text stays as printed (P10f-46).

**CI and documents**
- CI was red on `8fd9dcd` (#137) because pip-audit reported CVE-2026-150312 in pypdf 6.21.4. It was fixed in `223e40a`.
- `SECURITY.md` and `divergence/START-HERE.md` still name the old version pypdf 6.16.1 (REPO). This is logged, not fixed here (P10f-40).

**Backup**
- After the seal, an unprotected copy of the backup was in the owner's own Google Drive for a short time. It was deleted, and the folder was set to restricted when checked. The owner shared the folder link only with the planning assistant, which did not open it.

## Next steps

1. Commit this report and the three audit files, and wait for green CI.
2. Merge `feat/p10-bench` with a merge commit, not a squash (P10f-16, P10f-25).
3. Write and commit D79, the scoring rules, including P10f-03, 09 and 10.
4. **No arm may run before D79 is committed.**

## SELF-AUDIT

1. **Steps asked vs done:** B0, B1 and B2 are done. Part C has not started.
2. **Decisions made by the agent:** the spec hash is listed apart from the five file hashes, and two notes stand under the owner statement. The owner approved both.
3. **Implementation:** Part B created only this file. The commands are listed in point 4.
4. **Checks (LOCAL, Python 3.14, API key not set):**

   | Command | Result |
   |---|---|
   | `python -m pytest tests -p no:cacheprovider -q -rs` | 1065 passed, 1 skipped |
   | `python -m flake8 . --extend-exclude=_local --count --select=E9,F63,F7,F82 --show-source --statistics` | `0` |
   | `python -m divergence.bench_slots --spec divergence/bench/SPEC-v1.json --out divergence/bench/slots/SLOTS-v1.csv --check` | `OK`, sha256 `aa2b98eef17931d62e2fe43c244eecbb4ded10fda43b6a357360c02386e7ac0f` |
   | `python -m divergence.statute_validate --verify` | 34 records, 0 errors, 0 warnings |
   | `python corpus_hash.py --verify` in `divergence/` | 17 frozen hashes, 17 files, no drift |
   | `python gate0_check.py` in `divergence/` | 0 blocking problems, 7 known warnings, `GATE 0 CLEAR` |
   | `python run_pipeline.py --record-id CI-replay-check --tax-year "FY 2026-27" --text cases/D1/input.md --node5 --out <Windows temp>/p10f_replay_check.json` in `divergence/`, with `DIVERGENCE_REPLAY=1` | `facts`, `missing` and `attacked` equal the frozen seed 2 records; all replay markers set |

5. **Frozen items:** the corpus hash and the field-level replay pass. No frozen path changed between `223e40a` and `bcd2282`.
6. **Assumed or not checked:** the CI results, the dry run, `--check`, the backups and the owner statement are the owner's reports. The agent did not open the sealed TEST files. Python 3.10 ran only in CI.
7. **Errors and retries:** none in the phase gate. The plan named a wrong module path for `statute_validate`; the command above is the right one.
8. **Safety:** no commit, push, delete, install or network use by the agent. No API key was printed. One file was written outside the repo: the replay output in the Windows temp folder.
9. **Git:** four untracked files, namely this report and the audit files `2026-12-25_key_error_rate.json`, `2026-12-25_label_agreement.json` and `2026-12-28_label_rounds.json`. `git diff --stat` is empty.
10. **Risks for the next steps:** the sealed files must not change, and both verdict files must be kept, because their secret lines cannot be made again. The keys had several repair rounds, so mistakes may remain; they are handled by a dated amendment.
11. **I did not open anything under `divergence/bench/_local/`:** yes (nothing was opened).
12. **Model calls:** 0, cost: 0.
