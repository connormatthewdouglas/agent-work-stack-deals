"""Lium's on-demand "flex" tier is not serverless on the browser surfaces.

embed/rank.js isServerlessRate is inlined by the homepage, the GPU calculator and embed/badge.js. It must follow the
Lium flex exemption: on a row that names Lium (advertiser / vendor / provider, first non-empty one), a bare "flex"
match is skipped and later signals still count. RunPod, Modal, generic Flex and rows naming no vendor keep the old
rule. These tests run the actual JavaScript shipped in embed/rank.js, embed/badge.js, index.html and the calculator.
"""
import json
import tempfile
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FLEX_CAVEAT = "may move to other GPUs of the same model and count, with a short break"
LIUM_FLEX = f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT})"
LIUM_FLEX_LOWMIN = f"Marketplace flex node (on-demand; provider cannot reclaim it; {FLEX_CAVEAT}; lowest minimum bill)"
LIUM_FLEX_LABELS = [LIUM_FLEX, LIUM_FLEX_LOWMIN, "On-demand (flex)", "Flex", "flex", "FLEX", "Marketplace Flex node"]

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _rate(advertiser, tier, **kw):
    r = {"advertiser": advertiser, "gpu": "B300", "tier": tier, "tier_class": "marketplace",
         "interruptible": False, "billing_unit": "hourly", "billing": "per hour while running",
         "price_basis": "lowest price_per_gpu_hour among available nodes in the public nodes feed",
         "price_per_second_usd": None, "hourly_equiv_usd": 7.0, "min_gpus": 1}
    if advertiser is None:
        r.pop("advertiser")
    r.update(kw)
    return r


def _cases():
    cases = []  # (name, row, expected_serverless)
    for tier in LIUM_FLEX_LABELS:
        for key in ("advertiser", "vendor", "provider"):
            row = _rate(None, tier)
            row[key] = "Lium"
            cases.append((f"lium {key} {tier}", row, False))
    cases.append(("lium lowercase vendor", _rate(" lium ", "flex"), False))
    cases.append(("lium b300 flex realistic", _rate("Lium", LIUM_FLEX, min_gpus=8, gpu_count=1,
                                                    listing_url="https://lium.io/browse-pods/11955807-c4ec-47ba-a73d-218409ff5b76"), False))
    cases.append(("blank advertiser then vendor lium", dict(_rate("", "flex"), vendor="Lium"), False))
    for tier in ("Serverless Flex", "Lium serverless flex", "Serverless", "flex per second", "flex serverless"):
        cases.append((f"lium {tier}", _rate("Lium", tier), True))
    cases.append(("lium flex per-second price", _rate("Lium", LIUM_FLEX, price_per_second_usd=0.001), True))
    cases.append(("lium flex scale-to-zero", _rate("Lium", "flex", billing="scale-to-zero"), True))
    cases.append(("lium flex active worker", _rate("Lium", "flex active worker"), True))
    for adv, tier in (("RunPod", "Flex"), ("RunPod", "Serverless flex"), ("Modal", "Flex"),
                      ("Modal", "Serverless, preemptible (per second)"),
                      ("Koyeb", "Serverless GPU instance (per-second billing)"), ("SomeVendor", "Flex workers"),
                      ("Lium Cloud", "Flex")):
        cases.append((f"{adv} {tier}", _rate(adv, tier), True))
    cases.append(("first named vendor runpod wins", dict(_rate("RunPod", "Flex"), vendor="Lium"), True))
    cases.append(("no vendor flex", _rate(None, LIUM_FLEX), True))
    cases.append(("no vendor bare flex", _rate(None, "flex"), True))
    for label, kw in (("active worker", {"tier": "Active worker"}), ("scale-to-zero", {"billing": "scale-to-zero"}),
                      ("slash sec", {"billing": "$0.001/sec"}), ("per-sec", {"billing": "per-sec"}),
                      ("per-second unit", {"billing_unit": "per-second"}),
                      ("pps", {"price_per_second_usd": 0.002})):
        cases.append((f"runpod {label}", _rate("RunPod", "On-demand", **{k: v for k, v in kw.items() if k != "tier"})
                      if "tier" not in kw else _rate("RunPod", kw["tier"]), True))
    cases.append(("plain on-demand", _rate("RunPod", "On-demand"), False))
    cases.append(("lium secure", _rate("Lium", "Marketplace secure node"), False))
    return cases


NODE = r"""
const fs = require("fs");
const rank = require(process.argv[1]);
const rows = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = {rank: rows.map(r => rank.isServerlessRate(r)), head: rows.map(r => rank.headlineEligible(r))};
function slice(text) {
  const s = text.indexOf("function isSingleGpuRate");
  const h = text.indexOf("function headlineEligible", s);
  if (s < 0 || h < 0) throw new Error("eligibility slice not found");
  const e = text.indexOf("\n}\n", h);
  if (e < 0) throw new Error("headlineEligible end not found");
  return text.slice(s, e + 3);
}
for (const file of process.argv.slice(3)) {
  const src = slice(fs.readFileSync(file, "utf8"));
  const f = new Function(src + "\nreturn {isServerlessRate: isServerlessRate, headlineEligible: headlineEligible};")();
  out[file] = {serverless: rows.map(r => f.isServerlessRate(r)), head: rows.map(r => f.headlineEligible(r))};
}
process.stdout.write(JSON.stringify(out));
"""


def _run():
    cases = _cases()
    rows = [c[1] for c in cases]
    fd, tmp_name = tempfile.mkstemp(suffix=".json")
    import os
    os.close(fd)
    tmp = Path(tmp_name)
    tmp.write_text(json.dumps(rows), encoding="utf-8")
    surfaces = [ROOT / "embed" / "badge.js", ROOT / "index.html",
                ROOT / "tools" / "gpu-cost-calculator" / "index.html"]
    try:
        proc = subprocess.run(["node", "-e", NODE, str(ROOT / "embed" / "rank.js"), str(tmp), *map(str, surfaces)],
                              capture_output=True, text=True)
    finally:
        tmp.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr
    return cases, json.loads(proc.stdout), surfaces


def test_lium_flex_browser_serverless_classification():
    cases, out, surfaces = _run()
    bad = []
    for i, (name, _row, want) in enumerate(cases):
        if out["rank"][i] is not want:
            bad.append(("embed/rank.js", name, want, out["rank"][i]))
        for s in surfaces:
            got = out[str(s)]["serverless"][i]
            if got is not want:
                bad.append((s.relative_to(ROOT).as_posix(), name, want, got))
    assert not bad, bad


def test_browser_surfaces_share_rank_js_classification():
    cases, out, surfaces = _run()
    for s in surfaces:
        assert out[str(s)]["serverless"] == out["rank"], s
        assert out[str(s)]["head"] == out["head"], s
    # headlineEligible excludes serverless rows, so a Lium flex row stays headline-eligible.
    for i, (name, _row, want) in enumerate(cases):
        if name.startswith("lium") and not want and not (_row.get("min_gpus") or 1) > 1:
            assert out["head"][i] is True, name


def test_browser_js_matches_core_rule_when_core_has_lium_exemption():
    """When core/serverless.py carries the Lium exemption, the browser result must equal rate_reason on every case."""
    import sys
    sys.path.insert(0, str(ROOT))
    from core import serverless
    if not hasattr(serverless, "_lium_on_demand"):
        pytest.skip("core Lium flex exemption not on this tree yet")
    cases, out, _ = _run()
    bad = [(name, serverless.rate_reason(row), out["rank"][i]) for i, (name, row, _w) in enumerate(cases)
           if (serverless.rate_reason(row) is not None) is not out["rank"][i]]
    assert not bad, bad
