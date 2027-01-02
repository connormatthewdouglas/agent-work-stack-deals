"""Report plugin for the release pytest runner. Loaded only when the runner passes -p."""
from __future__ import annotations

import json
import os

_PATH = os.environ.get("LW_RELEASE_REPORT")
_PHASE = os.environ.get("LW_RELEASE_PHASE", "")
_seen: dict[str, str] = {}


def _write(row: dict) -> None:
    if not _PATH:
        return
    # Only the controller writes results. Workers also load plugins under xdist;
    # their reports are forwarded to the controller, so writing there would duplicate.
    if os.environ.get("PYTEST_XDIST_WORKER"):
        return
    with open(_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def pytest_collection_finish(session):
    if _PHASE != "collect":
        return
    for item in session.items:
        _write({"kind": "collected", "id": item.nodeid})


def pytest_runtest_logreport(report):
    if _PHASE == "collect":
        return
    nid = report.nodeid
    if report.when == "setup":
        if report.skipped:
            _seen[nid] = "skipped"
        elif report.failed:
            _seen[nid] = "failed"
    elif report.when == "call":
        if report.failed:
            _seen[nid] = "failed"
        elif report.skipped:
            _seen[nid] = "skipped"
        else:
            _seen.setdefault(nid, "passed")
    elif report.when == "teardown" and report.failed:
        _seen[nid] = "failed"


def pytest_sessionfinish(session, exitstatus):
    if _PHASE == "collect":
        return
    for nid, outcome in _seen.items():
        _write({"kind": "result", "id": nid, "outcome": outcome})
    if int(exitstatus) not in (0, 1):
        _write({"kind": "crash", "exitstatus": int(exitstatus)})


def pytest_testnodedown(node, error):
    if error:
        _write({"kind": "crash", "error": str(error)[:300]})
