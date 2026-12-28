# D79 amendment 3: the service's text filter

Date: 29 December 2026. Approved by the owner on this date.
It adds to `DECISION-D79-AMENDMENT-2026-12-29.md` and `DECISION-D79-AMENDMENT-2026-12-29-2.md`. Those files and `DECISION-D79.md` stay as they are.

**State at this time:** the pilot has run (6 model calls). The first full DEV run of arm B (name `dev-b`) stopped at its 13th question, D-008-a, repeat 1, after 14 model calls. Together that is 20 calls and about 0.022 US dollars. TEST is sealed. Nothing is frozen yet.

## 1. What happened

The service withheld a finished reply with the message "Response content blocked by label 'IPNLCitations'". The deployment used the standard filter set `Microsoft.DefaultV2`. In it, the filter "Protected Material Text" is on and blocks replies. It looks for text that is already published.

This benchmark asks every arm to quote the law word for word. The likely cause is therefore the task itself, not a harmful reply. The service gives no further reason.

## 2. The filter now (D79-57)

The deployment uses its own filter set `divergence-quotes`. It is a copy of `Microsoft.DefaultV2` with one change:

| Filter | Before | Now |
|---|---|---|
| Protected Material Text (replies) | on, blocks | on, reports only |
| Hate, sexual content, violence, self-harm (questions and replies), jailbreak (questions) | on, blocks | unchanged |
| Protected Material Code (replies) | on, reports only | unchanged |

This was read back from the service after the change. The setting is the same for every arm and for the final TEST run.

**Why this is not tuning.** The change was decided after one blocked reply. No score of `dev-b` had been computed or seen; only the lines of the run with its form and quote checks were seen. The prompt, the search, the scorer and the model are unchanged.

Another filter of the service may still block a reply. Section 4 of the first amendment stays in force: a blocked reply counts as empty, then follows one second try, then silence.

## 3. The model version stays fixed (D79-58)

The deployment was set to change to a new model version by itself. It is now set to "NoAutoUpgrade", so that all arms use version 1.

## 4. Repairs in the program (P11b-67)

- The program did not recognise this form of the message and stopped. It now treats it as a blocked reply.
- If the service cuts a reply off in the middle because of a filter, the part that arrived is thrown away. The first amendment already says that a blocked reply counts as empty; the program did not do this yet.
- The tokens of a blocked reply are counted when the service reports them.
- For every arm it is reported which filter blocked how many replies, and how many replies were flagged but not blocked, if the service reports this.

## 5. The stopped run

The 12 finished replies of `dev-b` are not used and not scored. The full DEV run starts again under the name `dev-b2`, with new calls for all 30 questions and 3 repeats.
