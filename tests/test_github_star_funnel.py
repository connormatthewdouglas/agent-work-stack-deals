"""GitHub star funnel (2026-12-24): live GPU price table in README.md, and the header
"Star on GitHub" link on generated pages when REPO_LINKS=github (never in self mode)."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import readme_live_prices as rlp  # noqa: E402
import site_ui  # noqa: E402
from core import repo_links as rl  # noqa: E402

START, END = rlp.START, rlp.END
GPUS = ["H100", "H200", "B200", "A100", "RTX 5090"]
REPO = "https://github.com/connormatthewdouglas/agent-work-stack-deals"
BOTS = re.compile(r"\b(Scout|Gauge|Bjorn|Atrium|Pulse|Mart|Trial)\b")
PERSONAL = re.compile(r"Connor|Frosty|Douglas(?!ville)", re.I)


def _block(text: str) -> str:
    assert text.count(START) == 1 and text.count(END) == 1
    a = text.index(START)
    return text[a:text.index(END, a) + len(END)]


def _outside(text: str) -> str:
    a = text.index(START)
    b = text.index(END, a) + len(END)
    return text[:a] + text[b:]


def _rows(block: str) -> dict[str, list[str]]:
    out = {}
    for line in block.splitlines():
        if line.startswith("| ") and not line.startswith("| GPU ") and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            out[cells[0]] = cells
    return out


def _expected():
    prices = json.loads((ROOT / "api/v1/gpu-prices.json").read_text(encoding="utf-8"))
    return prices, {r["label"]: r for r in rlp.cheapest_rows(prices)}


def test_readme_has_marker_block_with_five_live_rows():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = _block(text)
    prices, exp = _expected()
    rows = _rows(block)
    assert list(rows) == GPUS
    from core.money import usd
    for gpu in GPUS:
        e = exp[gpu]
        assert e["row"] is not None, gpu
        cells = rows[gpu]
        assert cells[1].startswith(e["provider"]), (gpu, cells)
        assert cells[2] == f"{usd(e['row']['hourly_equiv_usd'])}/hr", (gpu, cells)
        status = (e["row"].get("availability") or {}).get("status") or "not stated"
        assert cells[3] == status, (gpu, cells)
        assert cells[4] == (e["row"].get("checked_at") or e["row"].get("verified_at")), (gpu, cells)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", cells[4]), cells
    assert prices["feed_updated_at"] in block
    assert "curl -s https://thelanternworks.com/api/v1/gpu-prices.json" in block
    assert "uvx lantern-works-deals-mcp" in block
    assert "Star to bookmark live GPU prices" in block
    # Near the top, after the opening paragraph and badges, before the first content section.
    assert text.index(START) < text.index("## What an agent gets in one call")
    assert text.index("Free MCP server for GPU cloud rental prices") < text.index(START)


def test_readme_rows_match_model_page_headline_prices():
    # The model feeds publish the same headline rule; the "from $X/hr" meta on each rental page uses it.
    _, exp = _expected()
    for slug, label in rlp.GPUS:
        page = ROOT / "gpu" / f"cheapest-{slug}-rental" / "index.html"
        if not page.is_file():
            continue
        m = re.search(r'name="description" content="[^"]*?from (\$[0-9.,]+)/hr', page.read_text(encoding="utf-8"))
        assert m, slug
        assert m.group(1) == exp[label]["price"], (slug, m.group(1), exp[label]["price"])


def test_readme_block_never_claims_stock_the_feed_does_not():
    _, exp = _expected()
    rows = _rows(_block((ROOT / "README.md").read_text(encoding="utf-8")))
    for gpu, cells in rows.items():
        av = exp[gpu]["row"].get("availability") or {}
        if av.get("in_stock") is not True:
            assert "available when checked" not in cells[3] and "in stock" not in cells[3].lower(), (gpu, cells)


def _fixture_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "api" / "v1").mkdir(parents=True)
    shutil.copy2(ROOT / "README.md", root / "README.md")
    shutil.copy2(ROOT / "api/v1/gpu-prices.json", root / "api/v1/gpu-prices.json")
    return root


def test_fixture_feed_change_updates_only_the_marker_block(tmp_path):
    root = _fixture_root(tmp_path)
    before = (root / "README.md").read_text(encoding="utf-8")
    feed_path = root / "api/v1/gpu-prices.json"
    prices = json.loads(feed_path.read_text(encoding="utf-8"))
    _, exp = _expected()
    target = exp["H100"]["row"]
    # Raise nothing: make the current H100 headline unavailable for ranking by removing it, so another row leads.
    prices["rates"] = [r for r in prices["rates"] if r is not target and not (
        r.get("advertiser") == target.get("advertiser") and r.get("gpu") == target.get("gpu")
        and r.get("tier") == target.get("tier") and r.get("hourly_equiv_usd") == target.get("hourly_equiv_usd"))]
    prices["feed_updated_at"] = "2026-12-25T00:00:00Z"
    feed_path.write_text(json.dumps(prices), encoding="utf-8")
    rlp.update(root)
    after = (root / "README.md").read_text(encoding="utf-8")
    assert _outside(after) == _outside(before)
    new_rows = {r["label"]: r for r in rlp.cheapest_rows(prices)}
    rows = _rows(_block(after))
    assert rows["H100"][2] == f"{new_rows['H100']['price']}/hr"
    assert rows["H100"][1].startswith(new_rows["H100"]["provider"])
    assert "2026-12-25T00:00:00Z" in _block(after)
    assert _rows(_block(after))["H100"] != _rows(_block(before))["H100"]
    assert rows["H100"][3] == new_rows["H100"]["stock"]
    # Idempotent.
    rlp.update(root)
    assert (root / "README.md").read_text(encoding="utf-8") == after


def test_missing_markers_are_inserted_without_touching_other_text(tmp_path):
    root = _fixture_root(tmp_path)
    text = (root / "README.md").read_text(encoding="utf-8")
    stripped = _outside(text)
    (root / "README.md").write_text(stripped, encoding="utf-8")
    rlp.update(root)
    rebuilt = (root / "README.md").read_text(encoding="utf-8")
    assert _block(rebuilt) == _block(text)
    a = rebuilt.index(START)
    b = rebuilt.index(END) + len(END)
    head, tail = stripped.split("\n\n" + rlp.ANCHOR, 1)
    assert rebuilt[:a] == head + "\n\n"
    assert rebuilt[b:] == "\n\n" + rlp.ANCHOR + tail


def test_readme_block_has_no_bot_or_personal_names():
    block = _block((ROOT / "README.md").read_text(encoding="utf-8"))
    assert not BOTS.search(block)
    assert not PERSONAL.search(block)


def _brandbar(path: Path) -> str:
    t = path.read_text(encoding="utf-8")
    m = re.search(r'<header class="brandbar">.*?</header>', t, re.S)
    return m.group(0) if m else ""


TARGETS = ["index.html", "compare/index.html", "reports/index.html", "reports/vendors/index.html"]


def _target_pages():
    pages = [ROOT / p for p in TARGETS]
    pages += sorted((ROOT / "compare").glob("*/index.html"))
    pages += sorted((ROOT / "reports").glob("*/index.html"))
    pages += sorted((ROOT / "reports" / "vendors").glob("*/index.html"))
    return [p for p in pages if p.is_file()]


def test_committed_pages_follow_repo_links_mode(monkeypatch):
    # The committed pages were built with site_config.json's mode, not a test's LW_REPO_LINKS override.
    monkeypatch.delenv("LW_REPO_LINKS", raising=False)
    pages = _target_pages()
    assert len(pages) > 20
    for p in pages:
        bar = _brandbar(p)
        assert bar, p
        if rl.is_self():
            assert "gh-star" not in bar and REPO not in p.read_text(encoding="utf-8"), p
        else:
            assert f'href="{REPO}"' in bar and "Star on GitHub" in bar, p


def _copy_pages(tmp_path: Path) -> Path:
    root = tmp_path / "site"
    for p in _target_pages():
        rel = p.relative_to(ROOT)
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, root / rel)
    return root


def test_github_mode_adds_star_link_once_to_header(tmp_path, monkeypatch):
    root = _copy_pages(tmp_path)
    monkeypatch.setenv("LW_REPO_LINKS", "github")
    site_ui.inject_github_star(root)
    for p in root.rglob("index.html"):
        bar = _brandbar(p)
        assert bar.count(f'href="{REPO}"') == 1, p
        assert bar.count("Star on GitHub") == 1, p
    snap = {p: p.read_text(encoding="utf-8") for p in root.rglob("index.html")}
    site_ui.inject_github_star(root)
    assert {p: p.read_text(encoding="utf-8") for p in root.rglob("index.html")} == snap


def test_self_mode_removes_star_link(tmp_path, monkeypatch):
    root = _copy_pages(tmp_path)
    monkeypatch.setenv("LW_REPO_LINKS", "github")
    site_ui.inject_github_star(root)
    monkeypatch.setenv("LW_REPO_LINKS", "self")
    site_ui.inject_github_star(root)
    for p in root.rglob("index.html"):
        assert REPO not in p.read_text(encoding="utf-8"), p
        assert "gh-star" not in p.read_text(encoding="utf-8"), p


def test_star_link_text_has_no_bot_or_personal_names():
    visible = re.sub(r"<[^>]+>", "", site_ui.STAR_LINK)
    assert not BOTS.search(visible) and not PERSONAL.search(visible)
