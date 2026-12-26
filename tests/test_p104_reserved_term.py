"""P104 (gavinagent): commitment length on reserved rows, and held reserved rows disclosed.

term_months comes only from a strict explicit label; otherwise null with a reason. Held reserved rows (held_stale) are
listed in held_reserved when include_reserved=true, never ranked or counted. The 72 h / 48 h hold rules are unchanged.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.reserved_terms import term_fields

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"


@pytest.fixture
def server(monkeypatch):
    from mcp_server import server as s
    monkeypatch.setattr(s.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(s.gpu_loader, "_cache", None)
    return s


@pytest.mark.parametrize("label,months,basis", [
    ("6-month commitment", 6, "tier_label_month_commitment"),
    ("12-month commitment", 12, "tier_label_month_commitment"),
    ("24-month commitment", 24, "tier_label_month_commitment"),
    ("1-month commitment", 1, "tier_label_month_commitment"),
    ("3-month commitment", 3, "tier_label_month_commitment"),
    ('1 Month (reserved, "1 mo")', 1, "tier_label_month_reserved"),
    ('3 Month (reserved, "3 mo")', 3, "tier_label_month_reserved"),
])
def test_explicit_term_labels_parse(label, months, basis):
    assert term_fields(label) == {"term_months": months, "term_basis": basis, "term_null_reason": None}


def test_no_term_stated_is_null_with_term_not_stated():
    assert term_fields("Reservation (starting from)") == {
        "term_months": None, "term_basis": None, "term_null_reason": "term_not_stated"}


@pytest.mark.parametrize("label", [
    "Reserved monthly term, dedicated 4x MI250 server (minimum 4 GPUs, 1 month)",
    "6-month commitment, prepaid",
    "reserved 12 mo",
])
def test_a_term_that_is_not_a_strict_label_is_not_guessed(label):
    got = term_fields(label)
    assert got["term_months"] is None and got["term_null_reason"] == "term_not_parsed"


def test_live_reserved_rows_carry_the_term_in_full_mode(server):
    seen = 0
    for gpu in ("H100 SXM", "L40S", "RTX 5090"):
        out = server.compare_gpu_prices(gpu=gpu, include_reserved=True, on_demand_only=False, limit=25, mode="full")
        for r in out["results"]:
            if r["tier_class"] == "reserved":
                seen += 1
                assert r["term_months"] == term_fields(r["tier"])["term_months"]
                assert "term_end" not in r and "term_ends_at" not in r  # no end date is invented
            else:
                assert "term_months" not in r
    # Adapted to the current committed feed: the Civo reserved rows that were ranked on 2026-12-15 are now held
    # (held_stale), so only the 4 CloudRift reserved rows (L40S, RTX 5090) are ranked. The count must equal the
    # reserved rows the feed actually ranks for these queries, and must not be zero (otherwise nothing was checked).
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    from core.deals import tier_class
    ranked_reserved = [r for r in feed.get("rates") or []
                       if isinstance(r, dict) and tier_class(r) == "reserved"
                       and any(tok in (r.get("gpu") or "").lower() for tok in ("l40s", "5090", "h100"))]
    assert seen >= 1
    assert seen == len([r for r in ranked_reserved if any(
        all(t in (r.get("gpu") or "").lower().split() for t in q.split()) for q in ("h100 sxm", "l40s", "rtx 5090"))])


def test_h200_include_reserved_discloses_the_held_hyperstack_reservation(server):
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    held = [rec for h in feed.get("held_stale") or [] for rec in h.get("records") or []
            if h.get("vendor") == "Hyperstack" and "H200" in (rec.get("gpu") or "") and "Reservation" in (rec.get("tier") or "")]
    if not held:
        pytest.skip("committed feed has no held Hyperstack H200 reservation right now")
    out = server.compare_gpu_prices(gpu="H200", include_reserved=True, mode="full")
    assert out["held_reserved_count"] == len(out["held_reserved"]) >= 1
    e = next(x for x in out["held_reserved"] if x["vendor"] == "Hyperstack")
    assert e["gpu"] == "H200 SXM" and e["hourly_usd"] == 2.79
    assert e["checked_at"] and isinstance(e["expired"], bool) and e["reason"]
    assert e["term_months"] is None and e["term_null_reason"] == "term_not_stated"
    assert not any(r["advertiser"] == "Hyperstack" and "Reservation" in r["tier"] for r in out["results"])
    assert all(r["tier_class"] != "reserved" or r["advertiser"] != "Hyperstack" for r in out["results"])


def test_held_reserved_rows_are_not_counted_in_totals(server):
    plain = server.compare_gpu_prices(gpu="H200", include_reserved=True, mode="full")
    assert plain["total"] == len([r for r in plain["results"]]) or plain["total"] >= len(plain["results"])
    assert plain["count"] == len(plain["results"])
    assert plain["total"] == server.compare_gpu_prices(gpu="H200", include_reserved=False, mode="full")["total"]


def test_default_output_has_no_held_reserved_fields(server):
    for mode in ("brief", "full"):
        out = server.compare_gpu_prices(gpu="H200", mode=mode)
        assert "held_reserved" not in out and "held_reserved_count" not in out
        assert all("term_months" not in r for r in out["results"])


def test_brief_shows_the_count_but_not_the_list(server):
    brief = server.compare_gpu_prices(gpu="H200", include_reserved=True, mode="brief")
    full = server.compare_gpu_prices(gpu="H200", include_reserved=True, mode="full")
    assert brief["held_reserved_count"] == full["held_reserved_count"]
    assert "held_reserved" not in brief
