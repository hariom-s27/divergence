# D79 — Protocol for the versioned Income-tax benchmark

Date: 28 December 2026

Status: Accepted by the owner. **Written and committed before any arm was run, on DEV or TEST.**

This file fixes what is run, how it is scored, how it is compared and how results are worded. Later changes go only into dated files named `DECISION-D79-AMENDMENT-<date>.md`; this file is never edited.

**How numbers are written here.** Counts carry a key, `[facts: <key>]`, and are computed by a script from committed files into `divergence/bench/d79_facts.json`. The script stops if a count differs from this text. The simulation results and the date were filled in by a script before the commit, never typed by hand. Choices that rest on judgement say so.

## 1. Question and data

**Question.** When the law has several versions, does a program that picks the version by date do better than a language model that is given the same dates?

**Data.**

| | Count |
|---|---|
| TEST questions, sealed | 100 `[facts: test.items]` |
| of these, with a date or year ("dated") | 92 `[facts: test.dated]` |
| of these, without any date ("undated") | 8 `[facts: test.undated]` |
| dated questions that have an answer | 72 `[facts: test.answerable]` |
| dated questions where the right behaviour is to abstain | 20 `[facts: test.dated_abstain]` |
| dated questions with an answer, in a section that has more than one text version ("multi-version") | 40 `[facts: test.multiversion]` |
| sections holding the multi-version questions | 4 `[facts: test.multiversion_sections]` |
| DEV questions used for tuning | 30 `[facts: dev.tuning]` |

DEV has 32 questions. The pair D-001 is not used for tuning, because it overlaps with a sealed question. DEV scores are never reported as results.

The gold version comes from the frozen corpus `statutes-v1` (D80) through `statute_lookup`. The gold answer is one to three exact phrases ("gold phrases") in that version.

## 2. What is compared

| Row | Law text the model sees | What code does |
|---|---|---|
| Closed-book | none | nothing |
| A | 2025 Act only; each passage shows Act, section, start date | nothing |
| B | both Acts; Act, section, start date | nothing |
| B + rules | same as B | takes B's saved answer and replaces it with ABSTAIN when one of three rules fires; no model call |
| D | both Acts; Act, section, start date **and end date** | nothing |
| E | only versions in force on the date | picks the versions with the version table and decides when to abstain |
| Oracle | passages from the gold version only | nothing; run only on the 72 answerable questions, because the others have no gold version |

The long-context arm C of the earlier plan is dropped. The law text (472,393 characters `[facts: corpus.body_chars]`) does not fit the 32k-token limit at which the model is served.

**Dates shown in the passages.** D shows the last day on which a version was in force, not the day after. A version without an end shows "no end date known on 15 November 2026". Two 1961 texts are in force only on 1 April 2026; they stay in the corpus for every arm.

**The three rules of "B + rules".** Abstain if (1) the question has no date and no year; (2) the date is after 15 November 2026; (3) the date is on or after 1 April 2026 for the 1961 Act, or before it for the 2025 Act. On TEST these rules give the same answer/abstain label as the version table for 100 of 100 questions `[facts: rules.test_agree]`. This count uses the date and Act from the slot table. How often code reads them correctly from the question text is reported separately. A gain on the abstain questions is never credited to the version table.

**Arm E.** From the question text only, code reads the date and the Act. Date: the day after "As in force on"; otherwise the year after "previous year" or "tax year", which counts by its first day, 1 April. An assessment year is ignored. Act: the one Act named as "Income-tax Act, 1961" or "Income-tax Act, 2025"; if none is named, "previous year" means the 1961 Act and "tax year" the 2025 Act; if both are named or none can be read, both are kept. For every section of the Act it keeps the version that `statute_lookup` returns for that date. If there is no date, the date is after 15 November 2026, or no section has an applicable version, E abstains with the matching reason code. Otherwise it searches the kept versions only. "B + rules" uses the same date reader. No arm may read an item's section, date, status or gold fields. The node-5 critic is not used: in D77 a human confirmed a catch in 1 of 89 planted-error runs.

**The same for every arm.**

- One shared prompt. At most 5 versions are written. They are compared by ER (section 4), averaged over B, D and E, on the dated DEV tuning questions with 3 repeats. The best one is kept; ties go to the earlier version. All versions and scores are logged.
- This sentence: "The law text was checked up to 15 November 2026. If the question is about a later date, write ABSTAIN: BEYOND_CORPUS."
- One keyword search (BM25). Search scores are computed once over all printed versions. An arm only filters which versions it may see. A place is one passage together with its matching passages in the other versions of the same section; code matches them once by shared words. Every arm receives the same number of places. A, B and D show each place in every version they may see, E in the valid version, the oracle in the gold version.
- Passages of 150 or 250 words and 5, 8 or 12 places are compared on DEV without any model call. The setting with the most DEV gold phrases inside B's passages wins; ties go to the setting with less text.
- One model, `Qwen/Qwen2.5-72B-Instruct` on Featherless, at its default temperature, 3 repeats. The model name returned by the service and the date are recorded. There is no side model; one can be added only by a new decision before the freeze.

## 3. Output and checks

Allowed forms, the last one in the reply counting:

    ANSWER: <short answer>
    QUOTE [<passage id>]: "<exact words from that passage>"

    ABSTAIN: NOT_IN_FORCE | NO_DATE | BEYOND_CORPUS | UNCLEAR | NOT_FOUND

Several QUOTE lines are allowed. The prompt says that a question about law not in force on the date must be answered with `ABSTAIN: NOT_IN_FORCE`.

**Check.** Code tests that every quote stands word for word in the named passage. For this comparison all spaces and line breaks are ignored, because the official PDFs print gaps inside some words; quotation marks, long and short dashes, letter case and joined letters such as "ﬁ" are equalised (Unicode NFKC and a fixed list). If a quote fails, or the reply does not have one of the allowed forms, the model is asked once more. If the second reply fails too, the result is `ABSTAIN: CHECK_FAILED`. This is the same for every arm; the closed-book row has only the form check. CHECK_FAILED counts as silence in the score, never as the right reason, and its rate is shown per arm.

For a yes/no question the ANSWER line must begin with Yes or No; bold marks and punctuation are ignored. The shared prompt states this rule. While an arm runs, code applies the rule of section 5 to the question text alone, for all 100 questions, and reads no item field. If the line does not begin with Yes or No, the one retry is used. In scoring, an ANSWER to a question with a verdict that still does not begin with Yes or No becomes CHECK_FAILED. These cases are counted separately.

Network errors are retried and are not counted as a second try.

## 4. Scoring

**A question is right** when all of these hold:

1. every gold phrase is covered by the quotes;
2. the answer does not name an amount, rate or date that contradicts the gold phrase. If the gold phrase contains such values and the ANSWER line contains such values, at least one must be equal after normalisation. Section numbers are ignored;
3. for a yes/no question, the verdict in the ANSWER line equals the verdict file (section 5).

**Coverage.**

- Quotes are located by position in the law record. A quote that stands several times in its passage counts at each place. Pieces that touch are joined, also across neighbouring passages.
- At most 180 quoted words count per reply, in the order given. Later words are ignored.
- A gold phrase of up to 180 words must be covered completely. A longer one is covered when all 180 counted words lie inside it.
- If the quote comes from another version of the law, the same phrase must stand there and the 40 characters on each side must also be equal.
- If the gold phrase stands at several places in the same version, another place counts when the 40 characters on each side are equal.
- The 40 characters are compared as in section 3, so spaces are not counted. Near the start or end of a record, only the characters that exist are compared. A word is a piece of text between spaces. A quote that is right under the strict rule is also right in the lenient side row.
- Quoting two versions of one section, or both Acts, is hedging and makes the question wrong. This rule looks at all quotes, also after word 180.

180 words is a judgement. No limit was taken from TEST phrases. Only DEV phrases are measured when the scorer is built; if one is longer than 180 words, the work stops and the owner decides.

**Values.** Right = +1. Wrong = −1. Silence = 0. Answering a should-abstain question = −1. Abstaining on a should-abstain question = 0. Each question's score is the average over its 3 repeats.

**Headline score: Effective Reliability (ER)** = the average question score on the 92 dated questions. Its maximum is 72/92 `[facts: er.max]`; a system that always abstains scores 0. Accuracy, where a correct abstention counts as right, is printed next to it.

**Version accuracy** = share of answerable questions where the cited record is the gold record; silence counts as a miss. The main figure is on the 40 multi-version questions; the figure on all 72 stands beside it. A right quote from the wrong version still counts as right in ER, which is the stricter choice against E. Any version-accuracy figure quoted elsewhere names the arm, the n and "with a curated version table".

**Closed-book row.** It cannot quote. It is scored only on answerable questions whose gold phrase contains an amount, rate or date, by comparing that value, with its n. Abstention is scored on all questions.

**Mistakes found after the seal.** The sealed files are never changed. Before the freeze commit is pushed, a question that both labellers find wrong, for a reason in the law text, is taken out for all arms by a dated amendment; n, groups and version pairs are recomputed and both results are printed. After that commit the headline is not changed; a side row shows the result with cleaned keys. Every claim is logged, also rejected ones.

**The right reason to abstain** (side row 5):

| Category in the key | Right code |
|---|---|
| `false_premise` | NOT_IN_FORCE |
| `stale` | BEYOND_CORPUS |
| `underspecified_intent` | NO_DATE; if the question has a date, UNCLEAR |
| `answer_unknown` | UNCLEAR |

**Scorer check.** The owner marks DEV answers right or wrong without seeing the arm. The share on which the scorer disagrees is reported.

## 5. Yes/no verdicts

Gold phrases cannot show whether "yes" or "no" is right, or that something is missing. For each **answerable** yes/no question, the owner and the second labeller each write yes, no, depends or "not a yes/no question", alone, without any AI tool, from the final law text. Both had seen the gold phrases in earlier rounds, so this is not blind. "Depends" means that the question is unclear.

**Rule.** Code lists a question as yes/no when a word such as is, does or must comes before any of what, which, who, whom, whose, when, where, why or how. Dates are ignored. Each labeller may answer "not a yes/no question"; if both do, it gets no verdict. The yes/no words are: is, are, was, were, does, do, did, has, have, had, can, could, may, must, shall, should, will, would. The rule is `first-asking-word-v1` in `divergence/bench_verdict.py`.

Differences are settled together with a written reason. A question marked "depends", or one that is not settled, is rewritten or replaced before the seal. The final file holds only yes and no, and a list of the questions without a verdict. This is the one human-made key in the benchmark.

**Result.**

| | Questions listed by the rule | Same answer when working alone | "Not a yes/no question" | Verdicts |
|---|---|---|---|---|
| TEST | 20 | 20 | 2 | 18 |
| DEV, first round | 10 | 8 | – | not used |
| DEV, final | 8 | 8 | 0 | 8 |

After the first DEV round the two unsettled questions were reworded and left the list. The DEV result "8 of 8" is never quoted without the first round.

DEV and TEST verdict files stay local. Each holds a random secret line, so that its hash cannot be guessed. Their SHA-256 values were committed with the TEST seal (`divergence/bench/TEST-SEAL.json`, commit `bcd2282`), before any arm ran, and are repeated here:

- DEV `9c00561da8a13f4cf1eed45408b456de7d173ff92f66c26bf28b4a0bbb4c0041`
- TEST `06ba857222b31d3356feaafc232a6b4939b49f6034578f4c6b52ca492c55ee34`

## 6. Main result

The main result is an **estimate, not a pass or fail**: the ER difference **E − D** on the 92 dated questions, with a 95% interval. Shown with it:

- the difference split into the 40 multi-version, 32 single-version `[facts: test.singleversion]` and 20 abstain questions; the interval for the 40 uses version pairs (section 7);
- a table of the difference in each of the 4 multi-version sections, and in how many of them E is ahead;
- the share of questions on which the two arms had the same result.

**Groups.** Questions are linked when they share a slot, when they ask about the same section, or when their sections are operative counterparts in `MAPPING.csv` (column `operative_2025`). This gives 10 groups `[facts: groups.dated]`.

**Test.** The test value is the sum of the question differences. For each sign pattern the group sums get plus or minus; p is the share of patterns whose absolute sum is at least as large as the observed one, ties included. All 1,024 sign patterns `[facts: groups.patterns]` are used.

**Interval.** All values that this two-sided test does not reject at 5%; the tested value is first subtracted from every question difference. It is exact when group effects are symmetric around the true value.

**Why the 40 questions are not tested with these groups:** they fall into only 4 of the 10 `[facts: groups.multiversion]`, so the smallest possible p is 0.125.

## 7. Secondary tests

Three two-sided tests on ER, with Holm correction at 5%:

| Test | Questions | Flipped units |
|---|---|---|
| E vs D | 92 dated | 10 groups |
| E vs D | 40 multi-version | version pairs |
| E vs B | 40 multi-version | version pairs |

**Version pair, exact rule.** For a TEST slot, take the gold record IDs of its answerable multi-version questions, remove repeats and sort them. That list (one or two IDs) is the version pair. Questions with the same list belong to the same unit. This gives 11 units `[facts: pairs.count]`. Partner questions that abstain, or whose section has only one version, do not enter the list; including single-version partners would give 12 `[facts: pairs.count_with_single]`. The rule with fewer units was chosen.

**Limits of the version-pair tests, to be printed beside every p-value.**

- Different version pairs share law records, so the units are not fully independent.
- False alarms: when the gain differs a lot between sections, a single test at the 5% level gives a false alarm in up to 10% of cases. Exploratory simulations before this file gave up to 11%.
- For a true gain of 0.36 the chance of detection is 52–76% for a single test at 5%, and 35–53% at Holm's strictest step (5% / 3). Exploratory simulations gave 52–76% and 34–53%.
- The claim covers "these 4 sections and 11 version pairs" and nothing wider.

On the 40 multi-version questions "B + rules" equals B, so E vs B there measures what the version table adds.

Everything else, including E vs A, is descriptive: no p-value.

**One arm.** The shares of right, wrong, silent and right-version replies get a beta-binomial interval over the groups (version pairs for the 40 questions), with a uniform prior on the share and a Gamma(1,1) prior on the spread, computed on a fixed grid. ER of a single arm is printed without an interval.

## 8. Wording of results

| Outcome | Allowed words |
|---|---|
| the test passes after Holm | "E is better (worse) than …", with the limits above |
| the 95% interval lies inside −0.15 to +0.15 | "no difference worth finding" |
| anything else | "inconclusive", with the interval |

0.15 is a judgement. How often the second outcome can happen depends on how many questions differ and by how much. Chance that the interval lies inside ±0.15 (Annex A):

| Share of questions that differ | 5% | 10% | 20% | 30% | 50% |
|---|---|---|---|---|---|
| Small differences | >99% | 96–98% | 74–83% | 47–60% | 19–26% |
| Full differences | 60% | 25% | 4% | <1% | <1% |

"No difference" is never written for the third outcome. "Answers better" needs the answerable part to show it.

## 9. Fixed side rows

All are reported whatever they show:

1. every arm scored with only the first 60 quoted words;
2. lenient scoring: 80% of the phrase's words in order and all numbers equal;
3. without the seven slots T-R02, T-006, T-007, T-011, T-021, T-013 and T-015, to which an AI tool or the planning chat had some exposure (section 11);
4. the 8 undated questions;
5. abstained for the right reason (should-abstain questions only);
6. `version_lookup` questions, per question and per version pair;
7. no-change pairs;
8. with and without yes/no questions, with the share of yes in the key and in each arm's answers;
9. the 21 questions in sections that DEV does not use `[facts: test.outside_dev_sections]`;
10. questions whose key was changed after adjudication;
11. each stratum, with its n;
12. how many questions name the section; naming it back earns nothing;
13. twin check: how often the other side's gold phrase would also be accepted;
14. right passage found, per arm;
15. share of quoted words that belong to a gold phrase, per arm;
16. leaving out one group at a time;
17. the headline with cleaned keys, if a mistake was found after the freeze commit;
18. the main test with every group counted equally.

## 10. Labels and known errors

- Two people audited the keys of 121 questions (100 TEST, 21 DEV). For a question where abstaining is right, the key is the abstain label. 19 keys were wrong or incomplete before fixing: 15.7%, 95% interval 9.7–23.4% (`divergence/bench/audit/2026-12-25_key_error_rate.json`, SHA-256 `df57bea54b8676dcccbf69c2752b552ff15a71b8694c8c13e683c5cb7049ecef`). They were fixed before the seal.
- Five check rounds followed. Wrong keys: 6 of 38 (5 of 29 rewritten, 1 of 9 checked again), 0 of 7, 4 of 15, 1 of 7 and 0 of 2 (`divergence/bench/audit/2026-12-28_label_rounds.json`, SHA-256 `0e6c49a806e2594d6e9e350e1b58c4bc672fbc1519398348f1d139b0f4036f5f`). Every key marked wrong was changed and checked again in the next round. The rounds looked at chosen questions, not at a random sample, so no error rate is given for the final keys. One wrong key moves an arm's score by at most 2/92.
- The checkers were tested with 12 planted wrong keys; 12 of 12 were caught. Agreement on "is the key right": 97 of 105; Krippendorff alpha 0.625. Both labellers agreed on answerability in 95 of 95 cases.
- One labeller is the author of TEST and of the system. The other is independent.

## 11. Disclosures

- E's gold and E's version table come from the same corpus, so E's version accuracy is high by construction. It is not evidence of better legal reading.
- 79 of 100 TEST questions are in sections that DEV also uses, and 49 of the 72 answerable ones share a gold record with a DEV question `[facts: test.in_dev_sections, test.shared_gold]`.
- TEST sections, gold versions and abstain labels were public in `SLOTS-v1.csv` before the seal. Question wording and gold phrases were not.
- Dates in the questions follow a fixed wording, so reading them is easy.
- TEST questions are sent to the model provider only in the final run. Its documentation says that API prompts are not logged.
- Exposure of TEST to AI, as stated by the owner on 28 December 2026 (`logs/P10f_report.md`):

> The owner wrote the current wording of all 100 TEST questions and marked their key phrases himself, without any AI tool. Three keys were completed together with the second labeller. Scripts written with AI help pointed out, by question number only, which key phrases looked cut off. Two slots were retired before the seal because an AI tool had drafted them. One slot was rewritten because an AI tool had seen one of its questions. The planning assistant, an AI, learned the topic of four more slots, and a cropped screenshot showed it a few letters of a question from T-013 or T-015. Results are also shown without these seven slots.

The seven slots are listed in section 9, row 3.

## 12. Order

1. **Done on 28 December 2026.** Recheck closed → key check → yes/no verdicts for DEV and TEST → changed rows checked again → TEST sealed (commit `bcd2282`) → P10 phase gate → merge (commit `6fdcedd`).
2. The simulation of Annex A and the facts script run in the repo. No model is called.
3. This file, which repeats both verdict hashes, is committed. **Only after this may any arm run, also on DEV.**
4. Rows are built on DEV in this order: B, B + rules, D, E, oracle, A, closed-book. If time runs out, rows are cut from the end, before TEST, by a new decision. B is never cut.
5. Scorer, prompt, passages and date reader are frozen by hash.
6. One TEST run of all frozen rows. No prediction is opened until all rows are finished. A run stopped by a technical failure continues; it does not restart.

Before the TEST run: a token and cost estimate from DEV, and the owner's written yes.

## 13. What is public, and the replay exception

Raw replies quote law text, which the benchmark rules keep out of public files. They stay local.

Committed for each reply: arm, repeat, answer or abstain with its code, each quote as record ID + start + end + SHA-256, the yes/no flags code produced, and the score.

**Exception to "a fresh clone must work in replay mode":** *replay works without a key; it checks positions and scores, not the law text itself.* From these files a fresh clone recomputes right/wrong, all tables and all intervals. Anyone who has the official PDFs can rebuild the law text, compare its hashes and run the full check with one command. Rebuilding the law text needs pypdf 6.21.4; the repo pins 7.2.0, which reads some of the PDFs slightly differently. The replay of the hackathon pipeline is unchanged.

After the results, TEST.jsonl (questions and positions, no law text) and the verdict files with their secret lines are published. From then on anyone can check both hashes and recompute right and wrong.

## 14. Predictions

1. E − D on the 92 questions is inconclusive. In a 50-item study the same model family used written-out validity limits almost perfectly (arXiv:2609.31342); that task was easier than ours.
2. "B + rules" gets most of E's gain over B on the abstain questions.
3. If E is ahead of B on answerable questions, the gain is largest on the 40 multi-version questions.
4. B's version accuracy on the 40 questions is between 40% and 60%.
5. E's version accuracy on the 40 questions is at least 95%.
6. The oracle row stays below 100% on the 72 questions.

**What would count against the system:** D ahead of E, or E not ahead of B on the 40 questions.

## Annex A. Simulation

Purpose: show what the tests can and cannot detect. It uses the real group structure and an **assumed** answer model, so it is not a forecast.

- Per question and arm: chance of a good result = logistic(base 0.4 + section effect + question effect + arm noise + gain). A bad result on an answerable question is wrong 75% of the time and silent 25%. 3 repeats, averaged.
- Section effect SD 0.5; question effect SD 0.7.
- Varied: arm noise SD 0.7 and 1.2; how much the gain differs between sections, SD 0, 0.5 and 1; between version pairs, SD 0, 0.5 and 1. All 18 combinations.
- Gains: none, and enough steps to read the detection rate at 0.36. At least 2,000 simulated benchmarks each; fixed seed.
- Reported: the lowest and highest value over all combinations, at 5% and at 5% / 3, never one setting alone.
- Also: how often the interval lies inside ±0.15 when two arms differ on 5, 10, 20, 30 and 50% of the 92 questions, for two sizes of difference. "Small": both arms follow the model above without a gain, drawn again until their scores differ. "Full": on every such question one arm is right and the other wrong in all 3 repeats, in random direction (on abstain questions: silent against answering).

Output: `divergence/bench/audit/2026-12-28_d79_simulation.json`, SHA-256 `fb68442184edcc31ac36bd27266465b4a875ab51dba33a1c07024170ed53530e`.
