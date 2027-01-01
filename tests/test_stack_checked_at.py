"""New coverage for the checked_at validation in test_stack.test_every_offer_cited."""
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import test_stack  # noqa: E402


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setenv("LW_AVAIL_NOW", "2027-01-01T08:36:52Z")


def _run(monkeypatch, value):
    pub = copy.deepcopy(test_stack.PUB)
    assert pub["offers"]
    pub["offers"][0]["checked_at"] = value
    monkeypatch.setattr(test_stack, "PUB", pub)
    test_stack.test_every_offer_cited()


@pytest.mark.parametrize("value", [
    "2027-01-01T06:35:37+00:00",
    "2027-01-01T06:35:37Z",
    "2027-01-01T01:35:37.123456-05:00",
    "2026-01-01T00:00:00Z",
    "2026-12-31T03:15:50+00:00",
    "2027-01-01T08:36:52Z",  # exactly the test clock
])
def test_checked_at_2027_and_2026_onward_accepted(monkeypatch, value):
    _run(monkeypatch, value)


@pytest.mark.parametrize("value", [
    "2025-12-31T23:59:59Z",
    "2025-06-01T00:00:00+00:00",
    "2026-01-01T00:30:00+01:00",  # still 2025 in UTC
])
def test_checked_at_2025_rejected(monkeypatch, value):
    with pytest.raises(AssertionError):
        _run(monkeypatch, value)


@pytest.mark.parametrize("value", [
    "",
    "garbage",
    "2026",
    "2026-garbage",
    "2026-13-01T00:00:00Z",
    "2026-02-30T00:00:00Z",
    "2027-02-29T00:00:00Z",
    "2026-12-31T24:00:00Z",
    "2026-12-31T23:60:00Z",
    "2026-12-31T23:59:60Z",
    "2026-12-31T23:59:59+25:00",
    "2026-12-31T23:59:59+01:99",
    "2026-12-31T23:59:59Zjunk",
    " 2026-12-31T23:59:59Z",
    "2026-12-31T23:59:59Z\n",
])
def test_checked_at_garbage_rejected(monkeypatch, value):
    assert not test_stack._valid_checked_at(value)
    with pytest.raises(AssertionError):
        _run(monkeypatch, value)


@pytest.mark.parametrize("value", [
    "2027-01-01T08:36:53Z",
    "2027-01-01T04:36:53-04:00",
    "2028-01-01T00:00:00Z",
])
def test_checked_at_future_rejected(monkeypatch, value):
    with pytest.raises(AssertionError):
        _run(monkeypatch, value)
