"""P110 follow-up (Bjorn, Dec 15): an outage fixture built inside the tests, so outage assertions stay exact when the
committed feed happens to have no provider outages (Scout generation 212229Z).

The fixture starts from the captured Dec 15 feed (tests/fixtures/dec15_price_gate/gpu-prices.json, tests only) and records a failed stock read on the probed Hyperstack On-demand rows
(check_failed_http:http_401, a full outage) and on one RunPod Secure Cloud row (no_source:api_null_signal, a partial
outage next to usable rows). The feed's own stock-read and outage code then derives the records, so nothing is
hand-written into provider_outages.

Dec 24: the fixture used to start from the committed feed. After the 13:44Z Scout collection every RunPod Secure
Cloud row reads never_attempted, so the built feed had no partial outage and the fixture checks failed on a feed that
is legitimately without partial outages. The captured Dec 15 feed still has the probed RunPod Secure Cloud rows, so the
historical full + partial outage checks are pinned to it. The live-feed checks still read the committed feed.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEED = ROOT / "api" / "v1" / "gpu-prices.json"
DEC15_FEED = ROOT / "tests" / "fixtures" / "dec15_price_gate" / "gpu-prices.json"


def build_outage_feed() -> dict:
    from core.provider_outage import apply_to_feed
    from core.stock_read_state import apply_to_feed as apply_stock

    feed = copy.deepcopy(json.loads(DEC15_FEED.read_text(encoding="utf-8")))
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


def fixture_gpus() -> list:
    import json
    return sorted({r["gpu"] for r in json.loads(DEC15_FEED.read_text(encoding="utf-8"))["rates"] if r.get("gpu")})
