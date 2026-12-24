"""SDPE-61: Runcrate multi-GPU rows publish price_usd = the whole N-GPU instance total, but Scout's verbatim quote states only the
offer's own per-GPU price. check_gpu_changes (core.gpu_history.change_problems, unchanged here) needs the NEW price_usd as a $ amount in
evidence.quote, so 17 real multi-GPU price changes were rejected on 2026-12-24. The importer now appends the instance total, labelled
importer-derived, after the unchanged verbatim source text. These tests use the real 2026-12-14 Runcrate feed fixture."""
import copy
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))
sys.path.insert(0, str(ROOT / "scripts"))
import import_scout_wider as imp  # noqa: E402
import wider_gpu as w  # noqa: E402
from core import gpu_history as h  # noqa: E402

RAW = json.loads((ROOT / "scout" / "fixtures" / "runcrate_gpu_pricing_20261214.json").read_text())
FETCHED = datetime.fromisoformat(RAW["fetched_at"].replace("Z", "+00:00"))
AMT = re.compile(r"\$\s*([0-9][0-9,]*\.?[0-9]*)")
LATER = "2026-12-24T11:14:44Z"
TRAILING = (12.0, 26.0, 3.7, 7.4, 94.4)


def _amounts(q):
    return {float(x.replace(",", "")) for x in AMT.findall(q or "")}


def _doc():
    return {"vendor": "Runcrate", "deal_id": None, "source_url": "https://www.runcrate.ai/api/gpu-pricing",
            "checked_at": "2026-10-29T23:14:39+00:00", "billing_granularity": None, "records": [], "extras": {}}


def _import(payload):
    now = datetime.fromisoformat(payload["fetched_at"].replace("Z", "+00:00")) + timedelta(minutes=2)
    rows, _ = w.runcrate_rows(payload, "x", now=now)
    out, _, _ = imp.apply({"Runcrate": _doc()}, rows)
    return out["Runcrate"]


def _later_payload(scale_multi):
    """A later read of the same feed: fetched_at moved to LATER, multi-GPU on-demand prices scaled."""
    p = copy.deepcopy(RAW)
    p["fetched_at"] = "2026-12-24T11:14:44.000Z"
    for o in p["offers"]:
        if o["gpu_count"] > 1:
            o["price_per_gpu_hour"] = round(o["price_per_gpu_hour"] * scale_multi, 4)
    return p


def _suffix(n, total):
    return " (%d GPUs = $%s/hr, importer-derived: price_per_gpu_hour x %d)" % (n, total, n)


def _changed_multi(old, new):
    old_by = {h._key_of(r): r for r in old["records"]}
    return [r for r in new["records"] if (r.get("gpu_count") or 1) > 1
            and abs(old_by[h._key_of(r)]["price_usd"] - r["price_usd"]) > 1e-9]


def test_real_multigpu_price_changes_pass_check_gpu_changes():
    old = _import(RAW)
    new = _import(_later_payload(0.9))
    changed = _changed_multi(old, new)
    assert {r["gpu_count"] for r in changed} >= {2, 4, 8}
    assert h.change_problems(h.base_from_docs([old]), [new], "test base") == []
    for r in changed:
        assert r["price_usd"] in _amounts(r["evidence"]["quote"])
        assert r["hourly_usd"] in _amounts(r["evidence"]["quote"])  # T41-01: per-GPU price still a $ amount
        assert r["evidence"]["checked_at"] == LATER


def test_trailing_zero_and_decimal_instance_totals_pass():
    """Totals like 12.0, 26.0, 3.7, 7.4, 94.4 (from the 2026-12-24 failures): changed multi-GPU rows moved to those totals pass."""
    old = _import(RAW)
    new = copy.deepcopy(old)
    multi = [r for r in new["records"] if (r.get("gpu_count") or 1) > 1]
    for r, total in zip(multi, TRAILING):
        n = r["gpu_count"]
        per = total / n
        r["price_usd"] = total
        r["hourly_usd"] = round(per, 4)
        head = r["evidence"]["quote"].split(" (")[0]
        head = re.sub(r"\$[0-9.]+/GPU-hr$", "$%s/GPU-hr" % per, head)
        r["quote"] = r["evidence"]["quote"] = head + _suffix(n, total)
        r["evidence"]["checked_at"] = LATER
        assert total in _amounts(r["evidence"]["quote"])
    assert h.change_problems(h.base_from_docs([old]), [new], "test base") == []


def test_imported_multigpu_quotes_carry_their_instance_total():
    doc = _import(RAW)
    multi = [r for r in doc["records"] if (r.get("gpu_count") or 1) > 1]
    assert multi
    for r in multi:
        assert r["evidence"]["quote"].endswith(_suffix(r["gpu_count"], r["price_usd"]))
        assert r["price_usd"] in _amounts(r["evidence"]["quote"])
        assert r["hourly_usd"] in _amounts(r["evidence"]["quote"])
        assert len(r["evidence"]["quote"]) <= 200


def test_fabricated_multigpu_price_change_still_fails():
    old = _import(RAW)
    new = _import(_later_payload(0.9))
    victim = next(r for r in new["records"] if (r.get("gpu_count") or 1) > 1)
    victim["price_usd"] = round(victim["price_usd"] + 1.23, 4)  # price moved, evidence still quotes the real total
    probs = h.change_problems(h.base_from_docs([old]), [new], "test base")
    assert len(probs) == 1 and "evidence.quote does not contain the new price" in probs[0]


def test_bare_per_gpu_quote_on_changed_multigpu_row_still_fails():
    old = _import(RAW)
    new = _import(_later_payload(0.9))
    changed = _changed_multi(old, new)
    for r in changed:
        r["evidence"]["quote"] = r["quote"] = r["evidence"]["quote"].split(" (")[0]  # pre-fix shape
    probs = h.change_problems(h.base_from_docs([old]), [new], "test base")
    assert len(changed) > 0
    assert len(probs) == len(changed) and all("does not contain the new price" in p for p in probs)


def test_stale_evidence_time_still_fails():
    old = _import(RAW)
    new = _import(_later_payload(0.9))
    for r in new["records"]:
        r["evidence"]["checked_at"] = old["records"][0]["evidence"]["checked_at"]
    probs = h.change_problems(h.base_from_docs([old]), [new], "test base")
    assert probs and all("evidence.checked_at must be newer" in p for p in probs)


def test_single_gpu_runcrate_rows_unchanged_and_t41_compliant():
    doc = _import(RAW)
    ones = [r for r in doc["records"] if (r.get("gpu_count") or 1) == 1]
    assert ones
    for r in ones:
        o = next(x for x in RAW["offers"] if x["price_per_gpu_hour"] == r["hourly_usd"] and x["gpu_count"] == 1
                 and x["region"] == r["region"] and x["vram_gb"] == r["vram_gb"])
        assert r["quote"] == r["evidence"]["quote"] == (
            "Runcrate offers[]: %s 1x, region %s, on_demand, $%s/GPU-hr" % (o["gpu"], o["region"], o["price_per_gpu_hour"]))
        assert r["price_usd"] == r["hourly_usd"] and r["price_usd"] in _amounts(r["evidence"]["quote"])
        assert "importer-derived" not in r["quote"]


def test_multigpu_quote_keeps_verbatim_source_text_in_front():
    doc = _import(RAW)
    for r in doc["records"]:
        if (r.get("gpu_count") or 1) > 1:
            head = r["evidence"]["quote"].split(" (")[0]
            assert head.startswith("Runcrate offers[]: ") and head.endswith("/GPU-hr") and ", on_demand, $" in head
            assert r["evidence_kind"] == "verbatim" and r["quote"] == r["evidence"]["quote"]


def test_import_is_idempotent():
    first = _import(RAW)
    rows, _ = w.runcrate_rows(RAW, "x", now=FETCHED + timedelta(minutes=2))
    again, _, _ = imp.apply({"Runcrate": first}, rows)
    assert again["Runcrate"] == first
