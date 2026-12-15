"""P110 follow-up (Bjorn, Dec 15): an outage fixture built inside the tests, so outage assertions stay exact when the
committed feed happens to have no provider outages (Scout generation 212229Z).

The fixture starts from the committed feed and records a failed stock read on the probed Hyperstack On-demand rows
(check_failed_http:http_401, a full outage) and on one RunPod Secure Cloud row (no_source:api_null_signal, a partial
outage next to usable rows). The feed's own stock-read and outage code then derives the records, so nothing is
hand-written into provider_outages.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"


def build_outage_feed() -> dict:
    from core.provider_outage import apply_to_feed
    from core.stock_read_state import apply_to_feed as apply_stock

    feed = copy.deepcopy(json.loads(FEED.read_text(encoding="utf-8")))
    for r in feed.get("rates") or []:
        av = r.get("availability")
        if not isinstance(av, dict) or not av.get("checked_at"):
            continue
        if r.get("advertiser") == "Hyperstack" and r.get("tier") == "On-demand":
            av["availability_reason"], av["availability_reason_detail"] = "check_failed_http", "http_401"
        elif (r.get("advertiser") == "RunPod" and r.get("tier") == "On-demand (Secure Cloud)"
              and r.get("stock_read_outcome") == "attempt_failed"):
            av["availability_reason"], av["availability_reason_detail"] = "no_source", "api_null_signal"
    apply_stock(feed)
    apply_to_feed(feed, history=[])
    return feed


def committed_feed_has_outages() -> bool:
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    return bool(feed.get("provider_outages"))
