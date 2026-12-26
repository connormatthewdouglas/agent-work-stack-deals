"""Read-only publication monitor (adapted from Astra's feed_monitor.py)."""
from __future__ import annotations

import io
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_publication_monitor as M  # noqa: E402

NOW = datetime(2026, 12, 26, 2, 0, 0, tzinfo=timezone.utc)
PUBLISHED = "2026-12-25T22:20:06Z"
PUBLIC_GEN = "20261225T221428Z-279ff354"
SCOUT_GEN = "20261226T015405Z-ba47aee9"


def rate(vendor="Lium", in_stock=None, expires=None, regions=None, stock_outcome="ok",
         price_outcome="ok", request_id="req-1"):
    return {
        "advertiser": vendor,
        "availability": {"in_stock": in_stock, "availability_expires_at": expires,
                         "available_regions_detail": regions or []},
        "stock_check_outcome": stock_outcome,
        "price_check_outcome": price_outcome,
        "price_check_request_id": request_id,
    }


def feed(rates=None, gen=PUBLIC_GEN, published=PUBLISHED):
    return {"generation_id": gen, "feed_updated_at": published,
            "rates": rates if rates is not None else [rate(in_stock=True, expires="2026-12-26T06:00:00Z")]}


def scout_row(vendor="Lambda", live=True, checked=None):
    return {"vendor": vendor, "in_live_feed": live, "availability_checked_at": checked}


def scout(rows=None, gen=PUBLIC_GEN):
    return {"generation_id": gen, "rows": rows if rows is not None else [scout_row(checked="2026-12-25T22:00:00Z")]}


def codes(result):
    return [a["code"] for a in result["advisories"]]


def write(tmp_path, name, obj):
    p = tmp_path / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj))
    return p


@pytest.fixture
def frozen_monitor_clock(monkeypatch):
    """Pin the monitor's default (no --at) clock to the fixture NOW.

    main() falls back to datetime.now(timezone.utc) when --at is omitted, so a test that
    calls main([]) would otherwise compare the fixed fixture timestamps with the real wall
    clock and flip from OK to ADVISORY once the fixture row expires (2026-12-26T06:00:00Z).
    Only now() is overridden; fromisoformat/strptime keep working for parse_time.
    """
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is None else NOW.astimezone(tz)

    monkeypatch.setattr(M, "datetime", FrozenDatetime)


def run(argv, fetch=urllib.request.urlopen):
    return M.main(argv, fetch=fetch)


# --- inspection ---------------------------------------------------------------

def test_healthy_match_is_ok():
    r = M.inspect(feed(), NOW, scout())
    assert r["status"] == "OK" and r["advisories"] == [] and r["alerts"] == []
    assert r["generation_match"] is True
    assert r["scout_live_rows_checked_after_publication"] == 0
    assert r["positive_unexpired_by_vendor"] == {"Lium": 1}
    assert r["advisory_only"] is True


def test_generation_mismatch_without_newer_rows_is_advisory():
    r = M.inspect(feed(), NOW, scout(gen=SCOUT_GEN))
    assert r["generation_match"] is False
    assert codes(r) == ["generation_mismatch"]
    assert r["scout_generation_at"] == "2026-12-26T01:54:05+00:00"


def test_newer_unpublished_scout_observations():
    rows = [scout_row("Lambda", checked="2026-12-26T01:50:00Z"),
            scout_row("Vast.ai", checked="2026-12-26T01:47:00Z"),
            scout_row("Lium", checked="2026-12-25T21:00:00Z"),          # before publication
            scout_row("Nebius", live=False, checked="2026-12-26T01:50:00Z"),  # not a live-feed row
            scout_row("Clore.ai", checked="2026-12-26T03:00:00Z")]      # after the as-of time
    r = M.inspect(feed(), NOW, scout(rows, gen=SCOUT_GEN))
    assert r["scout_live_rows_checked_after_publication"] == 2
    assert r["scout_live_rows_checked_after_publication_by_vendor"] == {"Lambda": 1, "Vast.ai": 1}
    assert codes(r) == ["newer_unpublished_observations"]


def test_newer_rows_with_same_generation_do_not_alert():
    r = M.inspect(feed(), NOW, scout([scout_row(checked="2026-12-26T01:50:00Z")], gen=PUBLIC_GEN))
    assert r["scout_live_rows_checked_after_publication"] == 1
    assert r["status"] == "OK"


def test_expired_positive_stock_and_missing_expiry():
    rates = [rate("Vast.ai", True, "2026-12-26T01:00:00Z"),
             rate("Lambda", True, "2026-12-26T02:00:00Z"),   # expiry equal to now counts as expired
             rate("Lium", True, "2026-12-26T05:00:00Z"),
             rate("Oblivus", True, None),
             rate("Clore.ai", False, "2026-12-26T01:00:00Z")]  # not positive: ignored
    r = M.inspect(feed(rates), NOW)
    assert r["positive_expired_by_vendor"] == {"Vast.ai": 1, "Lambda": 1}
    assert r["positive_unexpired_by_vendor"] == {"Lium": 1}
    assert r["positive_missing_expiry"] == {"Oblivus": 1}
    assert r["positive_before_expiry_filter"] == 4  # the not-in-stock row is not a positive
    assert codes(r) == ["expired_evidence"]


def test_expired_region_entries_count_subentries():
    regions = [{"availability_expires_at": "2026-12-26T01:00:00Z"},
               {"availability_expires_at": "2026-12-26T01:30:00Z"},
               {"availability_expires_at": "2026-12-26T09:00:00Z"},
               {"availability_expires_at": None}, {}]
    r = M.inspect(feed([rate("Clore.ai", None, None, regions)]), NOW)
    assert r["expired_region_entries_by_vendor"] == {"Clore.ai": 2}
    assert codes(r) == ["expired_evidence"]


def test_failed_stock_checks_without_success_are_flagged():
    rates = [rate("Hyperstack", stock_outcome="failed"), rate("Hyperstack", stock_outcome="failed"),
             rate("Hyperstack", stock_outcome="never_checked"),
             rate("Lambda", stock_outcome="failed"), rate("Lambda", stock_outcome="ok")]
    r = M.inspect(feed(rates), NOW)
    assert r["stock_failures_without_success_by_vendor"] == {"Hyperstack": {"failed": 2, "never_checked": 1}}
    assert codes(r) == ["stock_checks_failed"]


def test_failed_price_checks_are_reported_not_advisory():
    rates = [rate("Nebius", price_outcome="failed", request_id=None),
             rate("Nebius", price_outcome="failed", request_id=None),
             rate("Lium", in_stock=True, expires="2026-12-27T00:00:00Z")]
    r = M.inspect(feed(rates), NOW)
    assert r["price_checks_failed"] == {"Nebius": 2}
    assert r["price_request_ids_missing"] == 2
    assert r["status"] == "OK"  # same as Astra: reported, not an advisory


def test_no_scout_skips_generation_comparison():
    r = M.inspect(feed(), NOW, None)
    assert r["scout_generation"] is None and r["generation_match"] is None
    assert "scout_live_rows_checked_after_publication" not in r


@pytest.mark.parametrize("doc", [
    [], {}, {"rates": [], "feed_updated_at": PUBLISHED},
    {"rates": [rate()]},
    {"rates": [rate()], "feed_updated_at": "not a time"},
    {"rates": [rate()], "feed_updated_at": "2026-12-25T22:20:06"},  # no timezone
    {"rates": ["x"], "feed_updated_at": PUBLISHED},
    {"rates": [rate(in_stock=True, expires="garbage")], "feed_updated_at": PUBLISHED},
])
def test_malformed_feed_is_rejected(doc):
    with pytest.raises(M.MonitorInputError):
        M.inspect(doc, NOW)


def test_as_of_before_publication_is_rejected():
    with pytest.raises(M.MonitorInputError):
        M.inspect(feed(), datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc))


@pytest.mark.parametrize("bad", [{"generation_id": "x"}, {"rows": "nope"}, []])
def test_malformed_scout_is_rejected(bad):
    with pytest.raises(M.MonitorInputError):
        M.inspect(feed(), NOW, bad)


# --- HTTP ---------------------------------------------------------------------

def test_public_fetch_sends_ci_user_agent():
    seen = []

    def fetch(request, timeout):
        seen.append((request, timeout))
        return io.BytesIO(json.dumps(feed()).encode())

    assert M.fetch_public(M.PUBLIC_URL, fetch=fetch)["generation_id"] == PUBLIC_GEN
    request, timeout = seen[0]
    assert isinstance(request, urllib.request.Request)
    assert request.full_url == M.PUBLIC_URL
    assert request.get_header("User-agent") == "lantern-works-ci"
    assert timeout == 25


def test_cli_live_default_uses_public_url_and_ci_user_agent(tmp_path, monkeypatch, capsys, frozen_monitor_clock):
    monkeypatch.delenv("LW_PUBLIC_FEED", raising=False)
    monkeypatch.setenv("LW_SCOUT_FEED", str(write(tmp_path, "scout.json", scout())))
    seen = []

    def fetch(request, timeout):
        seen.append(request)
        return io.BytesIO(json.dumps(feed()).encode())

    assert run([], fetch=fetch) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "OK" and out["source"] == M.PUBLIC_URL
    assert seen[0].get_header("User-agent") == "lantern-works-ci"


def test_cli_transport_error_is_exit_2_json(monkeypatch, capsys, frozen_monitor_clock):
    monkeypatch.setenv("LW_SCOUT_FEED", "/nonexistent/scout.json")

    def fetch(request, timeout):
        raise urllib.error.HTTPError(M.PUBLIC_URL, 403, "Forbidden", {}, None)

    assert run(["--no-scout"], fetch=fetch) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ERROR" and "HTTP 403" in out["error"]


# --- CLI ----------------------------------------------------------------------

def _offline_env(monkeypatch):
    monkeypatch.delenv("LW_SCOUT_FEED", raising=False)
    monkeypatch.setattr(M, "DEFAULT_SCOUT", "/nonexistent/feed_enriched_v2_latest.json")


def test_cli_advisory_is_exit_0_by_default_and_1_when_strict(tmp_path, monkeypatch, capsys):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed())
    s = write(tmp_path, "scout.json", scout([scout_row(checked="2026-12-26T01:50:00Z")], gen=SCOUT_GEN))
    base = ["--feed", str(f), "--scout", str(s), "--at", "2026-12-26T02:00:00Z"]
    assert run(base) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ADVISORY" and "newer_unpublished_observations" in codes(out)
    assert run(base + ["--strict"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "ADVISORY"


def test_cli_healthy_strict_is_exit_0(tmp_path, monkeypatch, capsys):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed())
    s = write(tmp_path, "scout.json", scout())
    assert run(["--feed", str(f), "--scout", str(s), "--at", "2026-12-26T02:00:00Z", "--strict"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "OK"


def test_cli_text_summary_goes_to_stderr(tmp_path, monkeypatch, capsys):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed([rate("Vast.ai", True, "2026-12-26T01:00:00Z",
                                                price_outcome="failed")]))
    assert run(["--feed", str(f), "--no-scout", "--at", "2026-12-26T02:00:00Z", "--text"]) == 0
    cap = capsys.readouterr()
    json.loads(cap.out)  # stdout stays pure JSON
    assert "PUBLICATION_MONITOR ADVISORY" in cap.err
    assert "expired positive stock by vendor" in cap.err
    assert "failed price checks by vendor" in cap.err
    assert "scout comparison skipped" in cap.err


@pytest.mark.parametrize("kind", ["missing", "malformed"])
def test_cli_missing_or_malformed_feed_is_exit_2(tmp_path, monkeypatch, capsys, kind, frozen_monitor_clock):
    _offline_env(monkeypatch)
    f = tmp_path / "feed.json" if kind == "missing" else write(tmp_path, "feed.json", "{not json")
    assert run(["--feed", str(f), "--no-scout"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ERROR" and out["error"]


def test_cli_explicit_missing_scout_is_exit_2(tmp_path, monkeypatch, capsys, frozen_monitor_clock):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed())
    assert run(["--feed", str(f), "--scout", str(tmp_path / "nope.json")]) == 2
    assert "file not found" in json.loads(capsys.readouterr().out)["error"]


def test_cli_bad_at_is_exit_2(tmp_path, monkeypatch, capsys):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed())
    assert run(["--feed", str(f), "--no-scout", "--at", "2026-12-26T02:00:00"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_scout_default_resolution(tmp_path, monkeypatch):
    _offline_env(monkeypatch)
    assert M.resolve_scout(None, False) is None  # box default absent, e.g. CI
    box = write(tmp_path, "feed_enriched_v2_latest.json", scout())
    monkeypatch.setattr(M, "DEFAULT_SCOUT", str(box))
    assert M.resolve_scout(None, False) == box
    env = write(tmp_path, "env.json", scout())
    monkeypatch.setenv("LW_SCOUT_FEED", str(env))
    assert M.resolve_scout(None, False) == env
    assert M.resolve_scout(str(box), False) == box
    assert M.resolve_scout(None, True) is None


def test_cli_does_not_modify_inputs(tmp_path, monkeypatch, capsys):
    _offline_env(monkeypatch)
    f = write(tmp_path, "feed.json", feed())
    s = write(tmp_path, "scout.json", scout(gen=SCOUT_GEN))
    before = (f.read_bytes(), s.read_bytes(), sorted(p.name for p in tmp_path.iterdir()))
    run(["--feed", str(f), "--scout", str(s), "--at", "2026-12-26T02:00:00Z"])
    capsys.readouterr()
    assert (f.read_bytes(), s.read_bytes(), sorted(p.name for p in tmp_path.iterdir())) == before
