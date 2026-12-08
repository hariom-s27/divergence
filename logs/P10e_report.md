# P10e report

8 Dec 2026

## PLAIN SUMMARY

- **WHAT HAPPENED** — Part A added `key_incomplete` for keys that are true but omit part of what the question asks. Part B added Python 3.10 and 3.14 to CI. Part C added the owner's rights notice and updated the README license line.
- **WHAT IT MEANS** — The scorer reports incomplete keys separately while counting them as key errors. The CI matrix checks the feature branch on both Python versions.
- **PROBLEMS** — The in-repo pytest temporary directory caused one additional skip. PyYAML was unavailable locally. Gate 0 reported seven warnings and zero blockers.
- **DECISION NEEDED** — None. Part C is ready for the owner to commit.
- **NEXT MESSAGE** — `Part C committed.`

## Decisions applied

- L12 added `key_incomplete` as an adjudication reason class.
- H-03 added the Python 3.10 and 3.14 CI matrix with `fail-fast: false` and `actions/setup-python@v6`.
- H-01′ and P10e-08, approved on 8 Dec 2026, authorize the exact `LICENSE` notice and the corresponding `README.md` line. H-01 MIT was replaced by H-01′.

## Part A checks

`44bc9a4` added the reason class and one regression test. `counts_reason_class` reports `key_incomplete` separately. The key error rate still uses `KEY_WRONG / n_audited`.

| Check | Result |
| --- | --- |
| `python -m pytest -p no:cacheprovider -q` | LOCAL — 967 passed, 2 skipped. The owner accepted this count. |
| `python -m pytest -p no:cacheprovider -q -rs` | LOCAL — 967 passed, 2 skipped. The explicit local evidence test and the Git work tree check were skipped. |
| `python -m pytest -p no:cacheprovider -v tests/test_bench_labels.py -k key_incomplete` | LOCAL — `test_score_key_incomplete_reason_class` passed. |
| `python -m flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics` | LOCAL — `0`. |
| `python corpus_hash.py --verify` from `divergence/` | LOCAL — all 17 frozen hashes matched. |
| `python gate0_check.py` from `divergence/` | LOCAL — 0 blockers and 7 warnings, the same counts as [P10c](P10c_report.md). |

> with basetemp inside the repo, test_v14_not_a_git_repo_warn skips (location), so the local count was 967 passed, 2 skipped

## Part B checks

`7e55edb` added the CI matrix to `.github/workflows/python-package-conda.yml`. The workflow diff matched the approved patch. The local YAML parse could not run because PyYAML was unavailable.

CI #135 green (owner screenshot, LOCAL); per-job view not captured

## Part C text

`LICENSE`

```text
Copyright (c) 2026 Hariom Singh and contributors. All rights reserved.
No licence is granted. You may read this repository; any other use needs written permission from the owner.
Statute text and benchmark data are not covered by this notice.
```

The `## License` section of `README.md` now reads `No licence yet: all rights reserved. See [LICENSE](LICENSE).`

## SELF-AUDIT

- Part A and Part B were committed by the owner. Part C covers `LICENSE`, `README.md`, and this report.
- The Part A corpus hash verification passed. The frozen corpus, replay cache, runs, and sealed TEST data were untouched. Replay was left to CI, and individual CI step results were not captured locally.
- Part C changed documentation only. The owner accepted the extra location-dependent skip. The PyYAML check was unavailable in Part B.
- The agent made no commits, pushes, network requests, or model calls. Total cost ₹0.
