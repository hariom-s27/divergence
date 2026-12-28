# D79 amendment: model, passages, scoring details

Date: 29 December 2026. Approved by the owner on this date.
`DECISION-D79.md` stays as it is. Where this file and D79 differ, this file counts.

**State at this time: no arm has run, and no model has been called for this benchmark.** TEST is sealed. The scorer, the prompt and the passages are not frozen yet.

## 1. The model (D79-51, D79-52, D79-53)

| | D79 | Now |
|---|---|---|
| Model | `Qwen/Qwen2.5-72B-Instruct` | `gpt-oss-120b`, version 1 |
| Service | Featherless | Azure (Microsoft Foundry), "Global Standard" |
| Thinking before the answer | not named | effort "medium", sent with every call |
| Longest reply | not named | 8,192 tokens, thinking included |
| Temperature, repeats | the model's default, 3 repeats | unchanged |

**Reason.** The Featherless subscription ended before any arm ran. The owner's Azure student account is the only service available. Among the models it offers there, `gpt-oss-120b` was chosen before any reply was seen, because its weights are open (Apache 2.0) and because Azure is listed as closing it only on 15 September 2027. The other candidates close earlier: Phi-4 on 17 January, Llama 3.3 70B on 3 February, Mistral Small on 15 February and `gpt-4.1-mini` on 14 April 2027.

No temperature and no seed are sent. The model name that the service returns, the date, the tokens and the reason why a reply ended are saved for every call. Thinking text is kept only locally. It is never scored.

Every arm uses the same model and settings. No other model or service is used when this one fails; the run stops.

## 2. Arm C (D79-54)

D79 drops the long-context arm because the law text does not fit into 32,000 tokens. That reason is no longer right: the new model takes 131,072 tokens. The arm stays dropped for another reason. The law text has 472,393 characters. That is an estimated 105,000 to 135,000 tokens, which leaves too little safe room for the question, the thinking and the answer. It was also the first arm on the owner's list of cuts.

## 3. What the service may keep (D79-55)

This replaces the sentence in D79 section 11 about prompts not being logged. Microsoft's documentation says: prompts and replies are not used to train models. Prompts that its abuse check flags may be stored and read by authorised Microsoft staff. With "Global" deployments a prompt may be processed in any region where the model runs.
Source, page as stored on 20 December 2026: https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy
TEST questions are still sent only in the final run.

## 4. Blocked replies (P11b-48)

The service has a content filter. If it blocks a prompt or a reply, the reply counts as empty. The normal rule follows: one second try, then CHECK_FAILED (silence). Blocked calls and replies cut at the token limit are counted and reported per arm.

## 5. Passages and search

- **Setting.** The comparison of D79 section 2 was run on DEV without a model. 250 words and 5 places won: 26 of the 29 tuning phrases are inside B's passages (`divergence/bench/audit/2026-12-29_dev_search.json`).
- **Cutting (D79-45).** The newest version of a section is cut into passages. The cut marks are then carried to the older versions along the words they share. A piece longer than 1.5 times the size is split, and the extra piece becomes its own place. Cutting each version alone was tried on invented text; the cuts drifted apart.
- **Order of places (D79-46).** A place gets the best score that any of its printed versions reaches. All arms use this order. An arm skips places it may not see and takes the next one.
- **Start date (D79-47).** If a change worked back in time, the passage shows the date from which it works, as in the version table. This concerns one text: 1961 Act, section 158B, third version, shown with 1 February 2025.
- The search uses BM25 with k1 = 1.2 and b = 0.75. The searched text is the passage and one line with Act, section and heading. The words of the question that state the date or year are left out of the search.
- In the prompt the best place comes first. Inside a place the oldest version comes first.

## 6. Reading a reply

- A reply may carry bold marks, list signs or a code fence. A quote that begins with a quotation mark ends at its last quotation mark that stands at the end of a line. Text after it is ignored. The quote itself must still be exact.
- The second try names only the check that failed: form, quote, or Yes/No, in this order. It says nothing about the content.

## 7. Scoring details

- **Numbers (D79-48).** Rates are compared with rates, amounts with amounts, dates with dates. A contradiction exists when, for at least one kind, both the gold phrases and the answer have values and none is equal. Dates that stand in the question are ignored in the answer. Of a range such as "10-20%" only the upper end is read.
- **Durations (D79-50).** "Six years" is not compared. The scorer counts how often this could matter.
- **Pieces that touch (D79-49).** Two quoted pieces touch when only spaces or line breaks stand between them in the same law record.
- **Long gold phrases.** A phrase of more than 180 words also counts as covered when the quotes hold it completely. For the 180-word rule it is enough that each counted quote has one place inside the phrase.

## 8. What is published for DEV

D79 section 13 lists the Yes/No word of each reply among the committed data. For DEV it is left out until the verdict files are published after the results, because word and score together would give the verdict away. Everything else is committed as listed.

## 9. Known limits

- A reply that quotes the same word 180 times can cover a gold phrase of more than 180 words. D79 counts words, so this rule is kept.
- A wrong duration with a right quote is marked right.
- DEV has 29 tuning phrases. The passage setting may partly be luck.
- The model knows texts up to about mid 2024. It may know parts of the 1961 Act by heart. The closed-book row measures this.

## 10. Still to come before the freeze

The side rows of D79 section 9, the closed-book check, and the owner's blind marking of DEV replies when B, D and E exist. Any further change goes into a new dated file.
