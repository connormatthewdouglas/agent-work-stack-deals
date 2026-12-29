"""P150: price-change headlines lead with the classification split; the total comes last."""
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import price_change_headline as pch  # noqa: E402

DAILY_PAGES = [
    "index.html",
    "gpu/changes/index.html",
    "gpu/digest/index.html",
    "for-agents/index.html",
    "api/index.html",
    "docs/watch-gpu-prices/index.html",
]


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def parse(text):
    m = re.fullmatch(r"(.+) \((\d+) tracked changes? in total\)", text)
    assert m, text
    split, total = m.group(1), int(m.group(2))
    assert "tracked change" not in split
    assert text.endswith(f"({total} tracked {'change' if total == 1 else 'changes'} in total)"), text
    counts = Counter()
    parts = re.split(r", (?=\d+ )", split)
    assert parts[0].endswith(" unknown or unclassified"), text
    for part in parts:
        n, label = part.split(" ", 1)
        counts[label] += int(n)
    assert sum(counts.values()) == total, text
    return counts, total


def expected(rows):
    """Independent count from the recorded feed fields."""
    out = Counter()
    for r in rows:
        kind = r.get("change")
        if r.get("event_type") == "rekey":
            kind = "rekey"
        fixed = {
            "new": "new offers or listings",
            "removed": "no longer ranked",
            "resize": "resized",
            "rekey": "re-keyed",
        }
        if kind in fixed:
            out[fixed[kind]] += 1
            continue
        old = r["from_hourly_usd"] if "from_hourly_usd" in r else r.get("old_hourly_usd")
        new = r["to_hourly_usd"] if "to_hourly_usd" in r else r.get("new_hourly_usd")
        if kind is None:
            if isinstance(old, (int, float)) and isinstance(new, (int, float)) and old != new:
                kind = "up" if new > old else "down"
        flag = r.get("composition_flag")
        if kind not in ("up", "down"):
            label = "unknown or unclassified"
        elif flag in ("composition", "mixed"):
            label = f"{flag} (not a price move)"
        elif flag not in (None, "price"):
            label = "unknown or unclassified"
        elif r.get("same_node") is False:
            label = "replacements (different node)"
        elif r.get("same_node") is True:
            label = f"same-node price {kind}"
        else:
            label = "unknown or unclassified"
        out[label] += 1
    return out


def rendered(rel):
    s = (ROOT / rel).read_text(encoding="utf-8")
    return [html.unescape(x) for x in re.findall(r'<p class="change-split"><strong>(.*?)</strong></p>', s)]


def assert_matches(text, rows):
    counts, total = parse(text)
    want = expected(rows)
    if not want["unknown or unclassified"]:
        want["unknown or unclassified"] = 0
    for plural, singular in (("new offers or listings", "new offer or listing"),
                             ("replacements (different node)", "replacement (different node)")):
        if want.get(plural) == 1:
            want[singular] = want.pop(plural)
    assert counts == want
    assert total == len(rows)


@pytest.mark.parametrize("rel", DAILY_PAGES)
def test_daily_surfaces_match_published_feed(rel):
    rows = load("api/v1/gpu-price-changes.json")["changes"]
    found = rendered(rel)
    assert len(found) == 1, (rel, found)
    assert_matches(found[0], rows)
    page = html.unescape((ROOT / rel).read_text(encoding="utf-8"))
    if rel == "for-agents/index.html":
        assert pch.FOR_AGENTS_NODE_NOTE in page
        before_deals = page[:page.index('id="deal-feed"')]
        assert "cheapest" not in before_deals.lower()
        assert pch.FOR_AGENTS_NODE_NOTE in before_deals
    else:
        assert pch.NODE_NOTE in page


def test_changes_page_split_follows_title_directly():
    s = (ROOT / "gpu/changes/index.html").read_text(encoding="utf-8")
    assert '<h1>GPU price changes</h1><p class="change-split">' in s


def test_homepage_summary_starts_with_split():
    s = (ROOT / "index.html").read_text(encoding="utf-8")
    sec = re.search(r'<section aria-labelledby="moved">(.*?)</section>', s, re.S).group(1)
    assert re.search(r'</h2>\s*<p class="change-split">', sec)


def test_gpu_pages_match_history():
    from core import gpu_history
    import gpu_pages

    history = load("api/v1/gpu-prices/history.json")
    recent = [c for c in gpu_history.recent_changes(history, days=30) if c.get("event_type") != "rekey"]
    pages = []
    for p in sorted((ROOT / "gpu").glob("**/index.html")):
        rel = str(p.relative_to(ROOT))
        if rel in DAILY_PAGES:
            continue
        if "<h2>Recent price changes</h2>" in p.read_text(encoding="utf-8"):
            pages.append(rel)
    assert "gpu/index.html" in pages
    checked = 0
    for rel in pages:
        s = (ROOT / rel).read_text(encoding="utf-8")
        found = rendered(rel)
        tail = s.split("<h2>Recent price changes</h2>", 1)[1]
        if not found:
            assert tail.lstrip().startswith("<p>No price changes among tracked providers"), rel
            continue
        assert tail.lstrip().startswith('<p class="change-split">'), rel
        if rel == "gpu/index.html":
            rows = recent
        else:
            candidates = {gpu_pages.family_of(c["gpu"]) for c in recent}
            table = tail.split("</table>", 1)[0]
            body_rows = re.findall(
                r"<tr><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>", table)
            assert body_rows, rel
            matches = []
            for fam in candidates:
                subset = [c for c in recent if gpu_pages.family_of(c["gpu"]) == fam]
                first = [
                    [str(c["date"]), str(c["vendor"]), f'{c["gpu"]} ({c["tier"]})']
                    for c in subset[:len(body_rows)]
                ]
                shown = [[html.unescape(v) for v in r[:3]] for r in body_rows]
                if first == shown:
                    matches.append(subset)
            assert matches, rel
            rows = matches[0]
            for alternative in matches[1:]:
                assert pch.headline(alternative) == pch.headline(rows) or expected(alternative) == expected(rows), rel
        assert_matches(found[0], rows)
        checked += 1
    assert checked >= 1


def daily(change, same_node=None, flag=None):
    return {
        "change": change,
        "same_node": same_node,
        "composition_flag": flag,
        "old_hourly_usd": 2.0,
        "new_hourly_usd": 1.0 if change == "down" else 3.0,
    }


def test_synthetic_feed_order_and_counts(tmp_path):
    rows = [
        daily("up", True),
        daily("up", True, "price"),
        daily("down", True),
        daily("new"),
        daily("new"),
        daily("new"),
        daily("down", False),
        daily("down", None),
        daily("up", False, "unknown"),
        daily("up", None, "composition"),
        daily("down", True, "mixed"),
        daily("resize", False),
        daily("rekey", True),
        daily("removed"),
        daily("something-else"),
    ]
    text = pch.headline(rows)
    assert text == (
        f"{3} unknown or unclassified, {3} new offers or listings, {1} replacement (different node), "
        f"{1} same-node price down, {2} same-node price up, {1} composition (not a price move), "
        f"{1} mixed (not a price move), {1} resized, {1} re-keyed, {1} no longer ranked "
        f"({len(rows)} tracked changes in total)"
    )
    assert_matches(text, rows)

    api = tmp_path / "api" / "v1"
    api.mkdir(parents=True)
    doc = {"previous_date": "2026-01-01", "date": "2026-01-02", "changes": rows}
    (api / "gpu-price-changes.json").write_text(json.dumps(doc), encoding="utf-8")
    out = pch.daily_block(tmp_path)
    assert out.startswith(f'<p class="change-split"><strong>{html.escape(text)}</strong></p>')
    assert out.index("unknown or unclassified") < out.index("tracked changes in total") < out.index("2026-01-01")
    assert pch.NODE_NOTE in html.unescape(out)


def test_synthetic_history_and_same_price_replacement():
    rows = [
        {"from_hourly_usd": 1.0, "to_hourly_usd": 2.0, "same_node": True},
        {"from_hourly_usd": 2.0, "to_hourly_usd": 1.0, "same_node": True},
        {"from_hourly_usd": 2.0, "to_hourly_usd": 2.0, "same_node": False, "change": "resize"},
        {"from_hourly_usd": 2.0, "to_hourly_usd": 3.0, "same_node": False},
        {"from_hourly_usd": 2.0, "to_hourly_usd": 3.0},
        {"from_hourly_usd": 2.0, "to_hourly_usd": 2.0, "event_type": "rekey"},
    ]
    assert_matches(pch.headline(rows), rows)
    assert pch.classify({"change": "up", "same_node": False}) == "replacement"
    assert "new node appears at the same price" in pch.NODE_NOTE
    assert "different, untested offer, not a reprice" in pch.NODE_NOTE


def test_zero_unknown_still_leads_and_empty_feed_is_zero():
    rows = [daily("down", True)]
    assert pch.headline(rows) == "0 unknown or unclassified, 1 same-node price down (1 tracked change in total)"
    assert pch.headline([]) == "0 unknown or unclassified (0 tracked changes in total)"


def test_singular_and_plural_labels():
    one_new = daily("new")
    one_replacement = daily("down", False)
    assert pch.headline([one_new, one_replacement]) == (
        "0 unknown or unclassified, 1 new offer or listing, 1 replacement (different node) (2 tracked changes in total)")
    assert pch.headline([one_new, one_new, one_replacement, one_replacement]) == (
        "0 unknown or unclassified, 2 new offers or listings, 2 replacements (different node) (4 tracked changes in total)")
