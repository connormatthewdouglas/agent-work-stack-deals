#!/usr/bin/env python3
"""Run vendor-health pytest, quarantine attributed vendors, write report + ALERT.

Exit 0 after a handled vendor-health failure (others may still be published).
Exit 3 (job resets the tree) when:
  - any failed test classifies as hard-gate,
  - pytest returncode is not 0 or 1,
  - or pytest rc==1 with no parsed test nodeids.

Unattributed vendor-health failures (e.g. p41 live-feed) are alert-only and do
not quarantine the whole feed. CI still runs the full suite with LW_JOB_GATE unset.

Nodeids are taken from pytest's own FAILED/ERROR summary lines (real nodeids),
not rebuilt from JUnit class names.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.job_test_classes import classify, classify_failure, failure_text_for, split_pytest_failures  # noqa: E402
from scripts.vendor_isolation import apply_failures  # noqa: E402

DESELECT = "tests/test_server.py::test_user_agent_sent"
# FAILED tests/foo.py::TestX::test_a - AssertionError
# FAILED tests/foo.py::test_a
_FAIL_LINE = re.compile(r"^(?:FAILED|ERROR) (\S+)")

RELEASE_NOTE = (
    "To release a quarantined vendor: delete the vendor-level stale object from "
    "data/gpu_pricing/<vendor>.json (do not invent or refresh stamps). Re-run the "
    "official refresh or import so a new scrape can be verified. refresh_gpu_prices "
    "skips vendor-level stale until that flag is removed. See docs/vendor-isolation/QUARANTINE-RELEASE.md."
)


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def parse_pytest_nodeids(text: str) -> list[str]:
    """Real pytest nodeids from FAILED/ERROR lines. Ignore collection paths with no '::'."""
    found: list[str] = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        m = _FAIL_LINE.match(s)
        if not m:
            continue
        node = m.group(1).split(" ", 1)[0].split(" - ", 1)[0].strip()
        if "::" not in node:
            continue
        if node not in found:
            found.append(node)
    return found


def runner_decision(returncode: int | None, failed_nodeids: list[str], classified: list[dict] | None = None) -> dict:
    """Decide whether this vendor-health run is ok, handled, or a hard reset (exit 3)."""
    if returncode is None:
        # --skip-pytest / inject-only: classify the injected failures the same way
        classified = classified if classified is not None else classify_failures(failed_nodeids)
        hard = [c for c in classified if c.get("gate") == "hard"]
        if hard:
            return {"action": "reset", "reason": "injected failure classified as hard-gate", "hard_failures": hard}
        return {"action": "handled" if failed_nodeids else "ok", "reason": None, "hard_failures": []}
    if returncode not in (0, 1):
        return {
            "action": "reset",
            "reason": f"pytest rc={returncode} is not a handled test failure",
            "hard_failures": [],
        }
    if returncode == 1 and not failed_nodeids:
        return {"action": "reset", "reason": "pytest rc=1 with no parsed failures", "hard_failures": []}
    classified = classified if classified is not None else classify_failures(failed_nodeids)
    hard = [c for c in classified if c.get("gate") == "hard"]
    if hard:
        return {"action": "reset", "reason": "hard-gate test failed in vendor-health run", "hard_failures": hard}
    if returncode == 0 and not failed_nodeids:
        return {"action": "ok", "reason": None, "hard_failures": []}
    return {"action": "handled", "reason": None, "hard_failures": []}


def run_vendor_health_pytest(root: Path, extra_args: list[str] | None = None) -> dict:
    env = os.environ.copy()
    env["LW_JOB_GATE"] = "vendor_health"
    cmd = [sys.executable, "-m", "pytest", "-q", "tests", "--tb=short", "--deselect", DESELECT]
    if extra_args:
        cmd.extend(extra_args)
    p = subprocess.run(cmd, cwd=root, capture_output=True, text=True, env=env)
    text = (p.stdout or "") + "\n" + (p.stderr or "")
    failed = parse_pytest_nodeids(text)
    return {
        "returncode": p.returncode,
        "stdout": p.stdout or "",
        "stderr": p.stderr or "",
        "failed_nodeids": failed,
        "cmd": cmd,
    }


def classify_failures(nodeids: list[str], pytest_text: str | None = None) -> list[dict]:
    """Classify failed nodeids; with pytest output, narrow multi-vendor tests by failure text."""
    blocks = split_pytest_failures(pytest_text) if pytest_text else {}
    out = []
    for n in nodeids:
        text = failure_text_for(n, blocks) if blocks else None
        meta = classify_failure(n, text) if text else classify(n)
        out.append({
            "nodeid": n,
            "vendors": list(meta.get("vendors") or []),
            "gate": meta["gate"],
            "rationale": meta["rationale"],
        })
    return out


def write_reports(report_dir: Path, job: str, payload: dict) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = _file_stamp()
    jpath = report_dir / f"vendor-health-{job}-{stamp}.json"
    mpath = report_dir / f"vendor-health-{job}-{stamp}.md"
    latest = report_dir / f"vendor-health-{job}-latest.json"
    jpath.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    latest.write_text(jpath.read_text(encoding="utf-8"), encoding="utf-8")
    lines = [
        f"# Vendor health ({job}) {payload.get('ts')}",
        "",
        f"- failed tests: {len(payload.get('failed') or [])}",
        f"- quarantined vendors: {', '.join(q['vendor'] for q in payload.get('quarantined') or []) or 'none'}",
        f"- unattributed (alert only): {len(payload.get('unattributed_failures') or [])}",
        f"- reset: {payload.get('reset_reason') or 'no'}",
        "",
    ]
    for f in payload.get("failed") or []:
        lines.append(
            f"- FAIL `{f.get('nodeid')}` vendors={', '.join(f.get('vendors') or []) or '(unattributed)'} "
            f"gate={f.get('gate')} outcome={f.get('outcome')}"
        )
    for q in payload.get("quarantined") or []:
        lines.append(f"- quarantine {q.get('vendor')}: {q.get('action')} ({q.get('reason')})")
    if payload.get("quarantined"):
        lines += ["", "## Release", "", RELEASE_NOTE]
    mpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    alert_path = None
    has_issue = bool(
        payload.get("quarantined")
        or payload.get("unattributed_failures")
        or payload.get("failed")
        or payload.get("reset_reason")
    )
    alert = report_dir / f"ALERT-vendor-health-{job}.txt"
    if has_issue:
        failed_ids = [f.get("nodeid") for f in (payload.get("failed") or []) if f.get("nodeid")]
        alert.write_text(
            "\n".join([
                f"time={payload.get('ts')}",
                f"job={job}",
                "kind=vendor-health",
                "note=Vendor-health failure did not block publishing other vendors."
                if not payload.get("reset_reason")
                else f"note=HARD RESET: {payload.get('reset_reason')}",
                f"quarantined={','.join(q['vendor'] for q in payload.get('quarantined') or []) or 'none'}",
                f"unattributed={len(payload.get('unattributed_failures') or [])}",
                f"report={jpath}",
                "failed_tests:",
                *[f"  {n}" for n in failed_ids],
                "release:",
                RELEASE_NOTE,
            ]) + "\n",
            encoding="utf-8",
        )
        alert_path = str(alert)
    else:
        if alert.exists():
            alert.unlink()
    return {"json": str(jpath), "md": str(mpath), "alert": alert_path, "latest": str(latest)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pre", required=True, help="PRE git commit or last-good directory")
    ap.add_argument("--job", default="gpu-refresh")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--report-dir", required=True)
    ap.add_argument("--inject-failures", nargs="*", default=[],
                    help="Treat these nodeids as failed without running pytest (replay/tests only)")
    ap.add_argument("--skip-pytest", action="store_true", help="Only apply --inject-failures")
    ap.add_argument("--inject-returncode", type=int, default=None,
                    help="Test hook: pretend pytest returned this code (with inject-failures / empty parse)")
    args = ap.parse_args(argv)
    root = Path(args.root)
    ts = _now_stamp()
    pytest_result = None
    failed_nodeids = list(args.inject_failures or [])
    rc = args.inject_returncode
    if not args.skip_pytest:
        pytest_result = run_vendor_health_pytest(root)
        rc = pytest_result["returncode"]
        for n in pytest_result.get("failed_nodeids") or []:
            if n not in failed_nodeids:
                failed_nodeids.append(n)
    pytest_text = None
    if pytest_result is not None:
        pytest_text = (pytest_result.get("stdout") or "") + "\n" + (pytest_result.get("stderr") or "")
    classified = classify_failures(failed_nodeids, pytest_text)
    decision = runner_decision(rc, failed_nodeids, classified)
    if decision["action"] == "reset":
        payload = {
            "job": args.job,
            "ts": ts,
            "pre": str(args.pre),
            "error": decision["reason"],
            "reset_reason": decision["reason"],
            "returncode": rc,
            "stdout_tail": ((pytest_result or {}).get("stdout") or "")[-4000:],
            "stderr_tail": ((pytest_result or {}).get("stderr") or "")[-4000:],
            "failed": [{**c, "outcome": "reset"} for c in classified],
            "quarantined": [],
            "unattributed_failures": [],
            "hard_failures": decision["hard_failures"],
            "pytest_returncode": rc,
        }
        paths = write_reports(Path(args.report_dir), args.job, payload)
        print("VENDOR_HEALTH_RESET=" + decision["reason"])
        print("REPORT=" + paths["json"])
        if paths.get("alert"):
            print("ALERT=" + paths["alert"])
        return 3
    applied = (
        apply_failures(root, classified, args.pre)
        if classified
        else {"quarantined": [], "unattributed_failures": [], "derived": None}
    )
    failed_out = []
    for c in classified:
        if c["gate"] != "vendor_health":
            outcome = "reset"
        elif not c["vendors"]:
            outcome = "alert_only"
        else:
            outcome = "quarantined"
        failed_out.append({**c, "outcome": outcome})
    payload = {
        "job": args.job,
        "ts": ts,
        "pre": str(args.pre),
        "failed": failed_out,
        "quarantined": applied["quarantined"],
        "unattributed_failures": applied["unattributed_failures"],
        "derived": applied.get("derived"),
        "pytest_returncode": rc,
    }
    paths = write_reports(Path(args.report_dir), args.job, payload)
    qnames = [q["vendor"] for q in applied["quarantined"]]
    print("QUARANTINED=" + ",".join(qnames))
    print("UNATTRIBUTED=" + str(len(applied["unattributed_failures"])))
    print("REPORT=" + paths["json"])
    if paths.get("alert"):
        print("ALERT=" + paths["alert"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
