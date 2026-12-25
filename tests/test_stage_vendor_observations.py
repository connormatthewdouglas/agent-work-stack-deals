"""Recovery step 3: durable per-vendor staging, single-vendor quarantine, hydrate after reset.

Dry-run proof from the Dec 24 QA handoff: "The next proof is a real staged collection that
remains recoverable after an intentionally failed private dry run." Real committed vendor files
(Civo, Lambda, Massed Compute) from this checkout are used as the collection inputs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "stage_vendor_observations.py"
PRESERVE = ROOT / "scripts" / "quarantine_gate_failed_observations.py"
sys.path.insert(0, str(ROOT / "scripts"))
import stage_vendor_observations as S  # noqa: E402
VENDORS = ("civo", "lambda", "massed-compute")


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def committed_obs(repo: Path, v: str) -> datetime:
    """Newest observation time in the committed ($PRE) vendor file, read dynamically so the
    simulated refresh stays newer than whatever the live feed currently carries."""
    t, _ = S.observation_time(base_doc(repo, v))
    return t or datetime(2026, 1, 1, tzinfo=timezone.utc)


def rel(repo: Path, v: str, hours: float) -> str:
    """Simulated collection timestamp = committed observation time + `hours`."""
    return iso(committed_obs(repo, v) + timedelta(hours=hours))


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.strip()


def tool(repo: Path, staging: Path, quarantine: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(repo), "--staging", str(staging),
                           "--quarantine", str(quarantine)], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def refreshed(doc: dict, stamp: str) -> dict:
    """What a healthy refresh does to an unchanged price: re-stamp the observation times."""
    doc = json.loads(json.dumps(doc))
    doc["checked_at"] = stamp
    for r in doc["records"]:
        r["checked_at"] = stamp
        if "verified_at" in r:
            r["verified_at"] = stamp
    return doc


def dump(p: Path, doc) -> None:
    p.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def env(tmp_path: Path):
    repo = tmp_path / "work"
    (repo / "data/gpu_pricing").mkdir(parents=True)
    for v in VENDORS:
        shutil.copy2(ROOT / f"data/gpu_pricing/{v}.json", repo / f"data/gpu_pricing/{v}.json")
    shutil.copytree(ROOT / "data/gpu_pricing/snapshots", repo / "data/gpu_pricing/snapshots")
    (repo / "api/v1").mkdir(parents=True)
    shutil.copy2(ROOT / "api/v1/gpu-prices.json", repo / "api/v1/gpu-prices.json")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "relay@test")
    _git(repo, "config", "user.name", "Relay Test")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    return repo, tmp_path / "staging", tmp_path / "quarantine", _git(repo, "rev-parse", "HEAD")


def base_doc(repo: Path, v: str) -> dict:
    return json.loads(_git(repo, "show", f"HEAD:data/gpu_pricing/{v}.json"))


def test_dry_run_proof_one_vendor_fails_healthy_observations_survive_reset_and_rehydrate(env):
    repo, staging, quarantine, pre = env
    base = {v: (repo / f"data/gpu_pricing/{v}.json").read_bytes() for v in VENDORS}

    # gpu-refresh collects: Civo and Lambda healthy, Massed Compute gets a price change whose
    # evidence quote does not contain the new price (the Dec 24 Runcrate failure shape).
    fresh = {}
    fresh_stamp = {v: rel(repo, v, 1) for v in VENDORS}  # committed observation + 1h
    for v in ("civo", "lambda"):
        fresh[v] = refreshed(base_doc(repo, v), fresh_stamp[v])
        dump(repo / f"data/gpu_pricing/{v}.json", fresh[v])
    bad = refreshed(base_doc(repo, "massed-compute"), fresh_stamp["massed-compute"])
    bad["records"][0]["price_usd"] = round(float(bad["records"][0]["price_usd"]) + 0.37, 2)
    dump(repo / "data/gpu_pricing/massed-compute.json", bad)

    cp = tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "gpu-refresh", "--now", rel(repo, "civo", 1.1))
    assert cp.returncode == 3, cp.stdout + cp.stderr
    # failing vendor quarantined with the exact reason and restored to PRE, alone
    qdirs = [d for d in quarantine.iterdir() if "vendor-massed-compute" in d.name]
    assert len(qdirs) == 1
    qm = json.loads((qdirs[0] / "manifest.json").read_text())
    assert qm["publish"] is False and any("evidence.quote does not contain the new price" in r for r in qm["reasons"])
    assert (repo / "data/gpu_pricing/massed-compute.json").read_bytes() == base["massed-compute"]
    for v in ("civo", "lambda"):
        assert json.loads((repo / f"data/gpu_pricing/{v}.json").read_text()) == fresh[v]
        assert json.loads((staging / f"{v}.json").read_text()) == fresh[v]
    assert not (staging / "massed-compute.json").exists()
    ledger = json.loads((staging / "ledger.json").read_text())
    assert ledger["vendors"]["civo"]["observation_time"] == fresh_stamp["civo"] and ledger["vendors"]["civo"]["job"] == "gpu-refresh"
    assert ledger["vendors"]["massed-compute"]["last_attempt_status"] == "quarantined"

    # the whole-feed gate then fails for an unrelated reason: preserve, then reset + clean
    subprocess.run([sys.executable, str(PRESERVE), "--root", str(repo), "--pre", pre, "--dest", str(quarantine),
                    "--job", "gpu-refresh"], check=True, stdout=subprocess.PIPE)
    _git(repo, "reset", "-q", "--hard", pre)
    _git(repo, "clean", "-fdq")
    for v in VENDORS:
        assert (repo / f"data/gpu_pricing/{v}.json").read_bytes() == base[v]

    # next job (scout-import) hydrates before building: healthy fresh observations come back
    cp = tool(repo, staging, quarantine, "hydrate", "--job", "scout-import")
    assert cp.returncode == 0, cp.stderr
    for v in ("civo", "lambda"):
        assert json.loads((repo / f"data/gpu_pricing/{v}.json").read_text()) == fresh[v]
    assert (repo / "data/gpu_pricing/massed-compute.json").read_bytes() == base["massed-compute"]


def test_hydrate_never_overwrites_equal_or_newer_worktree_observation(env):
    repo, staging, quarantine, pre = env
    dump(repo / "data/gpu_pricing/civo.json", refreshed(base_doc(repo, "civo"), rel(repo, "civo", 1)))
    assert tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "gpu-refresh").returncode == 0
    newer = refreshed(base_doc(repo, "civo"), rel(repo, "civo", 3))
    dump(repo / "data/gpu_pricing/civo.json", newer)
    tool(repo, staging, quarantine, "hydrate")
    assert json.loads((repo / "data/gpu_pricing/civo.json").read_text()) == newer
    same = refreshed(base_doc(repo, "civo"), rel(repo, "civo", 1))
    same["extras"] = json.loads(json.dumps(same["extras"]))
    dump(repo / "data/gpu_pricing/civo.json", same)
    tool(repo, staging, quarantine, "hydrate")
    assert json.loads((repo / "data/gpu_pricing/civo.json").read_text()) == same


def test_older_attempt_never_moves_staged_observation_backwards(env):
    repo, staging, quarantine, pre = env
    newest = refreshed(base_doc(repo, "lambda"), rel(repo, "lambda", 3))
    dump(repo / "data/gpu_pricing/lambda.json", newest)
    tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "gpu-refresh")
    dump(repo / "data/gpu_pricing/lambda.json", refreshed(base_doc(repo, "lambda"), rel(repo, "lambda", 1)))
    cp = tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "lium-collect")
    assert "STAGED_KEPT" in cp.stdout
    assert json.loads((staging / "lambda.json").read_text()) == newest


def test_invalid_schema_vendor_is_quarantined_and_untracked_new_vendor_removed(env):
    repo, staging, quarantine, pre = env
    (repo / "data/gpu_pricing/civo.json").write_text("{not json")
    (repo / "data/gpu_pricing/brandnew.json").write_text(json.dumps({"vendor": "Brand New", "records": []}))
    cp = tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "gpu-refresh")
    assert cp.returncode == 3
    assert (repo / "data/gpu_pricing/civo.json").read_bytes() == _git_bytes(repo, "HEAD:data/gpu_pricing/civo.json")
    assert not (repo / "data/gpu_pricing/brandnew.json").exists()
    reasons = sorted(json.loads((d / "manifest.json").read_text())["reasons"][0][:12]
                     for d in quarantine.iterdir() if "-vendor-" in d.name)
    assert reasons == ["invalid JSON", "records miss"]


def _git_bytes(repo: Path, spec: str) -> bytes:
    return subprocess.check_output(["git", "show", spec], cwd=repo)


def test_quarantine_check_is_read_only_and_lists_state(env):
    repo, staging, quarantine, pre = env
    dump(repo / "data/gpu_pricing/civo.json", refreshed(base_doc(repo, "civo"), rel(repo, "civo", 1)))
    tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "gpu-refresh")
    before = _git(repo, "status", "--porcelain")
    cp = tool(repo, staging, quarantine, "quarantine-check")
    assert cp.returncode == 0 and "civo" in json.loads(cp.stdout)["staged"]
    assert _git(repo, "status", "--porcelain") == before


def test_stage_refuses_dirs_inside_worktree(env):
    repo, staging, quarantine, pre = env
    cp = tool(repo, repo / "staging", quarantine, "stage", "--pre", pre)
    assert cp.returncode == 1 and not (repo / "staging").exists()


def test_hydrate_and_stage_reject_bad_marketplace_quote_and_vram_note(env):
    repo, staging, quarantine, _ = env
    for v in ("vast", "runpod", "verda", "everxcloud"):
        shutil.copy(ROOT / "data/gpu_pricing" / f"{v}.json", repo / "data/gpu_pricing" / f"{v}.json")
    _git(repo, "add", "data/gpu_pricing/vast.json", "data/gpu_pricing/runpod.json", "data/gpu_pricing/verda.json", "data/gpu_pricing/everxcloud.json")
    _git(repo, "commit", "-qm", "add vast runpod verda everxcloud")
    pre = _git(repo, "rev-parse", "HEAD")

    # 1. Poison staging with old dph_total marketplace quote on vast.json -> hydrate skips, stage quarantines
    base_v = base_doc(repo, "vast")
    ts_v = rel(repo, "vast", 2)
    before_v = (repo / "data/gpu_pricing/vast.json").read_bytes()
    bad_quote = refreshed(base_v, ts_v)
    mutated_q = False
    for r in bad_quote["records"]:
        if r.get("price_status") == "marketplace":
            r["quote"] = f"Vast offers API: median per-GPU dph_total over {r['offer_count']} offers = ${r['hourly_usd']}"
            r["evidence"]["quote"] = r["quote"]
            mutated_q = True
            break
    assert mutated_q, "expected at least one marketplace record in vast.json"
    raw_q = (json.dumps(bad_quote, indent=2) + "\n").encode("utf-8")
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "vast.json").write_bytes(raw_q)
    cp = tool(repo, staging, quarantine, "hydrate", "--job", "scout-import")
    assert cp.returncode == 0 and "failed validation" in cp.stdout
    assert (repo / "data/gpu_pricing/vast.json").read_bytes() == before_v
    (repo / "data/gpu_pricing/vast.json").write_bytes(raw_q)
    cp2 = tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "scout-import")
    assert cp2.returncode == 3 and (repo / "data/gpu_pricing/vast.json").read_bytes() == before_v

    # 2. Poison staging with non-canonical B200 model-level vram_note on runpod.json -> hydrate skips, stage quarantines
    base_r = base_doc(repo, "runpod")
    ts_r = rel(repo, "runpod", 2)
    before_r = (repo / "data/gpu_pricing/runpod.json").read_bytes()
    bad_note = refreshed(base_r, ts_r)
    mutated_n = False
    for r in bad_note["records"]:
        if r.get("gpu") == "B200" and r.get("vram_gb") == 180:
            r["vram_note"] = "vendor reports 179GB; " + (r.get("vram_note") or "")
            mutated_n = True
            break
    assert mutated_n, "expected at least one B200 180GB record in runpod.json"
    raw_n = (json.dumps(bad_note, indent=2) + "\n").encode("utf-8")
    (staging / "runpod.json").write_bytes(raw_n)
    cp3 = tool(repo, staging, quarantine, "hydrate", "--job", "scout-import")
    assert cp3.returncode == 0 and "failed validation" in cp3.stdout
    assert (repo / "data/gpu_pricing/runpod.json").read_bytes() == before_r
    (repo / "data/gpu_pricing/runpod.json").write_bytes(raw_n)
    cp4 = tool(repo, staging, quarantine, "stage", "--pre", pre, "--job", "scout-import")
    assert cp4.returncode == 3 and (repo / "data/gpu_pricing/runpod.json").read_bytes() == before_r
