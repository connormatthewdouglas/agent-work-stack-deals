"""Runcrate rate_id collision (Bjorn, 2026-12-14): the retired hand-curated Runcrate row "Aggregated lowest live rate
(from)" and a concrete one-GPU on-demand offer hash to the same rate_id (the id is built from the tier CLASS, and both
are on-demand). A published id must never be reused for a different offer, so the retired series keeps r_2de5184d14bf
(its published history is untouched) and the concrete offer gets a deterministic distinct id. No other id changes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import gpu_history as H  # noqa: E402
from core.ids import RESERVED_RATE_IDS, rate_id, rate_identity  # noqa: E402

RETIRED_ID = "r_2de5184d14bf"
AGG_TIER = "Aggregated lowest live rate (from)"
CONCRETE_TIER = "On-demand instance (1x GPU)"


def _row(tier, price=0.57, gpu="RTX 4090", vram=24, count=1, status="ranked"):
    return {"key": f"Runcrate|{gpu}|{tier}|{vram}|{count}", "vendor": "Runcrate", "gpu": gpu, "tier": tier,
            "vram_gb": vram, "gpu_count": count, "billing_unit": "hourly", "price_usd": price, "hourly_usd": price,
            "status": status, "verified_at": "2026-12-14T14:23:05Z", "source_url": "https://www.runcrate.ai/api/gpu-pricing"}


def _snap(day, *rows):
    return {"date": day, "rows": list(rows)}


def test_the_collision_exists_in_the_identity_formula_and_is_resolved_in_rate_id():
    agg, new = _row(AGG_TIER), _row(CONCRETE_TIER, 0.34)
    assert rate_identity(agg) == rate_identity(new)  # same economic-identity string: the bug this fixes
    assert rate_id(agg) == RETIRED_ID  # the published id stays with the retired series
    assert rate_id(new) != RETIRED_ID and rate_id(new).startswith("r_") and len(rate_id(new)) == 14
    assert rate_id(new) == rate_id(_row("on-demand instance (1x gpu)", 0.34))  # still rename-stable, deterministic


def test_only_the_reserved_id_is_special_cased():
    assert set(RESERVED_RATE_IDS) == {RETIRED_ID}
    # Other Runcrate rows (other GPUs, GPU counts) and other vendors' rows with the same tier keep the plain hash.
    import hashlib
    for r in (_row(CONCRETE_TIER, gpu="H100", vram=80), _row("On-demand instance (8x GPU)", count=8),
              {**_row(CONCRETE_TIER), "vendor": "Other"}):
        assert rate_id(r) == "r_" + hashlib.sha1(rate_identity(r).encode()).hexdigest()[:12]


def test_every_published_rate_and_history_series_keeps_its_id():
    feed = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text())
    import hashlib
    plain = lambda r: "r_" + hashlib.sha1(rate_identity(r).encode()).hexdigest()[:12]  # noqa: E731
    # The feed rows carry no rate_id; it is derived. Every published row's derived id is the plain hash (unremapped).
    # Only a concrete Runcrate 1x RTX 4090 on-demand row (present once Scout's Runcrate offers land) may be remapped.
    remapped = [r for r in feed["rates"] if rate_id(r) != plain(r)]
    assert all(r["advertiser"] == "Runcrate" and r["gpu"] == "RTX 4090" and r["gpu_count"] == 1
               and "aggregated lowest live rate" not in r["tier"].lower() for r in remapped)
    assert len(remapped) <= 1
    hist = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text())
    assert [s["key"] for s in hist["series"] if rate_id(s) != s["rate_id"]] == []
    assert len({s["rate_id"] for s in hist["series"]}) == len(hist["series"])


def test_every_committed_snapshot_series_has_a_unique_rate_id():
    snaps = H.load_snapshots()
    owners: dict[str, set[str]] = {}
    for s in snaps:
        for r in s["rows"]:
            owners.setdefault(rate_id(r), set()).add(r["key"])
    assert [(k, v) for k, v in owners.items() if len(v) > 1] == []


def test_history_keeps_the_retired_series_walkable_and_the_new_series_distinct():
    snaps = [_snap("2026-12-13", _row(AGG_TIER, status="held")),
             _snap("2026-12-14", _row(AGG_TIER, status="held")),
             _snap("2026-12-15", _row(CONCRETE_TIER, 0.34))]
    h = H.build_history(snaps)
    by_key = {s["key"]: s for s in h["series"]}
    old, new = by_key[f"Runcrate|RTX 4090|{AGG_TIER}|24|1"], by_key[f"Runcrate|RTX 4090|{CONCRETE_TIER}|24|1"]
    assert old["rate_id"] == RETIRED_ID and new["rate_id"] != RETIRED_ID
    assert len({s["rate_id"] for s in h["series"]}) == len(h["series"]) == 2
    # nothing deleted or rewritten: the old series' held point is still there, closed by a removed point on 12-15
    assert [(p["date"], p["status"], p["hourly_usd"]) for p in old["points"]] == \
        [("2026-12-13", "held", 0.57), ("2026-12-15", "removed", 0.57)]
    assert [(p["date"], p["status"], p["hourly_usd"]) for p in new["points"]] == [("2026-12-15", "ranked", 0.34)]
    # no rekey event is guessed between a retired aggregate and a concrete offer, and no price-move event is invented
    assert [c for c in h["changes"] if c.get("rate_id") in (RETIRED_ID, new["rate_id"])] == []
    assert h["last_seq"] == 0
    assert H.__dict__["series_for_rate"](h, RETIRED_ID)["key"] == old["key"]
