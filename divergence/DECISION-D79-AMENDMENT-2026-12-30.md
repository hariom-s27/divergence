# D79 amendment 6: the rows closed-book, oracle and A

Date: 30 December 2026. Approved by the owner on this date.
It adds to the five amendments of 29 December 2026. Those files and `DECISION-D79.md` stay as they are.

**State at this time:** arms B, D and E and the row "B + rules" have run on DEV with prompt versions 1 and 2; prompt 2 is chosen. **The rows closed-book, oracle and A have never run or been scored, on DEV or on TEST.** TEST is sealed. Nothing is frozen yet.

These points fill gaps in D79 for the three rows. They were found by reading D79, the scorer and the public DEV files, without a model. None of them changes arms B, D, E or "B + rules", the prompt choice, or any committed result.

## 1. Closed-book: its prompt (P11e-01, P11e-02)

D79 asks for one shared prompt. Prompt 2 says "Use only the law passages in the message. Do not use anything you remember" and asks for quotes. Closed-book shows no law text, so this wording would measure obedience, not memory.

Closed-book therefore uses `prompt_v2_closed.json`: a copy of `prompt_v2.json` with exactly these changes and no others.

1. The system line is: "You answer questions about Indian income-tax law. No law text is given. Answer from what you know."
2. The block LAW PASSAGES and the line above each passage are removed.
3. In the line before the checks, the words ", even if a passage seems to answer the question" are removed. The line then ends: "reply only with its ABSTAIN line."
4. Checks 1 and 2 stay word for word, also the sentence "The law text was checked up to 15 November 2026. If the question is about a later date, write ABSTAIN: BEYOND_CORPUS."
5. Check 3 is: "NOT_IN_FORCE: the law the question asks about was not in force on the date or in the year of the question."
6. Check 4 is: "UNCLEAR: the question gives only a year, and the law it asks about started or changed after that year had begun."
7. Check 5 is: "NOT_FOUND: you do not know the answer."
8. After the checks, the sentence "Do not abstain only because the text is long or hard to read." is removed. "If no check applies, answer." stays.
9. Rules 6 to 10, about quotes and versions, are removed. Rule 11, about Yes or No, stays word for word and is numbered 6.
10. The reply has one of two forms: `ANSWER: <short answer>` or `ABSTAIN: <code>`.
11. The second try names only FORM or YES_NO, with the same words as prompt 2.

Like prompt 2, it does not say when the 1961 Act ended. This file is "version 2, closed-book form". It does not count among the 5 versions of D79 section 2, takes no part in the choice of the prompt, and is used by no other arm.

## 2. Closed-book: checks and scoring (P11e-03, P11e-05, P11e-06)

- **Reading a reply.** The last ANSWER or ABSTAIN line counts, as in D79 section 3. A QUOTE line is not checked; it is ignored and counted. A reply without an allowed form gets the one second try; after a second failure the result is CHECK_FAILED (silence). A yes/no question whose ANSWER does not begin with Yes or No also gets the one second try. If the second answer still does not begin with Yes or No, it becomes CHECK_FAILED only for a question with a verdict, as in D79 section 3; on any other question it is scored as an answer, exactly as for the other arms.
- **Value questions.** An answerable question is a value question when its gold phrases hold at least one amount, rate or date, as read by the scorer's number reader. Durations do not count (amendment 1, section 7). The list is computed by code from the DEV files.
- **Right on a value question** needs all three: (1) the ANSWER line states at least one value of a kind that the gold phrases hold; dates that stand in the question do not count; (2) no kind contradicts, by rule 2 of D79 section 4; (3) for a question with a verdict, the ANSWER begins with the verdict's Yes or No. Otherwise an answer is wrong. Right = +1, wrong = -1, silence = 0.
- **Other answerable questions** are not scored for correctness. They are only counted as answered or silent.
- **Questions where silence is right** are scored as for every arm: answering = -1, silence = 0. The score uses the dated ones, as ER does; the right reason is a side row over all of them.
- **Reported:** two numbers that are never merged into one ER: the mean score on the value questions, with n; and the mean score on the dated questions where silence is right, with n. Plus the count of answered and silent replies on the other answerable questions.

## 3. Oracle (P11e-09 to P11e-13)

- The oracle sees passages of the gold record only. It uses the same search, the same order and 5 places, like every arm; places of other records are skipped. If the gold record has fewer than 5 places, all of them are shown. The line above each passage is the same as for B (Act, section, start date).
- It runs only on the answerable dated DEV tuning questions (21 on DEV); a question without a date is refused. It uses prompt 2 unchanged, and no other prompt version.
- One function alone reads an item's gold record, and only the oracle calls it. No other arm may read any gold field. A test with a planted mistake proves this.
- Score: ER on these questions, with right, wrong and silent. Version accuracy is not reported, because it is 100% by construction.
- It is shown per question next to E and B, with this reading fixed before the run: an oracle within 0.15 of E means that the weak spot is reading and quoting inside the right section; an oracle clearly above E means that the other sections or E's few wrong versions cost E points. These are readings for tuning, never claims from DEV.
- Before the run, code counts without a model, per answerable question, whether each gold phrase lies inside the passages that the oracle and arm E are shown. Only counts are committed.

## 4. Arm A (P11e-14, P11e-15)

- A sees all printed records of the 2025 Act and no record of the 1961 Act. Same search, order and 5 places; places of the 1961 Act are skipped. Line above each passage as for B. All 30 DEV tuning questions. Prompt 2 unchanged, and no other prompt version.
- A quote counts only in the same Act and section (D79 section 4), so A can never be right on a question about the 1961 Act. On DEV its best possible ER is 7/28.
- Reported next to ER: how many replies to the answerable 1961 questions give an answer (each is wrong), and ER on the answerable 2025 questions next to B and E.

## 5. What these rows may change

Nothing. They do not take part in the choice of the prompt, and no arm is changed because of them. DEV results are shown with the note "for tuning, not a result". A real program error may be repaired; each repair is written down.

## 6. Order and pilot

The rows run in the order of D79 section 12: oracle, A, closed-book. Closed-book first runs a pilot of the 5 pilot questions with 1 repeat, kept with its result. Each run needs the owner's yes after its cost estimate.

## 7. Expectations, written before any run

These are guesses, not limits. They are reported whatever happens.

| Row | Expectation |
|---|---|
| Oracle | ER on the 21 answerable questions between 0.302 (E) and 0.6, below 1.0, and within 0.15 of E |
| A | ER on the 28 dated questions at most 0.25; an answer in at least 1 of 5 replies to answerable 1961 questions; ER on the 7 answerable 2025 questions close to B's 0.524 |
| Closed-book | right on at most half of the value questions; it answers the question about the 1961 Act after its end; NO_DATE and BEYOND_CORPUS about as often right as in B |
