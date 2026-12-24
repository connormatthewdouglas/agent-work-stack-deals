"""Declarative verified GPU provider true-cost fields (egress, storage, billing increment).

Loads data/gpu_true_cost.json (the 11 providers with 3/3 official-page verification from
Delve's 2026-12-24 audit). Unverified providers are never fabricated or extrapolated:
unknown stays unknown.

Additive-only: attaches doc["extras"]["true_cost"] (which core.gpu.build_rates passes
through verbatim to vendors[].extras.true_cost in api/v1/gpu-prices.json without touching
core/) and record-level numeric egress_usd_per_gb, storage_usd_per_gb_month, and
billing_increment_seconds on verified vendors' records. Existing timestamps (checked_at,
verified_at), quotes, prices, billing_granularity, and prose extras are never modified.
"""
from __future__ import annotations

import copy
import json
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "data" / "gpu_true_cost.json"
PRICING_DIR = ROOT / "data" / "gpu_pricing"

NUMERIC_RECORD_KEYS = (
    "egress_usd_per_gb",
    "storage_usd_per_gb_month",
    "billing_increment_seconds",
)

EXTRAS_KEYS = (
    "egress_usd_per_gb",
    "egress_free_gb",
    "egress_unit_note",
    "storage_usd_per_gb_month",
    "ephemeral_storage_included",
    "billing_increment_seconds",
    "min_billing_seconds",
    "min_billing_usd",
    "source_url",
    "checked_at",
    "evidence",
)


@lru_cache(maxsize=4)
def load_config(path: Path | None = None) -> dict:
    p = path or CONFIG_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def provider_spec(vendor: str | None, path: Path | None = None) -> dict | None:
    if not vendor or not isinstance(vendor, str):
        return None
    providers = load_config(path).get("providers") or {}
    spec = providers.get(vendor)
    return copy.deepcopy(spec) if isinstance(spec, dict) else None


def provider_extras_true_cost(vendor: str | None, path: Path | None = None) -> dict | None:
    """Return the verified extras.true_cost payload for a provider, or None if unverified."""
    spec = provider_spec(vendor, path)
    if spec is None:
        return None
    return {k: copy.deepcopy(spec[k]) for k in EXTRAS_KEYS if k in spec}


def record_true_cost_fields(vendor: str | None, path: Path | None = None) -> dict:
    """Return verified numeric record-level true-cost keys, or {} if unverified."""
    spec = provider_spec(vendor, path)
    if spec is None:
        return {}
    return {k: spec[k] for k in NUMERIC_RECORD_KEYS if spec.get(k) is not None}


def apply_to_doc(doc: dict, path: Path | None = None) -> tuple[dict, bool]:
    """Pure transform: attach verified true_cost fields to a vendor doc without touching timestamps.

    Returns (new_doc, changed). Unverified vendors are returned unchanged with changed=False.
    """
    vendor = doc.get("vendor")
    tc_extras = provider_extras_true_cost(vendor, path)
    if tc_extras is None:
        return doc, False
    rec_fields = record_true_cost_fields(vendor, path)
    out = copy.deepcopy(doc)
    extras = out.setdefault("extras", {})
    changed = extras.get("true_cost") != tc_extras
    if changed:
        extras["true_cost"] = tc_extras
    for r in out.get("records") or []:
        for k, val in rec_fields.items():
            if r.get(k) != val:
                r[k] = val
                changed = True
    return out, changed


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in args
    check = "--check" in args
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from core.gpu import record_problems

    updated: list[str] = []
    problems_all: list[str] = []
    for p in sorted(PRICING_DIR.glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        new_doc, changed = apply_to_doc(doc)
        if not changed:
            continue
        probs = record_problems(new_doc)
        if probs:
            problems_all.extend(f"{p.name}: {x}" for x in probs)
            continue
        updated.append(p.name)
        if not dry and not check:
            p.write_text(json.dumps(new_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if problems_all:
        for msg in problems_all:
            print(f"ERROR: {msg}", file=sys.stderr)
        return 1
    if check and updated:
        print(f"OUT OF SYNC ({len(updated)} files): {', '.join(updated)}", file=sys.stderr)
        return 1
    mode = " (dry run)" if dry else (" (check ok)" if check else "")
    print(f"true_cost applied to {len(updated)} vendor file(s){mode}: {', '.join(updated)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
