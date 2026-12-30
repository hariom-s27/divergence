# P11e report: closed-book, oracle and arm A on DEV

31 December 2026. Written by the planner (Claude); the gate output comes from the owner's PC.

Tags: **REPO** = in a committed file. **LOCAL** = seen on the owner's PC. **INFERENCE** = reasoned, not observed.

## 1. PLAIN SUMMARY

- **WHAT HAPPENED:** The program learned the last three rows of D79: closed-book (no law text), oracle (only the right record) and arm A (only the 2025 Act). All three ran on DEV with 3 repeats.
- **WHAT IT MEANS:** Even with only the right record, the model gives a wrong or incomplete quote in 17 of 63 replies. So much of what is still wrong is reading and quoting, not finding the version. A tool that knows only the new Act stays silent on old-law questions. Without law text the model often answers on the 1961 Act and is mostly silent on the 2025 Act.
- **PROBLEMS:** Two of our written expectations were wrong. The oracle's distance to E lies just inside the limit we had fixed. See sections 5 and 6.
- **DECISION NEEDED:** none. These rows change nothing (amendment 6, section 5).
- **NEXT:** the side rows of D79 section 9 and the owner's blind marking.

All numbers here are DEV, for tuning, NOT a result.

## 2. What was built

| Part | Commit | Content |
|---|---|---|
| A | `8d91028` | the three rows, `bench_oracle.py`, `prompt_v2_closed.json`, a closed-book mode in the scorer, the commands `coverage` and `rescore-check`, amendment 6 of D79, tests (REPO) |
| B0 | `ee4e1f3` | count of the key phrases that each arm is shown, no model (REPO) |
| B1 | `da77dd8` | run `dev-oracle-p2` (REPO) |
| B2 | `5035312` | run `dev-a-p2` (REPO) |
| B3 | `dae6c5e` | pilot `pilot-closed`, 5 questions, 1 repeat (REPO) |
| B4 | `1016c52` | run `dev-closed-p2` (REPO) |

Amendment 6 was committed before any run of these rows. The scorer has a new mode for closed-book. `rescore-check` shows that the results of the other arms did not move (section 8). Only one function reads the gold record, and only the oracle calls it. Ten planted mistakes were tried and all ten were caught (LOCAL).

## 3. Numbers

Read by code from `divergence/bench/dev_runs/` (REPO). Model `gpt-oss-120b`, prompt version 2, 3 repeats. ER: right = +1, wrong = -1, silent = 0.

### 3a. Oracle and arm A beside B, D and E

| | B | D | E | Oracle | A |
|---|---|---|---|---|---|
| ER, 21 answerable questions | 0.381 | 0.381 | 0.302 | **0.444** | 0.222 |
| the same in repeat 1, 2, 3 | 0.286 0.476 0.381 | 0.429 0.429 0.286 | 0.190 0.429 0.286 | 0.429 0.429 0.476 | 0.238 0.190 0.238 |
| ER, 14 of them on the 1961 Act | 0.310 | 0.333 | 0.119 | 0.310 | 0.000 |
| ER, 7 of them on the 2025 Act | 0.524 | 0.476 | 0.667 | 0.714 | 0.667 |
| ER, 28 dated questions (headline) | 0.214 | 0.238 | 0.190 | not run | 0.167 |
| Right, wrong, silent (of 63) | 40, 16, 7 | 39, 15, 9 | 39, 20, 4 | 45, 17, 1 | 17, 3, 43 |
| Answered although silence was right (of 27) | 6 | 4 | 3 | not run | 0 |

Version accuracy is not reported for the oracle, because it is 100% by construction.

Arm A on the 14 answerable 1961 questions: 0 answers in 42 replies. It wrote NOT_FOUND 26 times and NOT_IN_FORCE 16 times.

### 3b. Closed-book: two numbers, never merged into one ER

| | Closed-book |
|---|---|
| Value score, 6 questions, 18 replies | **-1/6 = -0.167** (5 right, 8 wrong, 5 silent) |
| Silence score, 7 dated questions, 21 replies | **-2/7 = -0.286** (6 answered, 15 silent) |
| Silent for the right reason, 9 questions | 16 of 27 |
| Other 15 answerable questions, not scored | 33 answered, 12 silent |

The pilot (5 questions, 1 repeat): right form in every reply, value score 0 (2 questions), silence score 0 (1 question).

Silent replies on the answerable questions: 3 of 42 on the 1961 Act, 14 of 21 on the 2025 Act.

### 3c. Key phrases shown (no model, `2026-12-30_p11e_coverage.json`)

| | B | D | E | Oracle | A |
|---|---|---|---|---|---|
| Key phrases shown (of 29) | 26 | 26 | 26 | 26 | 11 |

B, D, E and the oracle miss the same three, all in D-002-a and D-002-b.

### 3d. Per question

r = right, w = wrong, s = silent, a = answered but not scored. One letter per repeat.

| Question | Act | B | E | Oracle | A | Closed-book |
|---|---|---|---|---|---|---|
| D-002-a | 1961 | www | www | www | sss | aas |
| D-002-b | 1961 | www | www | www | sss | saa |
| D-003-a | 1961 | wss | www | www | sss | aaa |
| D-003-b | 1961 | swr | wss | rrs | sss | www |
| D-004-a | 1961 | srr | wrw | wwr | sss | saa |
| D-004-b | 1961 | rsw | wrw | rrw | sss | aaa |
| D-005-a | 1961 | rrw | rrr | rrr | sss | aaa |
| D-005-b | 1961 | srr | rrr | rrr | sss | aaa |
| D-006-a | 1961 | rrr | rrr | rrr | sss | rrr |
| D-006-b | 2025 | wrw | rrr | rrr | rrr | rrs |
| D-007-a | 1961 | rrr | rrr | rrr | sss | aaa |
| D-007-b | 2025 | rrr | rrr | rrr | rrr | asa |
| D-008-a | 1961 | rrr | wrr | rrr | sss | aaa |
| D-008-b | 2025 | rrr | rsr | rrr | rsr | sas |
| D-009-b | 1961 | rrr | srr | rwr | sss | aaa |
| D-010-b | 2025 | rrr | rrr | rrr | rrr | sss |
| D-011-a | 1961 | rrr | rrr | rrr | sss | aaa |
| D-012-b | 1961 | wsr | rww | wrr | sss | www |
| D-013-b | 2025 | www | www | www | www | sss |
| D-014-b | 2025 | rrr | rrr | rrr | rrr | sss |
| D-015-a | 2025 | rrr | rrr | rrr | rrr | wws |

## 4. What was expected and what came

Written into amendment 6, section 7, before any run.

| Row | Expectation | Result | Held? |
|---|---|---|---|
| Oracle | ER on the 21 between 0.302 and 0.6 | 0.444 | yes |
| Oracle | within 0.15 of E | 0.143 above E | yes, narrowly |
| A | ER on the 28 at most 0.25 | 0.167 | yes |
| A | answers at least 1 of 5 replies to answerable 1961 questions | 0 of 42 | **no** |
| A | ER on the 7 answerable 2025 questions close to B's 0.524 | 0.667 (no limit for "close" was written) | open |
| Closed-book | right on at most half of the value questions | 5 of 18 replies; 1 of 6 questions right in all repeats | yes |
| Closed-book | answers the question about the 1961 Act after its end (D-011-b) | silent 3 of 3 | **no** |
| Closed-book | NO_DATE and BEYOND_CORPUS about as often right as B | 6 of 6 and 3 of 3, the same as B | yes |

## 5. How to read the rows (for tuning, not a result)

- **Oracle against E.** The reading was fixed before the run: within 0.15 of E means that the weak spot is reading and quoting inside the right section. The difference is 0.143, so this reading applies. It is close to the limit: one reply that turns from wrong to right would cross it. When the 21 questions are drawn again at random (20,000 rounds), 95% of the differences lie between 0.02 and 0.29 (added after seeing the result). So the other sections may also cost E points.
- **A second sign that does not depend on the limit.** E is shown the key phrase in 14 of its 20 wrong replies, the oracle in 11 of its 17. The other 6 are D-002-a and D-002-b in both arms. This closes the point that the P11d report left as INFERENCE.
- **Oracle against B.** The difference is 0.06 (range -0.14 to 0.27). DEV cannot tell them apart.
- **Arm A** is as good as E on the 2025 Act (0.667) and never answers on the 1961 Act. With this prompt a new-law-only tool is not confidently wrong on old law; it is silent. It still cannot help with two thirds of the answerable questions.
- **Closed-book** answers on the 1961 Act and is mostly silent on the 2025 Act. This fits a model whose texts mostly end before the 2025 Act (INFERENCE). Answering is not the same as being right: most of these answers are not scored.

## 6. Where it fails / what broke

- **The closed-book value score measures "states the number", not only "knows the law".** All 8 wrong replies have the reason NO_VALUE: no number was stated. None stated a wrong number. In 4 of the 8 (yes/no questions) the Yes or No was right. If these 4 counted as right, the score would be 5/18 = 0.278 instead of -0.167. This was computed after seeing the result. The rule stays as it was fixed before the run.
- **D-011-b in closed-book is silent for the wrong reason.** All three replies say BEYOND_CORPUS; right would be that the 1961 Act was no longer in force. This does not show that the model knows the Act ended.
- **D-009-a and D-012-a** are answered by closed-book in all replies although silence is right.
- **D-002-a and D-002-b:** the key phrase is not among the 5 places shown, not even for the oracle. Without these two the oracle has 0.596 and E 0.439.
- **D-013-b and D-003-a:** the oracle is shown the key phrase and is still wrong 3 of 3. D-013-b is wrong in every reply of B, D, E, oracle and A with prompt 2. Whether the model or a too strict key phrase is the cause is not checked.
- **The oracle row mixes two effects:** it removes wrong versions and also all other sections. It cannot separate them.
- **Small numbers.** Closed-book has 6 value questions, arm A has 7 answerable 2025 questions.
- **Two failed starts of the oracle run (LOCAL).** The key had been set from the clipboard while it held a command line, so the service refused it (401) twice. The key is now typed into a hidden prompt and its length is checked before a run.
- **The planner's cost guess was wrong.** It said Rs. 17 to 21 for this phase; the real cost was Rs. 14.25.

## 7. Spend

| Run | Model calls | Cost in rupees |
|---|---|---|
| `dev-oracle-p2` | 68 | 5.25 |
| `dev-a-p2` | 93 | 5.91 |
| `pilot-closed` | 5 | 0.13 |
| `dev-closed-p2` | 90 | 2.95 |
| **This phase** | **256** | **14.25** |

The total is computed from the unrounded costs. Five network retries are not counted as calls. The refused starts are not in the files. All phases: 930 calls, Rs. 76.85.

## 8. Phase gate on `1016c52` (LOCAL, all exit codes 0)

| Check | Output |
|---|---|
| `pytest tests` | 1516 passed, 14 skipped |
| `flake8` (E9, F63, F7, F82) | 0 |
| `bench_run rescore-check` | 14 files: 12 EQUAL, 2 OLD_SCORER (`pilot-b`, `dev-b2`, kept with their old rules) |
| `bench_score --selftest-dev` | 23 of 23, 23 of 23, 8 of 8, 9 of 9 |
| `bench_d79_facts --check` | OK (20 facts) |
| `bench_slots --check` | OK |
| `statute_validate --verify` | 34 records, 0 errors, 0 warnings |
| `statute_census --check`, `statute_facts --check` | OK, OK |
| `corpus_hash.py --verify` | no drift |
| `gate0_check.py` | GATE 0 CLEAR |
| `a11y_check.py --all` | 0 problems |
| replay without a key | facts, missing and attacked equal |
| old files changed since `d36f793` | `bench_arms.py`, `bench_run.py`, `bench_score.py` and two test files; no frozen file, record, D79 text, TEST seal, DEV question or older prompt |

CI on Python 3.10 and 3.14 was green on `1016c52` (#170). CI for this report and the merge come after it.

## 9. SELF-AUDIT

- **Asked and done:** decisions P11e-01 to P11e-23 and amendment 6.
- **Frozen items and TEST:** not touched. No TEST question was read, asked for or sent.
- **Key:** set only for the runs and removed afterwards; never in a file, a log or the chat.
- **Paid runs:** four, each approved by the owner before the start, with the estimate shown.
- **Added after seeing the results, and marked so:** the 0.278 in section 6, the random redraws in section 5.
- **Not checked:** why D-003-a and D-013-b stay wrong; whether the unscored closed-book answers are right; anything outside DEV.
