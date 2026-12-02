#!/usr/bin/env python3
"""Classify every pytest nodeid as hard-gate or vendor-health.

Hard-gate failures in the box job still abort and reset the tree (whole-feed
corruption). Vendor-health failures quarantine the attributed vendor (or alert
only if unattributed) and never freeze other vendors' fresh prices.

CI runs the full suite with LW_JOB_GATE unset, so nothing is dropped silently.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# File prefixes (tests/test_X.py) whose *entire* file is vendor-health.
# These are live recite/probe/stamp/content tests for one vendor or a live page.
VENDOR_HEALTH_FILES = {
    "test_build_clore.py": {"vendors": ["Clore.ai"], "rationale": "Clore snapshot/parser tests tied to that vendor's live capture."},
    "test_civo_probe.py": {"vendors": ["Civo"], "rationale": "Civo probe and live fixture/refresh tests."},
    "test_cloudrift_l40s_alternate_quote.py": {"vendors": ["CloudRift"], "rationale": "CloudRift L40S live quote/recite."},
    "test_cloudrift_rtx5090_alternate_quote.py": {"vendors": ["CloudRift"], "rationale": "CloudRift RTX 5090 live quote/recite."},
    "test_cloudrift_rtx5090_recite_2026_11_28.py": {"vendors": ["CloudRift"], "rationale": "CloudRift 2026-11-28 recite against the official page."},
    "test_e2e_inr_prefix_alternate_quote.py": {"vendors": ["E2E Networks"], "rationale": "E2E INR-prefix live quote/recite."},
    "test_import_clore_snapshot.py": {"vendors": ["Clore.ai"], "rationale": "Clore snapshot import and thin-market holds."},
    "test_lambda_price_effective.py": {"vendors": ["Lambda"], "rationale": "Lambda price_effective_at parse and refresh."},
    "test_sdpe30_providers.py": {"vendors": ["Massed Compute"], "rationale": "Massed official-page stamps and held-provider rules."},
    "test_job_cost_serverless.py": {"vendors": ["Modal", "Koyeb"], "rationale": "Live Modal/Koyeb serverless rows in rates and compare/job-cost results. A vendor-health quarantine holds that vendor out of rates; these assertions must not reset the whole feed."},
    "test_stack_cost_pages_serverless.py": {"vendors": ["Modal", "Koyeb"], "rationale": "Live Modal/Koyeb presence in stack/cost-page serverless helpers. Same quarantine-vs-rates reason as test_job_cost_serverless."},
}

# nodeid substring (tests/file.py::test_name) → vendor-health, with optional vendors.
# Longer / more specific prefixes should be listed; first match wins after file-level rules.
VENDOR_HEALTH_PREFIXES: list[tuple[str, list[str], str]] = [
    # Attribution is by test, not by cause: this test also runs record_problems on every vendor.
    # A schema-invalid record from another vendor still fails generate (hard gate) first.
    ("tests/test_gpu.py::test_records_schema_and_compat_fields",
     ["Modal"], "Includes a live assertion that Modal per-second rows are present in rates; must not hard-gate a Modal quarantine."),
    ("tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced",
     ["Massed Compute", "Oblivus"], "Live cost-page vendor-presence. Scratch sweep (quarantine each vendor, regenerate, re-run test_cost_pages.py): only this test flips, and only for Massed Compute and Oblivus. Structural cost-page tests stay on the hard gate."),
    ("tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode",
     ["Modal"], "Hardcoded/live Modal per-second amount; this assertion froze gpu-refresh for every vendor."),
    ("tests/test_p41_failed_probes.py::test_live_feed_lapsed_no_is_sold_out_and_no_source_is_null",
     [], "Live-feed content window for lapsed-sold H100 rows; must not block scout-import (unattributed: alert only)."),
    ("tests/test_gpu.py::test_new_families_and_modal_per_second",
     ["Modal"], "Asserts Modal per-second rows in the live catalog."),
    ("tests/test_gpu_model_json.py::test_modal_rows_carry_preemption_quote",
     ["Modal"], "Live Modal preemption quote on generated model JSON."),
    ("tests/test_job_cost_serverless.py::test_real_modal_and_koyeb_rows_are_serverless",
     ["Modal", "Koyeb"], "Live Modal/Koyeb serverless classification from the feed."),
    ("tests/test_job_cost_serverless.py::test_koyeb_and_modal_held_out_of_l40s_job_cost_in_every_mode",
     ["Modal", "Koyeb"], "Live Modal/Koyeb hold behavior in job-cost results."),
    ("tests/test_check_gpu_sources.py::test_e2e_official_page_text",
     ["E2E Networks"], "E2E official page USD text."),
    ("tests/test_e5_availability.py::test_verda_oos_demoted_not_dropped",
     ["Verda (formerly DataCrunch)"], "Live Verda out-of-stock demotion."),
    ("tests/test_f1_stack_availability.py::test_optimize_stack_skips_oos_verda",
     ["Verda (formerly DataCrunch)"], "Live Verda OOS in optimize_stack."),
    ("tests/test_f1_stack_availability.py::test_agent_stack_skips_oos_verda",
     ["Verda (formerly DataCrunch)"], "Live Verda OOS in agent_stack."),
    ("tests/test_gpu_availability.py::test_verda_auth_label_and_false_is_out_of_stock",
     ["Verda (formerly DataCrunch)"], "Live Verda auth/OOS label."),
    ("tests/test_gpu_history.py::test_verda_b300_vram_mapped_on_read",
     ["Verda (formerly DataCrunch)"], "Verda B300 vram mapping from live/history source."),
    ("tests/test_gpu_pricing_thin_market.py::test_clore_thin_markets_held_not_ranked",
     ["Clore.ai"], "Clore thin-market hold against live/captured rows."),
    ("tests/test_gpu.py::test_families_threshold_and_runpod",
     ["RunPod"], "Live RunPod family/threshold assertion."),
    ("tests/test_f3_find_available_gpus.py::test_live_feed_does_not_promote_unknown_or_stale",
     [], "Live-feed promotion rule against current gpu-prices.json (unattributed)."),
]

HARD_GATE_RATIONALE = (
    "Whole-feed integrity, schema/contract, fixtures, CI wiring, or generator/catalog "
    "rules that do not assert a particular vendor's live price, stamp, or feed-window content."
)


def _file_of(nodeid: str) -> str:
    path = nodeid.split("::", 1)[0]
    return Path(path).name


def classify(nodeid: str) -> dict:
    """Return {gate, vendors, rationale} for a pytest nodeid."""
    nid = nodeid.strip()
    # Normalize leading ./
    if nid.startswith("./"):
        nid = nid[2:]
    fname = _file_of(nid)
    if fname in VENDOR_HEALTH_FILES:
        meta = VENDOR_HEALTH_FILES[fname]
        return {"gate": "vendor_health", "vendors": list(meta["vendors"]), "rationale": meta["rationale"]}
    for prefix, vendors, rationale in VENDOR_HEALTH_PREFIXES:
        if nid.startswith(prefix) or prefix in nid:
            return {"gate": "vendor_health", "vendors": list(vendors), "rationale": rationale}
    return {"gate": "hard", "vendors": [], "rationale": HARD_GATE_RATIONALE}


def classify_many(nodeids: list[str]) -> list[dict]:
    out = []
    for n in nodeids:
        row = classify(n)
        row["nodeid"] = n
        out.append(row)
    return out


def collect_nodeids(root: Path | None = None) -> list[str]:
    import subprocess
    root = root or ROOT
    env = os.environ.copy()
    env.pop("LW_JOB_GATE", None)
    p = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "tests",
         "--deselect", "tests/test_server.py::test_user_agent_sent"],
        cwd=root, capture_output=True, text=True, env=env,
    )
    ids = []
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if "::" in line and not line.startswith("="):
            # pytest --collect-only -q prints nodeids; skip the summary line
            if line.startswith("tests/"):
                ids.append(line)
    return ids


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["classify", "pytest-hard-env", "summary"],
                    help="classify stdin nodeids, print LW_JOB_GATE hint, or summarize the suite")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    if args.command == "pytest-hard-env":
        print("LW_JOB_GATE=hard")
        return 0
    nodeids = collect_nodeids(Path(args.root))
    rows = classify_many(nodeids)
    hard = [r for r in rows if r["gate"] == "hard"]
    health = [r for r in rows if r["gate"] == "vendor_health"]
    if args.command == "summary":
        print(f"collected={len(rows)} hard_gate={len(hard)} vendor_health={len(health)}")
        tagged = {}
        for r in health:
            key = tuple(r["vendors"]) or ("(unattributed)",)
            tagged.setdefault(key, 0)
            tagged[key] += 1
        for k, n in sorted(tagged.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  health {', '.join(k)}: {n}")
        return 0
    # classify
    for r in rows:
        print(f"{r['gate']}\t{','.join(r['vendors']) or '-'}\t{r['nodeid']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
