"""P41 (marxsignal): keep failed / out-of-stock probes with a fixed reason enum. Additive; never guessed; ranking unchanged."""
import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import contract
from core import deals as core
from core import probe_reason as P
from core.gpu_availability import stale_guard

ROOT = Path(__file__).resolve().parents[1]
CHECK = "2026-11-11T12:00:00Z"
T0 = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)


def _claim(in_stock, **extra):
    a = {"status": "out of stock when checked" if in_stock is False else "available when checked" if in_stock is True else "unknown",
         "in_stock": in_stock, "checked_at": CHECK, "origin": "scout",
         "availability_expires_at": "2026-11-11T13:00:00Z", "max_age_hours": 1.0}
    a.update(extra)
    return a


def _finalize(av, in_stock, mode="full"):
    row = {"rank": 1, "rate_id": "r_000000000001", "advertiser": "A", "gpu": "H100", "hourly_usd": 2.0,
           "source_url": "https://a.example", "availability": av, "in_stock": in_stock}
    if av.get("availability_reason") is not None:
        row["availability_reason"] = av["availability_reason"]
    if av.get("availability_reason_detail") is not None:
        row["availability_reason_detail"] = av["availability_reason_detail"]
    return contract.finalize("compare_gpu_prices", {"gpu": "H100", "summary": "", "count": 1, "results": [row]}, mode)


def test_classify_sold_out_current_and_lapsed():
    assert P.classify(_claim(False)) == {"failure_reason": "sold_out", "failure_reason_detail": None}
    lapsed = stale_guard(_claim(False), T0 + timedelta(hours=2))
    assert lapsed["in_stock"] is None and lapsed["last_known_in_stock"] is False
    assert P.classify(lapsed)["failure_reason"] == "sold_out"  # kept, not dropped
    assert P.classify(_claim(True))["failure_reason"] is None
    assert P.classify(stale_guard(_claim(True), T0 + timedelta(hours=2)))["failure_reason"] is None
    assert P.classify({"status": "unknown", "in_stock": None}) == {"failure_reason": None, "failure_reason_detail": None}


def test_never_guess_region_or_quota():
    # derived_from_regions and "no confirmed region" are not a source-stated region reason
    a = _claim(False, derived_from_regions=True, note="unknown: no confirmed region claim at overall_recomputed_at")
    assert P.classify(a)["failure_reason"] == "sold_out"
    b = _claim(None, availability_reason="no_source", availability_reason_detail="unconfirmed_two_reads")
    assert P.classify(b) == {"failure_reason": None, "failure_reason_detail": None}  # no_source is not a classified no
    c = _claim(None, availability_reason="no_source", availability_reason_detail="api_null_signal")
    assert P.classify(c)["failure_reason"] is None
    # explicit source statements only
    r = _claim(False, availability_reason="region", availability_reason_detail="region_unavailable")
    assert P.classify(r) == {"failure_reason": "region", "failure_reason_detail": "region_unavailable"}
    q = _claim(False, availability_reason_detail="quota_exceeded", note="vendor said quota exceeded")
    assert P.classify(q)["failure_reason"] == "quota" and q["availability_reason_detail"] in P.classify(q)["failure_reason_detail"]
    f = _claim(None, availability_reason="check_failed_http", availability_reason_detail="http_403")
    assert P.classify(f) == {"failure_reason": "other", "failure_reason_detail": "http_403"}
    # our stale-claim note is not source detail
    lapsed = stale_guard(_claim(False), T0 + timedelta(hours=2))
    assert P.classify(lapsed)["failure_reason_detail"] is None


def test_mcp_keeps_reason_on_lapsed_claim_brief_and_full():
    lapsed = stale_guard(_claim(False), T0 + timedelta(hours=2))
    full = _finalize(lapsed, None, "full")["results"][0]
    av = full["availability"]
    assert av["in_stock"] is None and av["last_known_in_stock"] is False
    assert av["failure_reason"] == "sold_out" and av["failure_reason_detail"] is None
    assert full["failure_reason"] == "sold_out"
    brief = _finalize(lapsed, None, "brief")["results"][0]
    assert brief["failure_reason"] == "sold_out" and "failure_reason_detail" not in brief  # null detail omitted
    unknown = _finalize({"status": "unknown", "in_stock": None}, None, "brief")["results"][0]
    assert "failure_reason" not in unknown and "failure_reason_detail" not in unknown


def test_ranking_unchanged_on_the_committed_feed():
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    for gpu in ("H100", "A100", "RTX 4090"):
        a = [x["rate_id"] for x in core.compare_gpu_prices(copy.deepcopy(feed), gpu, limit=25, now=T0)["results"]]
        # strip any reason fields if a generator later writes them; ranking must ignore them
        stripped = copy.deepcopy(feed)
        for r in stripped["rates"]:
            for k in P.KEYS:
                r.pop(k, None)
                if isinstance(r.get("availability"), dict):
                    r["availability"].pop(k, None)
        b = [x["rate_id"] for x in core.compare_gpu_prices(stripped, gpu, limit=25, now=T0)["results"]]
        assert a == b, gpu


def _is_h100(r):
    g = r.get("gpu") or ""
    return g == "H100" or g.startswith("H100 ")


def _is_lapsed_sold(r):
    av = r.get("availability") or {}
    return (av.get("last_known_in_stock") is False
            and r.get("availability_reason") != "no_source"
            and av.get("availability_reason") != "no_source")


def _is_no_source(r):
    av = r.get("availability") or {}
    return r.get("availability_reason") == "no_source" or av.get("availability_reason") == "no_source"


def _finalize_h100(feed, now):
    return contract.finalize(
        "compare_gpu_prices",
        core.compare_gpu_prices(copy.deepcopy(feed), "H100", limit=25, now=now),
        "full",
    )


def _assert_sold_and_nosrc(out):
    sold = [r for r in out["results"] if _is_lapsed_sold(r)]
    assert sold and all(r["failure_reason"] == "sold_out" for r in sold)
    nosrc = [r for r in out["results"] if _is_no_source(r)]
    assert all(r.get("failure_reason") is None for r in nosrc)
    # P64: last_known on a no_source row is history, not current state.
    for r in nosrc:
        av = r.get("availability") or {}
        if av.get("last_known_in_stock") is not None or av.get("last_known_at"):
            assert isinstance(av.get("last_known_in_stock"), bool) and isinstance(av.get("last_known_at"), str) and av["last_known_at"]
    return sold


def _unknown_availability(av=None):
    """Neutral unknown reading: no current stock claim, no last_known, no expiry, no regions signal."""
    out = {}
    if isinstance(av, dict):
        for k in ("origin", "source", "source_label", "source_url"):
            if k in av:
                out[k] = av[k]
    out["status"] = "unknown"
    out["in_stock"] = None
    return out


def _strip_lapsed_sold_h100(feed):
    """Deep copy whose H100 rates cannot derive a lapsed-sold compare row.

    A current in_stock=False claim (or expiry/regions/last_known fields left behind)
    is re-annotated by compare_gpu_prices / stale_guard as last_known_in_stock False
    at feed_now or T0. Neutralise every such field to unknown.
    """
    built = copy.deepcopy(feed)
    for r in built["rates"]:
        if not _is_h100(r):
            continue
        r["availability"] = _unknown_availability(r.get("availability"))
        for k in ("last_known_in_stock", "last_known_at", "in_stock",
                  "availability_reason", "availability_reason_detail", "failure_reason"):
            r.pop(k, None)
    return built


def _with_lapsed_sold_h100(feed):
    """Empty the live lapsed-sold H100 window, then attach stale_guard(_claim(False)) to a real H100 row."""
    built = _strip_lapsed_sold_h100(feed)
    lapsed = stale_guard(_claim(False), T0 + timedelta(hours=2))
    row = next(
        r for r in built["rates"]
        if _is_h100(r)
        and (r.get("availability") or {}).get("availability_reason") != "no_source"
        and r.get("availability_reason") != "no_source"
    )
    av = dict(row.get("availability") or {})
    av.update(lapsed)
    av.pop("availability_reason", None)
    av.pop("availability_reason_detail", None)
    row["availability"] = av
    row.pop("availability_reason", None)
    return built


def test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null():
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    feed_now = datetime.fromisoformat(str(feed["feed_updated_at"]).replace("Z", "+00:00"))
    if feed_now.tzinfo is None:
        feed_now = feed_now.replace(tzinfo=timezone.utc)
    for now in (feed_now, T0):
        out = _finalize_h100(feed, now)
        sold = [r for r in out["results"] if _is_lapsed_sold(r)]
        if sold:
            # Live-feed path: every lapsed-sold H100 row in the compare window is sold_out.
            _assert_sold_and_nosrc(out)
        empty = _strip_lapsed_sold_h100(feed)
        assert not [r for r in _finalize_h100(empty, now)["results"] if _is_lapsed_sold(r)]
        constructed = _finalize_h100(_with_lapsed_sold_h100(feed), now)
        _assert_sold_and_nosrc(constructed)
        _assert_catches_classification_regression(constructed)


def _assert_catches_classification_regression(out):
    """If a lapsed-sold row lost failure_reason == sold_out, _assert_sold_and_nosrc must fail."""
    mutated = copy.deepcopy(out)
    touched = 0
    for r in mutated["results"]:
        if _is_lapsed_sold(r):
            r["failure_reason"] = None
            if isinstance(r.get("availability"), dict):
                r["availability"]["failure_reason"] = None
            touched += 1
    assert touched, "constructed compare window should contain a lapsed-sold H100 row"
    try:
        _assert_sold_and_nosrc(mutated)
    except AssertionError:
        return
    raise AssertionError("clearing sold_out on a lapsed-sold row must fail _assert_sold_and_nosrc")


def _plant_h100_claim(feed, availability, advertiser="Lambda", gpu="H100 PCIe"):
    built = _strip_lapsed_sold_h100(feed)
    row = next((r for r in built["rates"] if r.get("advertiser") == advertiser and r.get("gpu") == gpu), None)
    if row is None:
        row = next(r for r in built["rates"] if _is_h100(r))
    row["availability"] = dict(availability)
    row.pop("availability_reason", None)
    row.pop("availability_reason_detail", None)
    row.pop("last_known_in_stock", None)
    row.pop("last_known_at", None)
    return built


def test_empty_lapsed_sold_window_is_robust_to_claim_shapes():
    """Fresh in_stock=False (01:02Z Lambda shape), expired in_stock=False, and regions-only
    claims must not survive the empty-window strip; the constructed sold_out path still holds."""
    feed = json.loads((ROOT / "api/v1/gpu-prices.json").read_text())
    feed_now = datetime.fromisoformat(str(feed["feed_updated_at"]).replace("Z", "+00:00"))
    if feed_now.tzinfo is None:
        feed_now = feed_now.replace(tzinfo=timezone.utc)
    fresh = {
        "status": "out of stock when checked", "in_stock": False,
        "checked_at": "2026-12-02T00:55:20Z", "availability_expires_at": "2026-12-02T01:55:20Z",
        "last_known_in_stock": False, "last_known_at": "2026-12-02T00:55:20Z",
        "availability_reason": "out_of_stock", "origin": "scout", "max_age_hours": 1.0,
        "derived_from_regions": True, "regions_expires_at": "2026-12-02T01:55:20Z",
    }
    expired = dict(fresh)
    expired["availability_expires_at"] = "2026-11-11T11:00:00Z"  # already past T0 and any current feed clock
    expired["checked_at"] = "2026-11-11T10:00:00Z"
    expired["last_known_at"] = "2026-11-11T10:00:00Z"
    expired["regions_expires_at"] = "2026-11-11T11:00:00Z"
    regions_only = {
        "status": "unknown", "in_stock": None, "origin": "scout",
        "derived_from_regions": True, "available_regions": ["us-east-1"],
        "regions_expires_at": "2026-12-02T01:55:20Z", "checked_at": "2026-12-02T00:55:20Z",
    }
    for label, av in (("fresh_oos", fresh), ("expired_oos", expired), ("regions_only", regions_only)):
        planted = _plant_h100_claim(feed, av)
        for now in (feed_now, T0):
            # without the strip, some of these shapes become lapsed-sold in the compare window
            empty = _strip_lapsed_sold_h100(planted)
            leftover = [r for r in _finalize_h100(empty, now)["results"] if _is_lapsed_sold(r)]
            assert not leftover, (label, now)
            constructed = _finalize_h100(_with_lapsed_sold_h100(planted), now)
            _assert_sold_and_nosrc(constructed)
            _assert_catches_classification_regression(constructed)


def test_schema_and_manifest_lockstep():
    s = contract.output_schema("compare_gpu_prices")["properties"]["results"]["items"]["properties"]
    assert s["failure_reason"]["enum"] == ["sold_out", "region", "quota", "other", None]
    assert s["failure_reason_detail"]["type"] == ["string", "null"]
    av = s["availability"]["properties"]
    assert av["failure_reason"] == s["failure_reason"]
    assert {"failure_reason", "failure_reason_detail"} <= set(contract.SPEC["compare_gpu_prices"][4])
    assert {"failure_reason", "failure_reason_detail"} <= set(contract.SPEC["estimate_job_cost"][4])
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    tool = next(t for t in plugin["tools"] if t["name"] == "compare_gpu_prices")
    p = tool["outputSchema"]["properties"]["results"]["items"]["properties"]
    assert p["failure_reason"] == s["failure_reason"] and p["failure_reason_detail"] == s["failure_reason_detail"]
    assert "`failure_reason`" in (ROOT / "docs/GPU-PRICES-FIELDS.md").read_text()


def test_no_source_current_reading_keeps_carried_last_known_and_has_no_failure_reason():
    """Hyperstack/Oblivus shape after scout-data b0fc57362: current probe is no_source /
    unconfirmed_two_reads, with a carried last_known_in_stock false from an earlier firm out_of_stock.
    failure_reason follows the current reading; last_known_* stays (P64 history, not current state)."""
    av = {"status": "unknown", "in_stock": None, "checked_at": "2026-11-22T18:51:23Z", "origin": "scout",
          "availability_stale": True, "availability_reason": "no_source",
          "availability_reason_detail": "unconfirmed_two_reads",
          "last_known_in_stock": False, "last_known_at": "2026-11-22T03:07:58Z"}
    assert P.classify(av) == {"failure_reason": None, "failure_reason_detail": None}
    assert av["last_known_in_stock"] is False and av["last_known_at"] == "2026-11-22T03:07:58Z"
    row = {"availability": dict(av), "availability_reason": "no_source",
           "availability_reason_detail": "unconfirmed_two_reads",
           "last_known_in_stock": False, "last_known_at": "2026-11-22T03:07:52Z", "in_stock": None}
    assert P.classify(row) == {"failure_reason": None, "failure_reason_detail": None}
    assert row["last_known_in_stock"] is False and row["last_known_at"] == "2026-11-22T03:07:52Z"
    # lapsed sold_out without a no_source current reading is still sold_out
    lapsed = stale_guard(_claim(False), T0 + timedelta(hours=2))
    assert lapsed["last_known_in_stock"] is False
    assert P.classify(lapsed)["failure_reason"] == "sold_out"
