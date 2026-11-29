"""Primary feed URL is required; query.feed_mirror_url is optional (gist lockstep retired)."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_feed as vf  # noqa: E402

PRIMARY = "https://thelanternworks.com/deals.json"


@pytest.fixture(autouse=True)
def _clear_validate_feed_errors():
    vf.errors.clear()
    vf.warnings.clear()
    yield
    vf.errors.clear()
    vf.warnings.clear()


def _load(name: str) -> dict:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def _schema():
    return json.loads((ROOT / "schema.json").read_text(encoding="utf-8"))


def _assert_urls(feed: dict) -> None:
    q = feed.get("query")
    assert isinstance(q, dict)
    assert q.get("feed_url") == PRIMARY
    if "feed_mirror_url" in q:
        assert isinstance(q["feed_mirror_url"], str)


@pytest.mark.parametrize("path", ["deals.json", "api/v1/deals.json"])
def test_committed_feeds_have_primary_url_and_optional_mirror(path):
    feed = _load(path)
    _assert_urls(feed)


def test_committed_feeds_do_not_carry_feed_mirror_url():
    for path in ("deals.json", "api/v1/deals.json"):
        assert "feed_mirror_url" not in _load(path)["query"]


def test_schema_accepts_source_feed_with_and_without_feed_mirror_url():
    """schema.json applies to source deals.json; the served api/v1 copy is cite-guarded."""
    schema = _schema()
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    without = _load("deals.json")
    assert "feed_mirror_url" not in without["query"]
    validator.validate(without)
    _assert_urls(without)
    with_mirror = copy.deepcopy(without)
    with_mirror["query"]["feed_mirror_url"] = "https://example.com/unused-mirror.json"
    validator.validate(with_mirror)


@pytest.mark.parametrize("path", ["deals.json", "api/v1/deals.json"])
def test_check_feed_urls_accepts_both_shapes(path):
    feed = _load(path)
    vf.check_feed_urls(feed)
    assert vf.errors == []

    without = copy.deepcopy(feed)
    without["query"].pop("feed_mirror_url", None)
    vf.errors.clear()
    vf.check_feed_urls(without)
    assert vf.errors == []

    missing = copy.deepcopy(feed)
    missing["query"].pop("feed_url", None)
    vf.errors.clear()
    vf.check_feed_urls(missing)
    assert vf.errors, "missing query.feed_url must fail"


def test_retired_gist_flags_do_not_fetch(monkeypatch, capsys):
    def boom(*_a, **_k):
        raise AssertionError("gist must not be fetched")

    monkeypatch.setattr(vf.urllib.request, "urlopen", boom)
    monkeypatch.setattr(sys, "argv", ["validate_feed.py", "--gist", "--gist-strict"])
    # urlopen is used only by gist/link checks; default validate_feed path is local.
    rc = vf.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "gist_parity=skipped" in out
    assert "feed_url=ok" in out
