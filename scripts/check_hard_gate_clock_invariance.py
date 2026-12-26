#!/usr/bin/env python3
"""P127 #3: check that clock-candidate hard-gate tests give the same result when the wall clock moves.

A hard-gate pytest failure in the box job resets the tree, so a hard-gate test that depends on the
unpinned wall clock can freeze publishing as time passes (Dec 26: the publication monitor CLI test).

What it does (fast, a few seconds):
  1. Lists test functions under tests/ with ast (no pytest collection).
  2. Keeps those classified hard by scripts/job_test_classes.classify.
  3. Keeps clock candidates: the test body reads the wall clock (datetime.now, utcnow, date.today,
     time.time) or calls a CLI main (".main(" / "run([") without "--at".
  4. Skips files that use subprocess: child processes and shell "date" are not shifted, so a
     Python-only shift would report artifacts there. Those files are listed, not judged.
  5. Runs the candidates once at the real clock and once each with the Python clock shifted by
     --shift-days (default +1 and +30), through a temporary sitecustomize on PYTHONPATH so
     in-process imports see the shift. Compares per-nodeid outcomes.

Exit 0 when every candidate outcome is unchanged, 1 when any candidate changes outcome.
Read-only: writes nothing inside the repository.
"""
from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CLOCK_READS = ("datetime.now", "utcnow", "date.today", "time.time(")
CLI_CALLS = (".main(", "run([")
SELF_TEST_FILE = "test_hard_gate_clock_isolation.py"

SITECUSTOMIZE = '''import os
_d = os.environ.get("LW_CLOCK_SHIFT_DAYS")
if _d and float(_d):
    import datetime as _dt, time as _time
    _delta = _dt.timedelta(days=float(_d))
    _RDT, _RD = _dt.datetime, _dt.date
    _rt = _time.time

    class _DT(_RDT):
        @classmethod
        def now(cls, tz=None):
            return _RDT.now(tz) + _delta

        @classmethod
        def utcnow(cls):
            return _RDT.utcnow() + _delta

    class _D(_RD):
        @classmethod
        def today(cls):
            return (_RDT.now() + _delta).date()

    _dt.datetime = _DT
    _dt.date = _D
    _time.time = lambda: _rt() + _delta.total_seconds()
'''


def _classify(root: Path):
    sys.path.insert(0, str(root))
    from scripts.job_test_classes import classify  # noqa: WPS433
    return classify


def select_candidates(root: Path) -> tuple[list[str], list[str]]:
    """Return (candidate hard-gate nodeids, hard-gate clock-candidate files skipped for subprocess)."""
    classify = _classify(root)
    candidates: list[str] = []
    skipped: set[str] = set()
    for path in sorted((root / "tests").glob("test_*.py")):
        if path.name == SELF_TEST_FILE:
            continue  # the guard's own tests call this script; never re-run them (no recursion)
        src = path.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        lines = src.splitlines()
        uses_subprocess = "subprocess" in src
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith("test_"):
                continue
            nodeid = f"{rel}::{node.name}"
            if classify(nodeid)["gate"] != "hard":
                continue
            body = "\n".join(lines[node.lineno - 1:node.end_lineno])
            direct = any(k in body for k in CLOCK_READS)
            cli = any(c in body for c in CLI_CALLS) and "--at" not in body
            if not (direct or cli):
                continue
            if uses_subprocess:
                skipped.add(rel)
                continue
            candidates.append(nodeid)
    return candidates, sorted(skipped)


def run_pytest(root: Path, nodeids: list[str], shift_days: float, site_dir: Path) -> dict[str, str]:
    """Run nodeids and return {nodeid: outcome} from the JUnit report."""
    if not nodeids:
        return {}
    xml = site_dir / f"junit-{shift_days:g}.xml"
    env = os.environ.copy()
    env.pop("LW_JOB_GATE", None)
    env["LW_CLOCK_SHIFT_DAYS"] = str(shift_days)
    env["PYTHONPATH"] = str(site_dir) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["LW_CLOCK_GUARD_ACTIVE"] = "1"
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no",
         f"--junitxml={xml}", *nodeids],
        cwd=root, env=env, capture_output=True, text=True,
    )
    outcomes: dict[str, str] = {}
    if not xml.exists():
        return outcomes
    for case in ET.parse(xml).getroot().iter("testcase"):
        cls = case.get("classname", "")
        name = case.get("name", "")
        outcome = "passed"
        for child in case:
            if child.tag in ("failure", "error"):
                outcome = "failed"
            elif child.tag == "skipped":
                outcome = "skipped"
        outcomes[f"{cls}::{name}"] = outcome
    return outcomes


def _key(nodeid: str) -> str:
    # JUnit classname is dotted module path; compare on file stem + test name.
    return nodeid


def compare(base: dict[str, str], shifted: dict[str, str]) -> list[tuple[str, str, str]]:
    changed = []
    for k in sorted(set(base) | set(shifted)):
        b = base.get(k, "missing")
        s = shifted.get(k, "missing")
        if b != s:
            changed.append((k, b, s))
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--shift-days", type=float, nargs="+", default=[1, 30])
    ap.add_argument("--list", action="store_true", help="only list candidates")
    args = ap.parse_args(argv)
    if os.environ.get("LW_CLOCK_GUARD_ACTIVE") == "1":
        print("CLOCK_INVARIANCE_SKIPPED nested guard run")
        return 0
    root = Path(args.root).resolve()
    candidates, skipped = select_candidates(root)
    print(f"CLOCK_CANDIDATES={len(candidates)} SUBPROCESS_FILES_NOT_JUDGED={len(skipped)}")
    if args.list:
        for c in candidates:
            print(f"  candidate {c}")
        for s in skipped:
            print(f"  not judged (subprocess) {s}")
        return 0
    with tempfile.TemporaryDirectory(prefix="lw-clock-shift-") as tmp:
        site = Path(tmp)
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
        base = run_pytest(root, candidates, 0, site)
        problems: list[str] = []
        if candidates and not base:
            print("CLOCK_INVARIANCE_ERROR: baseline run produced no JUnit results")
            return 1
        for days in args.shift_days:
            shifted = run_pytest(root, candidates, days, site)
            for k, b, s in compare(base, shifted):
                problems.append(f"+{days:g}d {k}: baseline={b} shifted={s}")
    base_failed = sorted(k for k, v in base.items() if v == "failed")
    for k in base_failed:
        print(f"  baseline failure (not clock-related by itself): {k}")
    for s in skipped:
        print(f"  not judged (subprocess) {s}")
    if problems:
        for p in problems:
            print(f"CLOCK_DEPENDENT {p}")
        print(f"CLOCK_INVARIANCE_FAIL changed={len(problems)}")
        return 1
    print(f"CLOCK_INVARIANCE_OK candidates={len(candidates)} results={len(base)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
