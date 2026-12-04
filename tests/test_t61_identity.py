"""T61: sourced identity/memory registry; usable memory never silently falls back to nominal."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import gpu_identity as gi  # noqa: E402
from mcp_server import server as s  # noqa: E402
from tests.feed_presence import require_in_feed, load_feed, ranked, held_rows

DATA = json.loads((ROOT / "core/assets/gpu_identity.json").read_text())


def test_every_known_value_has_a_source():
    for m in DATA["models"]:
        for k in ("nominal_memory", "usable_memory"):
            v = m[k]
            if v["value"] != "unknown":
                assert v["source_url"].startswith("https://") and v["quote"], (m["model"], k)
    for name, a in DATA["amd_identity_specs"].items():
        assert a["source_url"].startswith("https://www.amd.com/") and a["quotes"]


def test_usable_unknown_everywhere_and_never_nominal():
    for m in DATA["models"]:
        ident = gi.identity(m["model"])
        assert ident["usable_memory"]["value"] == "unknown" and ident["usable_memory"]["gb"] is None


def test_unknown_nominal_stays_unknown():
    for m in ("B300", "GB300", "T4", "V100", "H100 PCIe"):
        assert gi.identity(m)["nominal_memory"]["gb"] is None
    a100 = gi.identity("A100")["nominal_memory"]
    assert "40GB" not in a100["value"] and a100["gb"] == 80 and "80GB" in a100["quote"]  # Gauge 1104: only the sourced figure
    assert "only the 80GB" in gi.identity("A100 SXM")["note"]


def test_aliases_do_not_collide():
    assert gi.identity("H100 NVL")["nominal_memory"]["gb"] == 94 and gi.identity("H100 NVLink")["nominal_memory"]["gb"] == 80
    assert gi.identity("L40")["model"] == "L40" and gi.identity("L40S")["model"] == "L40S"
    assert gi.identity("A10")["model"] == "A10" and gi.identity("A10")["nominal_memory"]["gb"] == 24
    assert gi.identity("RTX PRO 6000")["model"] != gi.identity("RTX 6000 Ada")["model"]
    assert gi.identity("MI250") is None and gi.identity("Nonexistent") is None


def test_amd_tbp_not_tdp():
    for m, gb, tbp in (("MI325X", 256, "1000W"), ("MI350X", 288, "1000W"), ("MI355X", 288, "1400W")):
        i = gi.identity(m)
        assert i["nominal_memory"]["gb"] == gb and i["amd_identity"]["manufacturer"] == "AMD"
        assert i["amd_identity"]["tdp"].startswith("unknown") and tbp in i["amd_identity"]["tdp"]
        assert "TBP" in i["amd_identity"]["power_note"]


def test_filter_reports_unknown():
    f = gi.filter_usable([{"gpu": "H100 SXM", "vram_gb": 80}, {"gpu": "Mystery", "vram_gb": 999}], 40)
    assert f["matched"] == [] and len(f["unknown"]) == 2 and "nominal" in f["note"]


def test_mcp_usable_filter_and_identity():
    o = s.compare_gpu_prices("H100", min_usable_memory_gb=40)
    assert "error" not in o, o
    assert o["results"] == [] and o["usable_memory_filter"]["matched"] == 0 and o["usable_memory_filter"]["unknown"] > 0
    assert "not used as usable" in o["summary"]
    full = s.compare_gpu_prices("H100", mode="full")
    assert full["model_identity"]["usable_memory"]["value"] == "unknown"
    plain = s.compare_gpu_prices("H100")
    assert plain["results"] and "usable_memory_filter" not in plain
    assert s.compare_gpu_prices("H100", min_usable_memory_gb=-1)["error"]


def test_brief_keeps_t115_fields_and_t61_filter_together():
    # #103 rebased onto #112: brief compare_gpu_prices keeps both the T115 constraint fields and the T61 filter outcome
    from core import contract
    full = {"gpu": "MI355X", "summary": "s", "count": 0, "total": 1, "on_demand_only": True,
            "on_demand_fallback": "No on-demand rate is tracked for this model, so these results include spot/community/marketplace rates.",
            "usable_memory_filter": {"min_usable_memory_gb": 200, "matched": 0, "below": 0, "unknown": 1, "note": "n"},
            "model_identity": {"usable_memory": {"value": "unknown"}},
            "results": [{"rank": 1, "rate_id": "r_x", "advertiser": "a", "gpu": "MI355X", "hourly_usd": 4.5,
                         "source_url": "https://example.invalid/", "tier_class": "interruptible", "interruptible": True}]}
    b = contract.finalize("compare_gpu_prices", full, "brief")
    assert b["on_demand_only"] is True and b["on_demand_fallback"] == full["on_demand_fallback"]
    assert b["usable_memory_filter"] == full["usable_memory_filter"]
    assert b["results"][0]["interruptible"] is True
    feed = load_feed()
    assert ranked(feed, gpu="MI355X") or held_rows(feed, gpu="MI355X"), "MI355X missing from rates and held_stale"
    live = s.compare_gpu_prices("MI355X", on_demand_only=True, min_usable_memory_gb=200)
    if not ranked(feed, gpu="MI355X"):
        assert (not live.get("ok")) or live.get("results") == [] or "usable_memory_filter" in live
    else:
        assert live["ok"] and live["mode"] == "brief" and "usable_memory_filter" in live and live["results"] == []
    assert s.BUILD_SHA  # #112 serverInfo build still wired


def test_usable_filter_runs_before_limit_and_counts_describe_filtered_rows(monkeypatch):
    # Gauge 1108 (a): count/total/cheapest_by_form_factor describe the FILTERED rows, and the filter sees every row
    # before limit. A test-only identity stub gives some H100 forms a usable figure; real data stays unknown.
    from core import deals as core
    data = s.gpu_loader.load()
    base = s.compare_gpu_prices("H100", mode="full", limit=25, on_demand_only=False)
    n_all = base["total"]
    assert n_all > 3
    real = gi.identity

    def fake(model):
        if model == "H100 SXM":
            return {"usable_memory": {"gb": 79.0}}
        return real(model)
    monkeypatch.setattr(gi, "identity", fake)
    want = [r for r in data["rates"] if r["gpu"] == "H100 SXM"]
    o = s.compare_gpu_prices("H100", mode="full", limit=1, on_demand_only=False, min_usable_memory_gb=40)
    u = o["usable_memory_filter"]
    assert u["matched"] + u["below"] + u["unknown"] == n_all  # every row seen, not just the first `limit`
    assert o["total"] == u["matched"] and o["count"] == min(1, u["matched"])
    assert all(r["gpu"] == "H100 SXM" for r in o["results"])
    for c in (o.get("cheapest_by_form_factor") or {}).values() if isinstance(o.get("cheapest_by_form_factor"), dict) else (o.get("cheapest_by_form_factor") or []):
        assert "SXM" in json.dumps(c)
    assert want  # the feed really has H100 SXM rows
    none = s.compare_gpu_prices("H100", mode="full", limit=1, on_demand_only=False, min_usable_memory_gb=100)
    assert none["ok"] and none["results"] == [] and none["count"] == 0 and none["total"] == 0
    assert none["usable_memory_filter"]["below"] >= 1 and "cheapest_by_form_factor" not in none


def test_identity_failure_is_never_fatal(monkeypatch):
    def boom():
        raise gi.IdentityUnavailable("GPU identity data unavailable: FileNotFoundError")
    monkeypatch.setattr(gi, "_data", boom)
    o = s.compare_gpu_prices("H100", mode="full")
    assert o["ok"] and o["results"] and o["model_identity"] is None and "unavailable" in o["model_identity_note"]
    b = s.compare_gpu_prices("H100")
    assert b["ok"] and b["results"] and "model_identity_note" in b
    f = s.compare_gpu_prices("H100", min_usable_memory_gb=40)
    assert f["ok"] and f["results"] == [] and f["usable_memory_filter"]["identity_unavailable"] is True


def test_brief_keeps_all_four_keys_after_102_and_103():
    # #103 rebased on #102: brief compare keeps on_demand_only, on_demand_fallback, excluded_serverless and usable_memory_filter
    from core import contract
    keys = {"on_demand_only", "on_demand_fallback", "excluded_serverless", "usable_memory_filter"}
    full = {"gpu": "L40S", "summary": "s", "count": 0, "total": 0, "results": [], "on_demand_only": False,
            "on_demand_fallback": "f", "excluded_serverless": 2, "usable_memory_filter": {"matched": 0}}
    assert keys <= set(contract.finalize("compare_gpu_prices", full, "brief"))
    o = s.compare_gpu_prices("L40S", on_demand_only=False, min_usable_memory_gb=40)
    feed = load_feed()
    require_in_feed(feed, "Modal", "L40S")
    require_in_feed(feed, "Koyeb", "L40S")
    from core.serverless import rate_reason
    serverless_ranked = [r for r in feed["rates"] if "L40S" in (r.get("gpu") or "") and rate_reason(r)]
    assert o["ok"] and "usable_memory_filter" in o and "on_demand_only" in o
    if serverless_ranked:
        assert o["excluded_serverless"] >= 1
    else:
        assert o.get("excluded_serverless", 0) == 0
