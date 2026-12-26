"""Unit tests for P128 private append-only availability + region history store."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import append_private_availability_history as mod  # noqa: E402


def _make_snapshot(rows: list[dict], *, generation_id: str = "gen-1", collected_at: str = "2026-12-26T15:00:00Z") -> dict:
    return {
        "schema": "lantern-works-gpu-availability/1",
        "source": "Lantern Scout availability collector v3.2",
        "generation_id": generation_id,
        "collected_at": collected_at,
        "imported_rows": len(rows),
        "rows": rows,
    }


def _sample_row(**overrides) -> dict:
    base = {
        "vendor": "Clore.ai",
        "gpu": "H100 NVL",
        "vram_gb": 94,
        "tier": "Marketplace on-demand",
        "region": "all",
        "available_regions": ["US", "DE"],
        "available_regions_normalized": ["us", "de"],
        "available_regions_detail": [
            {
                "region": "US",
                "stock_level": "High",
                "checked_at": "2026-12-26T15:07:41Z",
                "availability_expires_at": "2026-12-26T16:07:41Z",
                "confirmed": True,
                "confirmation": "two_reads",
            }
        ],
        "available_regions_label": "seen in stock at check time",
        "in_stock": True,
        "offer_count": 5,
        "unrented_servers": 3,
        "stock_level": "High",
        "availability_source": "https://api.clore.ai/v1/marketplace",
        "availability_source_type": "public no-auth API",
        "availability_checked_at": "2026-12-26T15:07:41Z",
        "availability_note": "unrented servers",
        "availability_expires_at": "2026-12-26T16:07:41Z",
        "availability_status": "in_stock",
        "availability_reason": "in_stock",
        "availability_reason_detail": None,
        "check_request_id": "clore-20261226T150741Z-aaaa1111",
        "check_attempted_at": "2026-12-26T15:07:41Z",
        "check_attempt_outcome": "ok",
        "collected_at": None,
        "probe_error": None,
        "probe_attempted_at": None,
    }
    base.update(overrides)
    return base


def test_repo_leak_guardrail_blocks_git_repo_paths(tmp_path: Path) -> None:
    fake_repo = tmp_path / "public_repo"
    (fake_repo / ".git").mkdir(parents=True)
    nested_store = fake_repo / "data" / "private_history"

    snap_path = tmp_path / "latest.json"
    snap_path.write_text(json.dumps(_make_snapshot([_sample_row()])), encoding="utf-8")

    with pytest.raises(mod.RepoLeakError):
        mod.append_snapshot(snap_path, nested_store)

    res = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "append_private_availability_history.py"),
            "--input",
            str(snap_path),
            "--store-dir",
            str(nested_store),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "Refusing store_dir inside git repository" in res.stderr
    assert not nested_store.exists()

    safe_store = tmp_path / "safe_store"
    with pytest.raises(mod.RepoLeakError):
        mod.append_snapshot(snap_path, safe_store, backup_dir=fake_repo / "backup")


def test_repo_leak_guardrail_blocks_actual_repo_root() -> None:
    with pytest.raises(mod.RepoLeakError):
        mod.assert_outside_git_repo(ROOT / "private-history", label="store_dir")


def test_append_preserves_timestamps_provenance_and_regions(tmp_path: Path) -> None:
    row_ok = _sample_row()
    row_failed = _sample_row(
        vendor="Hyperstack",
        gpu="A100 NVLink",
        vram_gb=80,
        tier="On-demand",
        region=None,
        available_regions=None,
        available_regions_detail=None,
        in_stock=None,
        availability_status="unknown",
        availability_reason="check_failed_http",
        availability_reason_detail="http_401",
        availability_checked_at=None,
        availability_expires_at=None,
        check_attempted_at="2026-12-26T15:07:42Z",
        check_attempt_outcome="failed",
        check_request_id="hyperstack-20261226T150742Z-f4004fde",
        collected_at=None,
    )
    snap_path = tmp_path / "latest.json"
    snap_path.write_text(json.dumps(_make_snapshot([row_ok, row_failed])), encoding="utf-8")

    store_dir = tmp_path / "private_store"
    manifest = mod.append_snapshot(snap_path, store_dir)

    assert manifest["total_observations"] == 2
    assert manifest["total_stockout_events"] == 0
    assert manifest["observation_dates"] == ["2026-12-26"]

    obs_file = store_dir / "observations" / "2026-12-26.jsonl"
    lines = [json.loads(line) for line in obs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2

    by_vendor = {rec["vendor"]: rec for rec in lines}
    clore = by_vendor["Clore.ai"]
    assert clore["region"] == "all"
    assert clore["available_regions"] == ["US", "DE"]
    assert clore["available_regions_detail"][0]["region"] == "US"
    assert clore["check_attempted_at"] == "2026-12-26T15:07:41Z"
    assert clore["availability_checked_at"] == "2026-12-26T15:07:41Z"
    assert clore["availability_expires_at"] == "2026-12-26T16:07:41Z"
    assert clore["collected_at"] is None
    assert clore["source"] == "https://api.clore.ai/v1/marketplace"
    assert clore["source_provenance"]["availability_source_type"] == "public no-auth API"

    hyper = by_vendor["Hyperstack"]
    assert hyper["availability_status"] == "unknown"
    assert hyper["availability_checked_at"] is None
    assert hyper["availability_expires_at"] is None
    assert hyper["collected_at"] is None
    assert hyper["check_attempt_outcome"] == "failed"
    assert hyper["check_attempted_at"] == "2026-12-26T15:07:42Z"


def test_idempotent_dedup_writes_zero_duplicates(tmp_path: Path) -> None:
    snap_path = tmp_path / "latest.json"
    snap_path.write_text(json.dumps(_make_snapshot([_sample_row()])), encoding="utf-8")
    store_dir = tmp_path / "private_store"

    m1 = mod.append_snapshot(snap_path, store_dir)
    assert m1["last_run_summary"]["observations_added"] == 1
    assert m1["last_run_summary"]["observations_skipped_duplicate"] == 0

    m2 = mod.append_snapshot(snap_path, store_dir)
    assert m2["last_run_summary"]["observations_added"] == 0
    assert m2["last_run_summary"]["observations_skipped_duplicate"] == 1
    assert m2["last_run_summary"]["stockout_events_added"] == 0
    assert m2["total_observations"] == 1

    obs_file = store_dir / "observations" / "2026-12-26.jsonl"
    assert len(obs_file.read_text(encoding="utf-8").splitlines()) == 1


def test_stockout_and_recovery_transitions_and_unknown_honesty(tmp_path: Path) -> None:
    store_dir = tmp_path / "private_store"
    snap_path = tmp_path / "snap.json"

    r1_clore = _sample_row(
        availability_status="in_stock",
        in_stock=True,
        check_attempted_at="2026-12-26T10:00:00Z",
        check_request_id="req-1",
    )
    r1_unknown = _sample_row(
        vendor="Hyperstack",
        gpu="A100",
        availability_status="unknown",
        in_stock=None,
        check_attempted_at="2026-12-26T10:00:00Z",
        check_request_id="req-u1",
    )
    snap_path.write_text(json.dumps(_make_snapshot([r1_clore, r1_unknown])), encoding="utf-8")
    m1 = mod.append_snapshot(snap_path, store_dir)
    assert m1["total_stockout_events"] == 0

    r2_clore = _sample_row(
        availability_status="out_of_stock",
        availability_reason="out_of_stock",
        in_stock=False,
        available_regions=None,
        check_attempted_at="2026-12-26T11:00:00Z",
        check_request_id="req-2",
    )
    r2_unknown = _sample_row(
        vendor="Hyperstack",
        gpu="A100",
        availability_status="unknown",
        in_stock=None,
        check_attempted_at="2026-12-26T11:00:00Z",
        check_request_id="req-u2",
    )
    snap_path.write_text(json.dumps(_make_snapshot([r2_clore, r2_unknown])), encoding="utf-8")
    m2 = mod.append_snapshot(snap_path, store_dir)
    assert m2["last_run_summary"]["stockout_events_added"] == 1
    assert m2["total_stockout_events"] == 1

    m2_dup = mod.append_snapshot(snap_path, store_dir)
    assert m2_dup["last_run_summary"]["stockout_events_added"] == 0
    assert m2_dup["total_stockout_events"] == 1

    r3_clore = _sample_row(
        availability_status="in_stock",
        availability_reason="in_stock",
        in_stock=True,
        available_regions=["US"],
        check_attempted_at="2026-12-26T11:30:00Z",
        check_request_id="req-3",
    )
    snap_path.write_text(json.dumps(_make_snapshot([r3_clore])), encoding="utf-8")
    m3 = mod.append_snapshot(snap_path, store_dir)
    assert m3["last_run_summary"]["stockout_events_added"] == 1
    assert m3["total_stockout_events"] == 2

    ev_file = store_dir / "stockout_events" / "2026-12-26.jsonl"
    events = [json.loads(line) for line in ev_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(events) == 2

    assert events[0]["event_type"] == "stockout"
    assert events[0]["prev_status"] == "in_stock"
    assert events[0]["new_status"] == "out_of_stock"
    assert events[0]["prev_check_attempted_at"] == "2026-12-26T10:00:00Z"
    assert events[0]["check_attempted_at"] == "2026-12-26T11:00:00Z"
    assert events[0]["duration_seconds"] == 3600.0
    assert events[0]["check_request_id"] == "req-2"

    assert events[1]["event_type"] == "recovery"
    assert events[1]["prev_status"] == "out_of_stock"
    assert events[1]["new_status"] == "in_stock"
    assert events[1]["prev_check_attempted_at"] == "2026-12-26T11:00:00Z"
    assert events[1]["check_attempted_at"] == "2026-12-26T11:30:00Z"
    assert events[1]["duration_seconds"] == 1800.0
    assert events[1]["check_request_id"] == "req-3"
    assert events[1]["available_regions"] == ["US"]


def test_private_backup_sync_mirrors_store_atomically(tmp_path: Path) -> None:
    snap_path = tmp_path / "latest.json"
    snap_path.write_text(json.dumps(_make_snapshot([_sample_row()])), encoding="utf-8")

    store_dir = tmp_path / "primary_store"
    backup_dir = tmp_path / "backup_store"

    manifest = mod.append_snapshot(snap_path, store_dir, backup_dir=backup_dir)
    assert manifest["backup_sync"]["enabled"] is True
    assert manifest["backup_sync"]["status"] == "ok"
    assert manifest["backup_sync"]["synced_files"] >= 3

    for rel in (
        Path("observations/2026-12-26.jsonl"),
        Path("state/latest_by_key.json"),
        Path("manifest.json"),
    ):
        assert (backup_dir / rel).is_file()
        assert (backup_dir / rel).read_bytes() == (store_dir / rel).read_bytes()
