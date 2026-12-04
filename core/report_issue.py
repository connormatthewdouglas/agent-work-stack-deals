"""T40: prefilled 'wrong price' link per result. Public row fields only: never the user's query,
workload, conversation or config. A link (not a write tool) keeps a human in the loop.

LW_REPORT_FORM_LIVE (off by default) gates the on-site form. Until it is on, the URL is the
same as before: a prefilled GitHub issue form, including in REPO_LINKS=self, because the
live /report-price/ page is still a paused placeholder. When the flag is on and
REPO_LINKS=self, the link opens https://thelanternworks.com/report-price/ with prefill query
params that page can read (rate_id, series_key, provider, gpu, tier, price_seen, observed_at,
reason). GitHub mode always uses the issue form. site_config.json REPORT_FORM_LIVE is the
same switch; LW_REPORT_FORM_LIVE overrides it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlencode

from . import repo_links as rl

ISSUE = "https://github.com/connormatthewdouglas/agent-work-stack-deals/issues/new"
SITE_FORM = "https://thelanternworks.com/report-price/"
# GitHub issue-form field ids, plus the on-site form's prefill keys (used when the form is live).
FORM_IDS = ("problem", "vendor", "gpu", "deal_id", "shown_price", "observed_price", "source_url", "page_url", "observed_at", "notes",
            "rate_id", "series_key", "provider", "tier", "price_seen", "reason", "note")
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_CONFIG = Path(__file__).resolve().parents[1] / "site_config.json"


def form_live() -> bool:
    """True only when the on-site /report-price/ form is the public reporting channel."""
    v = os.environ.get("LW_REPORT_FORM_LIVE")
    if v is not None and str(v).strip() != "":
        return str(v).strip().lower() in _TRUTHY
    try:
        raw = json.loads(_CONFIG.read_text(encoding="utf-8")).get("REPORT_FORM_LIVE", False)
    except (OSError, ValueError):
        return False
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in _TRUTHY



def _row_rate_id(r: dict) -> str:
    """Prefer an explicit rate_id; otherwise compute the stable id (public feed rows omit it)."""
    v = r.get("rate_id")
    if v:
        return str(v)
    from .ids import rate_id
    return rate_id(r)


def _row_series_key(r: dict) -> str:
    """Prefer an explicit series_key; otherwise compute it (public feed and MCP rows omit it)."""
    v = r.get("series_key")
    if v:
        return str(v)
    from .rate_dates import series_key
    return series_key(r)


def _price(r: dict):
    return r.get("hourly_usd", r.get("hourly_equiv_usd", r.get("price_usd")))


def _observed_at(r: dict) -> str:
    for k in ("checked_at", "last_verified", "verified_at", "price_read_at"):
        v = r.get(k)
        if v:
            return str(v)
    return ""


def report_issue_url(r: dict, tool: str = "compare_gpu_prices") -> str:
    vendor = r.get("advertiser") or r.get("vendor") or ""
    price = r.get("hourly_usd", r.get("hourly_equiv_usd", r.get("price_usd")))
    if rl.is_self() and form_live():
        q = {
            "rate_id": _row_rate_id(r),
            "series_key": _row_series_key(r),
            "provider": vendor,
            "gpu": r.get("gpu") or "",
            "tier": r.get("tier") or "",
            "price_seen": "" if price is None else f"{price:g}" if isinstance(price, (int, float)) else str(price),
            "observed_at": _observed_at(r),
            "reason": "wrong_price",
        }
        return f"{SITE_FORM}?{urlencode({k: v for k, v in q.items() if v})}"
    gpu = " ".join(str(x) for x in (r.get("gpu"), f"{r['vram_gb']} GB" if r.get("vram_gb") else "", r.get("tier")) if x)
    q = {"template": "wrong-price.yml", "title": f"[wrong price] {vendor} {r.get('gpu') or ''}".strip(),
         "vendor": vendor, "gpu": gpu, "deal_id": r.get("deal_id") or "",
         "shown_price": "" if price is None else f"{price:g}/hr" if isinstance(price, (int, float)) else str(price),
         "source_url": r.get("source_url") or "", "page_url": f"mcp:{tool}"}
    return f"{ISSUE}?{urlencode({k: v for k, v in q.items() if v})}"
