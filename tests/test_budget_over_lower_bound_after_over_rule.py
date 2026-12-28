"""estimate_job_cost: an "over" verdict made non-actionable by the over-budget rule still needs the lower bound.

The fail-closed verdict rule runs while a confirmed rentable_now rank-1 row judged over its cap can still be
actionable, so it leaves "over" in place. The over-budget rule then sets actionable False. If a returned option's
compute subtotal alone does not strictly exceed the cap (a confirmed, cheaper marketplace row ranked below the
on-demand lead), the final verdict must be null, never "over". When every returned option's compute alone exceeds
the cap, "over" stays.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TEMPLATES = json.loads((HERE / "lium_ondemand_synthetic_templates.json").read_text(encoding="utf-8"))
MODES = ["full", "brief"]
WITHIN_REASON = "judged_option_over_cap_other_returned_option_within_cap"


def _clock() -> datetime:
    import os
    raw = (os.environ.get("LW_AVAIL_NOW") or "").strip()
    if raw:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _stamp(row: dict, now: datetime) -> dict:
    z = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    t, exp = z(now), z(now + timedelta(hours=8))
    for k in ("verified_at", "checked_at", "price_check_at", "last_verified", "stock_check_at", "last_attempt_at",
              "last_usable_read_at", "snapshot_at", "stock_read_state_as_of"):
        if k in row:
            row[k] = t
    row["hold_after"] = z(now + timedelta(days=7))
    av = row.get("availability")
    if isinstance(av, dict):
        for k in ("stock_read_at", "price_read_at", "last_known_at", "checked_at", "first_read_at",
                  "second_read_at"):
            if isinstance(av.get(k), str):
                av[k] = t
        for k in ("availability_expires_at", "last_known_expires_at", "regions_expires_at"):
            if k in av:
                av[k] = exp
        for reg in av.get("available_regions_detail") or []:
            if isinstance(reg, dict):
                for k in ("checked_at", "first_read_at", "second_read_at"):
                    if isinstance(reg.get(k), str):
                        reg[k] = t
                if isinstance(reg.get("availability_expires_at"), str):
                    reg["availability_expires_at"] = exp
        av["in_stock"] = True
        av["last_known_in_stock"] = True
    row.pop("tier_class", None)
    return row


def _row(key: str, now: datetime, price: float) -> dict:
    r = _stamp(copy.deepcopy(TEMPLATES[key]), now)
    r.update(price_usd=price, hourly_equiv_usd=price)
    return r


def _serve(tmp_path, monkeypatch, rows, now):
    data = copy.deepcopy(TEMPLATES["_feed_top_level"])
    z = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for k in ("feed_updated_at", "availability_collected_at", "newest_row_checked_at"):
        if k in data:
            data[k] = z
    data["held_stale"] = []
    data["provider_outages"] = []
    data["provider_partial_outages"] = []
    data["rates"] = rows
    p = tmp_path / "gpu-prices-synthetic.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    from core.deals import GpuPricesLoader
    from mcp_server import server
    monkeypatch.setattr(server, "gpu_loader", GpuPricesLoader(file=str(p)))
    return server


def _a100_rows(now, lium_price):
    # Confirmed on-demand Civo A100 lead at $1.09/h (65.40 for 60 h) ranked before confirmed Lium secure rows.
    civo = _row("Civo|H100 SXM", now, 1.09)
    civo.update(gpu="A100", canonical_model="A100", vram_gb=40, min_gpus=1, gpu_count=1)
    lium = _row("FAM|Lium|Marketplace secure node", now, lium_price)
    lium.update(gpu="A100 SXM", canonical_model="A100", vram_gb=80, min_gpus=1, gpu_count=1,
                interruptible=False)
    return [civo, lium]


@pytest.mark.parametrize("mode", MODES)
def test_over_made_not_actionable_is_null_when_a_returned_option_is_within_cap(tmp_path, monkeypatch, mode):
    now = _clock()
    server = _serve(tmp_path, monkeypatch, _a100_rows(now, 0.81), now)  # Lium 48.60 for 60 h <= cap 50
    out = server.estimate_job_cost(gpu_family="A100", job_hours=60, cost_cap_usd=50, mode=mode)
    assert out["ok"] is True and out["results"]
    lead = out["results"][0]
    assert lead["vendor"] == "Civo" and lead["compute_subtotal_usd"] > 50
    assert any(r["vendor"] == "Lium" and r["compute_subtotal_usd"] <= 50 for r in out["results"]), out["results"]
    assert out["actionable"] is False
    assert out["budget_verdict"] is None
    assert out["budget_verdict_null_reason"] == WITHIN_REASON
    assert not (out.get("actionable_reason") or "").startswith("budget_verdict is over")


@pytest.mark.parametrize("mode", MODES)
def test_over_made_not_actionable_stays_over_when_every_returned_option_exceeds_cap(tmp_path, monkeypatch, mode):
    now = _clock()
    server = _serve(tmp_path, monkeypatch, _a100_rows(now, 0.95), now)  # Lium 57.00 for 60 h > cap 50
    out = server.estimate_job_cost(gpu_family="A100", job_hours=60, cost_cap_usd=50, mode=mode)
    assert out["ok"] is True and out["results"]
    assert all(r["compute_subtotal_usd"] > 50 for r in out["results"])
    assert out["actionable"] is False
    assert out["budget_verdict"] == "over"
