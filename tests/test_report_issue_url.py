import pytest
from urllib.parse import urlparse, parse_qs

from core import repo_links as rl
from core.report_issue import report_issue_url, FORM_IDS, SITE_FORM


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock


def test_report_issue_url_public_fields_only():
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Secure Cloud", "hourly_usd": 2.69,
         "deal_id": "runpod-gpu", "rate_id": "runpod:H100-SXM:secure", "source_url": "https://www.runpod.io/pricing",
         "checked_at": "2026-11-29T12:00:00Z", "query": "secret workload"}
    u = urlparse(report_issue_url(r))
    q = parse_qs(u.query)
    assert u.scheme == "https"
    if rl.is_self():
        assert u.netloc == "thelanternworks.com" and u.path.rstrip("/") == "/report-price"
        assert q["provider"] == ["RunPod"] and q["gpu"] == ["H100 SXM"]
        assert q["rate_id"] == ["runpod:H100-SXM:secure"]
        assert q["price_seen"] == ["2.69"] and q["reason"] == ["wrong_price"]
        assert q["observed_at"] == ["2026-11-29T12:00:00Z"]
        assert "template" not in q and "title" not in q
    else:
        assert u.netloc == "github.com"
        assert q["template"] == ["wrong-price.yml"] and q["deal_id"] == ["runpod-gpu"]
        assert set(q) <= set(FORM_IDS) | {"template", "title"}
    assert set(q) <= set(FORM_IDS) | {"template", "title"}
    assert "secret" not in report_issue_url(r)


def test_compare_results_carry_report_issue_url():
    import json
    from pathlib import Path
    from core.deals import compare_gpu_prices
    data = json.loads((Path(__file__).resolve().parents[1] / "api/v1/gpu-prices.json").read_text())
    out = compare_gpu_prices(data, "H100")
    assert out["results"]
    if rl.is_self():
        assert all(x["report_issue_url"].startswith(SITE_FORM) for x in out["results"])
        assert all("rate_id=" in x["report_issue_url"] or "provider=" in x["report_issue_url"] for x in out["results"])
        assert all("github.com" not in x["report_issue_url"] for x in out["results"])
    else:
        assert all("template=wrong-price.yml" in x["report_issue_url"] for x in out["results"])


def test_github_mode_keeps_issue_form(monkeypatch):
    monkeypatch.setattr(rl, "is_self", lambda: False)
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "hourly_usd": 2.69, "deal_id": "runpod-gpu"}
    u = urlparse(report_issue_url(r))
    assert u.netloc == "github.com" and "template=wrong-price.yml" in u.query
