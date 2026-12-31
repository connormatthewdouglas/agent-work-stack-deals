"""Isolate each outcome-envelope test from loader state left by other test modules."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pin_committed_feeds(monkeypatch):
    from mcp_server import server
    from core.deals import GpuChangesLoader, GpuHistoryLoader, GpuPricesLoader

    specs = (
        ("gpu_loader", GpuPricesLoader, "LANTERN_GPU_PRICES_FILE", ROOT / "api" / "v1" / "gpu-prices.json"),
        ("history_loader", GpuHistoryLoader, "LANTERN_GPU_HISTORY_FILE", ROOT / "api" / "v1" / "gpu-prices" / "history.json"),
        ("changes_loader", GpuChangesLoader, "LANTERN_GPU_CHANGES_FILE", ROOT / "api" / "v1" / "gpu-price-changes.json"),
    )
    for attr, cls, env, path in specs:
        monkeypatch.setenv(env, str(path))
        monkeypatch.setattr(server, attr, cls(file=str(path)))
