# Prompt versions of the benchmark

One shared prompt for every arm. D79 (section 2) allows at most 5 versions. The final version is chosen by ER, averaged over arms B, D and E on the dated DEV tuning questions with 3 repeats; ties go to the earlier version. All versions and their scores are logged. A version file is never changed after its first run.

| Version | Date | What changed | DEV runs |
|---|---|---|---|
| 1 | 29 December 2026 | first version | `dev-b2` (rules before amendment 4), `dev-b3` |
| 2 | 29 December 2026 | the checks for silence come first and in a fixed order; a new check for a year in which the law started or changed; quote only from the Act that is named; how to pick the version; quote the whole rule with its conditions | planned: `dev-b-p2` |

## Why version 2

It was written after looking at DEV replies of version 1. In `dev-b3`, 17 of 27 replies answered although silence was right. TEST was not used. The prompt does not say when the 1961 Act ended: arms D and E get this from the end dates they are shown, and B must not get it for free.

## Rule for version 2, fixed before its first run

Arms D and E do not exist yet, so the run on B alone does not choose the final prompt. It only shows whether version 2 is worth keeping. It is, if all three hold in `dev-b-p2` (arm B, 30 questions, 3 repeats):

1. at most 10 of 27 replies answer although silence was right (`dev-b3`: 17);
2. at least 35 of 63 replies to answerable questions are right (`dev-b3`: 38);
3. ER is not below 0.095 (`dev-b3`: 0.095).

The three numbers are a judgement. The result is written down here whatever it is.
