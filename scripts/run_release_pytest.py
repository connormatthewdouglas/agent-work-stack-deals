#!/usr/bin/env python3
"""Opt-in parallel pytest runner for release gates.

Default (LW_RELEASE_TEST_WORKERS unset, or LW_RELEASE_PARALLEL=0): replace this
process with the original serial command, `python -m pytest <args>`, so output
and exit status are unchanged.

When LW_RELEASE_TEST_WORKERS=N (N >= 2) and pytest-xdist is importable:
  1. collect the full node-id list with the same arguments
  2. run the serial-list files (tests that write into the checkout) serially
  3. run every other collected file with xdist -n N --dist loadfile
  4. check that the executed node ids equal the collected ids, with no duplicates
A worker crash, an internal pytest error, a collection error, or a failed
completeness check fails the run. Extra arguments and the environment are passed
through. PYTEST_ADDOPTS is never set.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT_PLUGIN = "release_pytest_report"

# Files that temporarily write into the checkout and restore it afterwards.
# They run alone, before the parallel phase. Override with LW_RELEASE_SERIAL_LIST
# (a file of paths, one per line).
DEFAULT_SERIAL_FILES = (
    "tests/test_import_manifest.py",
    "tests/test_no_unknown_prices.py",
    "tests/test_scout_collector.py",
    "tests/test_single_gpu_rank.py",
    "tests/test_sitemap_lastmod.py",
)

PREFIX = "release-pytest:"


def log(msg: str) -> None:
    print(f"{PREFIX} {msg}", file=sys.stderr, flush=True)


def serial_exec(args: list[str]) -> None:
    os.execv(sys.executable, [sys.executable, "-m", "pytest", *args])


def workers_requested() -> int | None:
    if os.environ.get("LW_RELEASE_PARALLEL", "").strip() == "0":
        return None
    raw = os.environ.get("LW_RELEASE_TEST_WORKERS", "").strip()
    if not raw:
        return None
    try:
        n = int(raw)
    except ValueError:
        log(f"LW_RELEASE_TEST_WORKERS={raw!r} is not an integer; running serial")
        return None
    if n < 2:
        return None
    return n


def xdist_available() -> bool:
    p = subprocess.run(
        [sys.executable, "-c", "import xdist, execnet"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return p.returncode == 0


def serial_files() -> list[str]:
    override = os.environ.get("LW_RELEASE_SERIAL_LIST", "").strip()
    if not override:
        return list(DEFAULT_SERIAL_FILES)
    out = []
    for line in Path(override).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def child_env(report: Path, phase: str, tmp: Path) -> dict[str, str]:
    env = os.environ.copy()
    # A nested run started from inside an xdist worker must act as its own
    # controller, otherwise the report plugin stays silent and collection looks empty.
    for key in list(env):
        if key.startswith("PYTEST_XDIST_"):
            env.pop(key, None)
    env["LW_RELEASE_REPORT"] = str(report)
    env["LW_RELEASE_PHASE"] = phase
    env["TMPDIR"] = str(tmp)
    prev = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(HERE) + (os.pathsep + prev if prev else "")
    return env


def run_pytest(args: list[str], env: dict[str, str]) -> int:
    p = subprocess.run([sys.executable, "-m", "pytest", *args], env=env)
    return p.returncode


def read_report(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def file_of(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def main(argv: list[str]) -> int:
    args = list(argv)
    n = workers_requested()
    if n is None:
        serial_exec(args)
    if not xdist_available():
        log("pytest-xdist is not available; running the original serial command")
        serial_exec(args)

    base_tmp = os.environ.get("TMPDIR") or tempfile.gettempdir()
    tmp = Path(tempfile.mkdtemp(prefix="lw-release-pytest-", dir=base_tmp))
    collect_report = tmp / "collect.jsonl"
    serial_report = tmp / "serial.jsonl"
    parallel_report = tmp / "parallel.jsonl"

    env = child_env(collect_report, "collect", tmp)
    rc_collect = run_pytest(
        [*args, "--collect-only", "-q", "-p", REPORT_PLUGIN],
        env,
    )
    collected_rows = [r for r in read_report(collect_report) if r.get("kind") == "collected"]
    collected = [r["id"] for r in collected_rows]
    if rc_collect != 0 or not collected:
        log(f"collection failed rc={rc_collect} collected={len(collected)}")
        return rc_collect or 2

    serial_set = set(serial_files())
    collected_files = []
    for nid in collected:
        f = file_of(nid)
        if f not in collected_files:
            collected_files.append(f)
    serial_phase_files = [f for f in collected_files if f in serial_set]
    parallel_phase_files = [f for f in collected_files if f not in serial_set]

    # Drop positional test paths from the forwarded args; phases select files explicitly.
    forwarded = strip_positionals(args, collected_files)

    rc_serial = 0
    if serial_phase_files:
        log("serial phase: " + " ".join(serial_phase_files))
        rc_serial = run_pytest(
            [*forwarded, "-p", REPORT_PLUGIN, *serial_phase_files],
            child_env(serial_report, "serial", tmp),
        )
    else:
        log("serial phase: no serial-list files collected")

    rc_parallel = 0
    crashed = False
    if parallel_phase_files:
        log(f"parallel phase: -n {n} --dist loadfile files={len(parallel_phase_files)}")
        rc_parallel = run_pytest(
            [*forwarded, "-p", REPORT_PLUGIN, "-n", str(n), "--dist", "loadfile", *parallel_phase_files],
            child_env(parallel_report, "parallel", tmp),
        )
    else:
        log("parallel phase: no files")

    executed = []
    for path in (serial_report, parallel_report):
        for row in read_report(path):
            if row.get("kind") == "result":
                executed.append(row["id"])
            if row.get("kind") == "crash":
                crashed = True

    problems = completeness(collected, executed)
    if crashed:
        problems.append("worker crash reported")
    for name, rc in (("serial", rc_serial), ("parallel", rc_parallel)):
        if rc not in (0, 1):
            problems.append(f"{name} phase internal error rc={rc}")

    if problems:
        for p in problems:
            log("FAIL " + p)
        if rc_serial not in (0, 1):
            return rc_serial
        if rc_parallel not in (0, 1):
            return rc_parallel
        return 1

    log(
        f"complete collected={len(collected)} executed={len(executed)} "
        f"serial_rc={rc_serial} parallel_rc={rc_parallel}"
    )
    if rc_serial == 1 or rc_parallel == 1:
        return 1
    return 0


def strip_positionals(args: list[str], files: list[str]) -> list[str]:
    """Remove collected test paths from args so each phase can name its own files.

    Options and their values are kept. A token is treated as a test path when it
    matches a collected file, a parent directory of one, or an existing path.
    """
    file_set = set(files)
    dirs = set()
    for f in files:
        parts = Path(f).parts
        for i in range(1, len(parts)):
            dirs.add(str(Path(*parts[:i])))
    value_opts = {
        "-k", "-m", "-p", "-o", "-c", "-W", "--tb", "--maxfail", "--deselect",
        "--ignore", "--ignore-glob", "--rootdir", "--confcutdir", "--basetemp",
        "--junitxml", "--durations", "--override-ini", "-n", "--dist",
    }
    out = []
    skip_next = False
    for a in args:
        if skip_next:
            out.append(a)
            skip_next = False
            continue
        if a in value_opts:
            out.append(a)
            skip_next = True
            continue
        if a.startswith("-"):
            out.append(a)
            continue
        norm = a[2:] if a.startswith("./") else a
        norm = norm.split("::", 1)[0].rstrip("/")
        if norm in file_set or norm in dirs or Path(a).exists():
            continue
        out.append(a)
    return out


def completeness(collected: list[str], executed: list[str]) -> list[str]:
    problems = []
    seen = {}
    for nid in executed:
        seen[nid] = seen.get(nid, 0) + 1
    dupes = sorted(k for k, v in seen.items() if v > 1)
    missing = sorted(set(collected) - set(executed))
    extra = sorted(set(executed) - set(collected))
    if missing:
        problems.append(f"missing {len(missing)} ids: " + ", ".join(missing[:8]))
    if dupes:
        problems.append(f"duplicate {len(dupes)} ids: " + ", ".join(dupes[:8]))
    if extra:
        problems.append(f"unexpected {len(extra)} ids: " + ", ".join(extra[:8]))
    if len(collected) != len(set(collected)):
        problems.append("collection itself contained duplicate ids")
    return problems


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
