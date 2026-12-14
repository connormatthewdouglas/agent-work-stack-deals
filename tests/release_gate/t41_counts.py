"""Shared T41-03 arithmetic. Brief compare output keeps min_gpus_unmet and drops excluded_min_gpus."""

# T41-21 and the price-comparison per-model "lowest" cell share core.deals.payg_eligible
# (168 h stale cut, no lead_key). Do not compute a second copy here.
from core.deals import payg_eligible  # noqa: E402

def ranked_after_min_gpus(n_ranked: int, tool_out: dict) -> int:
    """Subtract compare's min_gpus_unmet count. Ignore excluded_min_gpus; brief mode does not return it."""
    n = (tool_out or {}).get("min_gpus_unmet") or 0
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        n = 0
    return n_ranked - n




def lead_pool(pool: list, degraded) -> list:
    """Shared lead rule (core.data_age.lead_key): a degraded (> 48 h) row is shown and flagged but never ranked first
    while a fresh row exists. The expected cheapest is the cheapest FRESH row of the pool; only when every row is
    degraded (stale fallback) is it the cheapest of all. Dec 14: Lium H100 PCIe 1.85 (68.6 h old) is ranked last."""
    fresh = [r for r in pool if not degraded(r)]
    return fresh or pool


def lead_order_key(x: dict) -> tuple:
    """Result order under the lead rule, then E5 (out-of-stock last), then price ascending."""
    return (bool(x.get("degraded")), x.get("in_stock") is False, x["hourly_usd"])
