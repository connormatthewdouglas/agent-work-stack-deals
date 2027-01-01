"""Full get_price_moves responses do not newly cross 12,000 bytes, and carry no row_key."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _loaders(server, state):
    from core.deals import FeedLoader, GpuChangesLoader, GpuHistoryLoader, GpuPricesLoader, StackPricingLoader

    server.loader = FeedLoader(file=str(ROOT / "api" / "v1" / "deals.json"))
    server.gpu_loader = GpuPricesLoader(file=str(ROOT / "api" / "v1" / "gpu-prices.json"))
    server.history_loader = GpuHistoryLoader(file=str(ROOT / "api" / "v1" / "gpu-prices" / "history.json"))
    server.changes_loader = GpuChangesLoader(file=str(ROOT / "api" / "v1" / "gpu-price-changes.json"))
    server.stack_loader = StackPricingLoader(file=str(ROOT / "api" / "v1" / "stack-pricing.json"))
    if state in ("three", "five"):
        for attr in ("gpu_loader", "history_loader", "changes_loader"):
            getattr(server, attr).load()
    if state == "five":
        for attr in ("loader", "stack_loader"):
            getattr(server, attr).load()


CALLS = [
    ("weekly-10", {"gpu": "RTX PRO 6000", "period": "weekly", "limit": 10, "mode": "full"}),
    ("weekly-25", {"gpu": "RTX PRO 6000", "period": "weekly", "limit": 25, "mode": "full"}),
    ("moves_padded/1000/full", {"period": "daily" + " " * (1000 - 5), "mode": "full"}),
]


@pytest.mark.parametrize("state", ["fresh", "three", "five"])
@pytest.mark.parametrize("name,args", CALLS, ids=[c[0] for c in CALLS])
def test_full_moves_does_not_newly_cross_12000(name, args, state, monkeypatch):
    from mcp_server import server
    from tests.feed_isolation import pin_committed_feeds
    from tests.test_all_brief_unchanged import freeze_clock, unannotated_call

    pin_committed_feeds(monkeypatch)
    _loaders(server, state)
    freeze_clock(server, monkeypatch)
    out = server.get_price_moves(**args)
    _loaders(server, state)
    base = unannotated_call(lambda: server.get_price_moves(**args))
    assert out["ok"] is True and out["mode"] == "full"
    for row in out.get("results") or []:
        if isinstance(row, dict):
            assert "row_key" not in row
    size = _size(out)
    main_size = _size(base)
    if main_size <= 12000:
        assert size <= 12000, (name, state, main_size, size)
    else:
        assert size <= main_size, (name, state, main_size, size)
