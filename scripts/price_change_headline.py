"""Price-change headlines: classification split first (unknowns leading), total last.

Each feed row is counted once. New, removed, resized and re-keyed listings keep their own classes.
A price move is a reprice only when the feed records same_node true; same_node false is a replacement,
and null or missing node identity is unknown. Marketplace composition and mixed changes stay separate.
"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

NODE_NOTE = (
    "When the cheapest slot among tracked providers changes because a new node appears at the same price, that is a different, untested offer, "
    "not a reprice; the feed records a different node as same_node false and unknown node identity as null."
)

LABELS = {
    "unknown": "unknown or unclassified",
    "new": "new offers or listings",
    "replacement": "replacements (different node)",
    "down": "same-node price down",
    "up": "same-node price up",
    "composition": "composition (not a price move)",
    "mixed": "mixed (not a price move)",
    "resize": "resized",
    "rekey": "re-keyed",
    "removed": "no longer ranked",
}


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def classify(c: dict) -> str:
    """Classify one row of gpu-price-changes.json or gpu-prices/history.json without inferring node identity."""
    kind = c.get("change")
    if kind is None:
        kind = c.get("direction")
    if c.get("event_type") == "rekey":
        kind = "rekey"
    if kind in ("new", "removed", "resize", "rekey"):
        return kind

    old = c.get("from_hourly_usd") if "from_hourly_usd" in c else c.get("old_hourly_usd")
    new = c.get("to_hourly_usd") if "to_hourly_usd" in c else c.get("new_hourly_usd")
    if kind is None and _num(old) and _num(new):
        kind = "down" if new < old else "up" if new > old else None
    if kind not in ("down", "up"):
        return "unknown"

    flag = c.get("composition_flag")
    if flag in ("composition", "mixed"):
        return flag
    if flag not in (None, "price"):
        return "unknown"
    if c.get("same_node") is False:
        return "replacement"
    if c.get("same_node") is True:
        return kind
    return "unknown"


def count(rows) -> Counter:
    return Counter(classify(c) for c in rows)


SINGULAR_LABELS = {
    "new": "new offer or listing",
    "replacement": "replacement (different node)",
}


def headline(rows) -> str:
    rows = list(rows)
    counts = count(rows)
    parts = [f"{counts['unknown']} {LABELS['unknown']}"]
    parts += [
        f"{counts[k]} {SINGULAR_LABELS.get(k, label) if counts[k] == 1 else label}"
        for k, label in LABELS.items() if k != "unknown" and counts[k]
    ]
    total = "tracked change" if len(rows) == 1 else "tracked changes"
    return ", ".join(parts) + f" ({len(rows)} {total} in total)"


def block(rows, context: str, include_note: bool = True) -> str:
    out = f'<p class="change-split"><strong>{html.escape(headline(rows))}</strong></p>'
    out += f'<p class="meta">{html.escape(context)}</p>'
    if include_note:
        out += f'<p class="meta">{html.escape(NODE_NOTE)}</p>'
    return out


def daily_block(root: Path | None = None) -> str:
    root = Path(root or ROOT)
    return daily_doc_block(json.loads((root / "api" / "v1" / "gpu-price-changes.json").read_text(encoding="utf-8")))


def daily_doc_block(doc: dict) -> str:
    if doc.get("previous_date") and doc.get("date"):
        context = f"Snapshot {doc['previous_date']} to {doc['date']}, among tracked providers."
    else:
        context = "Daily changes among tracked providers."
    return block(doc.get("changes") or [], context)


# /for-agents/ omits the word "cheapest" above its deal feed; keep the same meaning and scope there.
FOR_AGENTS_NODE_NOTE = (
    "When the lowest-priced slot among tracked providers changes because a new node appears at the same price, "
    "that is a different, untested offer, not a reprice; the feed records a different node as same_node false "
    "and unknown node identity as null."
)


def for_agents_block(root: Path | None = None) -> str:
    return daily_block(root).replace(html.escape(NODE_NOTE), html.escape(FOR_AGENTS_NODE_NOTE))
