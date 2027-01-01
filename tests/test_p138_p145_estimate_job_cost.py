"""estimate_job_cost: unknown-stock recoverability counts, the top pick's stock age in the summary,
and machine-readable markers for cheaper rows ranked lower or cut by top_n.

Outside feedback: estimate_job_cost should carry the recoverable / unrecoverable unknown-stock split that
find_available_gpus already reports, print the top pick's stock_age_hours beside its rate, and expose why a
cheaper fresh rate ranked lower as fields, not only in the summary sentence.
"""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from core import cost_per_job  # noqa: E402
from core import deals  # noqa: E402
from core.gpu_availability import is_firm_observation  # noqa: E402
from core.ids import rate_id  # noqa: E402
from core.owner_hold import is_held  # noqa: E402

FEED = ROOT / "api" / "v1" / "gpu-prices.json"
GPUS = ["H100", "A100", "L40S", "RTX 4090", "H200", "B200", "L4", "A10"]
MODES = ["brief", "full"]
NEW_KEYS = ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count",
            "ranking_basis", "cheaper_excluded")


def _feed():
    return json.loads(FEED.read_text(encoding="utf-8"))


def _size(x) -> int:
    return len(json.dumps(x, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _final(raw, mode):
    return contract.finalize("estimate_job_cost", copy.deepcopy(raw), mode)


def _expected_unknown(priced):
    """Independent re-derivation with find_available_gpus' bucket rule and recoverability split."""
    reasons = []
    for r in priced:
        av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
        if is_held(r.get("advertiser")):
            reasons.append("owner_hold")
        elif deals._is_static_label(av):
            reasons.append(deals._unknown_stock_reason(av))
        elif is_firm_observation(av) and av.get("in_stock") in (True, False):
            continue
        else:
            reasons.append(deals._unknown_stock_reason(av))
    rec = sum(1 for x in reasons if deals.unknown_recoverability(x) == "recoverable")
    return len(reasons), rec, len(reasons) - rec


@pytest.mark.parametrize("gpu", GPUS)
@pytest.mark.parametrize("allow_interruptible", [False, True])
@pytest.mark.parametrize("mode", MODES)
def test_unknown_recoverability_counts_match_pool_and_split(gpu, allow_interruptible, mode):
    d = _feed()
    raw = cost_per_job._estimate_job_cost(d, gpu, job_hours=8, top_n=5, allow_interruptible=allow_interruptible)
    priced = raw["_p116_priced"]
    out = _final(cost_per_job.estimate_job_cost(d, gpu, job_hours=8, top_n=5,
                                                allow_interruptible=allow_interruptible), mode)
    n, rec, unrec = _expected_unknown(priced)
    assert out["unknown_count"] == n
    assert out["unknown_recoverable_count"] == rec
    assert out["unknown_unrecoverable_count"] == unrec
    assert out["unknown_recoverable_count"] + out["unknown_unrecoverable_count"] == out["unknown_count"]
    # Same split rule as find_available_gpus: its own counts also sum to its unknown_total.
    f = deals.find_available_gpus(d, gpu, limit=25, on_demand_only=not allow_interruptible)
    assert f["unknown_recoverable_count"] + f["unknown_unrecoverable_count"] == f["unknown_total"]
    for k in ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count"):
        assert isinstance(out[k], int) and out[k] >= 0


def test_recoverable_reasons_are_the_find_available_gpus_reasons():
    assert deals.UNKNOWN_RECOVERABLE_REASONS == ("stale", "held_stale")
    d = _feed()
    seen_rec = False
    for gpu in GPUS:
        raw = cost_per_job._estimate_job_cost(d, gpu, job_hours=8)
        _, rec, _ = _expected_unknown(raw["_p116_priced"])
        out = cost_per_job.estimate_job_cost(d, gpu, job_hours=8)
        assert out["unknown_recoverable_count"] == rec
        seen_rec = seen_rec or rec > 0
    assert seen_rec, "feed should exercise at least one recoverable unknown row"


def test_counts_do_not_depend_on_top_n():
    d = _feed()
    a = cost_per_job.estimate_job_cost(d, "H100", job_hours=8, top_n=1)
    b = cost_per_job.estimate_job_cost(d, "H100", job_hours=8, top_n=25)
    for k in ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count"):
        assert a[k] == b[k]


@pytest.mark.parametrize("mode", MODES)
def test_stock_age_printed_beside_top_pick_rate(mode):
    d = _feed()
    raw = cost_per_job.estimate_job_cost(d, "H100", job_hours=8)
    top = raw["results"][0]
    age = top["stock_age_hours"]
    assert isinstance(age, (int, float))
    out = _final(raw, mode)
    want = "at ${:,.2f} (stock_age_hours {:g})".format(top["compute_subtotal_usd"], age)
    assert want in out["summary"]
    assert out["summary"].index("(stock_age_hours") < out["summary"].index("instance(s)")


def _synthetic_stock_age_feed(age_hours):
    """A single synthetic offer. Its price has timestamps even when its stock read does not."""
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    price_stamp = "2026-01-15T11:00:00Z"
    if age_hours is None:
        availability = {"status": "unknown", "in_stock": None, "stock_read_at": None, "checked_at": None}
    else:
        read_stamp = (now - timedelta(hours=age_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        availability = {"status": "available when checked", "in_stock": True,
                        "stock_read_at": read_stamp, "checked_at": read_stamp}
    return {
        "feed_updated_at": "2026-01-15T12:00:00Z",
        "rates": [{
            "advertiser": "Example Vendor",
            "gpu": "B200",
            "vram_gb": 180,
            "gpu_count": 1,
            "min_gpus": 1,
            "tier": "On-demand",
            "tier_class": "on-demand",
            "interruptible": False,
            "unit": "hour",
            "billing_unit": "hourly",
            "price_usd": 7.36,
            "hourly_equiv_usd": 7.36,
            "checked_at": price_stamp,
            "verified_at": price_stamp,
            "source_url": "https://example.com/prices",
            "availability": availability,
        }],
    }


@pytest.mark.parametrize("mode", MODES)
def test_null_stock_age_is_not_printed_as_zero(mode, monkeypatch):
    d = _synthetic_stock_age_feed(None)
    monkeypatch.setenv("LW_AVAIL_NOW", d["feed_updated_at"])
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    raw = cost_per_job.estimate_job_cost(d, "B200", job_hours=8, now=now)
    assert len(raw["results"]) == 1
    assert raw["results"][0]["vendor"] == "Example Vendor"
    assert raw["results"][0]["stock_age_hours"] is None
    assert raw["results"][0]["stock_read_state"] == "never_read"
    out = _final(raw, mode)
    if mode == "full":
        assert "stock_age_hours" in out["results"][0]
        assert out["results"][0]["stock_age_hours"] is None
    else:
        assert out["results"][0].get("stock_age_hours") is None
    assert "stock_age_hours" not in raw["summary"]
    assert "stock_age_hours" not in out["summary"]
    assert "at ${:,.2f} (".format(raw["results"][0]["compute_subtotal_usd"]) in out["summary"]
    # Nothing is printed between the rate and the instance count, in particular not an invented zero age.
    for summary in (raw["summary"], out["summary"]):
        assert "Example Vendor B200 at $58.88 (1 instance(s), 1 GPUs billed) for 8 h;" in summary
        offer = summary[summary.index("Example Vendor"):summary.index("for 8 h;")]
        assert "0" not in offer.replace("B200", "", 1), offer


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("age", [0.4, 0.0])
def test_synthetic_known_stock_age_is_printed_beside_top_pick_rate(mode, age, monkeypatch):
    d = _synthetic_stock_age_feed(age)
    monkeypatch.setenv("LW_AVAIL_NOW", d["feed_updated_at"])
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    raw = cost_per_job.estimate_job_cost(d, "B200", job_hours=8, now=now)
    assert len(raw["results"]) == 1
    top = raw["results"][0]
    assert top["vendor"] == "Example Vendor"
    assert top["stock_age_hours"] == age
    out = _final(raw, mode)
    if mode == "full":
        assert out["results"][0]["stock_age_hours"] == age
    want = "at ${:,.2f} (stock_age_hours {:g})".format(top["compute_subtotal_usd"], age)
    assert want in out["summary"]
    assert out["summary"].index("(stock_age_hours") < out["summary"].index("instance(s)")


@pytest.mark.parametrize("gpu,reason,phrase", [
    ("L4", "cheaper_fresh_ranked_lower_by_tier", "Cheaper fresh rate ranked lower:"),
    ("L40S", "stock_unverified", "Cheaper price reference ranked lower (stock unverified"),
])
@pytest.mark.parametrize("mode", MODES)
def test_ranking_marker_matches_summary_and_returned_rows(gpu, reason, phrase, mode):
    d = _feed()
    out = _final(cost_per_job.estimate_job_cost(d, gpu, job_hours=8, top_n=5), mode)
    # Which GPU shows a given demotion note depends on live stock. If the named GPU does not show it on this feed,
    # check the same note on another GPU that does; the feed must still exercise the note somewhere, and on every
    # GPU the note and the marker must agree (checked below). No assertion on the matched marker is relaxed.
    if phrase not in out["summary"]:
        for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
            try:
                cand = _final(cost_per_job.estimate_job_cost(d, g, job_hours=8, top_n=5), mode)
            except Exception:  # noqa: BLE001  a GPU with no rankable hourly rate is not a candidate
                continue
            if cand.get("results") and phrase in cand.get("summary", ""):
                gpu, out = g, cand
                break
    assert phrase in out["summary"], f"no GPU on this feed shows {phrase!r}"
    rb = out["ranking_basis"]
    assert rb["top_rate_id"] == out["results"][0]["rate_id"]
    hits = [e for e in rb["cheaper_ranked_lower"] if e["reason"] == reason]
    assert len(hits) == 1
    e = hits[0]
    returned = {r["rate_id"]: r for r in out["results"]}
    assert e["rate_id"] in returned and e["rate_id"] != rb["top_rate_id"]
    assert e["compute_subtotal_usd"] < out["results"][0]["compute_subtotal_usd"]
    # Brief marker entries carry rate_id, compute_subtotal_usd and reason only; a cheaper_ranked_lower row is a
    # returned row, so its vendor and gpu are read from that returned row (same values as the full entry).
    named = e if "vendor" in e else returned[e["rate_id"]]
    if "vendor" not in e:
        assert mode == "brief"
        assert named["vendor"] == returned[e["rate_id"]]["vendor"]
    assert "{} {}".format(named["vendor"], named["gpu"]) in out["summary"]
    assert "${:,.2f}".format(e["compute_subtotal_usd"]) in out["summary"]
    for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
        try:
            o = _final(cost_per_job.estimate_job_cost(d, g, job_hours=8, top_n=5), mode)
        except Exception:  # noqa: BLE001
            continue
        if not o.get("results"):
            continue
        marked = [x for x in o["ranking_basis"]["cheaper_ranked_lower"] if x["reason"] == reason]
        assert bool(marked) == (phrase in o["summary"]), (g, reason)
        assert len(marked) <= 1, (g, reason)


def _demoted(out):
    return ("Cheaper fresh rate ranked lower" in out["summary"]
            or "Cheaper price reference ranked lower" in out["summary"])


@pytest.mark.parametrize("mode", MODES)
def test_no_demotion_gives_empty_markers(mode):
    d = _feed()
    out = _final(cost_per_job.estimate_job_cost(d, "RTX 4090", job_hours=8, top_n=25), mode)
    # Whether RTX 4090 itself has no demotion depends on live stock. When it does not, the same no-demotion case is
    # checked on another GPU that has none; the feed must still exercise it somewhere. No assertion is relaxed.
    if _demoted(out):
        for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
            try:
                cand = _final(cost_per_job.estimate_job_cost(d, g, job_hours=8, top_n=25), mode)
            except Exception:  # noqa: BLE001  a GPU with no rankable hourly rate is not a candidate
                continue
            if cand.get("results") and not _demoted(cand):
                out = cand
                break
    assert "Cheaper fresh rate ranked lower" not in out["summary"] and "Cheaper price reference ranked lower" not in out["summary"]
    assert out["ranking_basis"]["cheaper_ranked_lower"] == []
    assert out["cheaper_excluded"] == []
    assert out["ranking_basis"]["top_rate_id"] == out["results"][0]["rate_id"]
    # On every GPU, a summary with no demotion note must carry empty ranked-lower markers.
    for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
        try:
            o = _final(cost_per_job.estimate_job_cost(d, g, job_hours=8, top_n=25), mode)
        except Exception:  # noqa: BLE001
            continue
        if not o.get("results") or _demoted(o):
            continue
        assert o["ranking_basis"]["cheaper_ranked_lower"] == [], g


@pytest.mark.parametrize("mode", MODES)
def test_cheaper_excluded_lists_only_rows_cut_by_top_n(mode):
    d = _feed()

    def _case(g):
        raw = cost_per_job._estimate_job_cost(d, g, job_hours=8, top_n=5)
        priced = raw["_p116_priced"]
        out = _final(cost_per_job.estimate_job_cost(d, g, job_hours=8, top_n=5), mode)
        returned = {rate_id(r) for r in priced[:5]}
        want = sorted(rate_id(r) for r in priced[5:] if r["monthly_cost_usd"] < priced[0]["monthly_cost_usd"])
        got = sorted(e["rate_id"] for e in out["cheaper_excluded"])
        return out, returned, want, got

    out, returned, want, got = _case("L40S")
    # Whether L40S has cheaper rows cut by top_n depends on live prices. Every GPU must still list exactly the
    # cheaper rows cut by top_n, and when L40S has none, the non-empty case is checked on another GPU that has one.
    for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
        try:
            _o, _ret, _want, _got = _case(g)
        except Exception:  # noqa: BLE001  a GPU with no rankable hourly rate is not a candidate
            continue
        assert _got == _want, g
        assert not (set(_got) & _ret), g
    if not want:
        for g in sorted({r["gpu"] for r in d["rates"] if r.get("gpu")}):
            try:
                cand = _case(g)
            except Exception:  # noqa: BLE001
                continue
            if cand[2]:
                out, returned, want, got = cand
                break
    assert got == want and got, "no GPU on this feed has a cheaper row cut by top_n"
    assert not (set(got) & returned)
    assert all(e["reason"] == "cut_by_top_n" for e in out["cheaper_excluded"])
    # A cheaper row cut by top_n is never presented as a returned ranked-lower row.
    assert not ({e["rate_id"] for e in out["ranking_basis"]["cheaper_ranked_lower"]} - returned)


@pytest.mark.parametrize("gpu", GPUS)
def test_brief_and_full_carry_identical_new_fields(gpu):
    d = _feed()
    raw = cost_per_job.estimate_job_cost(d, gpu, job_hours=8)
    b, f = _final(raw, "brief"), _final(raw, "full")
    for k in NEW_KEYS:
        assert k in b and k in f
    for k in ("unknown_count", "unknown_recoverable_count", "unknown_unrecoverable_count"):
        assert b[k] == f[k]
    # Brief keeps every marker entry, in order, with the same rate_id, compute_subtotal_usd and reason as full; only
    # vendor, gpu, tier, tier_class and tracked_url are left off, and that is declared in brief_trimmed.
    keep = ("rate_id", "compute_subtotal_usd", "reason")
    proj = lambda lst: [{k: e[k] for k in keep} for e in lst]
    b_lower, f_lower = b["ranking_basis"]["cheaper_ranked_lower"], f["ranking_basis"]["cheaper_ranked_lower"]
    assert proj(b_lower) == proj(f_lower)
    assert proj(b["cheaper_excluded"]) == proj(f["cheaper_excluded"])
    for k in ("top_rate_id", "top_is_rentable_now", "rule"):
        assert b["ranking_basis"][k] == f["ranking_basis"][k]
    condensed = [e for e in f_lower + f["cheaper_excluded"] if set(e) - set(keep)]
    for e in b_lower + b["cheaper_excluded"]:
        assert set(e) <= set(keep)
    if condensed:
        om = b["brief_trimmed"]["ranking_marker_fields_omitted"]
        assert om["entries"] == len(condensed) and om["see"].startswith("mode=full")
        assert set(om["fields"]) == {k for e in condensed for k in set(e) - set(keep)}
    else:
        assert b["ranking_basis"] == f["ranking_basis"] and b["cheaper_excluded"] == f["cheaper_excluded"]


@pytest.mark.parametrize("gpu", GPUS)
def test_brief_growth_from_new_fields_is_bounded(gpu):
    d = _feed()
    b = _final(cost_per_job.estimate_job_cost(d, gpu, job_hours=8), "brief")
    stripped = {k: v for k, v in b.items() if k not in NEW_KEYS}
    assert _size(b) - _size(stripped) < 4000
