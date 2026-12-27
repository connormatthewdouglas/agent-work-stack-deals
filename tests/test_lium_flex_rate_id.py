"""Lium flex rate_id collision (live lium-collect hard gate, 2026-12-27): Lium's on-demand "Marketplace flex node (...)"
tier has tier class "marketplace", the same class as "Marketplace secure node". With the same GPU, VRAM and GPU count,
both offers hashed to one rate_id (B300 288 GB 8x: r_e676d68938e6). Flex rows now carry a "lium-flex" identity marker;
every previously published rate_id, including secure's r_e676d68938e6, stays the same."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import gpu_history as H  # noqa: E402
from core.deals import tier_class  # noqa: E402
from core.ids import commitment_term, is_lowest_minimum_bill, rate_id, rate_identity  # noqa: E402

FLEX = ("Marketplace flex node (on-demand; provider cannot reclaim it; may move to other GPUs of the same model "
        "and count, with a short break)")
FLEX_MIN_BILL = FLEX[:-1] + "; lowest minimum bill)"
SECURE = "Marketplace secure node"
SECURE_MIN_BILL = "Marketplace secure node (lowest minimum bill)"

B300_SECURE_ID = "r_e676d68938e6"
H200_SECURE_8X_ID = "r_a13ff20f80e0"

# Lium rows exactly as staged in the failed lium-collect snapshot of 2026-12-27 (identity fields only).
QUARANTINED_LIUM_ROWS = [
    {"vendor": "Lium", "gpu": "A100 SXM", "tier": "Marketplace secure node", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "B200", "tier": "Marketplace spot node (interruptible)", "vram_gb": 180, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "B300", "tier": FLEX, "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "B300", "tier": "Marketplace secure node", "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "B300", "tier": "Marketplace spot node (interruptible)", "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H100 PCIe", "tier": "Marketplace secure node", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H100 SXM", "tier": "Marketplace secure node", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H100 SXM", "tier": "Marketplace spot node (interruptible)", "vram_gb": 80, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H100 SXM", "tier": "Marketplace spot node (interruptible; lowest minimum bill)", "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H200 NVL", "tier": "Marketplace secure node", "vram_gb": 141, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H200", "tier": FLEX, "vram_gb": 141, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H200", "tier": "Marketplace secure node", "vram_gb": 141, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "H200", "tier": "Marketplace spot node (interruptible)", "vram_gb": 141, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "L40S", "tier": "Marketplace secure node", "vram_gb": 48, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 3090", "tier": "Marketplace secure node (lowest minimum bill)", "vram_gb": 24, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 3090", "tier": "Marketplace secure node", "vram_gb": 24, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 3090", "tier": "Marketplace spot node (interruptible)", "vram_gb": 24, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 4090", "tier": "Marketplace secure node", "vram_gb": 24, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 4090", "tier": "Marketplace spot node (interruptible)", "vram_gb": 24, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 4090", "tier": "Marketplace spot node (interruptible; lowest minimum bill)", "vram_gb": 24, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 5090", "tier": "Marketplace secure node (lowest minimum bill)", "vram_gb": 32, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 5090", "tier": "Marketplace secure node", "vram_gb": 32, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 5090", "tier": "Marketplace spot node (interruptible)", "vram_gb": 32, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 5090", "tier": "Marketplace spot node (interruptible; lowest minimum bill)", "vram_gb": 32, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX 6000 Ada", "tier": "Marketplace secure node", "vram_gb": 48, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX A6000", "tier": "Marketplace secure node (lowest minimum bill)", "vram_gb": 48, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX A6000", "tier": "Marketplace secure node", "vram_gb": 48, "gpu_count": 2, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX A6000", "tier": "Marketplace spot node (interruptible)", "vram_gb": 48, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX PRO 6000 Server", "tier": "Marketplace secure node (lowest minimum bill)", "vram_gb": 96, "gpu_count": 1, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX PRO 6000 Server", "tier": "Marketplace secure node", "vram_gb": 96, "gpu_count": 8, "billing_unit": "hourly"},
    {"vendor": "Lium", "gpu": "RTX PRO 6000 Server", "tier": "Marketplace spot node (interruptible)", "vram_gb": 96, "gpu_count": 1, "billing_unit": "hourly"},
]


def _row(gpu, tier, vram, count, vendor="Lium"):
    return {"vendor": vendor, "gpu": gpu, "tier": tier, "vram_gb": vram, "gpu_count": count, "billing_unit": "hourly"}


def _previous_rate_id(row: dict) -> str:
    """The rate_id formula as published before the Lium flex marker (plus the retired-Runcrate remap)."""
    tc = tier_class(row)
    term = commitment_term(row.get("tier")) if tc in ("reserved", "dedicated-monthly") else None
    norm = lambda s: " ".join(str(s or "").lower().split())  # noqa: E731
    parts = [norm(row.get("vendor") or row.get("advertiser")), norm(row.get("gpu")),
             str(int(float(row.get("vram_gb")))) if row.get("vram_gb") is not None else "",
             str(int(float(row.get("gpu_count") or 1)) or 1), tc, norm(row.get("billing_unit") or "hourly")]
    if term:
        parts.append(term)
    if is_lowest_minimum_bill(row):
        parts.append("lowest-minimum-bill")
    ident = "|".join(parts)
    rid = "r_" + hashlib.sha1(ident.encode("utf-8")).hexdigest()[:12]
    if rid == "r_2de5184d14bf" and "aggregated lowest live rate" not in norm(row.get("tier")):
        rid = "r_" + hashlib.sha1((ident + "|distinct-from-retired-aggregate").encode("utf-8")).hexdigest()[:12]
    return rid


def test_b300_flex_and_secure_have_distinct_rate_ids_and_secure_keeps_its_published_id():
    secure = _row("B300", SECURE, 288, 8)
    flex = _row("B300", FLEX, 288, 8)
    flex_mb = _row("B300", FLEX_MIN_BILL, 288, 8)
    secure_mb = _row("B300", SECURE_MIN_BILL, 288, 8)
    assert tier_class(flex) == tier_class(secure) == "marketplace"  # the shared class that caused the collision
    assert rate_id(secure) == B300_SECURE_ID
    ids = [rate_id(r) for r in (secure, flex, flex_mb, secure_mb)]
    assert len(set(ids)) == 4, ids
    # the lowest-minimum-bill flex offer is also distinct from the 1x lowest-minimum-bill secure series
    assert rate_id(_row("B300", FLEX_MIN_BILL, 288, 1)) not in set(ids) | {rate_id(_row("B300", SECURE_MIN_BILL, 288, 1))}
    # stable under cosmetic case/whitespace changes, and the advertiser field names Lium the same way
    assert rate_id(flex) == rate_id({**flex, "tier": "  " + FLEX.upper() + " "})
    assert rate_id(flex) == rate_id({k: v for k, v in flex.items() if k != "vendor"} | {"advertiser": "Lium"})
    assert rate_identity(flex).endswith("|lium-flex") and "lium-flex" not in rate_identity(secure)


def test_h200_flex_does_not_take_the_published_h200_secure_8x_id():
    assert rate_id(_row("H200", SECURE, 141, 8)) == H200_SECURE_8X_ID
    assert rate_id(_row("H200", FLEX, 141, 8)) != H200_SECURE_8X_ID


def test_flex_marker_is_lium_only():
    # Another vendor's tier that mentions flex keeps the previous identity (no published id moves).
    other = _row("B300", "Flex on-demand", 288, 8, vendor="Other Cloud")
    assert rate_id(other) == _previous_rate_id(other)


def test_quarantined_lium_flex_and_secure_rows_have_unique_rate_ids():
    rows = QUARANTINED_LIUM_ROWS + [
        _row("B300", FLEX_MIN_BILL, 288, 8), _row("H200", FLEX_MIN_BILL, 141, 8),
        _row("B300", SECURE_MIN_BILL, 288, 8), _row("H200", SECURE, 141, 8),
    ]
    assert len(QUARANTINED_LIUM_ROWS) == 31
    ids = [rate_id(r) for r in rows]
    assert len(set(ids)) == len(rows), sorted(i for i in ids if ids.count(i) > 1)
    by = {(r["gpu"], r["tier"], r["gpu_count"]): rate_id(r) for r in rows}
    assert by[("B300", SECURE, 8)] == B300_SECURE_ID
    # history built from these rows keeps one series per offer, each with its own rate_id
    snap = {"date": "2026-12-27", "rows": [
        {**r, "key": H.series_key(r["vendor"], r["gpu"], r["tier"], r["vram_gb"], r["gpu_count"]),
         "price_usd": 1.0, "hourly_usd": 1.0, "status": "ranked", "verified_at": "2026-12-27T00:38:05+00:00"}
        for r in rows]}
    h = H.build_history([snap])
    assert len(h["series"]) == len(rows)
    assert len({s["rate_id"] for s in h["series"]}) == len(rows)


def test_every_published_rate_id_is_unchanged():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    moved = [(r.get("advertiser"), r.get("gpu"), r.get("tier")) for r in feed["rates"]
             if rate_id(r) != _previous_rate_id(r) and "flex" not in (r.get("tier") or "").lower()]
    assert moved == []
    # a flex row that is published later is the only kind of row allowed to differ from the previous formula
    for r in feed["rates"]:
        if rate_id(r) != _previous_rate_id(r):
            assert r.get("advertiser") == "Lium" and "flex" in r["tier"].lower()
    hist = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text())
    assert [s["key"] for s in hist["series"] if rate_id(s) != s["rate_id"]] == []
    assert [s["key"] for s in hist["series"]
            if "flex" not in (s.get("tier") or "").lower() and s["rate_id"] != _previous_rate_id(s)] == []
    assert len({s["rate_id"] for s in hist["series"]}) == len(hist["series"])
    b300 = [s for s in hist["series"] if s["key"] == "Lium|B300|Marketplace secure node|288|8"]
    assert b300 and b300[0]["rate_id"] == B300_SECURE_ID
    owners: dict[str, set[str]] = {}
    for snap in H.load_snapshots():
        for r in snap["rows"]:
            owners.setdefault(rate_id(r), set()).add(r["key"])
            if "flex" not in (r.get("tier") or "").lower():
                assert rate_id(r) == _previous_rate_id(r), r["key"]
    assert [(k, v) for k, v in owners.items() if len(v) > 1] == []
