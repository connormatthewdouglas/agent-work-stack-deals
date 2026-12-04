"""Public /api/ docs page exists and states live-checked API facts."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_seo_pages as g  # noqa: E402


def test_api_docs_page_exists_and_covers_public_api():
    path = ROOT / "api" / "index.html"
    assert path.is_file()
    s = path.read_text(encoding="utf-8")
    assert "Lantern Works" in s
    assert "Frosty" not in s
    assert "Connor" not in s
    assert "/api/v1/gpu-prices.json" in s
    assert "https://lantern-works-mcp.lantern-works.workers.dev/mcp" in s
    assert "Streamable HTTP" in s
    assert "No API key is required" in s
    assert "Access-Control-Allow-Origin: *" in s
    assert "no published rate limit" in s
    assert "CC BY 4.0" in s
    assert 'href="https://thelanternworks.com/methodology/"' in s
    assert 'href="https://thelanternworks.com/privacy/"' in s
    assert 'href="https://thelanternworks.com/disclosure/"' in s
    assert "<loc>https://thelanternworks.com/api/</loc>" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    # Docs live at /api/index.html beside, not instead of, the JSON feeds.
    assert (ROOT / "api" / "v1" / "gpu-prices.json").is_file()


def test_api_docs_page_covers_p70_expiry_and_p71_alerts():
    s = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    assert 'id="availability-expiry"' in s
    assert "still valid at the exact expiry instant" in s
    assert "equals <code>availability_expires_at</code>" in s or "equals availability_expires_at" in s
    assert "no grace period" in s and "no clock-skew tolerance" in s
    assert "current UTC time" in s
    assert 'id="price-alerts"' in s
    assert "would_have_crossed" in s
    assert "not stored" in s
    assert "new evaluation of the current price" in s
    assert "not a delayed fire" in s
    assert "data_age_hours" in s
    assert "not from <code>feed_updated_at</code>" in s
    assert "Frosty" not in s and "Connor" not in s
    fa = (ROOT / "for-agents" / "index.html").read_text(encoding="utf-8")
    assert "still valid at the exact expiry instant" in fa
    assert "no clock-skew tolerance" in fa
    assert "find_available_gpus" in fa
    llms = (ROOT / "llms.txt").read_text(encoding="utf-8")
    assert "including at the exact expiry instant" in llms
    assert "no clock-skew tolerance" in llms



def test_redeem_url_plain_words_do_not_say_the_the():
    assert g.plain_words("Sign up via the redeem_url for proxies.") == "Sign up via the sign-up link for proxies."
    assert g.plain_words("Open the redeem_url link and get a free API key.") == "Open the sign-up link and get a free API key."
    assert "the the" not in g.plain_words("Start on the free plan via the redeem_url affiliate link.")
    assert "sign-up link link" not in g.plain_words("Open the redeem_url link and get a free API key.")


def test_trueproxies_disclosure_names_vendor_once():
    html = (ROOT / "deals" / "trueproxies-001" / "index.html").read_text(encoding="utf-8")
    assert "Lantern Works may earn a commission if you sign up through this TrueProxies link." in html
    assert "this link from TrueProxies" not in html
    assert "; we may earn a commission from TrueProxies." not in html


def test_api_and_for_agents_document_job_days_and_tracked_url():
    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    fa = (ROOT / "for-agents" / "index.html").read_text(encoding="utf-8")
    for s in (api, fa):
        assert 'id="estimate-job-cost"' in s
        assert "job_days" in s and "tracked_url" in s
        assert "wall-clock" in s
        assert "job_hours = job_days" in s or "job_hours = job_days" in s.replace("&times;", "×")
        assert "invalid_argument" in s
        assert "job_hours" in s and "job_days" in s
        assert "20,000" in s or "20000" in s
        assert "834" in s
        assert "not a reservation" in s
        assert "/go/" in s and "src=mcp" in s
        assert "lantern-works-telemetry.lantern-works.workers.dev/go/" in s
        assert "not from the caller" in s
        assert "receipt" in s.lower()
        assert "Frosty" not in s and "Connor" not in s
    assert 'href="https://thelanternworks.com/for-agents/#estimate-job-cost"' in api
    assert 'href="https://thelanternworks.com/api/#estimate-job-cost"' in fa


def test_api_and_for_agents_document_rent_here():
    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    fa = (ROOT / "for-agents" / "index.html").read_text(encoding="utf-8")
    for s in (api, fa):
        assert 'id="rent-here"' in s
        assert "rent_here" in s and "rent_url" in s and "tracked_url" in s
        assert "top 3" in s
        for name in ("compare_gpu_prices", "find_available_gpus", "estimate_job_cost"):
            assert f"<code>{name}</code>" in s
        assert "referral_disclosure" in s
        assert "src=mcp" in s and "/go/" in s
        assert "Frosty" not in s and "Connor" not in s
    assert 'href="https://thelanternworks.com/for-agents/#rent-here"' in api
    assert 'href="https://thelanternworks.com/api/#rent-here"' in fa



def test_api_and_for_agents_document_job_interruption():
    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    fa = (ROOT / "for-agents" / "index.html").read_text(encoding="utf-8")
    for s in (api, fa):
        assert 'id="job-interruption"' in s
        assert "checkpoint_interval_hours" in s and "acceptable_restarts" in s
        assert "worst_case_compute_usd" in s
        assert "zero-interruption floor" in s
        assert "cost_cap_usd" in s and "within_cost_cap" in s
        assert "non_comparable_costs" in s
        assert "Frosty" not in s and "Connor" not in s
    assert 'href="https://thelanternworks.com/for-agents/#job-interruption"' in api
    assert 'href="https://thelanternworks.com/api/#job-interruption"' in fa


def test_api_and_for_agents_document_horizon():
    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    fa = (ROOT / "for-agents" / "index.html").read_text(encoding="utf-8")
    for s in (api, fa):
        assert 'id="horizon"' in s
        assert "needed_until" in s and "needed_from" in s
        assert "available_past_horizon" in s
        assert "available_expires_before_horizon" in s
        assert "available_no_expiry" in s
        assert "not invented" in s
        assert "find_available_gpus" in s
        assert "Frosty" not in s and "Connor" not in s
    assert 'href="https://thelanternworks.com/for-agents/#horizon"' in api
    assert 'href="https://thelanternworks.com/api/#horizon"' in fa


def test_api_docs_page_documents_p85_change_history():
    """P85: both sides of a price move are documented, with a worked example from this tree."""
    import api_docs_page

    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    meth = (ROOT / "methodology" / "index.html").read_text(encoding="utf-8")
    assert 'id="change-history"' in api
    assert 'id="change-history"' in meth
    for s in (api, meth):
        assert "from_hourly_usd" in s
        assert "to_hourly_usd" in s
        assert "/data/snapshots/" in s
        assert "/api/v1/gpu-prices/history.json" in s
        assert "Frosty" not in s and "Connor" not in s
    assert "old_hourly_usd" in api and "new_hourly_usd" in api
    assert "get_price_changes" in api
    # Honest limits: history.changes is up/down only; latest-day feed is replaced.
    assert "up/down price moves" in api
    assert "replaced at the next refresh" in api
    assert "change_kind" in api and "previous_key" in api
    assert "resize" in api
    assert "rekey" in api
    # P83 kinds, not the pre-P83 set alone
    assert "change_kind</code> of <code>price</code>, <code>resize</code>, <code>both</code>, <code>rekey</code>, or <code>stock</code>" in api
    assert "no published retention cap" in api or "not pruned" in api
    assert 'href="https://thelanternworks.com/api/#change-history"' in meth

    ex = api_docs_page.worked_change_example(ROOT)
    assert ex is not None
    # The example on the page is recomputed from snapshot rows and matches history.json.
    assert ex["vendor"] in api
    assert ex["gpu"] in api
    assert ex["event_id"] in api
    assert str(ex["from_hourly_usd"]) in api
    assert str(ex["to_hourly_usd"]) in api
    assert str(ex["change_pct"]) in api
    assert ex["previous_date"] in api and ex["date"] in api
    assert ex["change_pct"] == ex["published_change_pct"]
    assert f"/data/snapshots/{ex['previous_date']}.json" in api
    assert f"/data/snapshots/{ex['date']}.json" in api

    ret = api_docs_page.snapshot_retention(ROOT)
    assert ret is not None
    assert ret["first"] in api and ret["last"] in api
    assert str(ret["count"]) in api
    for miss in ret["missing"]:
        assert miss in api
        assert miss in meth


def test_worked_change_example_recomputes_from_snapshot_rows():
    import api_docs_page

    ex = api_docs_page.worked_change_example(ROOT)
    assert ex is not None
    old, new = float(ex["from_hourly_usd"]), float(ex["to_hourly_usd"])
    assert ex["abs_usd"] == round(new - old, 4)
    assert ex["change_pct"] == round((new - old) / old * 100, 1)
    # Confirmed against history.json for the same event.
    import json
    hist = json.loads((ROOT / "api" / "v1" / "gpu-prices" / "history.json").read_text(encoding="utf-8"))
    row = next(c for c in hist["changes"] if c.get("event_id") == ex["event_id"])
    assert row["from_hourly_usd"] == ex["from_hourly_usd"]
    assert row["to_hourly_usd"] == ex["to_hourly_usd"]
    assert row["change_pct"] == ex["change_pct"]

def test_both_kind_reason_min_rentable_appeared():
    import api_docs_page

    reason = api_docs_page.both_kind_reason(
        {"change_kind": "both", "change": "down"},
        {"hourly_usd": 0.39, "gpu_count": 1},
        {"hourly_usd": 0.30, "gpu_count": 1, "min_rentable_gpu_count": 1},
    )
    assert reason is not None
    assert "min_rentable_gpu_count" in reason
    assert "appeared" in reason
    assert "price drop" in reason
    assert api_docs_page.both_kind_reason({"change_kind": "price", "change": "down"}, {}, {}) is None


def test_api_docs_page_explains_why_example_is_both_when_verified():
    """N2: if the worked example is change_kind=both, the page says why, from the feed."""
    import api_docs_page

    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    ex = api_docs_page.worked_change_example(ROOT)
    assert ex is not None
    daily = api_docs_page.daily_change_for(ROOT, ex["key"], ex["date"])
    if not daily or daily.get("change_kind") != "both":
        return
    old_key = daily.get("previous_key") or ex["key"]
    old_row = api_docs_page.snapshot_row_for(ROOT, ex["previous_date"], old_key)
    new_row = api_docs_page.snapshot_row_for(ROOT, ex["date"], ex["key"])
    reason = api_docs_page.both_kind_reason(daily, old_row, new_row)
    if reason:
        assert reason in api
        assert "change_kind=both" in api
