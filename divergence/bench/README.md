# divergence/bench — dated-statute benchmark (P10)

Contrast-pair questions about which version of an Income-tax Act provision applies on a
date or tax year, and when a model should abstain. Gold comes from deterministic code
(`divergence.statute_lookup.lookup` at `as_known_on` 2026-11-15), never from a model.

## Files

| path | public? | what |
|---|---|---|
| `SPEC-v1.json` | yes | seed, window, split sizes, strata quotas, per-unit cap, abstain class map |
| `schema/bench_item.schema.json` | yes | JSON Schema (draft 2020-12) for one item |
| `slots/SLOTS-v1.csv` | yes | sampled slots: one row per side (`a`/`b`/`single`), metadata and gold only |
| `slots/SLOTS-v1.summary.json` | yes | counts per split/stratum/unit, abstain share, reserves, excluded gaps |
| `items/DEV.jsonl`, `items/DEV.status.csv` | yes | DEV items (no nugget text) and slot status |
| `audit/*.json` | yes | audit results: ids, codes, counts and hashes only |
| `_local/drafts/` | **no** (git-ignored) | your draft CSVs |
| `_local/items/TEST.jsonl`, `TEST.status.csv` | **no** | TEST items; only their hash is published with the seal |
| `_local/nuggets/<split>.jsonl` | **no** | nugget phrases (copied law text) |
| label packs, `settle.csv`, returned sheets (under `_local/`) | **no** | questions, law text, keys and answers |
| verdict files for TEST and DEV (under `_local/`) | **no** | yes/no verdicts and a random secret |
| `_local/scratch/` | **no** | helper scripts and scratch output |
| `TEST-SEAL.json` | yes, once sealed | hashes of the TEST, DEV and verdict files, item and key counts |
| `d79_facts.json` | yes | deterministic D79 counts, definitions and source SHA-256s (no TEST identifiers) |
| `audit/2026-12-28_d79_simulation.json` | yes | 10,000-round D79 Annex A power and ±0.15 equivalence-interval simulation |
| `prompts/prompt_v<N>.json` | yes | the shared prompt, one file per version; its hash stands in every run |
| `dev_runs/<name>.json` | yes | DEV runs for tuning, not results: scores, counts and hashes, no law text, no reply text |
| `audit/2026-12-29_dev_search.json` | yes | search setting chosen on DEV without a model |
| `audit/2026-12-31_p11f_marking_seal.json` | yes | blind marking: counts and hashes of the local key and pages, made before the marking |
| `audit/2026-12-31_p11f_marking_lock_<marker>_step<1 or 2>.json` | yes | blind marking: hashes of the seal, the locked marks and the files of step 2, one file per lock |
| `audit/2026-12-31_p11f_marking_result.json` | yes | blind marking: counts, fractions and hashes after both steps are locked |

Never put statute text into a public file. Nugget phrases live only under `_local/`.

## Strata

- `version_lookup`: the same section on two dates that fall under different versions (both answerable).
- `proviso_condition`: the same frame as version_lookup, but the question must turn on a proviso or
  condition. A person checks this; if the record has none, mark the slot `unusable` (see below).
- `cross_act_counterpart`: a 1961 section before 1 April 2026 and its 2025 counterpart (MAPPING.csv) after.
- `cross_year_change`: the same section in two adjacent tax years with different gold.
- `abstain_boundary`: two dates on either side of a boundary where exactly one side must abstain
  (commencement, repeal, repeal day, horizon).
- `undated`: a single question with no date or tax year (always `underspecified_intent`).

Abstain category = the spec's class map applied to `reason_class()` of each gold reason. The priority is
false_premise > stale > answer_unknown > underspecified_intent. Intervals with before_coverage,
unknown_enactment_date or unprinted_intermediate are excluded from the frame.

## Writing items

1. Copy the slot ids you are working on into a draft CSV in `_local/drafts/`, with columns:
   `slot_id, side, status, unusable_reason, question, author, notes,`
   `nugget_phrase_1..3, nugget_occurrence_1..3, nugget_match_1..3, quotes_gazette_1..3`.
   - `side`: `a`, `b` or `single`, exactly as in SLOTS-v1.csv. Write both sides of a pair.
   - `question`: dated sides must name the date (e.g. "1 May 2025") or the tax year ("tax year 2024-25");
     undated questions must name neither. Bare years such as "Income-tax Act, 1961" are fine.
     The question must also name the time basis of the gold (rule R16, P10b-D2):
     - `as_of` sides: "As in force on D Month YYYY, …" with the slot's own date, day without a leading
       zero and the month in English words (e.g. "As in force on 5 September 2025, …"). Gold is the text
       in force on that date, not the version that governs income earned on it.
     - 1961 Act `tax_year` sides: "previous year X (assessment year X+1)", e.g.
       "For previous year 2024-25 (assessment year 2025-26), …". The slot's tax year is the financial-year
       (previous-year) label used by `statute_schema.tax_year_bounds`.
     - 2025 Act `tax_year` sides keep "tax year X"; undated sides are not affected.
   - Nuggets: an exact phrase from the body of the slot's `gold_record_id` (abstain sides have none).
     If the phrase occurs more than once, set `nugget_occurrence_n` (1-based). `nugget_match_n` is
     exact, regex or numeric. Set `quotes_gazette_n` true only if the phrase deliberately quotes a span
     listed in BODY-CAVEATS.csv.
   - `author`: owner (default) or claude-draft. A TEST item must have author owner.
   - `notes`: write what you like in the draft. The build copies only these tags into the item:
     `no-change`, `not-for-tuning`, `same-change-as T-###` and `same-change-as T-R##`, each as a whole
     token. Minutes and remarks stay in the draft, which is never changed. The build prints how many
     items carry each kind of tag and from how many items free text was left out.
2. Build (local bodies required):
   `python -m divergence.bench_build --draft divergence/bench/_local/drafts/dev.csv --created 2026-11-22`
   The command refuses to overwrite existing outputs unless you add `--force`. Errors name slot ids only.
3. Validate:
   `python -m divergence.bench_validate --items divergence/bench/items/DEV.jsonl --partial`
   Drop `--partial` once every slot of the split has been written. Exit 1 means at least one rule failed.
   Rules R01–R16. R09 checks nugget spans against BODY-CAVEATS.csv rows that have offsets; rows without
   offsets (`label_gap`, by design) carry no span and are skipped (counted in the R09 note).
4. Check the keys (local bodies required):
   `python -m divergence.bench_keycheck --items divergence/bench/items/DEV.jsonl`
   Prints item ids and codes, never text. Exit 1 if a blocking code was found.
   - Blocking: `NO_KEY`, `TOO_MANY_KEYS`, `KEY_ON_ABSTAIN`, `AUTHOR` (a TEST item not by the owner),
     `NOTES_TEXT` (notes hold more than the tags), `NOT_EXACT`, `BAD_SPAN`, `CUT_START` and `CUT_END`
     (the key begins or ends inside a word).
   - Warnings to look at: `SMALL_WORD` (the key ends in a word like "of"), `LINE_CUT` (the sentence goes on
     in the next line), `NOT_BEFORE` (a word like "not" stands right before the key), `REPEATED` (the
     phrase stands more than once in the body).

## Yes/no verdicts (P10f)

An answerable item needs a yes/no verdict if the first asking word of its question is a yes/no word
(rule `first-asking-word-v1`; the word lists are in `bench_verdict.py`). Two people answer separately.

1. `python -m divergence.bench_verdict --make --items ITEMS --out DIR [--keycheck-ids id,id,...]`
   writes one pack into a new folder under `_local/`: `verdict.csv` (question and date, no key),
   `texts/` (the section text) and, with `--keycheck-ids`, `keycheck.csv` (with the keys).
   The second person gets this one pack, fills `verdict.csv` first and opens `keycheck.csv` only after
   that, because it shows the keys.
   - `verdict`: `yes`, `no`, `depends` (needs a `reason`) or `not_yes_no`.
   - `key_ok`: `yes` or `no` (`no` needs a `reason`).
   - Leave `item_id` and `row_code` as they are. The code ties an answer to the question and the law text,
     in `keycheck.csv` also to the key positions; if any of these changed, the sheet is refused.
   - Sheets may come back as UTF-8 or Windows-1252, with extra columns.
2. `--compare --items ITEMS --a CSV --b CSV --out settle.csv` writes the rows on which the two differ or one
   said `depends`. Settle them together: fill `final` (`yes`, `no` or `not_yes_no`) and `final_reason`.
   If the answer still depends, the question is unclear: rewrite it before the seal.
3. `--final --items ITEMS --a CSV --b CSV --settle settle.csv --out FILE [--audit JSON]` writes the verdict
   file. It is bound to the hash of the items file, so make it after the last build. The audit file holds
   counts only.
4. `--keycheck-score --items ITEMS --sheet CSV --keycheck-ids id,id,... --out JSON` counts the key answers.
   Give the same ids as in `--make`; a missing row is refused.

The tool never prints how many verdicts are yes or no. Each verdict file holds a random secret: without it,
the published hash could be used to test guesses of the answers.

## Clock audit (P10b-D3)

`python -m divergence.bench_clock_audit` compares, for every 1961 slot side with a date, the record
`lookup()` returns by date with the one it returns by the financial year containing that date, and
writes counts, ids and record ids (no text) to `audit/2026-11-21_clock_audit.json`. It refuses to
overwrite an existing file or to write under `divergence/runs/`.

### Unusable slots and reserves

If a slot cannot be written honestly (e.g. no proviso exists), set `status` = `unusable` and
give an `unusable_reason` on that slot's row. The build then activates the next reserve slot
(`T-R..`/`D-R..`) of the same stratum and split in order, skipping any reserve that would break
the TEST per-unit cap. Then write the activated reserve's rows. Never pick reserves by hand.

## Checks

- `python -m divergence.bench_slots --spec divergence/bench/SPEC-v1.json --out divergence/bench/slots/SLOTS-v1.csv --check`
  recomputes the slots and compares them with the committed file (CI runs this step).
- Bench files are LF on every platform (`.gitattributes`: `divergence/bench/** text eol=lf`).

## Seal (P10f)

Commit the final `items/DEV.jsonl` first. Then the owner runs, once with `--dry-run` and once without:

    python -m divergence.bench_seal --seal divergence/bench/_local/items/TEST.jsonl \
        divergence/bench/_local/nuggets/test.jsonl --draft TEST_DRAFT_CSV --test-verdicts FILE \
        --dev-items divergence/bench/items/DEV.jsonl --dev-verdicts FILE --dry-run

Eight locks are checked, and each one is printed as OK or FAILED with ids or codes:

| lock | holds if |
|---|---|
| `count` | exactly 100 items, all of split test, ids unique |
| `rules` | every validator rule passes; no rule and no key was skipped |
| `keys` | every answerable item has 1 to 3 keys; the nuggets file has one matching line per key |
| `keycheck` | no blocking code from the key check (warnings are printed) |
| `rebuild` | building the draft again gives byte-identical items and nuggets |
| `test_verdicts`, `dev_verdicts` | the verdict file is valid, complete and made for this items file |
| `different_secrets` | the two verdict files have different secrets |

If a lock fails, nothing is written (exit 1). `--dry-run` never writes. An existing seal is never overwritten.

`--check TEST NUGGETS [--test-verdicts FILE] [--dev-verdicts FILE] [--dev-items FILE]` compares every given
file with the seal and names the fields that differ. A file that is not given is not compared.

What is public when:

- With the seal: `TEST-SEAL.json`, with the hashes of the TEST items, nuggets, both verdict files and the
  DEV items, the rule name and the numbers of items and keys. It does not say how many verdicts are yes,
  no or not_yes_no.
- Audit files, once committed: ids, codes, counts and hashes. The verdict audit shows how many candidates
  turned out not to be yes/no questions, but never how many are yes or no.
- After the results (owner decision P10f-18), `TEST.jsonl` (questions and key positions, no law text) and both
  verdict files with their secrets are published, so that anyone can recompute the hashes and the scores.
  Nugget phrases and section texts are law text and stay local in any case.

## D79 facts and simulation (P11a)

- `python -m divergence.bench_d79_facts --write`: checks every `[facts: ...]` count in `divergence/DECISION-D79.md` and writes `d79_facts.json` (refuses to overwrite or write on mismatch).
- `python -m divergence.bench_d79_facts --check`: recomputes all D79 facts and compares against `d79_facts.json` and `divergence/DECISION-D79.md`.
- `python -m divergence.bench_d79_facts --fill --sim divergence/bench/audit/2026-12-28_d79_simulation.json --date YYYY-MM-DD`: fills the date and simulation marks in `divergence/DECISION-D79.md` once (requires `rounds == 10000`, matching `slots_sha256`, no leftover `⟦`/`⟧`, and passing `--check`).
- `python -m divergence.bench_d79_sim --rounds N`: runs the power and interval simulation and prints progress and summary without writing.
- `python -m divergence.bench_d79_sim --write --date YYYY-MM-DD`: runs 10,000 rounds per setting/cell and writes `audit/<date>_d79_simulation.json` (refuses to overwrite or write non-10,000 rounds into `audit/`).

## Arms on DEV (P11b, P11d)

- `bench_passages.py`: builds version-aligned passages, runs BM25 place search, and writes the DEV search report.
- `bench_reader.py`: reads Act, effective date, and search text from a question string only.
- `bench_arms.py`: defines arms B, D and E, computes last in-force days, and selects rule/arm-E abstentions.
- `bench_score.py`: parses, checks, scores, and summarizes replies deterministically (plus `--selftest-dev`).
- `bench_run.py`: builds the prompts of arms B, D and E, runs DEV questions, and scores saved DEV runs.
- Arm D adds each passage's last in-force day; arm E searches only versions `statute_lookup` marks `FOUND` and abstains by code when none remain; "B + rules" replaces a saved arm B reply with `ABSTAIN` when one of the three D79 rules fires.

Commands:

```
python -m divergence.bench_run run --name NAME --questions pilot|tuning --repeats N --prompt 1|2 --arm B|D|E
python -m divergence.bench_run score --name NAME [--write] [--rules]
python -m divergence.bench_score --selftest-dev
```

- `run` without `--live` only prints an estimate and makes no model call.
- `--live` costs money and needs the owner's yes before running.
- Local law text must be on the machine to run or run `--selftest-dev`.
- Rules stand in `divergence/DECISION-D79.md` and its seven amendments (`DECISION-D79-AMENDMENT-2026-12-*.md`).

## Blind marking (P11f)

`bench_marking.py` compares the scorer with people (`divergence/DECISION-D79-AMENDMENT-2026-12-31.md`, sections 1 to 3).

```
python -m divergence.bench_marking make [--dry-run]
python -m divergence.bench_marking demo
python -m divergence.bench_marking lock --marker owner|second --step 1|2 --file PATH
python -m divergence.bench_marking score --second none|step1|both [--write]
```

- `make` writes the pages of step 1, the key and the public seal file. `--dry-run` prints counts and writes nothing.
  Without `--dry-run` it needs a clean `git status`.
- `demo` writes pages with invented questions. `lock --demo` tries the lock on them.
- `lock` refuses an incomplete file and never overwrites one. Locking step 1 writes the page of step 2.
- Each lock also writes a public lock file with hashes. **Commit the lock file before you open step 2 or run `score`.**
- `lock --step 2` and `score` stop if the seal, locked marks, a step 2 key or a step 2 page differ from the lock files.
- `score` needs both locked steps of the owner. `--second` says which steps the second marker has locked: `none`,
  `step1` or `both`. It stops if this does not fit the locks; the result file holds the option.
- Pages, `key.json`, marks and notes stay in `_local/marking/` (git-ignored): they hold law text, questions and
  answers. The public files (seal, locks, result) hold counts, fractions and hashes only.
- Do not open the key, run files or reports before step 1 is locked.
