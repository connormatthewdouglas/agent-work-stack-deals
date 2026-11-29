"""T40: prefilled 'wrong price' link per result. Public row fields only: never the user's query,
workload, conversation or config. A link (not a write tool) keeps a human in the loop.

In REPO_LINKS=self the link opens https://thelanternworks.com/report-price/ with prefill query
params that page can read (rate_id, series_key, provider, gpu, tier, price_seen, observed_at, reason).
In github mode it is a prefilled GitHub issue form.
"""
from __future__ import annotations

from urllib.parse import urlencode

from . import repo_links as rl

ISSUE = "https://github.com/connormatthewdouglas/agent-work-stack-deals/issues/new"
SITE_FORM = "https://thelanternworks.com/report-price/"
# GitHub issue-form field ids (github mode) plus the on-site form's prefill keys (self mode).
FORM_IDS = ("problem", "vendor", "gpu", "deal_id", "shown_price", "observed_price", "source_url", "page_url", "observed_at", "notes",
            "rate_id", "series_key", "provider", "tier", "price_seen", "reason", "note")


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
    price = _price(r)
    if rl.is_self():
        q = {
            "rate_id": r.get("rate_id") or "",
            "series_key": r.get("series_key") or "",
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
