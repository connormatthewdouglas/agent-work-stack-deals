"""MCP parity: estimate_job_cost summary notes only cite rows the response returns.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"

NOTE_RE = re.compile(
    r"(Cheaper price reference ranked lower|Cheaper fresh rate ranked lower|Cheaper but [^:]*): ([^$]*?) at \$([\d,]+\.\d\d)"
)


@pytest.fixture
def server(monkeypatch):
    from mcp_server import server as s
    monkeypatch.setattr(s.gpu_loader, "file", str(FEED))
    monkeypatch.setattr(s.gpu_loader, "_cache", None)
    return s


def _cited_ghosts(resp: dict) -> list[str]:
    """Notes whose cited compute subtotal is not the subtotal of any row in the returned results."""
    subs = {round(float(r["compute_subtotal_usd"]), 2) for r in resp.get("results") or []
            if isinstance(r, dict) and isinstance(r.get("compute_subtotal_usd"), (int, float))}
    ghosts = []
    for m in NOTE_RE.finditer(resp.get("summary") or ""):
        if round(float(m.group(3).replace(",", "")), 2) not in subs:
            ghosts.append(m.group(0))
    return ghosts


def _estimate(server, mode, **kw):
    from core import contract
    raw = server.estimate_job_cost(**kw)
    assert not (isinstance(raw, dict) and raw.get("error")), raw
    return contract.finalize("estimate_job_cost", raw, mode)


@pytest.mark.parametrize("mode", ["brief", "full"])
def test_b300_estimate_never_cites_unreturned_cheaper_reference(server, mode):
    resp = _estimate(server, mode, gpu_family="B300", job_hours=40)
    assert resp["results"], resp.get("summary")
    assert _cited_ghosts(resp) == [], resp["summary"]
    subs = {round(float(r["compute_subtotal_usd"]), 2) for r in resp["results"]}
    # The reported ghost: RunPod Community B300 at $277.60 ranked past the default top_n.
    if 277.60 not in subs:
        assert "$277.60" not in resp["summary"], resp["summary"]


@pytest.mark.parametrize("mode", ["brief", "full"])
@pytest.mark.parametrize("top_n", [1, 2, 3, 5, 10])
@pytest.mark.parametrize("family", ["B300", "H200", "H100", "A100", "L40S"])
def test_estimate_notes_cite_only_returned_rows(server, mode, top_n, family):
    resp = _estimate(server, mode, gpu_family=family, job_hours=40, top_n=top_n)
    assert len(resp["results"]) <= top_n
    assert _cited_ghosts(resp) == [], resp["summary"]


def test_brief_and_full_summaries_agree_on_cited_references(server):
    brief = _estimate(server, "brief", gpu_family="B300", job_hours=40)
    full = _estimate(server, "full", gpu_family="B300", job_hours=40)
    assert [m.group(0) for m in NOTE_RE.finditer(brief["summary"])] == \
           [m.group(0) for m in NOTE_RE.finditer(full["summary"])]
