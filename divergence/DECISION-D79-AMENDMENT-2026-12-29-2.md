# D79 amendment 2: one repair after the pilot

Date: 29 December 2026. Approved by the owner on this date.
It adds to `DECISION-D79-AMENDMENT-2026-12-29.md`. That file and `DECISION-D79.md` stay as they are.

**State at this time:** one pilot of arm B has run: 5 DEV questions, 1 repeat, 6 model calls, about 0.0051 US dollars. No other call has been made. TEST is sealed. Nothing is frozen yet.

## 1. Escaped quotation marks (D79-56)

**What happened.** One pilot reply (D-009-b, second try) quoted the law correctly, but wrote the quotation marks inside the quote with a backslash, as in program code: `\"`. The check compared the backslash with the law text and called the quote wrong.

**The rule now.** Backslashes that stand directly before a double quotation mark are removed from the text of a quote before it is read and compared. Every other backslash stays. The words themselves must still be exact. The rule is the same for every arm.

**Why this is a repair and not tuning.** The rule changes no word of a quote and does not look at the question, the gold phrase or the score. It was made after seeing one DEV reply, before any other arm existed. The prompt is unchanged (version 1).

The pilot keeps its old result: D-009-b stays CHECK_FAILED in `divergence/bench/dev_runs/pilot-b.json`. Later DEV runs use a new name and new calls.

## 2. Thinking tokens

The service returns the thinking text but no separate count of thinking tokens. The number of output tokens includes them, so the cost is complete. In the pilot file the total of 0 thinking tokens means "not reported". From now on this is written as empty, not as 0.

## 3. Other observations from the pilot

Both settings of the first amendment (effort "medium", longest reply 8,192 tokens) were accepted. No reply was blocked or cut, and no call was repeated because of the network. The pilot was made to test the technique. Its scores are not results.
