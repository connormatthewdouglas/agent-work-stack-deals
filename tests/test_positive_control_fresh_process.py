"""Positive controls use only feeds the query already loaded, with no retrieval-state side effects."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

_CHILD = r"""
import json, os, sys
from collections import Counter
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
cfg = json.loads(sys.stdin.read())
feed = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
os.environ["LW_AVAIL_NOW"] = feed["feed_updated_at"]
os.environ["LW_BUILD_HORIZON_MIN"] = "25"
from mcp_server import server
from core import deals, quote

loads = Counter()
original = deals.FeedLoader.load
def counted(self):
    loads[self.LABEL] += 1
    return original(self)
deals.FeedLoader.load = counted

def retrieval(o):
    r = o.get("retrieval") if isinstance(o, dict) and "retrieval" in o else server.retrieval_status()
    return {"status": r["status"], "feeds": [[f["feed"], f["retrieval"]] for f in r["feeds"]]}

tool = cfg["tool"]
kw = cfg["kw"]
broken = cfg.get("broken") or []
changed = []
for attr, label in (("loader", "deals"), ("stack_loader", "stack"), ("gpu_loader", "GPU prices"),
                    ("history_loader", "GPU price history"), ("changes_loader", "GPU price changes")):
    ld = getattr(server, attr)
    if label in broken:
        changed.append((ld, ld.file))
        ld.file = str(Path(cfg["tmp"]) / ("missing-" + attr + ".json"))
if tool == "rebuild_quote":
    revision = {"gpu_prices_feed_updated_at": feed["feed_updated_at"],
                "gpu_rates_sha256": quote._sha(feed.get("rates") or [])}
    kw["receipt"] = quote.full_receipt("estimate_job_cost", "q_synthetic", [], "alternatives", revision, {})
out = getattr(server, tool)(**kw)
first_loads = dict(loads)
first = retrieval(out)
caches = {a: getattr(server, a)._cache is not None
          for a in ("loader", "gpu_loader", "history_loader", "changes_loader", "stack_loader")}
# Make the unrelated feeds readable again without clearing any retrieval state left by the first query.
for ld, original_file in changed:
    ld.file = original_file
follow = server.get_price_trend(rate_id="r_f076abade920")
print(json.dumps({"ok": out.get("ok"), "retrieval": first, "loads": first_loads, "caches": caches,
                  "outcome": out.get("outcome"), "follow": retrieval(follow), "follow_ok": follow.get("ok")}))
"""

# Expected feed lists and load counts were recorded from main in fresh processes.
CASES = {
    "compare": ("compare_gpu_prices", {"gpu": "H100", "min_usable_memory_gb": 4000},
                ["GPU prices", "GPU price history"], {"GPU price history": 1, "GPU prices": 2}),
    "find": ("find_available_gpus", {"gpu": "MI355X", "gpus": 1, "on_demand_only": True},
             ["GPU prices", "GPU price history"], {"GPU prices": 1, "GPU price history": 1}),
    "estimate": ("estimate_job_cost", {"gpu_family": "H100", "job_hours": 4, "term": "24_month"},
                 ["GPU prices", "GPU price history"], {"GPU prices": 1, "GPU price history": 1}),
    "changes_since": ("get_price_changes", {"since": "2030-01-01"},
                      ["GPU price history"], {"GPU price history": 1}),
    "changes_latest": ("get_price_changes", {"gpu": "NoSuchGPU"},
                       ["GPU price history", "GPU price changes"],
                       {"GPU price changes": 1, "GPU price history": 1}),
    "moves_daily": ("get_price_moves", {"gpu": "NoSuchGPU"},
                    ["GPU prices", "GPU price history", "GPU price changes"],
                    {"GPU price history": 1, "GPU price changes": 1, "GPU prices": 2}),
    "moves_weekly": ("get_price_moves", {"gpu": "NoSuchGPU", "period": "weekly"},
                     ["GPU prices", "GPU price history", "GPU price changes"],
                     {"GPU price history": 1, "GPU price changes": 1, "GPU prices": 2}),
    "trend": ("get_price_trend", {"rate_id": "r_d4378b4dfae3"},
              ["GPU prices", "GPU price history"], {"GPU price history": 1, "GPU prices": 1}),
    "rebuild": ("rebuild_quote", {},
                ["GPU prices"], {"GPU prices": 1}),
}

ENV = {
    "GPU prices": ("LANTERN_GPU_PRICES_FILE", "api/v1/gpu-prices.json"),
    "GPU price history": ("LANTERN_GPU_HISTORY_FILE", "api/v1/gpu-prices/history.json"),
    "GPU price changes": ("LANTERN_GPU_CHANGES_FILE", "api/v1/gpu-price-changes.json"),
}


def _trend_empty_rate_id(root):
    history = json.loads((Path(root) / "api" / "v1" / "gpu-prices" / "history.json").read_text(encoding="utf-8"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANTERN_", "LW_"))}
    root = Path(root)
    for label, (var, rel) in ENV.items():
        env[var] = str(root / rel)
    script = r"""
import json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root))
feed = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
import os
os.environ["LW_AVAIL_NOW"] = feed["feed_updated_at"]
os.environ["LW_BUILD_HORIZON_MIN"] = "25"
from mcp_server import server
history = json.loads((root / "api" / "v1" / "gpu-prices" / "history.json").read_text(encoding="utf-8"))
for row in history.get("series") or []:
    rid = row.get("rate_id")
    if not isinstance(rid, str):
        continue
    out = server.get_price_trend(rate_id=rid, mode="full")
    oc = out.get("outcome") if isinstance(out, dict) else None
    if isinstance(out, dict) and out.get("ok") is True and isinstance(oc, dict) and oc.get("n") == 0:
        print(rid)
        break
"""
    p = subprocess.run([sys.executable, "-c", script, str(root)], cwd=str(root), env=env,
                       text=True, capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    rid = p.stdout.strip().splitlines()[-1]
    assert rid.startswith("r_"), rid
    return rid


def _run(root, name, mode, broken=None):
    tool, kw, _, _ = CASES[name]
    kw = dict(kw)
    if name == "trend":
        kw["rate_id"] = _trend_empty_rate_id(root)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANTERN_", "LW_"))}
    root = Path(root)
    for label, (var, rel) in ENV.items():
        env[var] = str(root / rel)
    cfg = {"tool": tool, "kw": dict(kw, mode=mode), "broken": [], "tmp": ""}
    if broken:
        cfg["broken"], cfg["tmp"] = list(broken[0]), str(broken[1])
    p = subprocess.run([sys.executable, "-c", _CHILD, str(root)], cwd=str(root), env=env,
                       input=json.dumps(cfg), text=True, capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("name", list(CASES))
def test_empty_query_retrieval_matches_main(name, mode):
    got = _run(ROOT, name, mode)
    _, _, feeds, loads = CASES[name]
    assert got["ok"] is True
    assert got["retrieval"] == {"status": "ok", "feeds": [[f, "ok"] for f in feeds]}
    assert got["loads"] == loads
    oc = got["outcome"]
    if mode == "brief":
        assert oc is None
        return
    if oc is None:
        # Already over the cap before annotation, so the unannotated response is returned.
        return
    assert oc["n"] == 0
    assert oc["reason"] == "complete_empty"
    assert oc["positive_control"]["passed"] is True


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("name", list(CASES))
def test_unreadable_unrelated_feed_does_not_degrade_follow_up(name, mode, tmp_path):
    feeds = CASES[name][2]
    unrelated = [f for f in ENV if f not in feeds] + ["deals", "stack"]
    got = _run(ROOT, name, mode, (unrelated, tmp_path))
    assert got["ok"] is True
    assert got["retrieval"] == {"status": "ok", "feeds": [[f, "ok"] for f in feeds]}
    follow_feeds = [f for f in ("GPU prices", "GPU price history", "GPU price changes")
                    if f in feeds or f in ("GPU prices", "GPU price history")]
    assert got["follow_ok"] is True
    assert got["follow"] == {"status": "ok", "feeds": [[f, "ok"] for f in follow_feeds]}


@pytest.mark.parametrize("tool", [
    "compare_gpu_prices", "find_available_gpus", "estimate_job_cost", "get_price_changes",
    "get_price_moves", "get_price_trend", "rebuild_quote",
])
def test_missing_query_feed_gives_null_control_without_loading(tool, monkeypatch):
    from core import deals
    from core import outcome_envelope as oe
    from tests.feed_isolation import pin_committed_feeds

    pin_committed_feeds(monkeypatch)

    def forbidden(self):
        raise AssertionError("positive control must not load a feed")

    monkeypatch.setattr(deals.FeedLoader, "load", forbidden)
    # Another feed loaded by the same query must not be substituted for the tool's own feed.
    other = {"deals": [{"x": 1}]}
    empty = {"ok": True, "mode": "full", "results": [], "available": [], "sold_out": [], "unknown": [],
             "changes": [], "windows": [], "lines": []}
    with deals.record_query_feeds():
        deals._QUERY_FEEDS.get().update(other)
        oc = oe.build_outcome(tool, empty, empty, None)
        compact = oe.slim_compact(tool, dict(empty), dict(empty, outcome=oc))
    assert oc["reason"] == "unknown_cause"
    pc = oc["positive_control"]
    assert pc["sentinel_n"] is None and pc["passed"] is None and pc["reason"]
    assert compact["outcome"]["reason"] == "unknown_cause"
    assert compact["outcome"]["positive_control"]["sentinel_n"] is None
    assert compact["outcome"]["positive_control"]["reason"]
