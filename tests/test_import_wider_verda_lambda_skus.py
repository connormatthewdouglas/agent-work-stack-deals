"""SDPE-63: the new Verda RTX PRO 4500 and Lambda 2x B200 / 8x B300 wider rows import cleanly (record_problems == []),
keep their instance-type ids in source_detail, and multi-GPU Lambda quotes carry the labelled instance total so a later
price change passes check_gpu_changes' quote rule. Curated Lambda rows are untouched."""
import copy
import io
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scout"))
sys.path.insert(0, str(ROOT / "scripts"))
import import_scout_wider as imp  # noqa: E402
import wider_gpu as w  # noqa: E402
import collect_v2 as c  # noqa: E402
from core.gpu import record_problems  # noqa: E402
from core import gpu_history as h  # noqa: E402

VT = json.loads((ROOT / "scout/fixtures/verda_instance_types_1x_20261224.json").read_text())
LT = json.loads((ROOT / "scout/fixtures/lambda_instance_types_20261224.json").read_text())


class _R(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def _rows(monkeypatch, tmp_path):
    def fake(req, timeout=40):
        assert req.get_method() == "GET"
        return _R(json.dumps(LT if "lambda" in req.full_url else VT).encode())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(c, "get", lambda url, data=None: {"access_token": "x"})
    (tmp_path / "verda.env").write_text("VERDA_CLIENT_ID=a\nVERDA_CLIENT_SECRET=b\n")
    (tmp_path / "lambda.env").write_text("LAMBDA_API_KEY=x\n")
    rows = w.verda(str(tmp_path / "verda.env")) + w.lambda_(str(tmp_path / "lambda.env"))
    return [r for r in rows if not w.is_live_dupe(r)]


def _docs():
    return {v: json.loads((ROOT / "data/gpu_pricing" / f).read_text()) for v, f in imp.FILES.items()
            if (ROOT / "data/gpu_pricing" / f).is_file()}


def _wid(doc, gpu, tier):
    return [x for x in doc["records"] if x.get("batch") == "wider-gpu" and x["gpu"] == gpu and x["tier"] == tier]


def test_new_skus_import_with_no_record_problems(monkeypatch, tmp_path):
    rows = _rows(monkeypatch, tmp_path)
    docs = _docs()
    curated_lambda = [x for x in docs["Lambda"]["records"] if x.get("batch") != "wider-gpu"]
    new_docs, unresolved, _ = imp.apply(copy.deepcopy(docs), rows)
    assert [u for u in unresolved if u["vendor"] in ("Verda", "Lambda")] == []
    assert record_problems(new_docs["Verda"]) == [] and record_problems(new_docs["Lambda"]) == []
    for tier, price in (("On-demand instance (1x GPU)", 1.0), ("Spot instance (1x GPU)", 0.5)):
        (rec,) = _wid(new_docs["Verda"], "RTX PRO 4500", tier)
        assert rec["price_usd"] == price and rec["vram_gb"] == 32
        assert rec["source_detail"].endswith("(1RTXPRO4500.14V)") and f"${price}" in rec["evidence"]["quote"]
    (b2,) = _wid(new_docs["Lambda"], "B200", "On-demand instance (2x GPU)")
    assert b2["gpu_count"] == 2 and b2["min_gpus"] == 2 and b2["price_usd"] == 15.78 and b2["hourly_usd"] == 7.89
    assert b2["server_hourly_usd"] == 15.78 and b2["source_detail"].endswith("(gpu_2x_b200_sxm6)")
    (b3,) = _wid(new_docs["Lambda"], "B300", "On-demand instance (8x GPU)")
    assert b3["gpu_count"] == 8 and b3["min_gpus"] == 8 and b3["price_usd"] == 76.0 and b3["hourly_usd"] == 9.5
    assert b3["server_hourly_usd"] == 76.0 and b3["vram_gb"] == 288 and b3["source_detail"].endswith("(gpu_8x_b300_e)")
    for rec, per_gpu, total in ((b2, "$7.89", "$15.78/hr"), (b3, "$9.5", "$76.0/hr")):
        q = rec["evidence"]["quote"]
        assert q.startswith("price_cents_per_hour / GPUs: ") and per_gpu in q and total in q and "importer-derived" in q
        assert len(q) <= 200
    assert [x for x in new_docs["Lambda"]["records"] if x.get("batch") != "wider-gpu"] == curated_lambda
    assert not any(x.get("batch") == "wider-gpu" and x["tier"] in ("On-demand instance (1x GPU)",) and x["gpu"] in ("GH200", "A10")
                   for x in new_docs["Lambda"]["records"]), "live-feed duplicate Lambda rows stay dropped"


def test_lambda_multigpu_price_change_is_supported_by_its_quote(monkeypatch, tmp_path):
    new_docs, _, _ = imp.apply(copy.deepcopy(_docs()), _rows(monkeypatch, tmp_path))
    lam = new_docs["Lambda"]
    for gpu, tier in (("B200", "On-demand instance (2x GPU)"), ("B300", "On-demand instance (8x GPU)")):
        (rec,) = _wid(lam, gpu, tier)
        base = {h._key_of(rec): {"price_usd": rec["price_usd"] - 1, "checked_at": "2020-01-01T00:00:00+00:00"}}
        assert h.change_problems(base, [lam], "sim") == []


def test_lambda_multigpu_row_without_allocation_is_still_held():
    r = {"vendor": "Lambda", "gpu_model": "B300", "vram_gb": 288, "tier": "On-demand instance (8x GPU)", "price_usd_hr": 9.5,
         "price_basis": "price_cents_per_hour / GPUs", "source_url": "https://lambda.com/pricing",
         "source_detail": "https://cloud.lambda.ai/api/v1/instance-types (gpu_8x_b300_e)", "verified_at": "2026-12-24T12:00:00Z",
         "batch": "wider-gpu"}
    rec, why = imp.normalize_ex(r)
    assert rec is None and why and "allocation missing" in why
