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
    # Multi-vendor test (Jarvislabs, Civo, Oblivus, E2E Networks, Massed Compute). The static list is
    # only the nodeid-level default; classify_failure() narrows it from the pytest failure text so a
    # Civo assertion (e.g. line 318 source check) never quarantines Massed Compute + Oblivus.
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
    # P127 #3 (Dec 26): advisory / presentation tests that froze the feed from the hard-gate default.
    # Unattributed vendor-health = alert only in vendor_health.py; CI still runs them (LW_JOB_GATE unset).
    ("tests/test_publication_monitor.py",
     [], "Read-only publication monitor tests (advisory-only script). Its unpinned CLI clock test froze scout-import/lium-collect on Dec 26 (unattributed: alert only)."),
    ("tests/test_homepage_lead_key.py::test_homepage_and_rental_price_titles_fit_search_limits",
     [], "Homepage/rental-price <title> length and copy. A 63-char title froze scout-import/lium-collect on Dec 26 (unattributed: alert only). Page regeneration is still hard-gated by test_generated_pages_match."),
    ("tests/test_relaunch_6_pages_scaffold.py::test_freshness_section_follows_build_clock_without_stale_banner",
     [], "Relaunch scaffold freshness wording on fixture builds (presentation). Froze gpu-refresh/lium-collect on Dec 25 (unattributed: alert only)."),
    ("tests/test_relaunch_6_pages_scaffold.py::test_template_pages_use_48h_wording",
     [], "Relaunch scaffold 48 h wording on fixture builds (presentation). Froze gpu-refresh/lium-collect on Dec 25 (unattributed: alert only)."),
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

# --- Failure-text attribution for multi-vendor tests -------------------------------------------
#
# Some vendor-health tests assert on several vendors. Attributing every failure of such a test to
# its static vendor list quarantines healthy vendors (Dec 24 8:18 AM ET: a Civo A100 stale-
# availability fallback failed the Civo source assertion at tests/test_cost_pages.py:318 and
# vendor-health quarantined Massed Compute and Oblivus).
#
# Rule (narrow-only): when failure text is available, keep only vendors that the static list and
# the vendors implicated by the failing assertion have in common. If the implicated vendors are
# known but none is in the static list, the failure is unattributed (alert only). If the failure
# text does not say which vendor failed, the failure is unattributed (alert only). Without failure
# text the static list is kept unchanged. The result is always a
# subset of the static list, and the gate never changes, so no failure becomes less visible than
# an alert and no hard gate is relaxed.

MULTI_VENDOR_TEXT_TESTS: dict[str, tuple[str, ...]] = {
    "tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced": (
        "Jarvislabs", "Civo", "Oblivus", "E2E Networks", "Massed Compute",
    ),
}

_TB_LINE = re.compile(r"^(\S+\.py):(\d+): (?:in \S+|AssertionError|\w*Error)", re.M)
_MISSING_HDR = "Extra items in the left set:"


def _test_source_lines(nodeid: str, root: Path | None = None) -> list[str]:
    path = (root or ROOT) / nodeid.split("::", 1)[0]
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _enclosing_block(lines: list[str], lineno: int, pattern: str) -> tuple[int, int] | None:
    """(start, end) 1-based inclusive range of the nearest block opened by `pattern` containing lineno."""
    rx = re.compile(pattern)
    for i in range(min(lineno, len(lines)) - 1, -1, -1):
        if not rx.search(lines[i]):
            continue
        indent = len(lines[i]) - len(lines[i].lstrip())
        end = i + 1
        j = i + 1
        while j < len(lines):
            t = lines[j]
            if t.strip() and (len(t) - len(t.lstrip())) <= indent:
                break
            if t.strip():
                end = j + 1
            j += 1
        if i + 1 <= lineno <= end:
            return (i + 1, end)
    return None


def _function_range(lines: list[str], name: str) -> tuple[int, int] | None:
    start = None
    for i, t in enumerate(lines):
        if start is None:
            if re.match(rf"^def {re.escape(name)}\(", t):
                start = i
            continue
        if t.strip() and not t[0].isspace() and not t.startswith("@"):
            return (start + 1, i)
    return (start + 1, len(lines)) if start is not None else None


def implicated_vendors_0327(nodeid: str, failure_text: str, root: Path | None = None) -> list[str] | None:
    """Vendors implicated by a failure of test_0327_new_h100_a100_rows_live_and_sourced.

    Returns None when the failure text does not identify a vendor."""
    cands = MULTI_VENDOR_TEXT_TESTS["tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced"]
    fname = nodeid.split("::", 1)[0]
    lineno = None
    for m in _TB_LINE.finditer(failure_text or ""):
        if m.group(1).endswith(fname) or fname.endswith(m.group(1)):
            lineno = int(m.group(2))
            break
    if lineno is None:
        return None
    lines = _test_source_lines(nodeid, root)
    if not lines or lineno > len(lines):
        return None
    fn = nodeid.split("::")[-1].split("[", 1)[0]
    fr = _function_range(lines, fn)
    if not fr or not (fr[0] <= lineno <= fr[1]):
        return None
    src = lines[lineno - 1]

    # 1) The failing statement names exactly one candidate vendor.
    named = [v for v in cands if v in src]
    if len(named) == 1:
        return named

    # 2) Presence check `assert want <= got | held`: pytest lists the missing (vendor, gpu) pairs.
    if "want <= got | held" in src:
        tail = failure_text.split(_MISSING_HDR, 1)
        if len(tail) == 2:
            found = []
            for raw in tail[1].splitlines():
                mm = re.match(r"^E\s+\('([^']+)',\s*'[^']*'\)\s*$", raw)
                if not mm:
                    if raw.startswith("E") and raw[1:].strip() and found:
                        break
                    continue
                if mm.group(1) in cands and mm.group(1) not in found:
                    found.append(mm.group(1))
            return found or None
        return None

    # 3) Inside a vendor-specific block, e.g. `if r["advertiser"] == "Civo":`.
    blk = _enclosing_block(lines, lineno, r"""advertiser["']\]\s*==\s*["']([^"']+)["']""")
    if blk:
        vm = re.search(r"""advertiser["']\]\s*==\s*["']([^"']+)["']""", lines[blk[0] - 1])
        if vm and vm.group(1) in cands:
            return [vm.group(1)]

    # 4) Inside the Oblivus same-capture block (`ob = [... "Oblivus"]` ... `for r in ob:`).
    if _enclosing_block(lines, lineno, r"^\s*for r in ob:") or re.search(r"^\s*assert ob\s*$", src):
        return ["Oblivus"]

    # 5) Page-presence loop `for v in (...): assert v in s ...`: the failing loop variable is not
    #    shown by --tb=short, so the vendor is unknown.
    return None


def classify_failure(nodeid: str, failure_text: str | None = None, root: Path | None = None) -> dict:
    """classify(nodeid), narrowed by pytest failure text for multi-vendor tests.

    Adds "static_vendors" and "attribution" ("nodeid", "failure_text", or "failure_text_unknown").
    """
    meta = classify(nodeid)
    static = list(meta["vendors"])
    meta["static_vendors"] = static
    meta["attribution"] = "nodeid"
    if meta["gate"] != "vendor_health" or not failure_text:
        return meta
    nid = nodeid.strip()
    if nid.startswith("./"):
        nid = nid[2:]
    key = next((k for k in MULTI_VENDOR_TEXT_TESTS if nid.startswith(k) or k in nid), None)
    if key is None:
        return meta
    implicated = implicated_vendors_0327(nid, failure_text, root)
    if implicated is None:
        # The failing assertion is shared by several vendors (e.g. the region/tier loop over
        # Jarvislabs, Civo, Oblivus and E2E Networks) or the traceback is unreadable: alert only
        # rather than guess Massed Compute + Oblivus.
        meta["vendors"] = []
        meta["attribution"] = "failure_text_unknown"
        return meta
    meta["vendors"] = [v for v in static if v in implicated]
    meta["attribution"] = "failure_text"
    meta["implicated_vendors"] = list(implicated)
    return meta


def split_pytest_failures(text: str) -> dict[str, str]:
    """Map test name (as pytest prints it in the FAILURES/ERRORS banner) to its traceback block."""
    out: dict[str, str] = {}
    cur = None
    buf: list[str] = []
    for line in (text or "").splitlines():
        m = re.match(r"^_{3,} (.+?) _{3,}\s*$", line)
        if m:
            if cur is not None:
                out[cur] = "\n".join(buf)
            cur = m.group(1).strip()
            if cur.startswith("ERROR at setup of "):
                cur = cur[len("ERROR at setup of "):]
            elif cur.startswith("ERROR at teardown of "):
                cur = cur[len("ERROR at teardown of "):]
            buf = []
            continue
        if cur is not None and re.match(r"^=+.*=+\s*$", line):
            out[cur] = "\n".join(buf)
            cur = None
            buf = []
            continue
        if cur is not None:
            buf.append(line)
    if cur is not None:
        out[cur] = "\n".join(buf)
    return out


def failure_text_for(nodeid: str, blocks: dict[str, str]) -> str | None:
    """Find the traceback block for a nodeid (banner shows the part after the file, '::' joined)."""
    parts = nodeid.strip().split("::")
    if len(parts) < 2:
        return None
    name = "::".join(parts[1:])
    if name in blocks:
        return blocks[name]
    # Banner names may be truncated with long parameter ids; accept a unique prefix match.
    hits = [v for k, v in blocks.items() if k.startswith(name) or name.startswith(k)]
    return hits[0] if len(hits) == 1 else None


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
