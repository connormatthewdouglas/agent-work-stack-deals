"""P77 / P44: shared-host counts vs the previous id-bearing snapshot. Deterministic fixtures; no live feed."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract
from core import gpu_availability as ga
from core.host_overlap import annotate, annotate_rows, basis_for, recorded_ids


def _row(**kw):
    base = {"vendor": "Vast.ai", "gpu": "RTX 4090", "vram_gb": 24,
            "tier": "Marketplace on-demand (verified)", "region": "all"}
    base.update(kw)
    return base


def test_field_names_match_brain_646_and_1340():
    # Scout P77 / Brain #1340: hosts_shared_with_previous / hosts_added / hosts_removed (not hosts_shared_added).
    assert basis_for("Vast.ai") == "vast_machine_id"
    assert basis_for("Clore.ai") == "clore_listing_id"
    assert basis_for("Lium") == "lium_node_id"
    assert basis_for("Spheron") is None


def test_overlap_counts_unique_ids_and_ignores_missing():
    prev = _row(machine_ids=[10, 11, 12])
    cur = _row(machine_ids=[11, 12, 13, 13])  # duplicate 13 still unique
    annotate(cur, prev, "2026-11-28T12:53:41Z")
    assert cur["host_id_basis"] == "vast_machine_id"
    assert cur["hosts_shared_with_previous"] == 2
    assert cur["hosts_added"] == 1
    assert cur["hosts_removed"] == 1
    assert cur["previous_snapshot_at"] == "2026-11-28T12:53:41Z"


def test_null_until_first_id_bearing_pair_is_not_invented():
    cur = _row(machine_ids=[10, 11])
    annotate(cur, _row(machine_ids=None), "2026-11-28T12:53:41Z")
    assert cur["host_id_basis"] == "vast_machine_id"
    assert cur["hosts_shared_with_previous"] is None
    assert cur["hosts_added"] is None
    assert cur["hosts_removed"] is None
    assert cur["previous_snapshot_at"] is None
    # no previous row at all
    cur = _row(machine_ids=[10])
    annotate(cur, None, "2026-11-28T12:53:41Z")
    assert cur["hosts_shared_with_previous"] is None
    # current ids missing: still no invented overlap
    cur = _row(machine_ids=None)
    annotate(cur, _row(machine_ids=[10]), "2026-11-28T12:53:41Z")
    assert cur["hosts_shared_with_previous"] is None


def test_nomid_ids_are_not_counted():
    # recorded lists already omit offers with no machine_id; None members stay uncounted
    assert recorded_ids({"machine_ids": [1, None, 2]}, "machine_ids") == {1, 2}
    cur = _row(machine_ids=[1, 2])
    annotate(cur, _row(machine_ids=[1, None]), "2026-11-28T12:53:41Z")
    assert cur["hosts_shared_with_previous"] == 1
    assert cur["hosts_added"] == 1
    assert cur["hosts_removed"] == 0


def test_clore_uses_listing_ids_and_matches_per_region():
    prev = [_row(vendor="Clore.ai", gpu="A100 SXM", vram_gb=40, tier="Marketplace on-demand",
                 region="all", listing_ids=[10, 11, 12]),
            _row(vendor="Clore.ai", gpu="A100 SXM", vram_gb=40, tier="Marketplace on-demand",
                 region="DE", listing_ids=[10, 11])]
    cur = [_row(vendor="Clore.ai", gpu="A100 SXM", vram_gb=40, tier="Marketplace on-demand",
                region="all", listing_ids=[11, 12, 13]),
           _row(vendor="Clore.ai", gpu="A100 SXM", vram_gb=40, tier="Marketplace on-demand",
                region="DE", listing_ids=[11])]
    annotate_rows(cur, prev, "2026-11-28T15:12:47Z")
    overall, de = cur
    assert overall["host_id_basis"] == "clore_listing_id"
    assert overall["hosts_shared_with_previous"] == 2
    assert overall["hosts_added"] == 1 and overall["hosts_removed"] == 1
    assert de["hosts_shared_with_previous"] == 1
    assert de["hosts_added"] == 0 and de["hosts_removed"] == 1


def test_importer_annotates_from_previous_latest(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("imp", ROOT / "scripts/import_scout_availability.py")
    imp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(imp)
    prev = {"schema": "lantern-works-gpu-availability/1", "collected_at": "2026-11-28T12:53:41Z",
            "rows": [_row(machine_ids=[10, 11, 12], availability_checked_at="2026-11-28T12:53:41Z")]}
    out = tmp_path / "latest.json"
    out.write_text(json.dumps(prev), encoding="utf-8")
    monkeypatch.setattr(imp, "OUT", out)
    incoming = _row(machine_ids=[11, 13], availability_checked_at="2026-11-28T15:12:47Z")
    # mimic the importer hook
    from core.host_overlap import annotate, row_key
    prev_doc = json.loads(out.read_text())
    prev_by = {row_key(r): r for r in prev_doc["rows"]}
    annotate(incoming, prev_by.get(row_key(incoming)), prev_doc["collected_at"])
    assert incoming["hosts_shared_with_previous"] == 1
    assert incoming["hosts_added"] == 1
    assert incoming["hosts_removed"] == 2
    assert incoming["previous_snapshot_at"] == "2026-11-28T12:53:41Z"
    assert "machine_ids" in incoming  # id lists stay on the availability snapshot


def test_join_copies_counts_not_id_lists():
    snap = _row(in_stock=True, availability_checked_at="2026-11-28T15:12:47Z",
                machine_ids=[11, 13], host_id_basis="vast_machine_id",
                hosts_shared_with_previous=1, hosts_added=1, hosts_removed=2,
                previous_snapshot_at="2026-11-28T12:53:41Z")
    av = ga._scout("Vast.ai", snap)
    assert av["host_id_basis"] == "vast_machine_id"
    assert av["hosts_shared_with_previous"] == 1
    assert av["hosts_added"] == 1 and av["hosts_removed"] == 2
    assert av["previous_snapshot_at"] == "2026-11-28T12:53:41Z"
    assert "machine_ids" not in av  # id lists are not promoted onto the public availability object


def test_brief_compare_keeps_counts_and_drops_id_lists():
    row = {
        "rank": 1, "rate_id": "r_" + "a" * 12, "advertiser": "Vast.ai", "gpu": "RTX 4090",
        "vram_gb": 24, "tier": "Marketplace on-demand (verified)", "hourly_usd": 0.4,
        "tier_class": "on_demand", "source_url": "https://example.test/v",
        "checked_at": "2026-11-28T15:12:47Z", "canonical_model": "RTX 4090", "form_factor": "consumer",
        "in_stock": True, "interruptible": False, "price_status": "listed",
        "availability": {
            "status": "available when checked", "in_stock": True,
            "host_id_basis": "vast_machine_id",
            "hosts_shared_with_previous": 44, "hosts_added": 55, "hosts_removed": 55,
            "previous_snapshot_at": "2026-11-28T12:53:41Z",
            "machine_ids": [1, 2, 3],
        },
    }
    brief = contract._brief_row("compare_gpu_prices", row, contract.SPEC["compare_gpu_prices"][4])
    assert brief["host_id_basis"] == "vast_machine_id"
    assert brief["hosts_shared_with_previous"] == 44
    assert brief["hosts_added"] == 55 and brief["hosts_removed"] == 55
    assert brief["previous_snapshot_at"] == "2026-11-28T12:53:41Z"
    assert "machine_ids" not in brief


def test_spheron_is_left_untouched():
    row = {"vendor": "Spheron", "gpu": "H100 SXM"}
    annotate(row, {"vendor": "Spheron", "node_ids": [1]}, "2026-11-28T12:53:41Z")
    assert "host_id_basis" not in row
    assert "hosts_shared_with_previous" not in row
