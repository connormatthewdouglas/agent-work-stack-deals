"""SDPE-63 offline tests: new live-API SKUs on Verda (1RTXPRO4500.14V) and Lambda (gpu_2x_b200_sxm6, gpu_8x_b300_e).
No network, fake keys. Fixtures are the live GET payloads read on 2026-12-24 (Verda: public 1x instance types; Lambda: instance types).
Run: python3 test_verda_lambda_skus.py"""
import io, json, os, sys, tempfile, urllib.request
D = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, D); sys.path.insert(0, os.path.dirname(D)); os.chdir(D)
import collect_v2 as c, wider_gpu as w
from core.gpu import family_of

VT = json.load(open("fixtures/verda_instance_types_1x_20261224.json"))
LT = json.load(open("fixtures/lambda_instance_types_20261224.json"))
METHODS = []
class R(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
def fake_urlopen(req, timeout=40):
    METHODS.append(req.get_method())
    url = req.full_url
    if "lambda" in url: return R(json.dumps(LT).encode())
    if "instance-types" in url: return R(json.dumps(VT).encode())
    raise AssertionError(url)
urllib.request.urlopen = fake_urlopen
c.get = lambda url, data=None: {"access_token": "x"} if "oauth2" in url else (_ for _ in ()).throw(AssertionError(url))
d = tempfile.mkdtemp()
open(d + "/verda.env", "w").write("VERDA_CLIENT_ID=a\nVERDA_CLIENT_SECRET=b\n")
open(d + "/lambda.env", "w").write("LAMBDA_API_KEY=x\n")

# ---- Verda 1RTXPRO4500.14V ----
assert ("RTX PRO 4500", "RTX PRO 4500", None) in w.VERDA_NEW
assert "RTX PRO 4500" in w.FAMILY_SCOPE and w.OFFICIAL_VRAM["RTX PRO 4500"] == 32
vd = {(x["gpu_model"], x["tier"]): x for x in w.verda(d + "/verda.env")}
on = vd[("RTX PRO 4500", "On-demand instance (1x GPU)")]; sp = vd[("RTX PRO 4500", "Spot instance (1x GPU)")]
live = next(t for t in VT if t["instance_type"] == "1RTXPRO4500.14V")
assert on["price_usd_hr"] == float(live["price_per_hour"]) and sp["price_usd_hr"] == float(live["spot_price"])
assert on["vram_gb"] == 32 and on["source_detail"] == "https://api.datacrunch.io/v1/instance-types (1RTXPRO4500.14V)"
assert on["source_url"] == "https://verda.com/pricing" and on["in_stock"] is None and family_of(on["gpu_model"]) == "rtx-pro-4500"
assert sp["price_basis"] == "instance-types spot_price (1 GPU)"
# six previously mapped 1x types x 2 tiers + the new two
assert len(vd) == 14, sorted(vd)
assert not any("CC" in x["source_detail"] for x in vd.values())

# ---- Lambda new SKUs ----
assert w.LAMBDA_EXTRA_SKUS == ("gpu_2x_b200_sxm6", "gpu_8x_b300_e")
def ids(rows): return {x["source_detail"].rsplit("(", 1)[1].rstrip(")"): x for x in rows}
by = ids(w.lambda_(d + "/lambda.env"))
assert set(w.LAMBDA_EXTRA_SKUS) <= set(by), sorted(by)
b2, b3 = by["gpu_2x_b200_sxm6"], by["gpu_8x_b300_e"]
assert b2["gpu_model"] == "B200" and b2["vram_gb"] == 180 and b2["tier"] == "On-demand instance (2x GPU)"
assert b2["gpu_count"] == 2 and b2["min_gpus"] == 2 and b2["whole_server_only"] is True
assert b2["price_usd_hr"] == round(LT["data"]["gpu_2x_b200_sxm6"]["instance_type"]["price_cents_per_hour"] / 100 / 2, 4)
assert b3["gpu_model"] == "B300" and b3["vram_gb"] == 288 and b3["tier"] == "On-demand instance (8x GPU)"
assert b3["gpu_count"] == 8 and b3["min_gpus"] == 8 and b3["whole_server_only"] is True
assert b3["price_usd_hr"] == round(LT["data"]["gpu_8x_b300_e"]["instance_type"]["price_cents_per_hour"] / 100 / 8, 4)
for x in (b2, b3):
    assert not w.is_live_dupe(x), x["source_detail"]
    assert x["in_stock"] is None and x["price_basis"] == "price_cents_per_hour / GPUs" and family_of(x["gpu_model"]) in ("b200", "b300")
    assert x["verified_at"] == x["checked_at"] == x["collected_at"]
# every previously mapped Lambda row is still a live duplicate (dropped) and keeps its old shape (no gpu_count added)
old = [x for k, x in by.items() if k not in w.LAMBDA_EXTRA_SKUS]
assert len(old) == 6 and all(w.is_live_dupe(x) for x in old) and not any("gpu_count" in x for x in old)
# the other live B200 8x variant (gpu_8x_b200_1800gib_e) is not mapped: nothing guessed
assert "gpu_8x_b200_1800gib_e" not in by
# a changed gpu_description stops the mapping (must-match guard), never a guessed row
saved = LT["data"]["gpu_8x_b300_e"]["instance_type"]["gpu_description"]
LT["data"]["gpu_8x_b300_e"]["instance_type"]["gpu_description"] = "B300 (999 GB)"
assert "gpu_8x_b300_e" not in ids(w.lambda_(d + "/lambda.env"))
LT["data"]["gpu_8x_b300_e"]["instance_type"]["gpu_description"] = saved
assert set(METHODS) == {"GET"}, METHODS  # Lambda and Verda reads are GET only

# ---- collect(): Lambda is read when its key file exists; without it the read is skipped exactly as before ----
src = open("wider_gpu.py").read()
assert "if not DROP_LIVE_DUPES or os.path.isfile(lam_env):" in src
print("test_verda_lambda_skus: OK")
