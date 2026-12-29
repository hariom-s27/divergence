# P11c report: prompt version 2 on arm B

29 December 2026. Written by the planner (Claude); the gate output comes from the owner's PC.

Tags: **REPO** = in a committed file. **LOCAL** = seen on the owner's PC. **INFERENCE** = reasoned, not observed.

## 1. PLAIN SUMMARY

- **WHAT HAPPENED:** Prompt version 2 puts the checks for silence first. The run command got a switch `--prompt`. Arm B ran once on DEV with version 2 (30 questions, 3 repeats).
- **WHAT IT MEANS:** The three limits that were committed before the run all hold. Version 2 is worth keeping. This does not choose the final prompt; D79 wants the average over arms B, D and E.
- **PROBLEMS:** Two questions are still always answered although silence is right, and false silence rose a little. See section 5.
- **DECISION NEEDED:** none.
- **NEXT:** arms B + rules, D and E.

## 2. What was built

| Part | Commit | Content |
|---|---|---|
| A | `3e6507d` | `prompt_v2.json`, its answer sheet (12 rows), the switch `--prompt`, 22 tests, and the limits for the run (REPO) |
| B | `37b9d2a` | result file `dev-b-p2.json` and the result in `divergence/bench/prompts/README.md` (REPO) |

A manifest lists only the prompt it used, and a run cannot change its prompt half way. Ten planted mistakes were made in a copy; the tests caught all ten (LOCAL). Prompt version 1, the scorer, the search and the model call are unchanged.

## 3. The limits, fixed before the run

`divergence/bench/prompts/README.md` was committed in `3e6507d`; the run names this commit in its manifest.

| Limit | Result | Holds |
|---|---|---|
| at most 10 of 27 replies answer although silence was right | 6 of 27 | yes |
| at least 35 of 63 right answers | 40 of 63 | yes |
| ER not below 0.095 | 3/14 = 0.214 | yes |

## 4. Numbers

For tuning, NOT a result. Read by code from `divergence/bench/dev_runs/dev-b3.json` and `dev-b-p2.json` (REPO). Both runs: arm B, `gpt-oss-120b`, same scorer.

| | version 1 (`dev-b3`) | version 2 (`dev-b-p2`) |
|---|---|---|
| ER, 28 dated questions (84 replies) | 2/21 = 0.095 | 3/14 = 0.214 |
| ER in repeat 1, 2, 3 | 0.250 -0.071 0.107 | 0.143 0.286 0.214 |
| Accuracy, 28 dated questions | 46 of 84 | 53 of 84 |
| Right version, 21 questions with an answer | 17/21 = 0.810 | 17/21 = 0.810 |
| Right version, 14 of them with several versions | 11/14 = 0.786 | 16/21 = 0.762 |
| Answered although silence was right | 17 of 27 | 6 of 27 |
| Silent for the right reason | 8 of 27 | 19 of 27 |
| Right answers to questions with an answer | 38 of 63 | 40 of 63 |
| Abstained on a question with an answer | 4 of 63 | 6 of 63 |
| Key phrase not covered | 19 of 63 | 16 of 63 |
| Quote or form check failed twice | 4 of 90 | 3 of 90 |
| Model calls | 102 | 96 |
| Cost in rupees | 9.57 | 9.88 |

The ER difference is 0.119. When only the chance between replies is simulated (20,000 rounds, drawn from the 3 replies of each question), 95% of the differences lie between 0.00 and 0.24. So the ER gain is not certain. The fall in wrong answers instead of silence is large.

## 5. Where it fails / what broke

- **D-011-b** is answered in 3 of 3 replies. The 1961 Act had already ended in that year. The prompt does not say so on purpose: arms D and E get it from the end dates, and B must not get it for free.
- **D-012-a** is answered in 3 of 3 replies (version 1: 2 of 3). The new check "the law started inside the year" does not work here.
- Two silent replies (D-009-a) are quotes that failed the check twice, not a decision to stay silent.
- **False silence** rose from 4 of 63 to 6 of 63. All of these replies say NOT_FOUND.
- **D-002-a and D-002-b** are wrong in all replies, because the search does not show their key phrases. A prompt cannot repair that.
- **D-006-b** still quotes the 1961 Act in 2 of 3 replies, although rule 6 forbids it. **D-013-b** does not cover its key phrase in 3 of 3.
- Version 2 changed several things at once, so it is not known which change helped.
- Version 2 was written after looking at the DEV replies and tested on the same questions. On new questions the gain may be smaller (INFERENCE).

## 6. Spend

This phase: 96 model calls, Rs. 9.88. All phases: 326 calls, Rs. 31.75; of these, 14 calls and Rs. 1.57 of the stopped run `dev-b` are known only from the owner's output (LOCAL).

## 7. Phase gate on `37b9d2a` (LOCAL, all exit codes 0)

| Check | Output |
|---|---|
| `pytest tests` | 1463 passed, 14 skipped |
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
| changes since `06c2494` in frozen files, records, D79, TEST seal, DEV questions | none |

CI on Python 3.10 and 3.14 was green on both commits (#154, #155). CI for this report and the merge come after it.

## 8. SELF-AUDIT

- **Asked and done:** decisions P11c-01 to P11c-13. P11c-01, 03 and 05 (choose later over B, D and E; keep the end of the 1961 Act out of the prompt; fix the limits first) were kept.
- **Frozen items and TEST:** not touched. No TEST question was read, asked for or sent.
- **Key:** set only for the run and removed afterwards; never in a file, a log or the chat.
- **Not checked:** how version 2 behaves in arms D and E, and on questions outside DEV.
- **Errors:** the planner first counted all silent replies as good decisions; two were failed checks (section 5).
