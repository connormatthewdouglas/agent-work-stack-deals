"""A pinned regenerate must match the pages on disk, and must not touch this checkout.

On a clean tree the pages on disk are the committed ones. A tree that was already
regenerated from the same feed (even if that regeneration is uncommitted) passes.
A hand-edited page fails.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_generated_pages as chk  # noqa: E402


def _worktree(path: Path) -> None:
    subprocess.check_call(
        ["git", "-C", str(ROOT), "worktree", "add", "--detach", "--quiet", str(path), "HEAD"],
        stdout=subprocess.DEVNULL,
    )


def _remove(path: Path) -> None:
    subprocess.call(
        ["git", "-C", str(ROOT), "worktree", "remove", "--force", str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def _regenerate(path: Path) -> None:
    stamp = json.loads((path / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]
    env = os.environ.copy()
    env["LW_AVAIL_NOW"] = stamp
    subprocess.check_call(
        [sys.executable, str(path / "scripts" / "generate_seo_pages.py")],
        cwd=path, env=env, stdout=subprocess.DEVNULL,
    )



def _pop_parent_clock_if_head_data_differs() -> str | None:
    """A parent LW_AVAIL_NOW belongs to this checkout's price/availability data.

    The GPU refresh job runs pytest on uncommitted vendor data, so a HEAD worktree
    still has the previous feed and must not inherit the job pin. latest-scout-import
    commits the snapshot first, then may leave only the index pin / pages dirty;
    dest is that same data and must keep the pin. Sibling dest tests that regenerate
    dest themselves always pop.
    """
    diff = subprocess.check_output(
        [
            "git", "-C", str(ROOT), "diff", "--name-only", "HEAD", "--",
            "data/gpu_pricing", "data/gpu_availability", "data/stack_pricing",
            "api/v1/gpu-prices.json",
        ]
    )
    if diff.strip():
        return os.environ.pop("LW_AVAIL_NOW", None)
    return None


def test_pages_match_stamp_is_the_tree_feed_not_a_parent_clock(monkeypatch):
    """check() must rebuild at the tree's feed_updated_at, even if a leftover job
    pin or a clock moved 24-72h forward is still in the environment.

    After the 2026-12-04 02:23 scout import, feed_updated_at was 07:20:06Z (1h
    RunPod Secure Cloud claims already past the 25-min build horizon) while a
    parent LW_AVAIL_NOW at the import start (06:46:31Z) sat before that cut.
    Honoring the parent clock rebuilt the tree without the honest stale labels
    and failed pages-match, the published-API test, and test_scout_v25.
    """
    stamp = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]
    from datetime import datetime, timedelta, timezone
    base = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    for delta in (timedelta(hours=-2), timedelta(hours=24), timedelta(hours=72)):
        ahead = (base + delta).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        monkeypatch.setenv("LW_AVAIL_NOW", ahead)
        assert chk._stamp(ROOT) == stamp


def test_committed_pages_match_pinned_generator(monkeypatch):
    """A clean tree must match a regenerate at its feed stamp, even when the parent
    clock has moved 72h past that stamp."""
    stamp = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))["feed_updated_at"]
    from datetime import datetime, timedelta, timezone
    ahead = (datetime.fromisoformat(stamp.replace("Z", "+00:00")) + timedelta(hours=72))
    monkeypatch.setenv("LW_AVAIL_NOW", ahead.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    assert chk.check(ROOT) == 0


def test_restamp_then_regenerate_still_matches(tmp_path):
    """A workflow that only moves a vendor check time, then regenerates, must pass."""
    dest = tmp_path / "restamp"
    _worktree(dest)
    try:
        pricing = dest / "data" / "gpu_pricing" / "civo.json"
        doc = json.loads(pricing.read_text(encoding="utf-8"))
        old = doc["checked_at"]
        doc["checked_at"] = old[:-1] + "1" if old.endswith("0") else old[:-1] + "0"
        assert doc["checked_at"] != old
        pricing.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        _regenerate(dest)
        # Parent LW_AVAIL_NOW (e.g. check_latest_scout_import) must not override dest's feed stamp.
        saved = os.environ.pop("LW_AVAIL_NOW", None)
        try:
            assert chk.check(dest) == 0
        finally:
            if saved is not None:
                os.environ["LW_AVAIL_NOW"] = saved
    finally:
        _remove(dest)


def test_snapshot_price_move_then_one_regenerate_matches(tmp_path):
    """A price refresh moves today's snapshot; ONE regenerate must already match (the "Since" column reads the
    changes feed, so that feed has to be written before the pages that read it)."""
    dest = tmp_path / "snapmove"
    _worktree(dest)
    try:
        snaps = sorted((dest / "data" / "gpu_pricing" / "snapshots").glob("*.json"))
        doc = json.loads(snaps[-1].read_text(encoding="utf-8"))
        row = next(r for r in doc["rows"] if r.get("gpu") == "H100" and r.get("hourly_usd"))
        row["hourly_usd"] = row["price_usd"] = round(row["hourly_usd"] * 1.1, 4)
        snaps[-1].write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        _regenerate(dest)
        saved = os.environ.pop("LW_AVAIL_NOW", None)
        try:
            assert chk.check(dest) == 0
        finally:
            if saved is not None:
                os.environ["LW_AVAIL_NOW"] = saved
    finally:
        _remove(dest)


def test_tampered_page_fails(tmp_path):
    dest = tmp_path / "tamper"
    _worktree(dest)
    try:
        page = dest / "index.html"
        page.write_text(page.read_text(encoding="utf-8").replace("H100", "H100-TAMPERED", 1), encoding="utf-8")
        assert chk.check(dest) != 0
    finally:
        _remove(dest)


def test_feed_commit_provenance_lag_passes_but_other_index_edits_fail(tmp_path):
    """feed_commit_for_listing_counts lags on the commit that changes the feed; nothing else may drift."""
    dest = tmp_path / "provenance"
    _worktree(dest)
    try:
        saved = _pop_parent_clock_if_head_data_differs()
        try:
            # Regen first so dest matches current code, then re-read and tamper.
            # Regenerating after the tamper would restore the file and the lag would not be tested.
            _regenerate(dest)
            index = dest / "api" / "v1" / "gpu-price-index.json"
            text = index.read_text(encoding="utf-8")
            doc = json.loads(text)
            days = [d for d in doc.get("history", doc.get("days", [])) if isinstance(d, dict) and "feed_commit_for_listing_counts" in d]
            if not days:
                days = [doc]
            days[-1]["feed_commit_for_listing_counts"] = "0" * 40
            index.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
            assert chk.check(dest) == 0
            index.write_text(text.replace('"median_usd_per_gpu_hour": ', '"median_usd_per_gpu_hour": 9', 1), encoding="utf-8")
            assert chk.check(dest) != 0
        finally:
            if saved is not None:
                os.environ["LW_AVAIL_NOW"] = saved
    finally:
        _remove(dest)


def test_sitemap_lastmod_drift_passes_but_url_changes_fail(tmp_path):
    """A squash merge moves git dates behind <lastmod>; URL adds/removals must still fail."""
    import re as _re
    dest = tmp_path / "sitemap"
    _worktree(dest)
    try:
        saved = _pop_parent_clock_if_head_data_differs()
        try:
            # Regen first, re-read, then tamper. Regenerating after a lastmod
            # rewrite restores every <lastmod> and the drift path is never tested.
            _regenerate(dest)
            sm = dest / "sitemap.xml"
            text = sm.read_text(encoding="utf-8")
            sm.write_text(_re.sub(r"<lastmod>[^<]*</lastmod>", "<lastmod>2000-01-01</lastmod>", text), encoding="utf-8")
            assert chk.check(dest) == 0  # lastmod drift is allowed
            # Prove an unrepaired content tamper (URL removal) still fails.
            first = _re.search(r"<url>.*?</url>\s*", text, _re.S).group(0)
            sm.write_text(text.replace(first, "", 1), encoding="utf-8")
            assert chk.check(dest) != 0
        finally:
            if saved is not None:
                os.environ["LW_AVAIL_NOW"] = saved
    finally:
        _remove(dest)


def test_generate_writes_gpu_price_feed_before_pages_that_read_it():
    """A refresh that moves feed_updated_at must already match after ONE generate.

    compare pages and the deal/badge and 'read ago' clocks read api/v1/gpu-prices.json.
    If gpu_calculator.write() runs after those pages, the first generate paints
    'read ago' from the previous stamp and check() rebuilds from the new one.
    """
    text = (ROOT / "scripts" / "generate_seo_pages.py").read_text(encoding="utf-8")
    body = text[text.find("def main()"):]
    write_at = body.find("gpu_calculator.write(")
    compare_at = body.find("write_compare_pages(")
    deal_at = body.find("write_deal_page(")
    assert 0 <= write_at < compare_at, "write GPU price feed before compare pages"
    assert 0 <= write_at < deal_at, "write GPU price feed before deal pages (badge clock)"


def test_gpu_refresh_workflow_pins_one_clock_for_generate_and_pytest():
    """#220: generate and the pages-match check must share one LW_AVAIL_NOW.

    The refresh job used to call generate_seo_pages.py with no pin (wall-clock
    expiry) and then pytest, whose check() falls back to feed_updated_at, which
    is kept when ranked prices are unchanged. Those clocks diverge, so
    test_committed_pages_match_pinned_generator fails and the refresh never
    publishes. The pin must be exported in run_refresh before generate, so
    pytest inherits it.
    """
    text = (ROOT / ".github" / "workflows" / "gpu-refresh.yml").read_text(encoding="utf-8")
    pin = text.find("export LW_AVAIL_NOW=")
    assert pin != -1 and "run_refresh()" in text[:pin]
    rest = text[pin:]
    close = rest.find("\n          }")
    gen = rest.find("scripts/generate_seo_pages.py")
    pytest_at = rest.find("pytest")
    assert close != -1 and 0 <= gen < pytest_at < close


def test_lium_collect_workflow_pins_one_build_clock():
    """Collector generate + pytest must share one LW_AVAIL_NOW, like gpu-refresh (#220).

    The 2026-11-15 Lium collector run (43772056777) generated the pin commit at wall
    clock while later CI pytest pinned to feed_updated_at, so pages, the published
    API, and the homepage spread came out of sync.
    """
    text = (ROOT / ".github" / "workflows" / "lium-collect.yml").read_text(encoding="utf-8")
    pin = text.find("export LW_AVAIL_NOW=")
    assert pin != -1 and "build()" in text[:pin]
    rest = text[pin:]
    close = rest.find("\n          }")
    gen = rest.find("scripts/generate_seo_pages.py")
    pytest_at = rest.find("pytest")
    assert close != -1 and 0 <= gen < pytest_at < close



def test_collector_workflows_refresh_clock_on_retry_and_repin_to_feed_stamp():
    """After a rejected push, a new collect must not reuse the first attempt's LW_AVAIL_NOW.

    Lium run 45845293580 (2026-11-26) kept the first clock via ${LW_AVAIL_NOW:-date},
    wrote feed_updated_at from a later Lium generated_at, and baked window_stale=true
    because last_check_at was in the future vs the pin. Deploy restamp (pinned to
    feed_updated_at) then saw real drift and blocked Pages. Each attempt takes a
    fresh date clock, then re-pins to the written feed_updated_at and regenerates
    before pytest and before the index-pin commit.
    """
    feed_expr = "json.load(open('api/v1/gpu-prices.json'))['feed_updated_at']"
    for name, fn in (
        ("gpu-refresh.yml", "run_refresh()"),
        ("lium-collect.yml", "build()"),
        ("scout-import.yml", "run_import()"),
    ):
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.lstrip().startswith("export LW_AVAIL_NOW=") and "${LW_AVAIL_NOW:-" in line:
                raise AssertionError(f"{name} reuses LW_AVAIL_NOW across retries: {line.strip()}")
        first = text.find('export LW_AVAIL_NOW="$(date -u +%Y-%m-%dT%H:%M:%SZ)"')
        assert first != -1 and fn in text[:first], name
        close = text.find("\n          }", first)
        assert feed_expr in text[first:close], name
        repin_at = text.find(feed_expr, first)
        gen_after = text.find("scripts/generate_seo_pages.py", repin_at)
        pytest_at = text.find("pytest", first)
        assert close != -1 and 0 <= gen_after < pytest_at < close, name
        # MRML-14: the workflows are check-only; the index pin pass still runs (on the working tree) and still re-pins to the feed stamp.
        pin_pass = text.find("# Check-only pin pass")
        assert pin_pass != -1, name
        window = text[pin_pass:pin_pass + 600]
        assert feed_expr in window and "scripts/gpu_index.py" in window, name


def test_check_latest_scout_import_repins_to_feed_stamp_before_pytest():
    """check_latest_scout_import.sh must re-pin to the written feed_updated_at and
    regenerate before pytest, like scout-import.yml.

    The script used to export a start-of-run date clock and keep it through
    pytest. If _finalize_feed_updated_at advanced the stamp (a 1h claim crossing
    the 25-min horizon), pytest inherited the earlier clock and failed the same
    way the 2026-12-04 02:23 import left main red for an unpinned full suite.
    """
    text = (ROOT / "scripts" / "check_latest_scout_import.sh").read_text(encoding="utf-8")
    feed_expr = "json.load(open('api/v1/gpu-prices.json'))['feed_updated_at']"
    # Start clock is a one-shot date assignment (not a retry loop).
    first = text.find("date -u +%Y-%m-%dT%H:%M:%SZ")
    assert first != -1
    pytest_at = text.find("python3 -m pytest", first)
    assert pytest_at != -1
    # A re-pin to the written stamp, then generate, then pytest.
    repin_at = text.find(feed_expr, first)
    assert first < repin_at < pytest_at
    gen_after = text.find("scripts/generate_seo_pages.py", repin_at)
    assert 0 <= gen_after < pytest_at


def test_lium_collect_pytest_after_pin_pass():
    """The check-only pin pass is gated like the box commit would be: validate_feed and pytest run again after it."""
    text = (ROOT / ".github" / "workflows" / "lium-collect.yml").read_text(encoding="utf-8")
    pin = text.find("# Check-only pin pass")
    assert pin != -1
    after = text[pin:]
    assert 0 <= after.find("gpu_index.py") < after.find("validate_feed.py") < after.find("pytest")
    assert "rebase_push_main.sh" not in text and "git commit" not in text


def test_generated_snapshot_dir_diff_lines_are_ignored():
    """diff -rq prints 'Only in /tmp/lw-pages-…/data: snapshots', not a 'data/snapshots' substring."""
    assert chk._is_generated_snapshot_diff("Only in /tmp/lw-pages-abc/data: snapshots")
    assert chk._is_generated_snapshot_diff("Only in /tmp/lw-pages-abc/data/snapshots: 2026-11-29.json")
    assert chk._is_generated_snapshot_diff(
        "Files /repo/data/snapshots/index.json and /tmp/lw-pages-abc/data/snapshots/index.json differ"
    )
    # Must not ignore the source archive under data/gpu_pricing/snapshots.
    assert not chk._is_generated_snapshot_diff("Only in /tmp/lw-pages-abc/data/gpu_pricing: snapshots")
    assert not chk._is_generated_snapshot_diff(
        "Only in /tmp/lw-pages-abc/data/gpu_pricing/snapshots: 2026-11-29.json"
    )
    assert not chk._is_generated_snapshot_diff(
        "Files /a/data/gpu_pricing/snapshots/x.json and /b/data/gpu_pricing/snapshots/x.json differ"
    )
    assert not chk._is_generated_snapshot_diff("Only in /tmp/lw-pages-abc/api: v1")
