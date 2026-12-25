"""Live GPU price table in the root README (marker-delimited, rewritten on every site build).

scripts/generate_seo_pages.py calls update() after api/v1/gpu-prices.json is written, so the block
between LIVE_GPU_PRICES_START and LIVE_GPU_PRICES_END always reflects the published feed. Each row is
the same headline the model's own rental page names as cheapest among tracked providers
(gpu_pages._pick_cheapest: compare_gpu_prices(gpus=1), spot/marketplace/interruptible included when
they are the lowest rankable rate). Stock status is the feed's own availability.status text; nothing
is inferred. Only the text between the markers changes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- LIVE_GPU_PRICES_START -->"
END = "<!-- LIVE_GPU_PRICES_END -->"
GPUS = (("h100", "H100"), ("h200", "H200"), ("b200", "B200"), ("a100", "A100"), ("rtx-5090", "RTX 5090"))
FEED_URL = "https://thelanternworks.com/api/v1/gpu-prices.json"
ANCHOR = "## What an agent gets in one call"


def _paths():
    for p in (str(ROOT), str(ROOT / "scripts")):
        if p not in sys.path:
            sys.path.insert(0, p)


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def cheapest_rows(prices: dict) -> list[dict]:
    """One dict per GPU: label, provider, gpu, tier, price, stock, checked_at (None when no rankable row)."""
    _paths()
    import gpu_pages
    from core.gpu import families
    from core.money import usd

    fam = families(prices.get("rates") or [])
    out = []
    for slug, label in GPUS:
        rows = (fam.get(slug) or {}).get("rates") or []
        lo = gpu_pages._pick_cheapest(rows) if rows else None
        if lo is None:
            out.append({"label": label, "row": None})
            continue
        av = lo.get("availability") if isinstance(lo.get("availability"), dict) else {}
        status = av.get("status")
        out.append({
            "label": label,
            "row": lo,
            "provider": lo.get("advertiser") or "",
            "gpu": lo.get("gpu") or "",
            "tier": lo.get("tier") or "",
            "price": usd(lo["hourly_equiv_usd"]),
            "stock": status if status else "not stated",
            "checked_at": lo.get("checked_at") or lo.get("verified_at") or "not stated",
        })
    return out


def render_block(prices: dict) -> str:
    feed_at = prices.get("feed_updated_at") or "not stated"
    lines = [
        START,
        "## Live GPU prices",
        "",
        f"Cheapest tracked rate per GPU, from the public feed (feed updated {feed_at}). Same headline each model's "
        "rental page on [thelanternworks.com](https://thelanternworks.com/gpu/?ref=readme) names as cheapest among "
        "tracked providers; spot, marketplace and interruptible rates are included when they are the lowest, and the "
        "offer type is shown. Stock status is the feed's own availability reading for that row: \"unknown\" means no "
        "current stock signal, not sold out. Prices are not real-time; confirm on the vendor's page before you rent.",
        "",
        "| GPU | Cheapest tracked provider | $/hr | Stock status | Checked at |",
        "|---|---|---|---|---|",
    ]
    for item in cheapest_rows(prices):
        if item["row"] is None:
            lines.append(f"| {item['label']} | no rankable tracked rate | n/a | n/a | n/a |")
            continue
        offer = ", ".join(x for x in (item["gpu"], item["tier"]) if x)
        provider = f"{item['provider']} ({offer})" if offer else item["provider"]
        lines.append(
            f"| {item['label']} | {_cell(provider)} | {_cell(item['price'])}/hr | {_cell(item['stock'])} | {_cell(item['checked_at'])} |"
        )
    lines += [
        "",
        f"One line: `curl -s {FEED_URL}` for the JSON feed, or `uvx lantern-works-deals-mcp` for the MCP server.",
        "",
        "**Star to bookmark live GPU prices.**",
        END,
    ]
    return "\n".join(lines)


def apply(readme: str, block: str) -> str:
    """Replace the marker block, or insert it before ANCHOR when the markers are absent."""
    if START in readme and END in readme:
        a = readme.index(START)
        b = readme.index(END, a) + len(END)
        return readme[:a] + block + readme[b:]
    if START in readme or END in readme:
        raise SystemExit("README.md has only one LIVE_GPU_PRICES marker; refusing to guess the block")
    i = readme.find("\n" + ANCHOR)
    if i < 0:
        raise SystemExit(f"README.md has no {ANCHOR!r} heading to place the live GPU price block before")
    return readme[: i + 1] + block + "\n\n" + readme[i + 1:]


def update(root: Path | None = None) -> Path:
    root = Path(root) if root else ROOT
    prices = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    path = root / "README.md"
    old = path.read_text(encoding="utf-8")
    new = apply(old, render_block(prices))
    if new != old:
        path.write_text(new, encoding="utf-8")
    return path
