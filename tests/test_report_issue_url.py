import pytest
from urllib.parse import urlparse, parse_qs

from core import repo_links as rl
from core.report_issue import report_issue_url, FORM_IDS, SITE_FORM, form_live
from core.data_license import report_issue_note


@pytest.fixture(autouse=True)
def _pin_committed_feed_clock(pin_committed_feed_clock):
    """Judge the committed feed at its feed_updated_at, not the wall clock."""
    return pin_committed_feed_clock


def test_flag_off_by_default():
    assert form_live() is False


def test_report_issue_url_public_fields_only():
    # Flag off (default): same as main — a prefilled GitHub issue, even in self mode.
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Secure Cloud", "hourly_usd": 2.69,
         "deal_id": "runpod-gpu", "rate_id": "runpod:H100-SXM:secure", "source_url": "https://www.runpod.io/pricing",
         "checked_at": "2026-11-29T12:00:00Z", "query": "secret workload"}
    u = urlparse(report_issue_url(r))
    q = parse_qs(u.query)
    assert u.scheme == "https" and u.netloc == "github.com"
    assert q["template"] == ["wrong-price.yml"] and q["deal_id"] == ["runpod-gpu"]
    assert set(q) <= set(FORM_IDS) | {"template", "title"}
    assert "secret" not in report_issue_url(r)


def test_compare_results_carry_report_issue_url():
    import json
    from pathlib import Path
    from core.deals import compare_gpu_prices
    data = json.loads((Path(__file__).resolve().parents[1] / "api/v1/gpu-prices.json").read_text())
    out = compare_gpu_prices(data, "H100")
    assert out["results"]
    # Default flag off: public MCP results keep main's GitHub issue-form URL.
    assert all("template=wrong-price.yml" in x["report_issue_url"] for x in out["results"])
    assert all("github.com" in x["report_issue_url"] for x in out["results"])


def test_flag_on_self_mode_uses_site_prefill(monkeypatch):
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1")
    monkeypatch.setattr(rl, "is_self", lambda: True)
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Secure Cloud", "hourly_usd": 2.69,
         "deal_id": "runpod-gpu", "rate_id": "runpod:H100-SXM:secure", "source_url": "https://www.runpod.io/pricing",
         "checked_at": "2026-11-29T12:00:00Z", "query": "secret workload"}
    u = urlparse(report_issue_url(r))
    q = parse_qs(u.query)
    assert u.scheme == "https" and u.netloc == "thelanternworks.com" and u.path.rstrip("/") == "/report-price"
    assert report_issue_url(r).startswith(SITE_FORM)
    assert q["provider"] == ["RunPod"] and q["gpu"] == ["H100 SXM"]
    assert q["rate_id"] == ["runpod:H100-SXM:secure"]
    assert q["price_seen"] == ["2.69"] and q["reason"] == ["wrong_price"]
    assert q["observed_at"] == ["2026-11-29T12:00:00Z"]
    assert "template" not in q and "title" not in q and "secret" not in report_issue_url(r)


def test_flag_on_github_mode_keeps_issue_form(monkeypatch):
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1")
    monkeypatch.setattr(rl, "is_self", lambda: False)
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "hourly_usd": 2.69, "deal_id": "runpod-gpu"}
    u = urlparse(report_issue_url(r))
    assert u.netloc == "github.com" and "template=wrong-price.yml" in u.query


def test_report_issue_note_both_flag_states(monkeypatch):
    from core import data_license as dl
    monkeypatch.setattr(dl, "_form_live", lambda: False)
    monkeypatch.setattr(dl._rl, "is_self", lambda: True)
    off = dl.report_issue_note()
    assert off == ("Report a wrong price: https://thelanternworks.com/report-price/ ("
                   "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")
    monkeypatch.setattr(dl, "_form_live", lambda: True)
    on = dl.report_issue_note()
    assert "the form posts to the hosted worker; no GitHub account or email is required;" in on
    assert "agents see report_issue.docs" in on


def test_flag_off_public_copy_matches_main():
    """Committed feeds and /for-agents/ keep main's wording while the form is not live."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    main_note = ("Report a wrong price: https://thelanternworks.com/report-price/ ("
                 "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")
    import json
    from core import repo_links as _rl
    if json.loads((root / "site_config.json").read_text(encoding="utf-8"))["REPO_LINKS"] == "github":
        # REPO_LINKS=github (approved 2026-12-24): the note names the public GitHub issue form.
        main_note = ("Report a wrong price: https://thelanternworks.com/report-price/ ("
                     "or the GitHub issue form in report_issue.issue_form; "
                     "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")
    assert report_issue_note() == main_note
    for rel, hint in (
        ("api/v1/gpu-prices.json", main_note),
        ("api/v1/gpu-price-changes.json", main_note),
        ("api/v1/gpu-price-digest.json", main_note),
        ("for-agents/index.html", "MCP results carry a prefilled <code>report_issue_url</code>.</p>"),
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert hint in text
        assert "posts to the hosted worker" not in text


def test_env_overrides_site_config(monkeypatch, tmp_path):
    import json
    from core.report_issue import form_live
    cfg = tmp_path / "site_config.json"
    cfg.write_text(json.dumps({"REPO_LINKS": "self", "REPORT_FORM_LIVE": True}))
    monkeypatch.setattr("core.report_issue._CONFIG", cfg)
    monkeypatch.delenv("LW_REPORT_FORM_LIVE", raising=False)
    assert form_live() is True  # site_config on, no env
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "0")
    assert form_live() is False
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "false")
    assert form_live() is False
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1")
    assert form_live() is True
    cfg.write_text(json.dumps({"REPO_LINKS": "self", "REPORT_FORM_LIVE": False}))
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "true")
    assert form_live() is True  # env wins over a false site_config


def test_report_issue_note_is_lazy(monkeypatch):
    import core.data_license as dl
    monkeypatch.setattr(dl, "_form_live", lambda: False)
    monkeypatch.setattr(dl._rl, "is_self", lambda: True)
    off = dl.REPORT_ISSUE_NOTE
    assert "hosted worker" not in off
    monkeypatch.setattr(dl, "_form_live", lambda: True)
    on = dl.REPORT_ISSUE_NOTE
    assert "the form posts to the hosted worker; no GitHub account or email is required;" in on
    assert off != on

def test_flag_on_computes_ids_when_feed_row_omits_them(monkeypatch):
    """Public feed rows have no rate_id/series_key; the prefill URL must still carry them."""
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1")
    monkeypatch.setattr(rl, "is_self", lambda: True)
    r = {"advertiser": "RunPod", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Secure Cloud",
         "hourly_equiv_usd": 2.69, "deal_id": "deal-runpod-001", "gpu_count": 1,
         "checked_at": "2026-12-04T12:00:00Z"}
    from core.ids import rate_id
    from core.rate_dates import series_key
    q = parse_qs(urlparse(report_issue_url(r)).query)
    assert q["rate_id"] == [rate_id(r)]
    assert q["series_key"] == [series_key(r)]
    assert q["provider"] == ["RunPod"] and q["price_seen"] == ["2.69"]

