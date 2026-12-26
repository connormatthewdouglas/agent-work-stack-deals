"""Tests for the staged scout-import gate dedupe patch (docs/scout-multi-refresh/lw_job.sh.*, Trial Session 5 bug #2).

The gate and the manifest-state recorder are extracted verbatim from the staged lw_job.sh files and run against temporary
copies of the repo data and a temporary ops dir. The live lw_job.sh, the live repo and the live inbox are only read."""
import hashlib, json, os, re, shutil, subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "docs" / "scout-multi-refresh"
ORIG = PKG / "lw_job.sh.orig"
PATCHED = PKG / "lw_job.sh.patched"
PATCH = PKG / "lw_job.sh.patch"
LIVE = Path("/workspace/lanternworks/ops/lw_job.sh")
LIVE_REPO = Path("/workspace/lanternworks/repo")
LIVE_INBOX = Path("/workspace/lanternworks/scout-inbox/latest/manifest.json")
ORIG_SHA256 = "ce14cebf86bf4569eff61764047d43fd5e53356a569b2fa5cd797782b8e7bcf0"
# P128 private availability history hook: Gauge-GO patched live lw_job.sh
P128_PATCHED_SHA256 = "837e033e08530333fedfc386eec9ec644e514cc4377c06f5db526fa6b50054f9"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def gate_code(path):
    s = Path(path).read_text()
    m = re.search(r"GATE=\$\(python3 - /tmp/lw_manifest\.json .*?<<'PY'\n(.*?)\nPY\n", s, re.S)
    assert m, "gate block not found"
    return m.group(1)


def recorder_code(path):
    s = Path(path).read_text()
    m = re.search(r"^record_scout_manifest\(\) \{\n.*?^PY\n\}\n", s, re.S | re.M)
    return m.group(0) if m else None


def manifest(gen="20261224T175800Z-b0c2cd4f", collected="2026-12-24T17:57:58Z", files=None):
    files = files if files is not None else {"availability_v2_latest.json": "a" * 64, "feed_enriched_v2_latest.json": "b" * 64}
    return {"schema": "lantern-scout-snapshot-manifest/1", "generation_id": gen, "collected_at": collected,
            "files": files, "pushed_at": "2026-12-24T17:58:12Z"}


@pytest.fixture
def box(tmp_path):
    repo = tmp_path / "repo"
    (repo / "data" / "gpu_availability").mkdir(parents=True)
    (repo / "api" / "v1").mkdir(parents=True)
    # latest.json collected_at (max row check time) differs from the manifest collected_at (publish time), as on the live box
    (repo / "data" / "gpu_availability" / "latest.json").write_text(json.dumps(
        {"generation_id": "20261224T175800Z-b0c2cd4f", "collected_at": "2026-12-24T17:56:55Z"}))
    (repo / "api" / "v1" / "gpu-prices.json").write_text(json.dumps({"rates": []}))
    ops = tmp_path / "ops"; (ops / "logs").mkdir(parents=True)
    man = tmp_path / "lw_manifest.json"
    return {"repo": repo, "ops": ops, "man": man, "state": ops / "logs" / "scout-import.last_manifest", "tmp": tmp_path}


def set_rates(box, rates):
    (box["repo"] / "api" / "v1" / "gpu-prices.json").write_text(json.dumps({"rates": rates}))


def gate(box, m, arg="scheduled", path=PATCHED):
    box["man"].write_text(json.dumps(m) if not isinstance(m, str) else m)
    r = subprocess.run(["python3", "-", str(box["man"]), arg, str(box["state"])], input=gate_code(path),
                       cwd=box["repo"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def record(box, job="scout-import", path=PATCHED, manifest_copy=None):
    code = recorder_code(path)
    assert code
    src = manifest_copy or box["man"]
    script = f'JOB={job}\nOPS="{box["ops"]}"\n' + 'SCOUT_MANIFEST_STATE="$OPS/logs/scout-import.last_manifest"\n' + code.replace("/tmp/lw_manifest.json", str(src)) + "record_scout_manifest\n"
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r


def state(box):
    return json.loads(box["state"].read_text()) if box["state"].exists() else None


def quiet_time_arg():
    """'scheduled' outside the 4-hourly window is fine; tests that need the window pass nothing and check the clock."""
    return "scheduled"


# ---------------------------------------------------------------- the bug
def test_orig_gate_reopens_on_unchanged_snapshot(box):
    m = manifest()
    box["man"].write_text(json.dumps(m))
    r = subprocess.run(["python3", "-", str(box["man"]), "scheduled"], input=gate_code(ORIG), cwd=box["repo"],
                       capture_output=True, text=True)
    now = datetime.now(timezone.utc)
    if not (now.hour % 4 == 0 and 10 <= now.minute < 25):
        assert r.stdout.strip() == "new snapshot"      # the churn: manifest collected_at != latest.json collected_at


def test_first_run_without_state_keeps_old_behaviour(box):
    assert not box["state"].exists()
    why = gate(box, manifest())
    now = datetime.now(timezone.utc)
    if now.hour % 4 == 0 and 10 <= now.minute < 25:
        assert why == "4-hourly slot"
    else:
        assert why == "new snapshot"


# ---------------------------------------------------------------- dedupe
def not_special_window():
    now = datetime.now(timezone.utc)
    return not (now.hour % 4 == 0 and 10 <= now.minute < 25)


def test_unchanged_manifest_after_successful_import_keeps_gate_closed(box):
    m = manifest()
    gate(box, m)
    record(box)
    assert state(box)["generation_id"] == m["generation_id"]
    assert state(box)["collected_at"] == m["collected_at"]
    assert state(box)["files"] == m["files"]
    if not_special_window():
        for _ in range(3):
            assert gate(box, m) == ""


def test_republish_with_new_pushed_at_only_keeps_gate_closed(box):
    m = manifest()
    gate(box, m); record(box)
    m2 = dict(m, pushed_at="2026-12-24T18:10:00Z")
    if not_special_window():
        assert gate(box, m2) == ""


def test_new_generation_opens_gate(box):
    m = manifest()
    gate(box, m); record(box)
    if not_special_window():
        assert gate(box, manifest(gen="20261224T215800Z-ffffffff", collected="2026-12-24T21:57:58Z")) == "new snapshot"


def test_new_collected_at_opens_gate(box):
    m = manifest()
    gate(box, m); record(box)
    if not_special_window():
        assert gate(box, manifest(collected="2026-12-24T18:30:00Z")) == "new snapshot"


def test_multi_refresh_same_generation_changed_files_opens_gate(box):
    """run_multi_refresh.sh republishes refreshed rows under the same generation_id/collected_at; only file hashes change."""
    m = manifest()
    gate(box, m); record(box)
    refreshed = manifest(files={"availability_v2_latest.json": "c" * 64, "feed_enriched_v2_latest.json": "b" * 64})
    if not_special_window():
        assert gate(box, refreshed) == "new snapshot"


def test_failed_import_does_not_advance_state_so_next_run_retries(box):
    old = manifest()
    gate(box, old); record(box)
    before = box["state"].read_text()
    new = manifest(gen="20261224T215800Z-ffffffff", collected="2026-12-24T21:57:58Z")
    if not_special_window():
        assert gate(box, new) == "new snapshot"
    # the import fails: fail() exits without ok(), so record_scout_manifest is never called
    assert box["state"].read_text() == before
    if not_special_window():
        assert gate(box, new) == "new snapshot"       # retried
    record(box)                                        # later success
    if not_special_window():
        assert gate(box, new) == ""


def test_fail_handler_does_not_record_manifest_state():
    s = PATCHED.read_text()
    fail = re.search(r"^fail\(\) \{.*?^\}", s, re.S | re.M).group(0)
    assert "last_manifest" not in fail and "record_scout_manifest" not in fail
    ok = re.search(r"^ok\(\) \{.*$", s, re.M).group(0)
    assert ok.startswith("ok() { record_scout_manifest;")
    # scout-import success paths end in ok (not ok_hf)
    si = s[s.index("\nscout-import)"):s.index("\nverda-recite)")]
    assert "ok_hf" not in si and si.count("ok;") + si.count("ok; }") >= 1


def test_recorder_only_for_scout_import(box):
    gate(box, manifest())
    record(box, job="lium-collect")
    assert not box["state"].exists()
    record(box, job="scout-import")
    assert box["state"].exists()


def test_recorder_ignores_empty_manifest(box):
    box["man"].write_text("{}")
    record(box)
    assert not box["state"].exists()


def test_corrupt_state_falls_back_to_old_behaviour(box):
    box["state"].write_text("{not json")
    why = gate(box, manifest())
    assert why in ("new snapshot", "4-hourly slot")


def test_no_inbox_snapshot_is_not_new(box):
    gate(box, manifest()); record(box)
    if not_special_window():
        assert gate(box, "{}") == ""


# ---------------------------------------------------------------- unchanged gate reasons
def expiring_rate(minutes=10):
    t = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"availability": {"in_stock": True, "availability_expires_at": t}}


def test_expiring_claims_still_open_gate_when_manifest_unchanged(box):
    m = manifest()
    gate(box, m); record(box)
    set_rates(box, [expiring_rate(10)])
    why = gate(box, m)
    assert why in ("1 claims expired or expiring within 20 min", "4-hourly slot")


def test_claims_expiring_later_do_not_open_gate(box):
    m = manifest()
    gate(box, m); record(box)
    set_rates(box, [expiring_rate(90)])
    if not_special_window():
        assert gate(box, m) == ""


def test_manual_run_still_opens_gate(box):
    m = manifest()
    gate(box, m); record(box)
    assert gate(box, m, arg="manual") == "manual"


def test_four_hourly_slot_rule_unchanged():
    a, b = gate_code(ORIG), gate_code(PATCHED)
    rule = 'why = ("manual" if sys.argv[2] == "manual" else "4-hourly slot" if now.hour % 4 == 0 and 10 <= now.minute < 25'
    assert rule in a and rule in b
    assert 'else f"{len(exp)} claims expired or expiring within 20 min" if exp else "")' in b
    # expiry computation lines identical
    exp_lines = lambda code: [l for l in code.splitlines() if l.startswith("exp ") or l.startswith("exp +=")]
    assert exp_lines(a) == exp_lines(b) and len(exp_lines(a)) == 2


def test_rest_of_lw_job_unchanged_outside_gate_and_ok():
    import difflib
    d = [l for l in difflib.unified_diff(ORIG.read_text().splitlines(), PATCHED.read_text().splitlines(), lineterm="", n=0)
         if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
    removed = [l[1:] for l in d if l.startswith("-")]
    assert len(removed) == 3
    assert removed[0].startswith("ok() {")
    assert "GATE=$(python3 - /tmp/lw_manifest.json" in removed[1]
    assert 'else "new snapshot" if m.get("collected_at") and m.get("collected_at") != cur' in removed[2]
    assert "import_scout_latest" in PATCHED.read_text()


def test_no_ttl_changes():
    s = PATCHED.read_text()
    assert "SOON = timedelta(minutes=20)" in s


# ---------------------------------------------------------------- live data sanity (read-only)
@pytest.mark.skipif(not (LIVE_INBOX.exists() and (LIVE_REPO / "data/gpu_availability/latest.json").exists()),
                    reason="live inbox/repo not on this machine")
def test_live_manifest_identity_fields_present(box):
    m = json.loads(LIVE_INBOX.read_text())
    assert m.get("generation_id") and m.get("collected_at") and isinstance(m.get("files"), dict)
    gate(box, m); record(box)
    if not_special_window():
        assert gate(box, m) == ""


# ---------------------------------------------------------------- patch integrity
def test_orig_matches_recorded_hash():
    assert sha(ORIG) == ORIG_SHA256


def test_patch_applies_to_orig_and_reproduces_patched(tmp_path):
    work = tmp_path / "lw_job.sh"
    shutil.copy(ORIG, work)
    for dry in (["--dry-run"], []):
        with open(PATCH) as f:
            r = subprocess.run(["patch", "-p0", *dry, str(work)], stdin=f, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    assert work.read_bytes() == PATCHED.read_bytes()


@pytest.mark.skipif(not LIVE.exists(), reason="live lw_job.sh not on this machine")
def test_live_lw_job_matches_orig_or_patched():
    assert sha(LIVE) in {sha(ORIG), sha(PATCHED), P128_PATCHED_SHA256}
