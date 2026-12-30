"""P11e: single gold-record selector for the oracle arm (D79 amendment 6, section 3).

This module is the ONLY code on the run path allowed to read an item's gold_record_id.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping

from divergence.bench_arms import load_records
from divergence.bench_passages import is_printed_record


def oracle_visible(
    item: Mapping,
    *,
    printed_ids: Collection[str] | None = None,
) -> frozenset[str]:
    """Return frozenset({gold_record_id}) for an answerable item with a printed gold record."""
    if not isinstance(item, Mapping):
        raise TypeError("oracle_visible expects an item mapping")
    if bool(item.get("should_abstain")):
        raise ValueError("oracle cannot run on a should-abstain item")
    gold_id = item.get("gold_record_id")
    if not isinstance(gold_id, str) or not gold_id.strip():
        raise ValueError("oracle item has no gold_record_id")
    if printed_ids is None:
        valid_ids = {
            rid
            for rid, rec in load_records().items()
            if is_printed_record(rec)
        }
    else:
        valid_ids = set(printed_ids)
    if gold_id not in valid_ids:
        raise ValueError(f"oracle gold_record_id is not a printed version: {gold_id!r}")
    return frozenset({gold_id})
