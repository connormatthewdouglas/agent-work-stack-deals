import pytest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _restore_build_horizon_env():
    """Importing scripts.generate_seo_pages setdefaults LW_BUILD_HORIZON_MIN=25 for the whole process; restore it after
    each test so later tests don't depend on which test imported the generator first (Gauge nov1_mart4 fix 2)."""
    import os
    before = {k: os.environ.get(k) for k in ("LW_BUILD_HORIZON_MIN", "LW_AVAIL_NOW")}
    yield
    for k, v in before.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


HOLD_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "owner_hold_vendors.json"


@pytest.fixture
def fixed_owner_hold(monkeypatch):
    """Point core.owner_hold at the frozen Hyperstack/Verda hold list, not the live data/owner_hold.json."""
    import core.owner_hold as oh
    monkeypatch.setattr(oh, "CONFIG", HOLD_FIXTURE)
    monkeypatch.setenv("LW_OWNER_HOLD", str(HOLD_FIXTURE))
    return HOLD_FIXTURE


@pytest.fixture(autouse=True)
def pin_committed_feed_clock(monkeypatch):
    """Pin LW_AVAIL_NOW to the committed feed stamp so availability is not judged on the wall clock.

    Autouse: a leftover parent LW_AVAIL_NOW (import start, or a clock moved 24-72h
    forward) would otherwise flip 1h claims across the 25-min build horizon, make
    a consistent tree fail pages-match, and make a live snapshot look hours old
    to the importer. Tests that need the wall clock must delenv LW_AVAIL_NOW.
    Tests that need a different clock monkeypatch LW_AVAIL_NOW themselves.
    """
    import json
    feed = Path(__file__).resolve().parent.parent / "api" / "v1" / "gpu-prices.json"
    stamp = json.loads(feed.read_text(encoding="utf-8"))["feed_updated_at"]
    monkeypatch.setenv("LW_AVAIL_NOW", stamp)
    monkeypatch.setenv("LW_BUILD_HORIZON_MIN", "25")
    return stamp


def pytest_collection_modifyitems(config, items):
    """Job gates deselect (not skip/xfail) by class when LW_JOB_GATE is set.

    Unset LW_JOB_GATE (CI and ad-hoc full runs) leaves the complete suite in place.
    """
    import os
    gate = (os.environ.get("LW_JOB_GATE") or "").strip()
    if not gate:
        return
    from scripts.job_test_classes import classify
    keep, deselected = [], []
    for item in items:
        cls = classify(item.nodeid)
        if gate == "hard" and cls["gate"] != "hard":
            deselected.append(item)
        elif gate == "vendor_health" and cls["gate"] != "vendor_health":
            deselected.append(item)
        else:
            keep.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = keep
