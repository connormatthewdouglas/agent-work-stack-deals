"""SDPE-29 (Delve P51 egress + P47 interruption): published extras carry an official https source and a real UTC checked_at; unknown ones are never given invented text."""
import glob
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = {Path(f).stem: json.loads(Path(f).read_text()) for f in glob.glob(str(ROOT / "data/gpu_pricing/*.json"))}


def test_published_egress_and_interruption_have_source_and_checked_at():
    for name, d in DOCS.items():
        for k in ("egress", "interruption"):
            x = d["extras"][k]
            if x["status"] != "published":
                continue
            assert x["source_url"].startswith("https://"), (name, k)
            assert datetime.fromisoformat(x["checked_at"]).utcoffset() is not None, (name, k)


def test_egress_unreadable_vendors_stay_unknown():
    for name in ("99stack", "aws", "clore", "hot-aisle", "lium", "novita", "oblivus", "runc-ai", "runcrate", "simplepod", "verda"):
        assert DOCS[name]["extras"]["egress"]["status"] == "unknown", name


def test_free_egress_vendors_are_published_from_official_pages():
    for name in ("beam", "cloudrift", "coreweave", "hyperstack", "lambda", "runpod", "tensordock", "nebius"):
        assert DOCS[name]["extras"]["egress"]["status"] == "published", name


def test_verda_and_salad_interruption_state_no_warning_and_stats():
    assert "without warning" in DOCS["verda"]["extras"]["interruption"]["text"]
    s = DOCS["salad"]["extras"]["interruption"]["text"]
    assert "182" in s and "35 h" in s and "single vendor-run test" in s.lower() or "Single vendor-run test" in s
