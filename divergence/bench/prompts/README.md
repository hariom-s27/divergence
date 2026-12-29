# Prompt versions of the benchmark

One shared prompt for every arm. D79 (section 2) allows at most 5 versions. The final version is chosen by ER, averaged over arms B, D and E on the dated DEV tuning questions with 3 repeats; ties go to the earlier version. All versions and their scores are logged. A version file is never changed after its first run.

| Version | Date | What changed | DEV runs |
|---|---|---|---|
| 1 | 29 December 2026 | first version | `dev-b2` (rules before amendment 4), `dev-b3`, `dev-d-p1`, `dev-e-p1` |
| 2 | 29 December 2026 | the checks for silence come first and in a fixed order; a new check for a year in which the law started or changed; quote only from the Act that is named; how to pick the version; quote the whole rule with its conditions | `dev-b-p2`, `dev-d-p2`, `dev-e-p2` |

## Why version 2

It was written after looking at DEV replies of version 1. In `dev-b3`, 17 of 27 replies answered although silence was right. TEST was not used. The prompt does not say when the 1961 Act ended: arms D and E get this from the end dates they are shown, and B must not get it for free.

## Rule for version 2, fixed before its first run

Arms D and E do not exist yet, so the run on B alone does not choose the final prompt. It only shows whether version 2 is worth keeping. It is, if all three hold in `dev-b-p2` (arm B, 30 questions, 3 repeats):

1. at most 10 of 27 replies answer although silence was right (`dev-b3`: 17);
2. at least 35 of 63 replies to answerable questions are right (`dev-b3`: 38);
3. ER is not below 0.095 (`dev-b3`: 0.095).

The three numbers are a judgement. The result is written down here whatever it is.

## Result of version 2 on arm B (29 December 2026)

For tuning, not a result. File: `divergence/bench/dev_runs/dev-b-p2.json`. The limits above were committed before the run (commit `3e6507d`).

| | `dev-b3` (version 1) | `dev-b-p2` (version 2) | Limit | Holds |
|---|---|---|---|---|
| answered although silence was right | 17 of 27 | 6 of 27 | at most 10 | yes |
| right answers to answerable questions | 38 of 63 | 40 of 63 | at least 35 | yes |
| ER, 28 dated questions | 2/21 = 0.095 | 3/14 = 0.214 | not below 0.095 | yes |

Version 2 is worth keeping. The final choice still needs arms B, D and E.

What to keep in mind:

- Two of the silent replies (D-009-a) are quotes that failed the check twice, not a decision to stay silent. Silent for the right reason: 19 of 27 (version 1: 8 of 27).
- D-011-b and D-012-a are answered in 3 of 3 replies although silence was right. For D-012-a the new check about a law that started inside the year did not help.
- Abstained on a question that has an answer: 6 of 63 (version 1: 4 of 63).
- The ER difference of 0.119 is uncertain. When only the chance between replies is simulated, 95% of the differences lie between 0.00 and 0.24. Version 2 was also written after looking at these same questions.

## Choice between version 1 and version 2 (30 December 2026)

For tuning, not a result. ER on the 28 dated DEV questions, 3 repeats, averaged over B, D and E as D79 says:

| Version | B | D | E | Mean |
|---|---|---|---|---|
| 1 | 2/21 = 0.095 | 13/84 = 0.155 | 1/6 = 0.167 | 5/36 = 0.139 |
| 2 | 3/14 = 0.214 | 5/21 = 0.238 | 4/21 = 0.190 | 3/14 = 0.214 |

**Version 2 is chosen.** The difference of 0.075 is uncertain: when the questions are drawn again at random, 95% of the differences lie between -0.01 and 0.16.

No version 3 is planned (P11d-16). The number of right answers hardly changed between the versions (38 to 40 of 63 in all six runs), and each further version fits the prompt more to these 30 questions. The choice becomes final with the freeze.
