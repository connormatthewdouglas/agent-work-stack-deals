#!/usr/bin/env python3
"""Advisory watchdog notes for hard-gate tests that fail in consecutive runs of one job.

Reads lw_job.sh logs named <job>-<YYYYMMDDTHHMMSSZ>.log. The pytest summary lines
(FAILED tests/x.py::test_y or ERROR tests/x.py::test_y) give the node ids. One log is
one job run, even if the hard gate ran more than once within it. Runs without a pytest
result (lock timeouts, integrity failures, jobs still running) are ignored.

One note is emitted when a test first fails in a second consecutive hard-gate run.
Further consecutive failures do not repeat that note; a later new streak does.

Default is read-only stdout. Give --notes-file and/or --state-file to record and
deduplicate notes. This script never changes a job, gate, alert, or deployment.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_dont_write = sys.dont_write_bytecode
sys.dont_write_bytecode = True
try:
    from scripts.job_test_classes import classify  # noqa: E402
finally:
    sys.dont_write_bytecode = _dont_write

LOGS_ENV = "LW_HARDGATE_LOGS_DIR"
ET = ZoneInfo("America/New_York")

# Likely owner, first match wins. Scheduler tests come first because some of their
# filenames also match the data pipeline patterns. Unmapped tests go to the engine team for initial triage.
# This is a routing hint only; it does not change ownership of any code.
OWNER_MAP = (
    ("tests/test_scheduler_*", "reliability"),
    ("tests/test_watchdog*", "reliability"),
    ("tests/*mcp*", "engine"),
    ("tests/test_core*", "engine"),
    ("tests/test_server.py", "engine"),
    ("tests/test_quote_receipts.py", "engine"),                 # comparison ordering test
    ("tests/test_p138_p145_estimate_job_cost.py", "engine"),   # #458: live-data estimate test
    ("tests/*scout*", "data pipeline"),
    ("tests/test_import_*", "data pipeline"),
)

LOG_NAME = re.compile(r"(?P<job>.+)-(?P<ts>\d{8}T\d{6}Z)\.log")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAILURE = re.compile(r"^(?:FAILED|ERROR) ((?:\./)?tests/(?:[^\s:\[]+\.py))(.*)$")
COUNT = r"\d+ (?:failed|passed|skipped|deselected|xfailed|xpassed|warnings?|errors?|reruns?)"
SUMMARY = re.compile(
    rf"^=*\s*(?:{COUNT}(?:, {COUNT})*|no tests ran) in \d+(?:\.\d+)?s"
    r"(?: \(\d+:\d+:\d+\))?\s*=*$"
)
MARKER = re.compile(r"\[hardgate-repeat:([0-9a-f]{24})\]")


@dataclass(frozen=True)
class Run:
    job: str
    at: datetime
    failed: frozenset[str]


@dataclass(frozen=True)
class Repeat:
    job: str
    test: str
    previous: datetime
    latest: datetime
    active: bool

    @property
    def key(self) -> str:
        raw = json.dumps([self.job, self.test, utc(self.latest)], separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()[:24]


def utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def both(dt: datetime) -> str:
    local = dt.astimezone(ET)
    return f"{utc(dt)} ({local:%Y-%m-%d %H:%M:%S} ET)"


def owner_for(test: str) -> str:
    path = test.split("::", 1)[0]
    for pattern, owner in OWNER_MAP:
        if fnmatchcase(path, pattern):
            return owner
    return "engine (triage)"


def parse_node(line: str) -> str | None:
    """Extract a node id, preserving spaces and separators inside parametrized ids."""
    m = FAILURE.match(line)
    if not m:
        return None
    path, rest = m.groups()
    if path.startswith("./"):
        path = path[2:]
    if rest == "" or rest.startswith(" - "):
        node = path
    elif rest.startswith("::") and len(rest) > 2:
        depth = 0
        end = len(rest)
        for i in range(2, len(rest)):
            ch = rest[i]
            if depth == 0:
                if rest.startswith(" - ", i):
                    end = i
                    break
                if ch.isspace():
                    return None
            if ch == "[":
                depth += 1
            elif ch == "]" and depth:
                depth -= 1
        if depth:
            return None
        node = path + rest[:end]
        if node.endswith("::"):
            return None
    else:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 or ch == "\ufffd" for ch in node):
        return None
    return node


def parse_log(text: str, job: str, at: datetime) -> Run | None:
    failed: set[str] = set()
    complete = False
    for raw in text.splitlines():
        line = ANSI.sub("", raw).rstrip("\r")
        if SUMMARY.fullmatch(line):
            complete = True
            continue
        node = parse_node(line)
        if node and classify(node)["gate"] == "hard":
            failed.add(node)
    return Run(job, at, frozenset(failed)) if complete else None


def read_runs(logs: Path, now: datetime, lookback_hours: float) -> dict[str, list[Run]]:
    if not logs.is_dir():
        raise OSError(f"logs directory not found or not a directory: {logs}")
    cutoff = now - timedelta(hours=lookback_hours)
    candidates: dict[str, list[tuple[datetime, Path]]] = {}
    with os.scandir(logs) as entries:
        for entry in entries:
            m = LOG_NAME.fullmatch(entry.name)
            if not m:
                continue
            try:
                at = datetime.strptime(m["ts"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if at > now or any(ord(c) < 32 or ord(c) == 127 for c in m["job"]):
                continue
            candidates.setdefault(m["job"], []).append((at, Path(entry.path)))

    result: dict[str, list[Run]] = {}
    for job in sorted(candidates):
        runs: list[Run] = []
        earlier = 0
        for at, path in sorted(candidates[job], reverse=True):
            if path.is_dir():
                continue
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                continue  # rotated away during the scan
            run = parse_log(data.decode("utf-8", errors="replace"), job, at)
            if run is not None:
                runs.append(run)
            if at < cutoff and run is not None:
                earlier += 1
                # Two earlier gate runs establish whether a pair begins a new streak.
                if earlier == 2:
                    break
        result[job] = list(reversed(runs))
    return result


def find_repeats(runs: dict[str, list[Run]], now: datetime, lookback_hours: float,
                 latest_only: bool = False) -> list[Repeat]:
    cutoff = now - timedelta(hours=lookback_hours)
    found: list[Repeat] = []
    for job in sorted(runs):
        history = runs[job]
        for i in range(1, len(history)):
            previous, latest = history[i - 1], history[i]
            if latest.at < cutoff or (latest_only and i != len(history) - 1):
                continue
            for test in sorted(previous.failed & latest.failed):
                # One note per continuous failure streak: the second consecutive failure.
                if not latest_only and i >= 2 and test in history[i - 2].failed:
                    continue
                active = all(test in r.failed for r in history[i + 1:])
                found.append(Repeat(job, test, previous.at, latest.at, active))
    return sorted(found, key=lambda r: (r.latest, r.job, r.test))


def detail(r: Repeat) -> str:
    status = "still failing" if r.active else "no longer failing"
    return (
        f"  - repeated hard-gate failure: job={r.job} | test={r.test}"
        f" | previous run={both(r.previous)} | latest run={both(r.latest)}"
        f" | likely owner={owner_for(r.test)} | {status} [hardgate-repeat:{r.key}]"
    )


def parse_now(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("--now must be an ISO 8601 timestamp with a timezone")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise argparse.ArgumentTypeError("--now must include a timezone, e.g. 2026-12-31T14:00:00Z")
    return dt.astimezone(timezone.utc)


def read_optional(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def execute(args: argparse.Namespace, repeats: list[Repeat]) -> int:
    notes: Path | None = args.notes_file
    state: Path | None = args.state_file
    writing = bool(notes or state) and not args.dry_run
    with ExitStack() as stack:
        if writing:
            # Lock existing parent directories so atomic state replacement cannot
            # split the lock, without creating an extra lock file.
            parents = {p.resolve().parent for p in (notes, state) if p is not None}
            for parent in sorted(parents, key=str):
                fd = os.open(parent, os.O_RDONLY)
                stack.callback(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX)

        existing_notes = read_optional(notes)
        seen = set(MARKER.findall(existing_notes))
        state_keys: set[str] = set()
        if state is not None:
            try:
                raw = state.read_text(encoding="utf-8")
            except FileNotFoundError:
                raw = None
            if raw is not None:
                try:
                    saved = json.loads(raw)
                except ValueError as e:
                    raise OSError(f"invalid deduplication state file: {state}") from e
                if not isinstance(saved, list) or not all(isinstance(k, str) for k in saved):
                    raise OSError(f"invalid deduplication state file: {state}")
                state_keys.update(saved)
        seen.update(state_keys)

        fresh = [r for r in repeats if r.key not in seen]
        if not fresh:
            return 0
        text = (
            f"{utc(args.now)} watchdog: {len(fresh)} advisory note(s)\n"
            + "".join(detail(r) + "\n" for r in fresh)
        )
        if writing and notes is not None:
            prefix = "\n" if existing_notes and not existing_notes.endswith("\n") else ""
            with notes.open("a", encoding="utf-8") as f:
                f.write(prefix + text)
                f.flush()
        if writing and state is not None:
            saved_keys = sorted(state_keys | {r.key for r in repeats})
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", encoding="utf-8", dir=state.parent, prefix=".hardgate-repeat-", delete=False
                ) as f:
                    tmp = Path(f.name)
                    json.dump(saved_keys, f)
                    f.write("\n")
                os.replace(tmp, state)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
        sys.stdout.write(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    env_logs = os.environ.get(LOGS_ENV)
    ap.add_argument("--logs-dir", type=Path, default=Path(env_logs) if env_logs else None,
                    help=f"directory of per-job run logs (required unless {LOGS_ENV} is set)")
    ap.add_argument("--now", type=parse_now, help="evaluation time, ISO 8601 with timezone (default: current UTC)")
    ap.add_argument("--lookback-hours", type=float, default=72.0,
                    help="report repeated failures whose latest run is within this many hours (default: 72)")
    ap.add_argument("--latest-only", action="store_true",
                    help="only compare each job's two latest runs that recorded a pytest result, including ongoing streaks")
    ap.add_argument("--notes-file", type=Path,
                    help="append new notes to this file, e.g. ops/logs/watchdog.log; existing notes deduplicate")
    ap.add_argument("--state-file", type=Path, help="record emitted notes here for stdout deduplication")
    ap.add_argument("--dry-run", action="store_true", help="show new notes without writing any file")
    args = ap.parse_args(argv)
    if args.logs_dir is None:
        ap.error(f"--logs-dir or {LOGS_ENV} is required")
    if not math.isfinite(args.lookback_hours) or args.lookback_hours <= 0:
        ap.error("--lookback-hours must be a positive finite number")
    if args.now is None:
        args.now = datetime.now(timezone.utc)
    outputs = [p for p in (args.notes_file, args.state_file) if p is not None]
    try:
        resolved = [p.resolve() for p in outputs]
        if len(set(resolved)) != len(resolved):
            ap.error("--notes-file and --state-file must be different files")
        for p in resolved:
            if LOG_NAME.fullmatch(p.name) or p.name.startswith("ALERT-"):
                ap.error(f"output must not be a job run log or an ALERT file: {p}")
        repeats = find_repeats(read_runs(args.logs_dir, args.now, args.lookback_hours),
                               args.now, args.lookback_hours, args.latest_only)
        return execute(args, repeats)
    except OverflowError:
        ap.error("time range is out of bounds")
    except (OSError, UnicodeError) as e:
        print(f"check_hardgate_repeat_failures: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
