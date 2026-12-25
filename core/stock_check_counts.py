"""P115 (rivetquill): distinct stock-check counts beside row counts, and a term filter applied before
the cheapest row per stock check is chosen.

Distinct stock checks: rows that share one stock_check_request_id are one observation (one stock check).
A row without a request id cannot be tied to a check, so it is never counted as a check and never merged
with another row; it is counted in rows_without_request_id. When rows exist but none carries a request id,
distinct_stock_checks is null with a reason, never 0.

Term filter: term selects rows by billing term before anything picks the cheapest row per stock check, so a
24-month commitment rate can never stand in for an on-demand quote. Display and filtering only: default
ranking, defaults and existing fields are unchanged when term is omitted.
"""
from __future__ import annotations

import re

from .deals import DealError, tier_class

OUTCOMES = ("ok", "failed", "stale", "never_checked", "unknown")
TERMS = ("on_demand", "reserved", "1_month", "3_month", "6_month", "12_month", "24_month")
RESERVED_TERMS = TERMS[1:]
BASIS = "stock_check_request_id"
RULE = ("Rows sharing one stock_check_request_id are one stock check (one observation). Rows without a "
        "stock_check_request_id are not counted as checks; see rows_without_request_id.")
NULL_NONE_RECORDED = "no_stock_check_request_id_recorded"
NULL_NO_ROWS = None

_COMMIT = re.compile(r"^\s*(\d{1,2})[- ]month commitment\s*$", re.I)
_MONTH_RESERVED = re.compile(r"^\s*(\d{1,2}) Month \(reserved\b.*\)\s*$")


def term_months(tier: str | None) -> int | None:
    """Commitment length in months read only from an explicit tier label, else None (never guessed)."""
    t = tier or ""
    for rx in (_COMMIT, _MONTH_RESERVED):
        m = rx.match(t)
        if m and int(m.group(1)) > 0:
            return int(m.group(1))
    return None


def validate_term(term, error=DealError):
    if term is None:
        return None
    if not isinstance(term, str) or term not in TERMS:
        raise error("invalid_argument", f"term must be one of {list(TERMS)} (got {term!r})")
    return term


def term_selects_reserved(term: str | None) -> bool:
    return term in RESERVED_TERMS


def row_matches_term(row: dict, term: str | None) -> bool:
    if term is None:
        return True
    tc = tier_class(row)
    if term == "on_demand":
        return tc == "on-demand"
    if tc != "reserved":
        return False
    if term == "reserved":
        return True
    want = int(term.split("_", 1)[0])
    return term_months(row.get("tier")) == want


def split_by_term(rows: list, term: str | None) -> tuple[list, list]:
    keep, drop = [], []
    for r in rows:
        (keep if row_matches_term(r, term) else drop).append(r)
    return keep, drop


def _rid(rec: dict):
    rid = rec.get("stock_check_request_id")
    return rid if isinstance(rid, str) and rid.strip() else None


def _outcome(rec: dict) -> str:
    oc = rec.get("stock_check_outcome")
    return oc if oc in OUTCOMES else "unknown"


def counts_for(receipts: list[dict]) -> dict:
    """Distinct stock-check counts for one set of rows, each given as its stock-check receipt."""
    receipts = [r for r in receipts if isinstance(r, dict)]
    row_count = len(receipts)
    with_id = [r for r in receipts if _rid(r)]
    without = [r for r in receipts if not _rid(r)]
    ids = {_rid(r) for r in with_id}
    if row_count == 0:
        distinct, reason = 0, None
    elif not ids:
        distinct, reason = None, NULL_NONE_RECORDED
    else:
        distinct, reason = len(ids), None
    by_outcome = {}
    rows_by_outcome = {}
    without_by_outcome = {}
    outcome_reason = {}
    for oc in OUTCOMES:
        rows_oc = [r for r in receipts if _outcome(r) == oc]
        ids_oc = {_rid(r) for r in rows_oc if _rid(r)}
        rows_by_outcome[oc] = len(rows_oc)
        without_by_outcome[oc] = sum(1 for r in rows_oc if not _rid(r))
        if not rows_oc:
            by_outcome[oc] = 0
        elif not ids_oc:
            by_outcome[oc] = None
            outcome_reason[oc] = NULL_NONE_RECORDED
        else:
            by_outcome[oc] = len(ids_oc)
    return {
        "row_count": row_count,
        "rows_with_request_id": len(with_id),
        "rows_without_request_id": len(without),
        "distinct_stock_checks": distinct,
        "distinct_stock_checks_null_reason": reason,
        "distinct_stock_checks_complete": row_count == 0 or not without,
        "distinct_stock_checks_by_outcome": by_outcome,
        "distinct_stock_checks_by_outcome_null_reason": outcome_reason,
        "rows_by_outcome": rows_by_outcome,
        "rows_without_request_id_by_outcome": without_by_outcome,
        "basis": BASIS,
    }


def receipt_of(row: dict, now=None, from_rates: bool = True) -> dict:
    """Tool-clock stock-check receipt for a feed rate (same helper the tool rows use)."""
    from .check_receipt import tool_stock_receipt
    av = row.get("availability") if isinstance(row.get("availability"), dict) else {}
    src = {"availability": av}
    try:
        return tool_stock_receipt({}, row, src, now, from_rates=from_rates)
    except Exception:  # noqa: BLE001 - fall back to the published receipt; never invent an id
        return {k: row.get(k) for k in ("stock_check_outcome", "stock_check_request_id")}


def cheapest_per_stock_check(rows: list[dict], receipts: list[dict], price_key: str = "hourly_equiv_usd") -> tuple[list, int]:
    """One cheapest row per distinct stock_check_request_id, over rows ALREADY filtered by term.

    Rows without a request id are not grouped (they cannot be tied to a check); their count is returned.
    """
    from .ids import rate_id
    groups: dict[str, list] = {}
    no_id = 0
    for r, rec in zip(rows, receipts):
        rid = _rid(rec)
        if rid is None:
            no_id += 1
            continue
        groups.setdefault(rid, []).append((r, rec))
    out = []
    for rid, members in groups.items():
        def price(m):
            v = m.get(price_key)
            return v if isinstance(v, (int, float)) else float("inf")
        best, rec = min(members, key=lambda m: (price(m[0]), m[0].get("advertiser") or "", m[0].get("tier") or ""))
        tc = tier_class(best)
        out.append({
            "stock_check_request_id": rid,
            "rows_in_check": len(members),
            "vendor": best.get("advertiser") or best.get("vendor"),
            "gpu": best.get("gpu"),
            "tier": best.get("tier"),
            "tier_class": tc,
            "term_months": term_months(best.get("tier")) if tc == "reserved" else None,
            "hourly_usd": best.get(price_key) if isinstance(best.get(price_key), (int, float)) else None,
            "rate_id": rate_id(best),
            "stock_check_outcome": rec.get("stock_check_outcome"),
        })
    out.sort(key=lambda x: (x["hourly_usd"] is None, x["hourly_usd"] or 0, x["vendor"] or "", x["stock_check_request_id"]))
    return out, no_id


def term_disclosure(term: str | None, excluded_by_term: int, excluded_unknown_term: int, kept: int,
                    overrides_default_tier_filter: bool) -> dict:
    note = None
    if term is not None and kept == 0:
        note = (f"No tracked row matches term={term}; {excluded_by_term} row(s) were left out by the term filter. "
                "No other term is substituted.")
    elif term is not None:
        note = f"term={term} applied before ranking and before the cheapest row per stock check is chosen."
    return {
        "term": term,
        "term_filter_applied": term is not None,
        "excluded_by_term": excluded_by_term,
        "excluded_term_length_unknown": excluded_unknown_term,
        "term_overrides_default_tier_filter": bool(overrides_default_tier_filter),
        "supported_terms": list(TERMS),
        "term_filter_note": note,
    }


def unknown_term_count(dropped: list[dict], term: str | None) -> int:
    """Reserved rows left out by a month term because their commitment length is not stated in the label."""
    if term is None or term in ("on_demand", "reserved"):
        return 0
    return sum(1 for r in dropped if tier_class(r) == "reserved" and term_months(r.get("tier")) is None)
