"""P91: one shared provider-wide outage record instead of N separate attempt_failed rows."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.provider_outage import (
    FEED_KEY,
    ROW_REF_KEY,
    apply_to_feed,
    detect_outages,
    outage_id,
    rate_key,
)
from core.stock_read_state import ATTEMPT_FAILED, IN_STOCK, NEVER_ATTEMPTED, apply_to_feed as apply_stock

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
REASON = "no_source:api_null_signal"
OTHER = "type_wide_hint_no_region_confirmed"
WINDOW = "2026-12-05T18:44:10Z"


def _rate(gpu, reason=REASON, outcome=ATTEMPT_FAILED, when=WINDOW, usable=None, provider="RunPod",
          tier="On-demand (Community Cloud)", vram=80):
    row = {
        "advertiser": provider,
        "gpu": gpu,
        "vram_gb": vram,
        "tier": tier,
        "gpu_count": 1,
        "hourly_equiv_usd": 1.0,
        "stock_read_outcome": outcome,
        "stock_read_outcome_reason": reason if outcome == ATTEMPT_FAILED else None,
        "last_attempt_at": when if outcome != NEVER_ATTEMPTED else None,
        "last_usable_read_at": usable,
        "availability": {"checked_at": when} if outcome != NEVER_ATTEMPTED else {},
    }
    return row


def test_same_reason_window_emits_one_outage_and_keeps_rows():
    rates = [_rate("H100 SXM"), _rate("H100 PCIe"), _rate("A100 SXM", usable="2026-10-30T13:37:35Z")]
    payload = {"rates": rates}
    apply_to_feed(payload, history=[])
    assert len(payload[FEED_KEY]) == 1
    o = payload[FEED_KEY][0]
    assert o["provider"] == "RunPod"
    assert o["tier"] == "On-demand (Community Cloud)"
    assert o["reason"] == REASON
    assert o["affected_count"] == 3
    assert o["last_attempt_at"] == WINDOW
    assert o["last_usable_read_at"] == "2026-10-30T13:37:35Z"
    assert o["since"] is None
    assert o["since_null_reason"] == "availability_history_not_available"
    assert len(rates) == 3
    for r in rates:
        assert r["stock_read_outcome"] == ATTEMPT_FAILED
        assert r[ROW_REF_KEY] == o["id"]
        assert r["stock_read_outcome_reason"] == REASON


def test_mixed_reasons_do_not_qualify():
    rates = [_rate("H100 SXM"), _rate("H100 NVL", reason=OTHER)]
    assert detect_outages(rates, history=[]) == []
    payload = {"rates": rates}
    apply_to_feed(payload, history=[])
    assert payload[FEED_KEY] == []
    assert all(ROW_REF_KEY not in r for r in rates)
    assert all(r["stock_read_outcome"] == ATTEMPT_FAILED for r in rates)


def test_one_usable_probed_row_blocks_outage():
    rates = [_rate("H100 SXM"), _rate("H100 PCIe", reason=None, outcome=IN_STOCK)]
    assert detect_outages(rates, history=[]) == []


def test_never_attempted_rows_are_ignored():
    rates = [
        _rate("H100 SXM"),
        _rate("H100 PCIe"),
        _rate("RTX 4090", reason=None, outcome=NEVER_ATTEMPTED, when=None),
    ]
    out = detect_outages(rates, history=[])
    assert len(out) == 1
    assert out[0]["affected_count"] == 2
    assert all("RTX 4090" not in k for k in out[0]["affected_keys"])


def test_single_failed_row_is_not_an_outage():
    assert detect_outages([_rate("H100 SXM")], history=[]) == []


def test_attempts_farther_apart_than_window_do_not_qualify():
    rates = [
        _rate("H100 SXM", when="2026-12-05T18:44:10Z"),
        _rate("H100 PCIe", when="2026-12-06T06:44:11Z"),  # 12h+1s
    ]
    assert detect_outages(rates, history=[]) == []
    # True 8h+1s bound (18:44:10 + 8h = 02:44:10; +1s does not qualify).
    rates[1]["last_attempt_at"] = "2026-12-06T02:44:11Z"
    rates[1]["availability"]["checked_at"] = "2026-12-06T02:44:11Z"
    assert detect_outages(rates, history=[]) == []
    # Exactly 8h still qualifies (inclusive).
    rates[1]["last_attempt_at"] = "2026-12-06T02:44:10Z"
    rates[1]["availability"]["checked_at"] = "2026-12-06T02:44:10Z"
    assert len(detect_outages(rates, history=[])) == 1


def test_since_from_injected_history_transition():
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    ok_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
    ]
    bad_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-04T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-04T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
    ]
    history = [("2026-12-01T12:00:00Z", ok_rows), ("2026-12-04T10:00:00Z", bad_rows)]
    out = detect_outages(failed, history=history)
    assert out[0]["since"] == "2026-12-04T10:00:00Z"
    assert out[0]["since_null_reason"] is None


def test_since_null_when_history_starts_in_failure():
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    bad_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": None, "availability_checked_at": "2026-11-01T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": None, "availability_checked_at": "2026-11-01T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
    ]
    history = [("2026-11-01T10:00:00Z", bad_rows)]
    out = detect_outages(failed, history=history)
    assert out[0]["since"] is None
    assert out[0]["since_null_reason"] == "failure_run_starts_before_recorded_history"


def test_tools_include_outage_only_when_results_intersect(monkeypatch):
    from core.deals import compare_gpu_prices, find_available_gpus
    # Fixture rows are dated WINDOW, so judge them one hour after WINDOW. conftest pins the clock to the committed feed
    # stamp, which moves on every refresh: once it passed WINDOW + 168 h (2026-12-12T18:44Z) every fixture row aged out
    # of the current-price window and compare returned no results.
    monkeypatch.setenv("LW_AVAIL_NOW", "2026-12-05T19:44:10Z")
    failed = [_rate("H100 SXM"), _rate("H100 PCIe")]
    other = _rate("H100 SXM", provider="Lambda", tier="On-Demand")
    other["stock_read_outcome"] = IN_STOCK
    other["stock_read_outcome_reason"] = None
    other["availability"] = {"in_stock": True, "checked_at": WINDOW}
    other["verified_at"] = WINDOW
    other["source_url"] = "https://example.com/h100"
    for r in failed:
        r["verified_at"] = WINDOW
        r["source_url"] = "https://example.com/rp"
        r["availability"] = {"in_stock": None, "checked_at": WINDOW, "availability_reason": "no_source",
                             "availability_reason_detail": "api_null_signal"}
    payload = {"rates": failed + [other], "feed_updated_at": WINDOW}
    apply_stock(payload)
    apply_to_feed(payload, history=[])
    assert payload[FEED_KEY]  # RunPod group still qualifies after re-apply? apply_stock may rewrite outcomes
    cmp_hit = compare_gpu_prices(payload, "H100", limit=10)
    assert cmp_hit[FEED_KEY]
    assert any(r.get(ROW_REF_KEY) for r in cmp_hit["results"] if r.get("advertiser") == "RunPod")
    # A vendor-only match with no failed RunPod rows in the result: use a gpu only Lambda has? 
    # Lambda and RunPod both H100 — compare will include both. Use a different gpu for negative case.
    only_lambda = [other, _rate("A100 SXM"), _rate("A100 PCIe")]  # A100s failed RunPod
    only_lambda[0] = {**other, "gpu": "B200"}
    only_lambda[0]["availability"] = {"in_stock": True, "checked_at": WINDOW}
    pay2 = {"rates": only_lambda, "feed_updated_at": WINDOW}
    apply_stock(pay2)
    apply_to_feed(pay2, history=[])
    miss = compare_gpu_prices(pay2, "B200", limit=10)
    assert miss["results"]
    assert miss[FEED_KEY] == []
    # find: unknown/sold/available lists
    found = find_available_gpus(payload, "H100", gpus=1, limit=10)
    assert FEED_KEY in found


def test_content_build_id_ignores_outage_ref():
    from core.ids import content_build_id
    a = [_rate("H100 SXM"), _rate("H100 PCIe")]
    b = [_rate("H100 SXM"), _rate("H100 PCIe")]
    apply_to_feed({"rates": b}, history=[])
    assert any(r.get(ROW_REF_KEY) for r in b)
    assert content_build_id(a) == content_build_id(b)


def test_plugin_compare_mentions_p91():
    import inspect
    from mcp_server import server
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    tool = next(t for t in plugin["tools"] if t["name"] == "compare_gpu_prices")
    assert "provider_outages (P91)" in (inspect.getdoc(server.compare_gpu_prices) or "")
    assert "provider_outages (P91)" in (inspect.getdoc(server.find_available_gpus) or "")
    assert inspect.cleandoc(tool["description"] or "").strip() == (inspect.getdoc(server.compare_gpu_prices) or "").strip()


def test_published_outages_obey_the_rule():
    feed = json.loads(FEED.read_text())
    assert isinstance(feed.get(FEED_KEY), list)
    rates = [r for r in feed["rates"] if isinstance(r, dict)]
    # Re-detect with no git walk must agree on membership (since may differ if history was used).
    recomputed = detect_outages(rates, history=[])
    published_ids = {o["id"] for o in feed[FEED_KEY]}
    detected_ids = {o["id"] for o in recomputed}
    assert published_ids == detected_ids
    for o in feed[FEED_KEY]:
        group = [r for r in rates if (r.get("advertiser") == o["provider"] and r.get("tier") == o["tier"])]
        probed = [r for r in group if r.get("stock_read_outcome") != NEVER_ATTEMPTED]
        assert len(probed) >= 2
        assert all(r.get("stock_read_outcome") == ATTEMPT_FAILED for r in probed)
        assert {r.get("stock_read_outcome_reason") for r in probed} == {o["reason"]}
        refs = {r.get(ROW_REF_KEY) for r in rates if r.get(ROW_REF_KEY) == o["id"]}
        assert refs == {o["id"]}


def test_runpod_community_on_current_feed():
    """Live count: mixed reasons today means Community does not qualify; keep rows visible."""
    feed = json.loads(FEED.read_text())
    comm = [r for r in feed["rates"]
            if r.get("advertiser") == "RunPod" and r.get("tier") == "On-demand (Community Cloud)"]
    if not comm:
        pytest.skip("no RunPod Community rows on this feed")
    probed = [r for r in comm if r.get("stock_read_outcome") != NEVER_ATTEMPTED]
    reasons = {r.get("stock_read_outcome_reason") for r in probed}
    oid = outage_id("RunPod", "On-demand (Community Cloud)")
    published = [o for o in feed.get(FEED_KEY) or [] if o.get("id") == oid]
    if len(reasons) != 1 or any(r.get("stock_read_outcome") != ATTEMPT_FAILED for r in probed):
        assert published == []
        assert all(r.get("stock_read_outcome") for r in comm)  # rows still present
    else:
        assert published and published[0]["reason"] in reasons


def test_duplicate_series_key_is_not_two_affected():
    """N1: the N>=2 gate and affected_count both use unique series keys."""
    a = _rate("H100 SXM")
    b = _rate("H100 SXM")  # same series key
    assert detect_outages([a, b], history=[]) == []
    c = _rate("H100 PCIe")
    out = detect_outages([a, b, c], history=[])
    assert len(out) == 1 and out[0]["affected_count"] == 2
    assert len(out[0]["affected_keys"]) == 2


def test_price_checked_at_is_not_an_attempt():
    """N2: a price-row checked_at is not stock-attempt evidence."""
    a = _rate("H100 SXM")
    b = _rate("H100 PCIe")
    for r in (a, b):
        r["last_attempt_at"] = None
        r["availability"] = {}  # no availability.checked_at
        r["checked_at"] = WINDOW
    assert detect_outages([a, b], history=[]) == []
    # availability.checked_at still counts as a stock attempt
    for r in (a, b):
        r["availability"] = {"checked_at": WINDOW}
    assert len(detect_outages([a, b], history=[])) == 1


def test_since_ignores_other_provider_stamp_in_same_snapshot():
    """B1: since is the group's own check time, not the newest stamp in the whole snapshot."""
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    ok_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
    ]
    bad_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-02T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-02T10:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        {"vendor": "Lambda", "tier": "On-Demand", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-02T23:59:00Z",
         "availability_reason": "in_stock"},
    ]
    # Injected tuple stamp is deliberately the whole-snapshot max; since must still be 10:00.
    history = [("2026-12-01T12:00:00Z", ok_rows), ("2026-12-02T23:59:00Z", bad_rows)]
    out = detect_outages(failed, history=history)
    assert out[0]["since"] == "2026-12-02T10:00:00Z"
    assert out[0]["since_null_reason"] is None


def test_since_null_when_later_than_last_attempt():
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    ok_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
    ]
    later = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-06T20:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": None, "availability_checked_at": "2026-12-06T20:00:00Z",
         "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
    ]
    history = [("2026-12-01T12:00:00Z", ok_rows), ("2026-12-06T20:00:00Z", later)]
    out = detect_outages(failed, history=history)
    assert out[0]["since"] is None
    assert out[0]["since_null_reason"] == "since_after_last_attempt_at"
    assert out[0]["last_attempt_at"] == WINDOW


def test_since_not_visible_when_history_exists_but_does_not_show_failure():
    """N3: history was loaded but does not show this failure run."""
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    ok_rows = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
    ]
    out = detect_outages(failed, history=[("2026-12-01T12:00:00Z", ok_rows)])
    assert out[0]["since"] is None
    assert out[0]["since_null_reason"] == "failure_not_visible_in_committed_history"
    empty = detect_outages(failed, history=[])
    assert empty[0]["since_null_reason"] == "availability_history_not_available"


def _write_latest(repo: Path, rows: list) -> None:
    dest = repo / "data" / "gpu_availability" / "latest.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"rows": rows}) + "\n")


def _git(repo: Path, *args: str) -> None:
    import subprocess
    subprocess.check_call(["git", "-C", str(repo), *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_since_from_git_uses_group_stamp_not_whole_snapshot(tmp_path, monkeypatch):
    """B1: the real _since_from_git path stamps since from the matched group only."""
    import subprocess
    from core.provider_outage import _since_from_git

    repo = tmp_path / "p91git"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "p91@test.invalid")
    _git(repo, "config", "user.name", "P91 Test")
    # First commit: group is in stock.
    ok = [
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
        {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
         "in_stock": True, "availability_checked_at": "2026-12-01T12:00:00Z",
         "availability_reason": "in_stock"},
    ]
    _write_latest(repo, ok)
    _git(repo, "add", "data/gpu_availability/latest.json")
    _git(repo, "commit", "-m", "ok")
    # Failure run starts: group at 10:00, another provider at 23:59 in the same snapshot.
    def failed_at(stamp, extra=None):
        rows = [
            {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "H100 SXM",
             "in_stock": None, "availability_checked_at": stamp,
             "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
            {"vendor": "RunPod", "tier": "On-demand (Community Cloud)", "gpu": "A100 SXM",
             "in_stock": None, "availability_checked_at": stamp,
             "availability_reason": "no_source", "availability_reason_detail": "api_null_signal"},
        ]
        if extra:
            rows.append(extra)
        return rows
    _write_latest(repo, failed_at("2026-12-02T10:00:00Z", {
        "vendor": "Lambda", "tier": "On-Demand", "gpu": "H100 SXM",
        "in_stock": True, "availability_checked_at": "2026-12-02T23:59:00Z",
        "availability_reason": "in_stock",
    }))
    _git(repo, "add", "data/gpu_availability/latest.json")
    _git(repo, "commit", "-m", "fail-12-02")
    for day, stamp in (("03", "2026-12-03T10:00:00Z"), ("04", "2026-12-04T10:00:00Z")):
        _write_latest(repo, failed_at(stamp))
        _git(repo, "add", "data/gpu_availability/latest.json")
        _git(repo, "commit", "-m", f"fail-12-{day}")

    monkeypatch.setattr("core.provider_outage._repo_root", lambda: repo)
    since, reason = _since_from_git("RunPod", "On-demand (Community Cloud)", REASON)
    assert reason is None
    assert since == "2026-12-02T10:00:00Z"

    # detect_outages with history=None must use the same git path.
    failed = [_rate("H100 SXM"), _rate("A100 SXM")]
    out = detect_outages(failed, history=None)
    assert out[0]["since"] == "2026-12-02T10:00:00Z"
    assert out[0]["since_null_reason"] is None
