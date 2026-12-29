# D79 amendment 4: three repairs in checking and scoring

Date: 29 December 2026. Approved by the owner on this date.
It adds to the three amendments of the same date. Those files and `DECISION-D79.md` stay as they are.

**State at this time:** the full DEV run of arm B has run and is scored (`dev-b2`, prompt version 1, 30 questions, 3 repeats, 108 model calls, about 0.11 US dollars). Its result is committed with the old rules in `divergence/bench/dev_runs/dev-b2.json` and is not changed. No other arm has run. TEST is sealed. Nothing is frozen yet.

These rules were made after seeing the DEV replies and scores of `dev-b2`. DEV is there for this. The rules were chosen before their effect on the score was computed. They are the same for every arm.

## 1. The right version, but another piece of it (D79-59)

**What happened.** Long sections are cut into pieces, and each piece has a number. In 9 of the 90 dialogues the model quoted the law word for word and named the right section and version, but gave the number of another piece, or its quote ran across two pieces. The check called this a wrong quote. In none of these cases did the words stand only in another version.

**The rule now.** A quote is first looked for in the piece it names. If it is not there, it is looked for in the other pieces of the same Act, section and version that were shown in the same prompt. It may run from one piece into the next if both were shown and touch. The words must still be exact. A quote that stands only in another version, in another section, or in text that was not shown is still wrong.

The result file shows for every quote whether it stood in another piece, and how many there were.

## 2. One small word at the edge of a key phrase (D79-60)

**What happened.** Six replies quoted a key phrase completely except for its first word, "by" or "or". They were counted as not covering the phrase.

**The rule now.** A key phrase also counts as covered when its first word, its last word, or both are missing, if the missing word is one of these: a, an, the, and, or, of, by, in, for, with. The phrase must have at least 4 words. At most one word may be missing at each end. All other words count as before, above all "not", "no", "if", "unless", "except" and "only".

## 3. A line break written as `\n` (D79-61)

A line break that a reply writes as the signs `\n` (or `\r\n`) inside a quote is read as a space. This is the same kind of repair as in amendment 2. The law texts contain no backslash.

## 4. What stays a mistake

Quotes from the wrong version or the wrong Act, quotes with a changed, missing or added word, quotes that leave out a part of the key phrase, and answers where silence was right.

## 5. Next run

The prompt stays at version 1. Arm B runs again on DEV as `dev-b3`, with new calls for all 30 questions and 3 repeats, so that the effect of these rules is not mixed with a new prompt. `dev-b2` and `dev-b3` differ in the rules and by chance.
