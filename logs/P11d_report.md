# P11d report: arms B + rules, D and E on DEV, choice of the prompt

30 December 2026. Written by the planner (Claude); the gate output comes from the owner's PC.

Tags: **REPO** = in a committed file. **LOCAL** = seen on the owner's PC. **INFERENCE** = reasoned, not observed.

## 1. PLAIN SUMMARY

- **WHAT HAPPENED:** The program learned the arms D and E and the row "B + rules". D and E ran on DEV with both prompt versions (30 questions, 3 repeats each). "B + rules" was computed from the two saved runs of B.
- **WHAT IT MEANS:** The rule of D79 chooses prompt version 2: mean ER 0.214 against 0.139. Arm E finds the right version most often, but it does not have the best ER on DEV.
- **PROBLEMS:** CI was red on two commits because of a badly written test. Most wrong answers now come from quotes that do not cover the needed words. See section 6.
- **DECISION NEEDED:** none. Stopping at version 2 is approved (P11d-16).
- **NEXT:** the other DEV runs of D79 (closed-book, oracle, arm A).

All numbers here are DEV, for tuning, NOT a result.

## 2. What was built

| Part | Commit | Content |
|---|---|---|
| A | `ad502b7` | `bench_arms.py`, the switches `--arm` and `--rules`, amendment 5 of D79, 32 new tests (REPO) |
| B1 | `42015f1` | "B + rules" from `dev-b3` and `dev-b-p2` (REPO) |
| B2 | `04a6f53` | run `dev-d-p2` (REPO) |
| A2 | `fd2326c` | the test that made CI red is repaired; a test for the cost estimate of arm D (REPO) |
| B3 | `c5b16b3` | run `dev-e-p2` (REPO) |
| B4 | `c22c05a` | runs `dev-d-p1` and `dev-e-p1` (REPO) |

Prompt versions, scorer, search, date reader and model call are unchanged. Amendment 5 was committed before any run of D, E or "B + rules". A second implementation by the planner gave the same choice of rule and version for 20,000 random questions, each with the invented and the real law records (checked on the planner's copy).

## 3. Choice of the prompt

D79: ER on the dated DEV questions, averaged over B, D and E; ties go to the earlier version.

| Prompt | B | D | E | Mean |
|---|---|---|---|---|
| 1 | 2/21 = 0.095 | 13/84 = 0.155 | 1/6 = 0.167 | 5/36 = 0.139 |
| **2** | 3/14 = 0.214 | 5/21 = 0.238 | 4/21 = 0.190 | **3/14 = 0.214** |

Version 2 is higher in each arm. The difference of the means is 0.075. When the 28 questions are drawn again at random (20,000 rounds), 95% of the differences lie between -0.01 and 0.16. So version 2 is probably better, but this is not certain.

D79 allows up to 5 versions. We stop at 2 (P11d-16): the number of right answers hardly changed between the versions, and each further version fits the prompt more to these 30 questions. Until the freeze a new version can still be added.

## 4. Numbers

Read by code from `divergence/bench/dev_runs/` (REPO). Model `gpt-oss-120b`, same scorer. 28 dated questions, 84 replies. 21 of them have an answer (63 replies); silence is right for the other 7 and for 2 questions without a date (together 27 replies).

**Prompt version 2**

| | B | B + rules | D | E |
|---|---|---|---|---|
| ER | 0.214 | 0.250 | 0.238 | 0.190 |
| ER in repeat 1, 2, 3 | 0.143 0.286 0.214 | 0.179 0.321 0.250 | 0.286 0.321 0.107 | 0.107 0.286 0.179 |
| Accuracy | 53 of 84 | 56 of 84 | 53 of 84 | 57 of 84 |
| Right version | 0.810 | 0.810 | 0.841 | 0.937 |
| Right version, 14 questions with several versions | 0.762 | 0.762 | 0.833 | 0.929 |
| Right answers | 40 of 63 | 40 of 63 | 39 of 63 | 39 of 63 |
| Wrong answers | 16 of 63 | 16 of 63 | 15 of 63 | 20 of 63 |
| Silent although there is an answer | 7 of 63 | 7 of 63 | 9 of 63 | 4 of 63 |
| Answered although silence was right | 6 of 27 | 3 of 27 | 4 of 27 | 3 of 27 |
| Silent for the right reason | 19 of 27 | 22 of 27 | 19 of 27 | 24 of 27 |
| Replies decided by code | 0 | 21 of 90 | 0 | 24 of 90 |
| Model calls | 96 | the same 96 | 102 | 74 |
| Cost in rupees | 9.88 | 0 | 10.78 | 5.80 |

**Prompt version 1**

| | B | B + rules | D | E |
|---|---|---|---|---|
| ER | 0.095 | 0.179 | 0.155 | 0.167 |
| ER in repeat 1, 2, 3 | 0.250 -0.071 0.107 | 0.321 0.036 0.179 | 0.214 0.214 0.036 | 0.143 0.214 0.143 |
| Accuracy | 46 of 84 | 53 of 84 | 49 of 84 | 58 of 84 |
| Right version | 0.810 | 0.810 | 0.778 | 0.984 |
| Right version, 14 questions with several versions | 0.786 | 0.786 | 0.667 | 0.976 |
| Right answers | 38 of 63 | 38 of 63 | 38 of 63 | 40 of 63 |
| Wrong answers | 19 of 63 | 19 of 63 | 15 of 63 | 23 of 63 |
| Silent although there is an answer | 6 of 63 | 6 of 63 | 10 of 63 | 0 of 63 |
| Answered although silence was right | 17 of 27 | 4 of 27 | 14 of 27 | 3 of 27 |
| Silent for the right reason | 8 of 27 | 21 of 27 | 13 of 27 | 24 of 27 |
| Replies decided by code | 0 | 21 of 90 | 0 | 24 of 90 |
| Model calls | 102 | the same 102 | 95 | 77 |
| Cost in rupees | 9.57 | 0 | 8.91 | 5.36 |

## 5. The arms compared (for tuning, not a result)

Difference of ER with prompt version 2. The range holds 95% of 20,000 random redraws of the 28 questions.

| | Difference | Range |
|---|---|---|
| D minus B | 0.02 | -0.15 to 0.21 |
| E minus D | -0.05 | -0.21 to 0.11 |
| E minus B | -0.02 | -0.21 to 0.18 |
| E minus (B + rules) | -0.06 | -0.24 to 0.13 |

Every range contains 0. **DEV gives no winner.** No arm is changed because of this table.

## 6. Where it fails / what broke

- **Arm E did not win on ER.** It picks the right version, and its silence is the most reliable. But it also answers where B and D stay silent, and those answers are often wrong.
- **Right version, wrong or incomplete quote.** With prompt 2 all 20 wrong answers of E use the right version. In 7 of them only a part of the key phrase is quoted; in 13 the quote stands at another place. 6 of these 13 are D-002-a and D-002-b, the only two DEV questions whose key phrase the search does not show (`2026-12-29_dev_search.json`). For the other 14 the DEV search report finds the key phrase among the passages. It was made for arm B; that the same holds for E is INFERENCE.
- **The planner's first explanation was wrong.** During the phase the planner told the owner that the search is the weak spot of E. The count above shows that the search explains 6 of 20 wrong answers, not most of them.
- **D-002-a and D-013-b** are wrong in all 18 replies (3 arms, 2 prompts, 3 repeats).
- **D-009-a** is the only question on which E still answers although silence is right: 3 of 3 replies with both prompts. The section changed inside the year of the question. E looks only at the first day of the year, finds one version there and does not see the change.
- **D-012-a in arm D, prompt 2,** is silent in 2 of 3 replies, but only because the quote check failed. That is no good decision.
- **CI was red on `42015f1` and `04a6f53`** (#159, #160). A test wanted exactly 4 result files. The planner had read this test and did not see the problem. The runs `dev-d-p2` and `dev-e-p2` were started while CI was red. The program was not affected: only this test failed, and CI is green since `c5b16b3` (#161).
- One planted mistake (cost estimate of arm D without the last days) was not caught by the tests of part A. The test was added in A2.
- The prompt was written after looking at DEV and is tested on the same questions. On new questions the gain may be smaller (INFERENCE).

## 7. Spend

This phase: 348 model calls, Rs. 30.85. All phases: 674 calls, Rs. 62.60.

## 8. Phase gate on `c22c05a` (LOCAL, all exit codes 0)

| Check | Output |
|---|---|
| `pytest tests` | 1497 passed, 14 skipped |
| `flake8` (E9, F63, F7, F82) | 0 |
| `bench_score --selftest-dev` | 23 of 23, 23 of 23, 8 of 8, 9 of 9 |
| `bench_d79_facts --check` | OK (20 facts) |
| `bench_slots --check` | OK |
| `statute_validate --verify` | 34 records, 0 errors, 0 warnings |
| `statute_census --check`, `statute_facts --check` | OK, OK |
| `corpus_hash.py --verify` | no drift |
| `gate0_check.py` | GATE 0 CLEAR |
| `a11y_check.py --all` | exit code 0 |
| replay without a key | facts, missing and attacked equal |
| changes since `049d9ee` in frozen files, records, D79, TEST seal, DEV questions, prompts, scorer | none |

CI on Python 3.10 and 3.14 was green on `c22c05a` (#162). CI for this report and the merge come after it.

## 9. SELF-AUDIT

- **Asked and done:** decisions P11d-01 to P11d-16 and D79-62 to D79-65.
- **Frozen items and TEST:** not touched. No TEST question was read, asked for or sent.
- **Key:** set only for the runs and removed afterwards; never in a file, a log or the chat.
- **Paid runs:** four, each approved by the owner before the start, with the estimate shown.
- **Not checked:** whether the key phrases are among the passages that arm E shows (section 6); anything outside DEV.
