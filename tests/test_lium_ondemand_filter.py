"""on_demand_only keeps non-interruptible Lium flex/secure nodes (site parity) without changing tier_class or rate_ids.

Lium flex and secure nodes are non-interruptible on-demand rentals on the site pages, but their tier label says
"Marketplace", so tier_class stays "marketplace" (rate_ids, history series and stored JSON unchanged). The
on_demand_only filter uses on_demand_for_filter instead: tier_class "on-demand", or a Lium flex/secure node whose
interruptible flag is explicitly False. Lium spot, Lium rows with unknown interruptible, and other marketplaces stay out.

Live Lium inventory changes between collections (rows and whole GPU models appear and disappear), so every
behaviour check runs on a deterministic synthetic fixture covering H200, L40S, A100 and B300, and the live feed
is checked dynamically over whatever Lium rows it currently has (no pinned row count or GPU model list).
"""
from __future__ import annotations

import copy
import os
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import deals  # noqa: E402
from core.deals import on_demand_for_filter, tier_class  # noqa: E402
from core.ids import commitment_term, is_lowest_minimum_bill, rate_id  # noqa: E402

FEED = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
FLEX = ("Marketplace flex node (on-demand; provider cannot reclaim it; may move to other GPUs of the same model "
        "and count, with a short break)")
SECURE = "Marketplace secure node"
SECURE_MIN_BILL = "Marketplace secure node (lowest minimum bill)"
SPOT = "Marketplace spot node (interruptible)"
SPOT_MIN_BILL = "Marketplace spot node (interruptible; lowest minimum bill)"


def _size(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _srv():
    from mcp_server import server
    return server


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


def clock_now() -> datetime:
    """The clock availability is judged on: LW_AVAIL_NOW when the test run pins it (conftest pins it to the feed
    stamp), otherwise the wall clock. Synthetic rows are stamped on this clock so they stay fresh whatever the
    live feed's feed_updated_at is."""
    import os
    raw = (os.environ.get("LW_AVAIL_NOW") or "").strip()
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


# ---- synthetic fixtures (independent of live Lium inventory) ---------------------------------------------------

# Row shapes for the synthetic fixtures, captured once from published rows and stored beside this file, so the
# synthetic feeds never depend on any particular vendor/GPU row still being present in the live feed.
_TEMPLATES = json.loads((Path(__file__).resolve().parent / "lium_ondemand_synthetic_templates.json")
                       .read_text(encoding="utf-8"))


def _template(key: str) -> dict:
    return copy.deepcopy(_TEMPLATES[key])


def _stamp_fresh(row: dict, now: datetime) -> dict:
    """Stamp a synthetic row as checked and stock-read just now, in stock, so it is live at test time."""
    z = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    t, exp = z(now), z(now + timedelta(hours=8))
    for k in ("verified_at", "checked_at", "price_check_at", "last_verified", "stock_check_at", "last_attempt_at",
              "last_usable_read_at", "snapshot_at", "min_rentable_read_at", "stock_read_state_as_of"):
        if k in row:
            row[k] = t
    row["hold_after"] = z(now + timedelta(days=7))
    av = row.get("availability")
    if isinstance(av, dict):
        for k in ("stock_read_at", "price_read_at", "last_known_at", "checked_at"):
            if k in av:
                av[k] = t
        for k in ("availability_expires_at", "last_known_expires_at", "regions_expires_at"):
            if k in av:
                av[k] = exp
        for k in ("first_read_at", "second_read_at", "previous_snapshot_at"):
            if isinstance(av.get(k), str):
                av[k] = t
        # per-region reads carry their own timestamps; stale region reads would otherwise expire the row
        for reg in av.get("available_regions_detail") or []:
            if not isinstance(reg, dict):
                continue
            for k in ("checked_at", "first_read_at", "second_read_at", "stock_read_at"):
                if isinstance(reg.get(k), str):
                    reg[k] = t
            if isinstance(reg.get("availability_expires_at"), str):
                reg["availability_expires_at"] = exp
        av["in_stock"] = True
        av["last_known_in_stock"] = True
    row.pop("tier_class", None)
    return row


def _feed(rows: list, now: datetime) -> dict:
    # Top-level metadata comes from the stored fixture too (live provider outages or holds must not leak in).
    data = copy.deepcopy(_TEMPLATES["_feed_top_level"])
    z = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for k in ("feed_updated_at", "availability_collected_at", "newest_row_checked_at"):
        if k in data:
            data[k] = z
    data["held_stale"] = []
    data["rates"] = rows
    return data


SYN_SPECS = {"H200": (141, 1), "L40S": (48, 1), "A100": (80, 1), "B300": (288, 8)}


def _synthetic_family_feed(now: datetime) -> dict:
    """H200, L40S, A100 and B300, each with Lium secure, flex, spot and secure-with-unknown-interruptible rows,
    plus Vast.ai marketplace, RunPod Community, RunPod Secure and Lambda on-demand rows. All live and in stock."""
    rows = []
    lium_t = lambda: _template("FAM|Lium|Marketplace secure node")  # noqa: E731
    for i, (fam, (vram, mg)) in enumerate(SYN_SPECS.items()):
        gpu = "A100 SXM" if fam == "A100" else fam
        for tier, interruptible, price in ((SECURE, False, 1.0), (FLEX, False, 1.5), (SPOT, True, 0.5),
                                           (SECURE_MIN_BILL, None, 1.2)):
            r = lium_t()
            count = 8 if (fam == "B300" or tier == FLEX and mg > 1) else mg
            r.update(gpu=gpu, tier=tier, interruptible=interruptible, price_usd=price + i, hourly_equiv_usd=price + i,
                     min_gpus=mg if tier != FLEX else max(mg, 1), gpu_count=count, vram_gb=vram, canonical_model=fam)
            if tier == FLEX and fam == "B300":
                r.update(min_gpus=8, gpu_count=8)
            rows.append(_stamp_fresh(r, now))
        for vendor, tier, price in (("Vast.ai", None, 0.7), ("RunPod", "On-demand (Community Cloud)", 1.9),
                                    ("RunPod", "On-demand (Secure Cloud)", 2.9),
                                    ("Lambda", "On-demand instance (1x GPU)", 3.1)):
            r = _template(f"FAM|{vendor}|{tier}")
            r.update(gpu=gpu, vram_gb=vram, price_usd=price + i, hourly_equiv_usd=price + i, interruptible=False,
                     min_gpus=1, gpu_count=1, canonical_model=fam)
            rows.append(_stamp_fresh(r, now))
    return _feed(rows, now)


H100_SEVEN = (("Thunder Compute", "H100 SXM"), ("Lambda", "H100 PCIe"), ("Lambda", "H100 SXM"),
              ("Verda (formerly DataCrunch)", "H100 SXM"), ("Lium", "H100 PCIe"), ("Lium", "H100 SXM"),
              ("Civo", "H100 SXM"))


def _synthetic_h100_feed(now: datetime) -> dict:
    """Seven live in-stock on-demand-filter H100 rows (including 2 Lium secure) plus one sold-out row."""
    rows = []
    for vendor, gpu in H100_SEVEN:
        r = _template(f"{vendor}|{gpu}")
        rows.append(_stamp_fresh(r, now))
    ob = _template("Oblivus|H100 PCIe")
    _stamp_fresh(ob, now)
    ob["availability"]["in_stock"] = False
    ob["availability"]["last_known_in_stock"] = False
    rows.append(ob)
    return _feed(rows, now)


@pytest.fixture
def server_feed(tmp_path, monkeypatch):
    """Point the MCP server's GPU loader at a synthetic feed file for the duration of one test."""
    S = _srv()

    def use(data: dict):
        p = tmp_path / "gpu-prices-synthetic.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setattr(S.gpu_loader, "file", str(p))
        monkeypatch.setattr(S.gpu_loader, "_cache", None)
        return S
    yield use
    S.gpu_loader._cache = None


# ---- truth table ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("row, expected", [
    ({"advertiser": "Lium", "tier": SECURE, "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": SECURE_MIN_BILL, "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": FLEX, "interruptible": False}, True),
    ({"advertiser": "Lium", "tier": SPOT, "interruptible": True}, False),
    ({"advertiser": "Lium", "tier": SPOT, "interruptible": False}, False),
    ({"advertiser": "Lium", "tier": SECURE, "interruptible": True}, False),
    ({"advertiser": "Lium", "tier": SECURE, "interruptible": None}, False),
    ({"advertiser": "Lium", "tier": SECURE}, False),
    ({"advertiser": "Lium", "tier": FLEX}, False),
    ({"advertiser": "Lium", "tier": "Marketplace node", "interruptible": False}, False),
    ({"advertiser": "Vast.ai", "tier": "Marketplace (median)", "interruptible": False, "price_status": "marketplace"}, False),
    ({"advertiser": "Vast.ai", "tier": SECURE, "interruptible": False}, False),
    ({"advertiser": "RunPod", "tier": "Community Cloud", "interruptible": False}, False),
    ({"advertiser": "RunPod", "tier": "On-demand (Secure Cloud)", "interruptible": False}, True),
    ({"advertiser": "Lambda", "tier": "On-demand instance (1x GPU)"}, True),
    ({"advertiser": "Lambda", "tier": "Spot", "interruptible": True}, False),
])
def test_on_demand_for_filter_truth_table(row, expected):
    assert on_demand_for_filter(row) is expected


def test_published_lium_rows_follow_the_truth_table():
    for r in (r for r in FEED["rates"] if r.get("advertiser") == "Lium"):
        tier = r["tier"].lower()
        want = r.get("interruptible") is False and "spot" not in tier and ("secure" in tier or "flex" in tier)
        assert on_demand_for_filter(r) is want, (r["gpu"], r["tier"])


# ---- tier_class and rate_ids unchanged -----------------------------------------------------------------------

# Deterministic synthetic Lium rows with their published rate_ids (identity fields only).
SYNTHETIC_LIUM_IDS = [
    ({"vendor": "Lium", "gpu": "B300", "tier": SECURE, "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly",
      "interruptible": False}, "r_e676d68938e6", "marketplace"),
    ({"vendor": "Lium", "gpu": "B300", "tier": FLEX, "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly",
      "interruptible": False}, "r_f31e52a8d762", "marketplace"),
    ({"vendor": "Lium", "gpu": "B300", "tier": SPOT, "vram_gb": 288, "gpu_count": 8, "billing_unit": "hourly",
      "interruptible": True}, "r_654d0d82c847", "interruptible"),
    ({"vendor": "Lium", "gpu": "H200", "tier": SECURE, "vram_gb": 141, "gpu_count": 1, "billing_unit": "hourly",
      "interruptible": False}, "r_9b6c41e948a4", "marketplace"),
    ({"vendor": "Lium", "gpu": "H200", "tier": FLEX, "vram_gb": 141, "gpu_count": 1, "billing_unit": "hourly",
      "interruptible": False}, "r_869a3fc169fa", "marketplace"),
    ({"vendor": "Lium", "gpu": "L40S", "tier": SECURE, "vram_gb": 48, "gpu_count": 1, "billing_unit": "hourly",
      "interruptible": False}, "r_2e8ea80f4ad3", "marketplace"),
    ({"vendor": "Lium", "gpu": "A100 SXM", "tier": SECURE, "vram_gb": 80, "gpu_count": 1, "billing_unit": "hourly",
      "interruptible": False}, "r_0192cfe6ed16", "marketplace"),
    ({"vendor": "Lium", "gpu": "A100 PCIe", "tier": SECURE_MIN_BILL, "vram_gb": 80, "gpu_count": 1,
      "billing_unit": "hourly", "interruptible": False}, "r_5a4e2bd9de8d", "marketplace"),
    ({"vendor": "Lium", "gpu": "H100 SXM", "tier": SPOT_MIN_BILL, "vram_gb": 80, "gpu_count": 1,
      "billing_unit": "hourly", "interruptible": True}, "r_4aa94355acfa", "interruptible"),
]


def test_tier_class_stays_marketplace_and_published_lium_rate_ids_are_unchanged():
    # (a) deterministic synthetic fixture: exact pinned rate_ids and tier classes
    ids = []
    for row, want_id, want_tc in SYNTHETIC_LIUM_IDS:
        assert tier_class(row) == want_tc, (row["gpu"], row["tier"], tier_class(row))
        assert rate_id(row) == want_id, (row["gpu"], row["tier"], rate_id(row))
        ids.append(rate_id(row))
        if "flex" not in row["tier"].lower():
            assert rate_id(row) == _previous_rate_id(row)
    assert len(set(ids)) == len(ids)
    # (b) dynamic live-feed check over whatever Lium rows the feed currently has (no pinned count or model list)
    for r in (r for r in FEED["rates"] if r.get("advertiser") == "Lium"):
        tier = r["tier"].lower()
        if "secure" in tier or "flex" in tier:
            assert tier_class(r) == "marketplace", (r["gpu"], r["tier"])
            if "tier_class" in r:
                assert r["tier_class"] == "marketplace", (r["gpu"], r["tier"], r["tier_class"])
        if "rate_id" in r and r["rate_id"]:
            assert rate_id(r) == r["rate_id"], (r["gpu"], r["tier"])
        if "flex" not in tier:
            assert rate_id(r) == _previous_rate_id(r), (r["gpu"], r["tier"])
        else:
            assert rate_id(r) != _previous_rate_id(r)  # flex keeps its own distinct lium-flex identity


# ---- synthetic compare_gpu_prices / find_available_gpus, default on_demand_only=True -------------------------

def _lium_ids(data, fam, pred):
    return {rate_id(r) for r in data["rates"] if r.get("advertiser") == "Lium"
            and str(r.get("gpu", "")).startswith(fam) and pred(r)}


@pytest.mark.parametrize("fam, gpus", [("H200", 1), ("L40S", 1), ("A100", 1), ("B300", 8)])
def test_synthetic_compare_default_includes_lium_secure_flex_and_excludes_the_rest(fam, gpus):
    data = _synthetic_family_feed(clock_now())
    out = deals.compare_gpu_prices(data, fam, 25, on_demand_only=True, gpus=gpus)
    ids = {r["rate_id"] for r in out["results"]}
    secure_flex = _lium_ids(data, fam, lambda r: r["tier"] in (SECURE, FLEX) and r["interruptible"] is False)
    assert len(secure_flex) == 2
    assert secure_flex <= ids, (fam, secure_flex - ids)
    excluded = _lium_ids(data, fam, lambda r: "spot" in r["tier"] or r["interruptible"] is None)
    assert len(excluded) == 2 and not (ids & excluded)
    for r in out["results"]:
        assert on_demand_for_filter(r), (r["advertiser"], r["tier"])
        assert r["advertiser"] != "Vast.ai"
        assert not (r["advertiser"] == "RunPod" and "Community" in r["tier"])
    assert any(r["advertiser"] == "RunPod" and "Secure" in r["tier"] for r in out["results"])
    for r in out["results"]:
        if r["advertiser"] == "Lium":
            assert r["tier_class"] == "marketplace"


@pytest.mark.parametrize("fam, gpus", [("H200", 1), ("L40S", 1), ("A100", 1), ("B300", 8)])
def test_synthetic_find_available_default_includes_live_lium_secure_flex(fam, gpus, server_feed):
    data = _synthetic_family_feed(clock_now())
    S = server_feed(data)
    out = S.find_available_gpus(fam, gpus=gpus, mode="full")
    assert out["ok"] is True and out["on_demand_only"] is True
    avail = {r["rate_id"] for r in out["available"]}
    listed_rows = out["available"] + out["sold_out"]
    secure_flex = _lium_ids(data, fam, lambda r: r["tier"] in (SECURE, FLEX) and r["interruptible"] is False)
    assert len(secure_flex) == 2
    assert secure_flex <= avail, (fam, secure_flex - avail)
    by_id = {rate_id(r): r for r in data["rates"]}
    listed_ids = {r["rate_id"] for r in listed_rows}
    excluded = _lium_ids(data, fam, lambda r: "spot" in r["tier"] or r["interruptible"] is None)
    assert len(excluded) == 2 and not (listed_ids & excluded)
    for rid in listed_ids:
        src = by_id[rid]
        assert on_demand_for_filter(src), (src["advertiser"], src["tier"])
        assert src["advertiser"] != "Vast.ai"
        assert not (src["advertiser"] == "RunPod" and "Community" in src["tier"])


# ---- dynamic live-feed parity --------------------------------------------------------------------------------

def _live_lium_targets() -> list:
    """(gpu, gpus, rate_id) for every non-interruptible Lium flex/secure row currently in the live feed."""
    return [(r["gpu"], max(int(r.get("min_gpus") or 1), 1), rate_id(r))
            for r in FEED["rates"] if r.get("advertiser") == "Lium" and on_demand_for_filter(r)
            and tier_class(r) == "marketplace"]


def _compare_all(data, gpu, gpus, on_demand_only):
    """compare_gpu_prices caps limit at 25; callers assert total <= 25 so every ranked row is visible."""
    return deals.compare_gpu_prices(data, gpu, 25, on_demand_only=on_demand_only, gpus=gpus)


def test_live_feed_compare_default_keeps_every_current_lium_secure_flex_row():
    targets = _live_lium_targets()
    lium_spot = {rate_id(r) for r in FEED["rates"] if r.get("advertiser") == "Lium" and "spot" in r["tier"].lower()}
    checked = 0
    for gpu, gpus, rid in targets:
        unfiltered = _compare_all(FEED, gpu, gpus, False)
        eligible = {r["rate_id"] for r in unfiltered["results"]}
        held_elsewhere = rid not in eligible and unfiltered["total"] <= 25
        if held_elsewhere:
            # not ranked even with every tier (e.g. stale-price hold or min_gpus); the tier filter is not the cause
            continue
        out = _compare_all(FEED, gpu, gpus, True)
        ids = {r["rate_id"] for r in out["results"]}
        assert out["total"] <= 25, (gpu, "more than 25 rows; parity check cannot see every row")
        assert rid in ids, (gpu, gpus, rid, "live Lium secure/flex row missing from default compare")
        assert not (ids & lium_spot), (gpu, "Lium spot leaked into default compare")
        for r in out["results"]:
            assert on_demand_for_filter(r), (r["advertiser"], r["tier"])
        checked += 1
    # every current target was either checked or not ranked even with every tier included (never skipped silently)
    if targets:
        assert checked > 0, "no current live Lium secure/flex row was rankable even with on_demand_only=false"


def test_live_feed_find_available_default_agrees_with_unfiltered_for_lium_secure_flex():
    targets = _live_lium_targets()
    checked = 0
    for gpu, gpus, rid in targets:
        od = deals.find_available_gpus(FEED, gpu, gpus=gpus, on_demand_only=True, include_unknown=True)
        allev = deals.find_available_gpus(FEED, gpu, gpus=gpus, on_demand_only=False, include_unknown=True)
        bucket = lambda out: {r["rate_id"]: k for k in ("available", "sold_out", "unknown")  # noqa: E731
                              for r in (out.get(k) or [])}
        b_all, b_od = bucket(allev), bucket(od)
        if rid not in b_all:
            continue  # not listed even with every tier (e.g. excluded_min_gpus); not caused by the tier filter
        assert b_od.get(rid) == b_all[rid], (gpu, gpus, rid, b_all[rid], b_od.get(rid))
        for k in ("available", "sold_out"):
            for r in od.get(k) or []:
                assert not (r.get("advertiser") == "Lium" and "spot" in (r.get("tier") or "").lower())
        checked += 1
    if targets:
        assert checked > 0, "no current live Lium secure/flex row was listed even with on_demand_only=false"


def test_explicit_on_demand_only_false_still_lists_lium_spot():
    data = _synthetic_family_feed(clock_now())
    out = deals.compare_gpu_prices(data, "H200", 25, on_demand_only=False)
    assert any(r["advertiser"] == "Lium" and "spot" in r["tier"].lower() for r in out["results"])


# ---- compact byte caps ---------------------------------------------------------------------------------------

def _check_compact(S, mode):
    base = S.find_available_gpus("H100", gpus=4, mode=mode)
    comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
    assert _size(comp) < 12000, (mode, _size(comp))
    for k in ("available", "sold_out"):
        assert [r["rate_id"] for r in comp[k]] == [r["rate_id"] for r in base[k]]
    # repeated last-known fields are left off only when identical; the omission is declared
    for c, b in zip(comp["available"] + comp["sold_out"], base["available"] + base["sold_out"]):
        for lk, cur in (("last_known_at", "checked_at"), ("last_known_in_stock", "in_stock")):
            if lk in b and b[lk] != b.get(cur):
                assert c.get(lk) == b[lk]
            if lk in c:
                assert c[lk] == b[lk]
        if "rent_url" in c:
            assert c["rent_url"] == b["rent_url"]
    return base, comp


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_find_compact_h100_4gpu_stays_under_12000_bytes_and_keeps_every_row(mode):
    _check_compact(_srv(), mode)


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_synthetic_seven_row_h100_compact_stays_under_12000_bytes(mode, server_feed):
    S = server_feed(_synthetic_h100_feed(clock_now()))
    base, comp = _check_compact(S, mode)
    assert len(base["available"]) == 7, [r["advertiser"] for r in base["available"]]
    assert sum(r["advertiser"] == "Lium" for r in base["available"]) == 2
    assert len(base["sold_out"]) == 1
    assert "repeated_row_fields" in comp["compact_omitted"]


def test_brief_compare_stays_under_2700_byte_cap():
    from tests.test_p45_marketplace_query import _BRIEF_ALLOWLISTED_CAP, _brief_without_allowlisted
    S = _srv()
    brief = S.compare_gpu_prices("A100 SXM", limit=8, mode="brief")
    allowlisted = len(json.dumps(brief)) - len(json.dumps(_brief_without_allowlisted(brief)))
    assert allowlisted <= _BRIEF_ALLOWLISTED_CAP == 2700, allowlisted
    for mode in ("brief", "full"):
        comp = S.find_available_gpus("H100", gpus=4, mode=mode, compact=True)
        assert _size(comp) < 12000, (mode, _size(comp))
