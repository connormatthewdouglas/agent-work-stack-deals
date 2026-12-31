#!/usr/bin/env python3
"""Scheduled advisory runner for repeated hard-gate failure notes.

Usage: run_hardgate_repeat_watch.py OPS_DIR [checker options]
Runs in a separate scheduler process, uses its own nonblocking lock, and contains
all errors so that no job or gate is affected. Never takes the pipeline lock.
"""
from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_hardgate_repeat_failures.py"
TIMEOUT_S = 60


def record(ops: Path, message: str) -> None:
    try:
        logs = ops / "logs"
        path = logs / "hardgate-repeat-watch.status"
        if logs.is_dir():
            mode = "w" if path.exists() and path.stat().st_size > 100_000 else "a"
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            with path.open(mode, encoding="utf-8") as f:
                f.write(f"{stamp} hardgate-repeat-watch: {message}\n")
            return
    except OSError:
        pass
    try:
        print(f"hardgate-repeat-watch: {message}", file=sys.stderr)
    except OSError:
        pass


def build_command(ops: Path, extra: list[str]) -> list[str]:
    logs = ops / "logs"
    return [
        sys.executable, "-B", str(CHECKER),
        "--logs-dir", str(logs),
        "--notes-file", str(logs / "watchdog.log"),
        "--state-file", str(logs / "hardgate-repeat-state.json"),
        *extra,
    ]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("hardgate-repeat-watch: missing ops directory; advisory check skipped", file=sys.stderr)
        return 0
    ops = Path(args[0])
    try:
        if not ops.is_dir():
            record(ops, "ops directory unavailable; advisory check skipped")
            return 0
        locks = ops / "locks"
        locks.mkdir(exist_ok=True)
        with (locks / "hardgate-repeat-watch.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            proc = subprocess.Popen(
                build_command(ops, args[1:]),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, errors="replace", start_new_session=True, close_fds=True,
            )
            try:
                _, err = proc.communicate(timeout=TIMEOUT_S)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
                record(ops, f"advisory check timed out after {TIMEOUT_S}s")
                return 0
            if proc.returncode:
                detail = err.strip().replace("\n", " | ")[:1000]
                record(ops, f"advisory check exited {proc.returncode}: {detail}")
    except Exception as e:
        record(ops, f"advisory check skipped: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
