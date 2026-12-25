"""Stack optimizer page (/tools/stack-optimizer/): GPU rates without a deal page, shared monthly hours, billed GPUs.

Regression for two blank-result failures in the page script: it built a deal URL with
``r.deal_id.replace(...)`` (a TypeError when ``deal_id`` is null, which most GPU-only rates are), and the
non-GPU summary read ``H`` outside the function that defined it. The page now receives each eligible GPU
rate with a ready ``deal_url`` (the deal page, or the provider source when there is no deal page), the
billed GPU allocation from ``core.stack._gpu_options`` and the ranking flags the stack engine uses.
"""
import importlib.util
import json
import re
from pathlib import Path

from core import stack

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "tools" / "stack-optimizer" / "index.html"
GPU = json.loads((ROOT / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))


def _gen():
    spec = importlib.util.spec_from_file_location("stack_optimizer_under_test", ROOT / "scripts" / "stack_optimizer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _page_rates(html: str) -> list[dict]:
    m = re.search(r"const D=(\{.*?\});\n", html, re.S)
    assert m, "embedded optimizer data not found"
    return json.loads(m.group(1))["g"]["rates"]


def test_browser_rates_never_lack_a_link_and_match_engine_allocation():
    rows = _gen()._browser_rates(GPU)
    assert rows, "no eligible GPU rates"
    assert any(not row["deal_id"] for row in rows), "feed has no GPU rate without a deal id; regression not exercised"
    for row in rows:
        assert row["deal_url"] and row["deal_url"].startswith("https://"), row
        assert "/deals/null/" not in row["deal_url"]
        if not row["deal_id"]:
            assert row["deal_url"] == row["source_url"], row
        same = [r for r in GPU["rates"] if r.get("advertiser") == row["advertiser"] and r.get("gpu") == row["gpu"]
                and r.get("tier") == row["tier"] and r.get("price_usd") == row["price_usd"]]
        opts = stack._gpu_options({"rates": same}, 1, None, set())
        assert opts and row["billed"] in {o["gpus_billed"] for o in opts} and row["billed"] >= 1


def test_browser_rates_drop_rows_the_engine_never_ranks():
    kept = _gen()._browser_rates(GPU)
    eligible = [r for r in GPU["rates"] if stack._gpu_options({"rates": [r]}, 1, None, set())]
    assert len(kept) == len(eligible) <= len(GPU["rates"])


def test_page_script_uses_precomputed_links_and_shared_hours():
    html = PAGE.read_text(encoding="utf-8")
    assert "r.deal_id.replace(" not in html
    assert "/deals/null/" not in html
    assert 'href=""' not in html
    decl = "const H=D.g.hours_per_month||730;"
    assert html.count(decl) == 1  # declared once, at shared scope
    assert html.index(decl) < html.index("function gpuOpts(")
    assert "c.redeem_url||c.deal_url||c.source_url" in html
    rows = _page_rates(html)
    assert rows
    for row in rows:
        assert row["deal_url"] and row["deal_url"].startswith("https://"), row
        assert isinstance(row["billed"], int) and row["billed"] >= 1
