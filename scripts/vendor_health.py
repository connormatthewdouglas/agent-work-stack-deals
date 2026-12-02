#!/usr/bin/env python3
"""Run vendor-health pytest, quarantine attributed vendors, write report + ALERT.

Exit 0 after a handled health failure (others may still be published). Exit 3 only
if the runner itself crashes or cannot write the report. Never blocks the job for
a single vendor's assertion; unattributed failures (e.g. p41 live-feed) are
alert-only and do not quarantine the whole feed.

CI still runs the full pytest suite with LW_JOB_GATE unset.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.job_test_classes import classify  # noqa: E402
from scripts.vendor_isolation import apply_failures  # noqa: E402

DESELECT = "tests/test_server.py::test_user_agent_sent"


def _now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _nodeids_from_junit(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        import xml.etree.ElementTree as ET
        tree = ET.parse(path)
    except Exception:
        return []
    failed = []
    for case in tree.iter("testcase"):
        if case.find("failure") is None and case.find("error") is None:
            continue
        cls = case.attrib.get("classname") or ""
        name = case.attrib.get("name") or ""
        # classname is like tests.test_foo, file is in file= or we map dots
        file_attr = case.attrib.get("file") or ""
        if file_attr:
            node = file_attr if file_attr.startswith("tests/") else file_attr
            node = f"{node}::{name}"
        elif cls.startswith("tests."):
            node = "tests/" + cls.split(".", 1)[1].replace(".", "/") + ".py::" + name
        else:
            node = f"{cls}::{name}" if cls else name
        failed.append(node)
    return failed


def run_vendor_health_pytest(root: Path, extra_args: list[str] | None = None, junit_path: Path | None = None) -> dict:
    env = os.environ.copy()
    env["LW_JOB_GATE"] = "vendor_health"
    junit_path = Path(junit_path) if junit_path else Path("/tmp") / f"lw-vh-junit-{os.getpid()}.xml"
    cmd = [sys.executable, "-m", "pytest", "-q", "tests", "--tb=short",
           "--deselect", DESELECT, "--junitxml", str(junit_path)]
    if extra_args:
        cmd.extend(extra_args)
    p = subprocess.run(cmd, cwd=root, capture_output=True, text=True, env=env)
    failed = _nodeids_from_junit(junit_path)
    text = (p.stdout or "") + "\n" + (p.stderr or "")
    if not failed:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("FAILED "):
                node = line[len("FAILED "):].split(" ", 1)[0].split(" - ", 1)[0]
                if "::" in node:
                    failed.append(node)
    collected = 0
    for line in text.splitlines():
        # "110 failed, 0 passed in ..." or "110 passed"
        if " collected" in line or line.strip().endswith(" collected"):
            try:
                collected = int(line.strip().split()[0])
            except ValueError:
                pass
    return {
        "returncode": p.returncode,
        "stdout": p.stdout or "",
        "stderr": p.stderr or "",
        "failed_nodeids": failed,
        "collected": collected,
        "cmd": cmd,
        "junit": str(junit_path),
    }


def classify_failures(nodeids: list[str]) -> list[dict]:
    out = []
    for n in nodeids:
        meta = classify(n)
        out.append({"nodeid": n, "vendors": list(meta.get("vendors") or []), "gate": meta["gate"], "rationale": meta["rationale"]})
    return out


def write_reports(report_dir: Path, job: str, payload: dict) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    ts = payload.get("ts") or _file_stamp()
    file_ts = ts.replace(":", "").replace("-", "")
    if "T" in file_ts:
        # 2026-12-02T03:01:06Z -> 20261202T030106Z already handled if we use _file_stamp
        pass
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
        "",
    ]
    for f in payload.get("failed") or []:
        lines.append(f"- FAIL `{f.get('nodeid')}` vendors={', '.join(f.get('vendors') or []) or '(unattributed)'} outcome={f.get('outcome')}")
    for q in payload.get("quarantined") or []:
        lines.append(f"- quarantine {q.get('vendor')}: {q.get('action')} ({q.get('reason')})")
    mpath.write_text("\n".join(lines) + "\n", encoding="utf-8")
    alert_path = None
    has_issue = bool(payload.get("quarantined") or payload.get("unattributed_failures") or payload.get("failed"))
    alert = report_dir / f"ALERT-vendor-health-{job}.txt"
    if has_issue:
        alert.write_text(
            "\n".join([
                f"time={payload.get('ts')}",
                f"job={job}",
                "kind=vendor-health",
                "note=Vendor-health failure did not block publishing other vendors.",
                f"quarantined={','.join(q['vendor'] for q in payload.get('quarantined') or []) or 'none'}",
                f"unattributed={len(payload.get('unattributed_failures') or [])}",
                f"report={jpath}",
                "failed:",
                *[f"  {f.get('nodeid')}" for f in (payload.get('failed') or [])],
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
    args = ap.parse_args(argv)
    root = Path(args.root)
    ts = _now_stamp()
    pytest_result = None
    failed_nodeids = list(args.inject_failures or [])
    if not args.skip_pytest:
        pytest_result = run_vendor_health_pytest(root)
        for n in pytest_result.get("failed_nodeids") or []:
            if n not in failed_nodeids:
                failed_nodeids.append(n)
        # If pytest failed but we could not parse nodeids, still surface a runner-visible failure list from output.
        if pytest_result["returncode"] not in (0, 1) and not failed_nodeids:
            # pytest usage/error/no-tests, not a handled test failure
            payload = {
                "job": args.job,
                "ts": ts,
                "error": "vendor_health pytest runner failed",
                "returncode": pytest_result["returncode"],
                "stdout_tail": (pytest_result["stdout"] or "")[-4000:],
                "stderr_tail": (pytest_result["stderr"] or "")[-4000:],
                "failed": [],
                "quarantined": [],
                "unattributed_failures": [],
            }
            write_reports(Path(args.report_dir), args.job, payload)
            print("VENDOR_HEALTH_RUNNER_ERROR")
            print((pytest_result["stderr"] or pytest_result["stdout"] or "")[-2000:])
            return 3
    classified = classify_failures(failed_nodeids)
    applied = apply_failures(root, classified, args.pre) if classified else {"quarantined": [], "unattributed_failures": []}
    failed_out = []
    q_vendors = {q["vendor"] for q in applied["quarantined"]}
    unattr_ids = {u["nodeid"] for u in applied["unattributed_failures"]}
    for c in classified:
        outcome = "alert_only" if not c["vendors"] else "quarantined"
        failed_out.append({**c, "outcome": outcome})
    payload = {
        "job": args.job,
        "ts": ts,
        "pre": str(args.pre),
        "failed": failed_out,
        "quarantined": applied["quarantined"],
        "unattributed_failures": applied["unattributed_failures"],
        "pytest_returncode": None if pytest_result is None else pytest_result["returncode"],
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
