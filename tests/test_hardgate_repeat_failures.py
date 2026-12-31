"""Synthetic tests for the advisory repeated hard-gate failure checker."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import check_hardgate_repeat_failures as chk  # noqa: E402

A = "tests/test_quote_receipts.py::test_ids_stable_across_sort_order"
B = "tests/test_import_gate_dedupe.py::test_import"
NOW = "2026-12-30T12:00:00Z"


@pytest.fixture
def logs(tmp_path):
    d = tmp_path / "logs"
    d.mkdir()
    return d


def add(logs, hour, *failed, job="import-job", kind="FAILED"):
    p = logs / f"{job}-20261230T{hour:02d}0000Z.log"
    lines = [f"=== {job}  start 2026-12-30T{hour:02d}:00:00Z"]
    if failed:
        lines += [f"{kind} {test} - AssertionError: synthetic failure" for test in failed]
        lines += [f"{len(failed)} failed, 10 passed, 1 skipped in 2.00s"]
    else:
        lines += ["10 passed, 1 skipped in 2.00s (0:00:01)"]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def run(logs, capsys, *args, now=NOW):
    rc = chk.main(["--logs-dir", str(logs), "--now", now, *map(str, args)])
    captured = capsys.readouterr()
    notes = [line for line in captured.out.splitlines() if "repeated hard-gate failure:" in line]
    return rc, notes, captured


def test_two_consecutive_failures_emit_note(logs, capsys):
    add(logs, 1, A)
    add(logs, 2, A, kind="ERROR")
    rc, notes, out = run(logs, capsys)
    assert rc == 0 and len(notes) == 1
    assert out.out.startswith("2026-12-30T12:00:00Z watchdog: 1 advisory note(s)\n  - ")
    assert "job=import-job" in notes[0]
    assert f"test={A}" in notes[0]
    assert "2026-12-30T01:00:00Z (2026-12-29 20:00:00 ET)" in notes[0]
    assert "2026-12-30T02:00:00Z (2026-12-29 21:00:00 ET)" in notes[0]
    assert "likely owner=engine" in notes[0]
    assert "still failing" in notes[0]


@pytest.mark.parametrize("sequence", [
    [(A,)],
    [(A,), ()],
    [(A,), (), (A,)],
    [(A,), (B,)],
    [(), ()],
])
def test_non_repeated_failures_do_not_trigger(logs, capsys, sequence):
    for hour, failed in enumerate(sequence, 1):
        add(logs, hour, *failed)
    assert run(logs, capsys)[:2] == (0, [])


def test_fail_pass_pass_fail_is_not_a_streak(logs, capsys):
    for hour, failed in enumerate([(A,), (), (), (A,)], 1):
        add(logs, hour, *failed)
    assert run(logs, capsys)[:2] == (0, [])
    assert run(logs, capsys, "--latest-only")[:2] == (0, [])


def test_logs_directory_from_environment(logs, tmp_path, capsys, monkeypatch):
    add(logs, 1, A)
    add(logs, 2, A)
    monkeypatch.setenv(chk.LOGS_ENV, str(logs))
    assert chk.main(["--now", NOW]) == 0
    assert A in capsys.readouterr().out
    empty = tmp_path / "empty"
    empty.mkdir()
    assert run(empty, capsys)[:2] == (0, [])
    monkeypatch.delenv(chk.LOGS_ENV)
    with pytest.raises(SystemExit) as e:
        chk.main(["--now", NOW])
    assert e.value.code == 2
    capsys.readouterr()


def test_multiple_pytest_invocations_in_one_job_count_as_one_run(logs, capsys):
    p = add(logs, 1, A)
    p.write_text(p.read_text() * 2)
    assert run(logs, capsys)[:2] == (0, [])


def test_one_note_per_streak_and_new_streak_after_recovery(logs, capsys):
    for hour in (1, 2, 3):
        add(logs, hour, A)
    notes = run(logs, capsys)[1]
    assert len(notes) == 1 and "latest run=2026-12-30T02:00:00Z" in notes[0]
    latest = run(logs, capsys, "--latest-only")[1]
    assert len(latest) == 1 and "latest run=2026-12-30T03:00:00Z" in latest[0]
    add(logs, 4)
    recovered = run(logs, capsys)[1]
    assert len(recovered) == 1 and "no longer failing" in recovered[0]
    assert run(logs, capsys, "--latest-only")[:2] == (0, [])
    add(logs, 5, A)
    add(logs, 6, A)
    assert len(run(logs, capsys)[1]) == 2


@pytest.mark.parametrize("option", ["--notes-file", "--state-file"])
def test_dedupe_persists_and_new_streak_is_emitted(logs, tmp_path, capsys, option):
    dest = tmp_path / "saved.txt"
    add(logs, 1, A)
    add(logs, 2, A)
    assert len(run(logs, capsys, option, dest, "--dry-run")[1]) == 1
    assert not dest.exists()
    assert len(run(logs, capsys, option, dest)[1]) == 1
    saved = dest.read_bytes()
    assert run(logs, capsys, option, dest, now="2026-12-30T13:00:00Z")[:2] == (0, [])
    assert dest.read_bytes() == saved
    add(logs, 3)
    add(logs, 4, A)
    add(logs, 5, A)
    rc, notes, out = run(logs, capsys, option, dest)
    assert rc == 0 and len(notes) == 1
    assert "latest run=2026-12-30T05:00:00Z" in notes[0]
    if option == "--notes-file":
        assert dest.read_text().endswith(out.out)


def test_combined_persistence_and_append_preserves_existing_content(logs, tmp_path, capsys):
    notes_file = tmp_path / "watchdog.log"
    state = tmp_path / "state.json"
    notes_file.write_text("existing watchdog entry")
    add(logs, 1, A)
    add(logs, 2, A)
    assert len(run(logs, capsys, "--notes-file", notes_file, "--state-file", state)[1]) == 1
    assert notes_file.read_text().startswith("existing watchdog entry\n2026-12-30T12:00:00Z watchdog:")
    assert run(logs, capsys, "--state-file", state)[:2] == (0, [])
    assert run(logs, capsys, "--notes-file", notes_file)[:2] == (0, [])


def test_jobs_are_independent(logs, capsys):
    add(logs, 1, A, job="import-job")
    add(logs, 2, A, job="lium-collect")
    assert run(logs, capsys)[:2] == (0, [])
    add(logs, 3, A, job="import-job")
    add(logs, 3, job="gpu-refresh")
    add(logs, 4, A, job="lium-collect")
    rc, notes, _ = run(logs, capsys)
    assert rc == 0 and len(notes) == 2
    assert {n.split("job=")[1].split(" ")[0] for n in notes} == {"import-job", "lium-collect"}


def test_runs_without_pytest_results_do_not_break_sequence(logs, capsys):
    add(logs, 1, A)
    (logs / "import-job-20261230T020000Z.log").write_text("FAILED: could not get the pipeline lock in 25 min\n")
    (logs / "import-job-20261230T030000Z.log").write_text("FAILED(import-job, stage=data): hard-gate pytest / feed integrity\n")
    (logs / "import-job-20261230T040000Z.log").write_text("=== import-job  start 2026-12-30T04:00:00Z\n")
    add(logs, 5, A)
    assert len(run(logs, capsys)[1]) == 1


def test_malformed_logs_are_tolerated(logs, capsys):
    (logs / "import-job-20261230T000000Z.log").write_bytes(b"\xff\xfe\x00garbage\nFAILED tests/\n")
    (logs / "import-job-20269999T000000Z.log").write_text("bad timestamp")
    (logs / "import-job-20261230T003000Z.log").mkdir()
    (logs / "import-job-20261230T004000Z.log").write_bytes(b"")
    (logs / "ALERT-import-job.txt").write_text(f"FAILED {A}\n1 failed in 1.00s\n")
    add(logs, 1, A)
    p = add(logs, 2, A)
    p.write_bytes(b"\xff\nFAILED tests/test_x.py::test_y[broken\n" + p.read_bytes())
    before = {q.name: q.read_bytes() for q in logs.iterdir() if q.is_file()}
    rc, notes, _ = run(logs, capsys)
    assert rc == 0 and len(notes) == 1 and A in notes[0]
    assert before == {q.name: q.read_bytes() for q in logs.iterdir() if q.is_file()}


@pytest.mark.parametrize("line,expected", [
    (f"FAILED {A}", A),
    (f"ERROR {A} - RuntimeError: boom", A),
    ("FAILED tests/test_x.py::test_y[a b - c[0]] - assert [1] == [2]", "tests/test_x.py::test_y[a b - c[0]]"),
    ("FAILED tests/test_x.py::TestX::test_y", "tests/test_x.py::TestX::test_y"),
    ("ERROR tests/test_x.py - ImportError: missing", "tests/test_x.py"),
    ("FAILED tests/test_x.py::test_y[broken", None),
    ("FAILED: could not get the pipeline lock in 25 min", None),
    (f"    FAILED {A}", None),
])
def test_parse_node(line, expected):
    assert chk.parse_node(line) == expected


def test_ansi_and_vendor_health(logs, capsys):
    vendor = "tests/test_publication_monitor.py::test_example"
    for hour in (1, 2):
        p = add(logs, hour, A, vendor)
        p.write_text(p.read_text().replace("FAILED ", "\x1b[31mFAILED\x1b[0m "))
    notes = run(logs, capsys)[1]
    assert len(notes) == 1 and A in notes[0]


def test_explicit_clock_controls_window_and_future_runs(logs, capsys):
    add(logs, 1, A)
    add(logs, 2, A)
    assert run(logs, capsys, now="2026-12-30T01:30:00Z")[:2] == (0, [])
    assert len(run(logs, capsys, now="2026-12-30T02:00:00Z")[1]) == 1
    assert run(logs, capsys, "--lookback-hours", "2")[:2] == (0, [])
    add(logs, 3, A)
    # The third run crosses into a moving window; the same streak is not reannounced.
    assert run(logs, capsys, "--lookback-hours", "2", now="2026-12-30T04:30:00Z")[:2] == (0, [])
    add(logs, 4)
    add(logs, 5, A)
    add(logs, 6, A)
    assert len(run(logs, capsys, "--lookback-hours", "2", now="2026-12-30T06:00:00Z")[1]) == 1


def test_daylight_saving_time():
    assert chk.both(chk.parse_now("2026-07-01T12:00:00Z")) == "2026-07-01T12:00:00Z (2026-07-01 08:00:00 ET)"


@pytest.mark.parametrize("test,owner", [
    ("tests/test_scheduler_collect.py::test_x", "reliability"),
    ("tests/test_mcp_unsourced_price.py::test_x", "engine"),
    ("tests/test_core.py::test_x", "engine"),
    ("tests/test_scout_collector.py::test_x", "data pipeline"),
    ("tests/test_import_manifest.py::test_x", "data pipeline"),
    ("tests/test_other.py::test_x", "engine (triage)"),
])
def test_owner_map(test, owner):
    assert chk.owner_for(test) == owner


def test_usage_and_io_errors(logs, tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        chk.main(["--logs-dir", str(logs), "--now", "2026-12-30T12:00:00"])
    assert e.value.code == 2
    assert chk.main(["--logs-dir", str(tmp_path / "missing"), "--now", NOW]) == 2
    add(logs, 1, A)
    add(logs, 2, A)
    state = tmp_path / "state.json"
    state.write_text("not json")
    assert chk.main(["--logs-dir", str(logs), "--now", NOW, "--state-file", str(state)]) == 2
    assert chk.main(["--logs-dir", str(logs), "--now", NOW, "--notes-file", str(tmp_path / "missing" / "n")]) == 2
    with pytest.raises(SystemExit) as e:
        chk.main(["--logs-dir", str(logs), "--now", NOW, "--notes-file", str(logs / "ALERT-watchdog.txt")])
    assert e.value.code == 2
    capsys.readouterr()


def test_cli_repeated_failure_exits_zero(logs):
    add(logs, 1, A)
    add(logs, 2, A)
    p = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts/check_hardgate_repeat_failures.py"),
         "--logs-dir", str(logs), "--now", NOW],
        capture_output=True, text=True, timeout=30,
    )
    assert p.returncode == 0, p.stderr
    assert A in p.stdout
