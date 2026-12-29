# D79 amendment 5: details of the arms D, E and "B + rules"

Date: 29 December 2026. Approved by the owner on this date.
It adds to the four amendments of the same date. Those files and `DECISION-D79.md` stay as they are.

**State at this time:** arm B has run on DEV with prompt versions 1 and 2. **Arms D and E and the row "B + rules" have never run or been scored.** TEST is sealed. Nothing is frozen yet.

These points are gaps in D79, not repairs after a result. They were found by comparing the rules with the public law records and the public DEV questions, without a model.

## 1. The last day that arm D shows (D79-62)

D79 says that D shows the last day on which a version was in force. For one text the stored end is not that day: section 158B of the 1961 Act, second version. Its stored end is 29 March 2025, but the third version works back to 1 February 2025. With the stored end, D would show two versions as valid at the same time.

**The rule now.** The last day is the day before the earlier of these two: the stored end of the version, and the day from which the version that replaces it counts. For section 158B, second version, this is 31 January 2025. For all other printed versions nothing changes. `statute_lookup` changes from one version to the next on the same days.

**The wording.** Only for arm D, code adds the end to the line above each passage:

- `in force from 1 April 2025 to 31 March 2026`
- `in force from 1 April 2026, no end date known on 15 November 2026`

The prompt file is the same for every arm.

## 2. What arm E does with a section that is not clear (D79-63)

For each section of the Act, E keeps the version that `statute_lookup` returns. When it returns none, because the version table is not clear for that day or has no version for it, E leaves this section out and searches the others. E is silent only when no section is left.

## 3. The code that arm E gives when it is silent (D79-64)

In this order:

1. no date and no year in the question: `NO_DATE`
2. date after 15 November 2026: `BEYOND_CORPUS`
3. no section is left, and the Act had ended or had not started: `NOT_IN_FORCE`
4. no section is left for another reason, for example a day before the texts in the corpus begin: `UNCLEAR`

The code matters only for the side row "right reason to abstain". It never changes ER.

When E is silent by code, no model is called. The three repeats are then equal.

## 4. "B + rules" (D79-65)

- The three rules are tried in the order of D79. Rule 3 needs exactly one Act; if the question names both Acts or none can be read, it does not fire.
- When a rule fires, the saved reply of B is replaced, whatever it was: an answer, a silence or a failed check. The codes are `NO_DATE`, `BEYOND_CORPUS` and `NOT_IN_FORCE`.
- The row is computed from a saved run of B. The result file names that run.

## 5. DEV

The comparison of E and D on DEV is shown only with the note "for tuning, not a result". No arm is changed because of it. A real program error may be repaired; each repair is written down.
