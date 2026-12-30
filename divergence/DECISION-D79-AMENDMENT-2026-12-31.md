# D79 amendment 7: blind marking, side rows and the result code

Date: 31 December 2026. Approved by the owner on this date.
It adds to the six amendments of 29 and 30 December 2026. Those files and `DECISION-D79.md` stay as they are.

**State at this time:** all rows of D79 have run on DEV (prompt version 2). TEST is sealed and no arm has run on it. Nothing is frozen yet. **The blind marking has not started. No code exists for the main result, the tests or the intervals.** Of the side rows, only row 5 (right reason to abstain) and a count for row 14 (passages found) have been computed, both on DEV.

These points fill gaps in D79. They were found by reading D79, the scorer, the public DEV files and the public slot table. None of them changes an arm, the prompt, the scorer or a committed result.

## 1. Blind marking of DEV answers (scorer check, D79 section 4)

- **Who.** The owner marks everything. A second marker marks 11 of the 21 questions, alone. If there is no second marker, the report says so.
- **What.** All answers of the arms B, D and E (`dev-b-p2`, `dev-d-p2`, `dev-e-p2`) to answerable questions that the scorer calls right or wrong. Replies that quote exactly the same places for the same question form one **case**. There are 169 replies in 74 cases on 21 questions. One reply per case is drawn by code with a fixed seed and shown; its marks count for the whole case. In 14 of the 74 cases the replies word the answer differently; this number, and how many replies differ from the one shown, stand beside the result. Every count is given over cases and over replies.
- **Left out.** Questions where silence is right, because the label decides there; closed-book, which has its own number rule; oracle and A, which use the same scorer.
- **Order.** One question at a time with all its cases. Questions and cases stand in random order.
- **Hidden from the marker.** Arm, run, repeat, score, passage number, key phrases, and how often a case occurred.
- **Shown.** The question, the answer, each quote with Act, section and start date, and the full text of the right version of the section.
- **Step 1, for each case.** (1) Is the answer right in law on the date of the question? (2) Do the quotes prove it? Each: yes, no, unsure. "Unsure" needs a note.
  Human mark: **right** if both are yes; **wrong** if at least one is no; **unsure** otherwise.
- **Step 2, only after step 1 is complete and locked.** The key phrases are shown. For each phrase: needed to answer the question; helpful but not needed; does not belong; unsure (with a note).
- **Locking.** When a step is locked, the hash of the marks is written into a public file. This file is committed before the page of step 2 is opened or the result is computed.
- No AI tool marks, words or checks a mark. The DEV keys are not changed.

## 2. What is reported

1. scorer right, human wrong (the scorer is too soft);
2. scorer wrong, human right (the scorer is too strict);
3. disagreement = (1 + 2) divided by all replies with a human mark that is not "unsure"; the number of unsure ones stands beside it;
4. the same counts for each arm (a case counts for every arm that has a reply in it);
5. how often the two markers give the same mark on the cases both saw;
6. how many key phrases are needed, helpful, do not belong, or are unsure.

No interval is given over cases, because cases of one question are not independent.

## 3. What may change after the marking

Fixed before the marking:

- Disagreement over the replies of at most 10%, and no kind of mistake in 3 or more questions: the scorer stays as it is.
- Otherwise the cause is looked for. At most **one general rule** may be written, in a dated amendment, equal for every arm.
- A real program error is always repaired and written down.
- Never: changing the score of a single question, or choosing a rule because it helps an arm.

A **kind of mistake** is: for "too soft", each mark that is no (answer, quotes); for "too strict", each reason that the scorer gave. They are counted one by one: a case with two noes or two reasons counts for both kinds. After a change of the scorer all DEV runs are scored again; the old and the new result are kept. 10% and 3 questions are judgements.

## 4. Human check on TEST, after the run

Three scoring rules were repaired after seeing DEV replies (amendment 4). Agreement on DEV may therefore look better than it is on TEST.

- After the TEST run is finished and scored, the owner and the second marker mark, with the rules of section 1, step 1, the cases of E and D on two sets of answerable dated questions: (a) all questions on which the scores of E and D differ; (b) 10 questions with equal scores, drawn by code with a fixed seed, or all if there are fewer.
- Reported as one side row: E minus D when the owner's marks replace the scorer's on set (a) (right +1, wrong -1, unsure keeps the scorer's value), and the disagreement on set (b).
- **The headline of D79 section 6 does not change.** The limit is printed beside it: checking mainly the questions that differ can shrink a difference more easily than grow it.
- If it is not done, the report says so.

## 5. Are the TEST keys too strict?

Only if, in step 2 on DEV, the owner marks 3 or more of the 29 key phrases as "helpful but not needed" or "does not belong": before the freeze, the owner and the second marker mark every key phrase of TEST as needed or not needed, alone, without any AI tool. The hash of the file is committed before any TEST run. It gives one extra side row: ER when only the needed phrases must be covered. A phrase counts as not needed only if both say so. A question always keeps at least one phrase; if none would be left, all stay. The sealed files and the headline do not change.

## 6. Side rows of D79 section 9: exact rules

"ER" is the score of D79 section 4. Each row shows ER for B, B + rules, D, E and A on the named questions, and E minus D.

| Row | Rule |
|---|---|
| 1 | The normal scorer with a limit of 60 quoted words instead of 180, everywhere in the rule. Beside it: how many key phrases are longer than 60 words. |
| 2 | A key phrase is covered if it is covered under the normal rule, or if both hold: (a) at least 80% of its words stand in the same order in the counted quotes of the same Act and section, gaps allowed (longest common subsequence of cleaned words); (b) every rate, amount and date of the phrase stands in these quotes. The rules about two versions, numbers in the ANSWER and Yes/No stay. |
| 3 | All questions except those of the seven slots of D79 section 9. |
| 4 | The undated questions alone. |
| 5 | As in D79 section 4. |
| 6 | `version_lookup` questions: mean over questions, and mean over version pairs with equal weight. |
| 7 | Questions with the tag `no-change`. |
| 8 | Questions with a verdict, and all others; the share of yes in the key and in each arm's answers to questions with a verdict. |
| 9 | Dated questions in sections that DEV does not use. |
| 10 | Questions whose key was changed after adjudication. The owner keeps the list of ids in a local file; its hash is committed before the TEST run. |
| 11 | Each stratum. |
| 12 | How many questions contain the word "section" followed by their own section number. |
| 13 | For each pair with two answerable sides, in both directions: would quoting the key phrases of one side, from its own version, cover all key phrases of the other side under the normal rule? |
| 14 | Share of answerable questions for which every key phrase is inside the passages shown, per arm. |
| 15 | Of the counted quoted words (at most 180), the share that lies inside a key phrase; replies that answer an answerable question. |
| 16 | E minus D without one group at a time; the lowest and the highest value. |
| 17 | As in D79. |
| 18 | E minus D as the mean of the group means, with the sign-flip test on the group means. |
| **19 (new)** | The average share of key phrases covered under the normal rule, on answerable questions; a silent reply counts as 0. |

On DEV the share of yes in the key (row 8) is shown only locally and is not committed before the results (amendment 1, section 8). Rows 3, 9, 10 and 17 are about TEST and are tried on invented data.

## 7. Intervals

- **Difference between two arms.** Tested values run from -2 to 2 in steps of 0.001. The interval runs from the lowest to the highest value that the test of D79 section 6 does not reject at 5%. If a value between them is rejected, this is noted.
- **Split of the main result.** 40 multi-version questions: version pairs. 32 single-version and 20 should-abstain questions: the groups of D79 (10 and 9 of them).
- **Too few groups.** With 5 groups or fewer the smallest possible p is above 5%, so no 95% interval exists. The row then shows the difference, n, the number of groups and the words "too few groups for an interval". On TEST this concerns three strata (cross-Act, proviso, version lookup) and row 9.
- **One arm** (D79 section 7). For the groups g = 1 ... G with n_g questions and k_g = the sum over these questions of the average of the 3 repeats: share p has a uniform prior on 0 to 1; concentration d has a Gamma(1,1) prior; k_g follows a beta-binomial distribution with a = p d and b = (1 - p) d, written with gamma functions so that k_g need not be whole. Grid: 400 midpoints for p, 300 midpoints for d from 0 to 30. The interval runs from 2.5% to 97.5% of the summed weights of p. A question counts once, not three times, because its repeats are alike. This is the clustered model of Bowyer and others (arXiv 2503.01747), with d as the concentration. With 40 of 40 right over the 11 version pairs the interval starts at about 0.80.

## 8. When the code is built, and what it shows on DEV

The code for the main result, the tests, the intervals and the side rows is built and tried before the freeze. On DEV it shows differences only: no p-value and no word of D79 section 8. The full code is tried with invented scores laid over the public group structure of TEST. No TEST question is opened.

## 9. Disclosures

- Before the marking the owner had seen the per-question tables of `logs/P11e_report.md`. The owner had not seen which arm wrote a given text on the page.
- The planning assistant, an AI, compared the public positions of quotes and key phrases on DEV and believes it knows why one question fails in every arm. It told the owner that it has such a finding, and holds the finding back until the marking is locked.
- The owner wrote the system and decides about the keys. The second marker is the second labeller of D79 section 10.
