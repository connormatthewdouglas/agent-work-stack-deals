"""/api/: public JSON feeds and hosted MCP documentation."""
from __future__ import annotations

import html
import json
from datetime import date, timedelta
from pathlib import Path
import sys as _rl_sys
_rl_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402
from core.money import usd, usd_pair  # noqa: E402

PATH = "api"
ROOT = Path(__file__).resolve().parents[1]

def previous_snapshot_date(dates: list[str], day: str) -> str | None:
    """Last published snapshot date strictly before `day` (not always the previous calendar day)."""
    earlier = [d for d in dates if d < day]
    return earlier[-1] if earlier else None


def snapshot_dirs(root: Path) -> list[Path]:
    """Committed source snapshots first: public copies under data/snapshots/ may lag mid-generate."""
    return [root / "data" / "gpu_pricing" / "snapshots", root / "data" / "snapshots"]


def list_snapshot_dates(root: Path) -> tuple[list[str], Path | None]:
    for d in snapshot_dirs(root):
        if not d.is_dir():
            continue
        dates = []
        for path in sorted(d.glob("????-??-??.json")):
            try:
                date.fromisoformat(path.stem)
            except ValueError:
                continue
            if path.is_file():
                dates.append(path.stem)
        if dates:
            return dates, d
    return [], None


def snapshot_retention(root: Path | None = None) -> dict | None:
    """Retention facts from the snapshot files in this tree (no pruning claim beyond what is on file)."""
    dates, _ = list_snapshot_dates(Path(root or ROOT))
    if not dates:
        return None
    first, last = dates[0], dates[-1]
    missing: list[str] = []
    try:
        start, end = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError:
        start = end = None
    if start and end:
        day = start
        have = set(dates)
        while day <= end:
            iso = day.isoformat()
            if iso not in have:
                missing.append(iso)
            day += timedelta(days=1)
    return {
        "first": first,
        "last": last,
        "count": len(dates),
        "missing": missing,
    }


def worked_change_example(root: Path | None = None) -> dict | None:
    """Newest history.json up/down move whose old and new snapshot rows are on file.

    Values are read from the snapshot files in this tree at build time (the committed
    source under data/gpu_pricing/snapshots/, or the public copies after generate).
    The move is recomputed from those snapshot rows, not copied blindly from change_pct.
    """
    root = Path(root or ROOT)
    hist_path = root / "api" / "v1" / "gpu-prices" / "history.json"
    dates, snap_dir = list_snapshot_dates(root)
    if not hist_path.is_file() or not dates or snap_dir is None:
        return None
    try:
        hist = json.loads(hist_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    def _example(c, prev, old, new):
        old_p, new_p = c["from_hourly_usd"], c["to_hourly_usd"]
        abs_usd = round(float(new_p) - float(old_p), 4)
        pct = round((float(new_p) - float(old_p)) / float(old_p) * 100, 1)
        return {
            "date": c["date"],
            "previous_date": prev,
            "key": c["key"],
            "rate_id": c.get("rate_id"),
            "event_id": c.get("event_id"),
            "vendor": c.get("vendor") or "",
            "gpu": c.get("gpu") or "",
            "tier": c.get("tier") or "",
            "from_hourly_usd": old_p,
            "to_hourly_usd": new_p,
            "abs_usd": abs_usd,
            "change_pct": pct,
            "published_change_pct": c.get("change_pct"),
            "old_verified_at": old.get("verified_at"),
            "new_verified_at": new.get("verified_at"),
        }

    # Newest snapshot date that has a usable up/down move, then the largest |percent|
    # on that day (deterministic; clearer than an arbitrary first row).
    cache: dict[str, dict] = {}
    found_day = None
    best = None
    for c in hist.get("changes") or []:
        old_p, new_p = c.get("from_hourly_usd"), c.get("to_hourly_usd")
        day, key = c.get("date"), c.get("key")
        if old_p is None or new_p is None or not day or not key or not old_p:
            continue
        if found_day is not None and day < found_day:
            break
        prev = previous_snapshot_date(dates, day)
        if not prev:
            continue
        for needed in (prev, day):
            if needed not in cache:
                path = snap_dir / f"{needed}.json"
                try:
                    cache[needed] = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    cache[needed] = {}
        old = next((r for r in (cache.get(prev) or {}).get("rows") or [] if r.get("key") == key), None)
        new = next((r for r in (cache.get(day) or {}).get("rows") or [] if r.get("key") == key), None)
        if not old or not new:
            continue
        if old.get("hourly_usd") != old_p or new.get("hourly_usd") != new_p:
            continue
        cand = _example(c, prev, old, new)
        found_day = day
        if best is None or abs(cand["change_pct"]) > abs(best["change_pct"]):
            best = cand
    return best


def daily_change_for(root: Path, key: str, day: str) -> dict | None:
    """Latest-day feed row for this key, only when that file's date matches `day`."""
    path = root / "api" / "v1" / "gpu-price-changes.json"
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if doc.get("date") != day:
        return None
    return next((c for c in doc.get("changes") or [] if c.get("key") == key), None)



def snapshot_row_for(root: Path, day: str, key: str) -> dict | None:
    """One ranked row from the source (or public) snapshot for `day`, or None."""
    _dates, snap_dir = list_snapshot_dates(root)
    if not snap_dir or not day or not key:
        return None
    path = snap_dir / f"{day}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return next((r for r in doc.get("rows") or [] if r.get("key") == key), None)


def both_kind_reason(daily: dict, old_row: dict | None, new_row: dict | None) -> str | None:
    """Why a latest-day row is change_kind=both, from the feed and the two snapshot rows.

    Returns a short HTML phrase (field names in <code>), or None when the reason cannot be verified.
    """
    if not daily or str(daily.get("change_kind") or "") != "both":
        return None
    chg = str(daily.get("change") or "")
    direction = "price drop" if chg == "down" else ("price rise" if chg == "up" else "price move")
    appeared = []
    changed = []
    for field in ("min_rentable_gpu_count", "min_gpus", "gpu_count"):
        old_v = None if not old_row or old_row.get(field) is None else old_row[field]
        new_v = None if not new_row or new_row.get(field) is None else new_row[field]
        if old_v is None and new_v is not None:
            appeared.append((field, new_v))
        elif old_v is not None and new_v is not None and old_v != new_v:
            changed.append((field, old_v, new_v))
    if appeared:
        field, new_v = appeared[0]
        return (
            f"<code>{html.escape(str(field))}</code> appeared alongside the {html.escape(direction)}, "
            f"verified against the previous and current snapshot rows and the daily-feed row "
            f"(now <code>{html.escape(str(new_v))}</code>; the field was absent from the previous snapshot)"
        )
    if changed:
        field, old_v, new_v = changed[0]
        return (
            f"<code>{html.escape(str(field))}</code> moved from <code>{html.escape(str(old_v))}</code> "
            f"to <code>{html.escape(str(new_v))}</code> alongside the {html.escape(direction)}, "
            f"verified against the previous and current snapshot rows and the daily-feed row"
        )
    return None


def change_history_html(base: str, root: Path | None = None) -> str:
    """Docs section: how to pull both sides of a change and recompute the move."""
    root = Path(root or ROOT)
    ex = worked_change_example(root)
    ret = snapshot_retention(root)
    e = html.escape

    example = ""
    if ex:
        old_s, new_s = usd_pair(ex["from_hourly_usd"], ex["to_hourly_usd"])
        abs_s = usd(abs(ex["abs_usd"]))
        sign = "down" if ex["abs_usd"] < 0 else "up"
        match = (
            " This matches the published <code>change_pct</code>."
            if ex["change_pct"] == ex["published_change_pct"]
            else f" The published <code>change_pct</code> on the change row is {e(str(ex['published_change_pct']))}."
        )
        daily = daily_change_for(root, ex["key"], ex["date"])
        daily_note = ""
        if daily and daily.get("change_kind"):
            kind = e(str(daily.get("change_kind")))
            chg = e(str(daily.get("change") or ""))
            daily_note = (
                f" On the latest-day changes feed this same move is <code>change={chg}</code> with "
                f"<code>change_kind={kind}</code>"
            )
            old_key = daily.get("previous_key") or ex["key"]
            old_row = snapshot_row_for(root, ex["previous_date"], old_key)
            new_row = snapshot_row_for(root, ex["date"], ex["key"])
            reason = both_kind_reason(daily, old_row, new_row)
            if reason:
                daily_note += f" because {reason}"
            if daily.get("previous_key"):
                daily_note += (
                    f"; the previous series key is <code>{e(str(daily['previous_key']))}</code>"
                )
            daily_note += (
                f". The hourly prices and the recompute are the same. <code>history.json</code> does not carry "
                f"<code>change_kind</code>."
            )
        example = f"""  <p>Worked example (values read from the published files in this build). On {e(ex['date'])}, {e(ex['vendor'])} {e(ex['gpu'])} ({e(ex['tier'])}) moved from {e(old_s)}/GPU-hr to {e(new_s)}/GPU-hr. The change row is <code>event_id</code> <code>{e(ex['event_id'] or '')}</code> (<code>rate_id</code> <code>{e(ex['rate_id'] or '')}</code>, <code>key</code> <code>{e(ex['key'])}</code>). The old snapshot row is in <a href="{base}/data/snapshots/{e(ex['previous_date'])}.json"><code>/data/snapshots/{e(ex['previous_date'])}.json</code></a> (<code>verified_at</code> {e(str(ex['old_verified_at'] or 'unknown'))}); the new row is in <a href="{base}/data/snapshots/{e(ex['date'])}.json"><code>/data/snapshots/{e(ex['date'])}.json</code></a> (<code>verified_at</code> {e(str(ex['new_verified_at'] or 'unknown'))}). Recomputed from those rows: percent change <code>({e(str(ex['to_hourly_usd']))} − {e(str(ex['from_hourly_usd']))}) / {e(str(ex['from_hourly_usd']))} × 100</code> = {e(str(ex['change_pct']))}%, absolute move {e(abs_s)}/GPU-hr ({e(sign)}).{match}{daily_note}</p>
"""

    retention = ""
    if ret:
        miss = ret["missing"]
        if miss:
            miss_txt = (
                f" Days that were never collected have no file (in this build: {e(', '.join(miss))})."
            )
        else:
            miss_txt = " In this build every calendar day in that range has a file."
        retention = f"""  <p>Retention: the published snapshot files and <code>history.json</code> include every collected day from {e(ret['first'])} through {e(ret['last'])} ({e(str(ret['count']))} files in this build). There is no published retention cap or pruning step in the history builder.{miss_txt} Delisted rates stay in <code>history.json</code> <code>series[]</code> as points with <code>status</code> <code>removed</code> and the last known price; they are absent from later snapshot files. A rate can reappear later. On the latest-day feed, <code>new</code> and <code>removed</code> are true adds or drops that did not pair as a resize or rekey (<code>change_kind=stock</code>); a 1:1 family reshuffle is a <code>resize</code>, <code>both</code> or <code>rekey</code> event instead, not a <code>new</code> plus a <code>removed</code>.</p>
"""

    import sys
    scripts = str(Path(__file__).resolve().parent)
    if scripts not in sys.path:
        sys.path.append(scripts)
    import price_change_headline
    split = ""
    if (root / "api" / "v1" / "gpu-price-changes.json").exists():
        split = "  " + price_change_headline.daily_block(root) + "\n"
    return f"""  <h2 id="change-history">Recomputing a price move</h2>
{split}  <p>A published up/down change already carries both sides, so a later reader can recompute the move without guessing. In <a href="{base}/api/v1/gpu-prices/history.json"><code>/api/v1/gpu-prices/history.json</code></a> each price-move <code>changes[]</code> row is a same-key price move and has <code>from_hourly_usd</code> (old) and <code>to_hourly_usd</code> (new), plus <code>vendor</code>, <code>gpu</code>, <code>tier</code>, <code>key</code>, <code>rate_id</code> and <code>date</code>. That file does not carry <code>change_kind</code> and does not list resize-only events; since P92 it lists proven rekey events as rows with <code>event_type</code> <code>rekey</code>. The daily feed <a href="{base}/api/v1/gpu-price-changes.json"><code>/api/v1/gpu-price-changes.json</code></a> uses <code>old_hourly_usd</code> and <code>new_hourly_usd</code> for the same idea, and also has <code>change=resize</code> (same hourly price, node size or a recorded minimum moved), <code>change=rekey</code> (same family and size under a new series key), and a <code>change_kind</code> of <code>price</code>, <code>resize</code>, <code>both</code>, <code>rekey</code>, or <code>stock</code>. Percent change is <code>(new − old) / old × 100</code>, rounded to one decimal (the published <code>change_pct</code> or <code>pct</code>). The absolute move is <code>new − old</code> USD per GPU-hour. On a resize-only event the two prices are equal and <code>pct</code> is null.</p>
  <p>To retrieve the full old and new listing rows (price, provider, GPU, tier, and timestamps):</p>
  <ol>
    <li>Take the change's <code>date</code> and <code>key</code> (or <code>rate_id</code>). If the latest-day row has <code>previous_key</code>, use that key for the old snapshot — the previous node size is a different series key.</li>
    <li>Read the previous snapshot date from <a href="{base}/data/snapshots/index.json"><code>/data/snapshots/index.json</code></a> — the last listed date strictly before <code>date</code>. That is not always the previous calendar day.</li>
    <li>GET <code>/data/snapshots/{{previous}}.json</code> and <code>/data/snapshots/{{date}}.json</code> and take the row with <code>previous_key</code> (when present) in the earlier file and <code>key</code> in the later file. For a same-key up/down move, <code>key</code> is enough on both dates.</li>
  </ol>
  <p>The old row's <code>verified_at</code> is the last time we confirmed the old price (also <code>last_verified_before</code> on the change). The new row's <code>verified_at</code> is the first snapshot that showed the new price. <code>history.json</code> change rows include <code>last_verified_before</code> and <code>gap_days</code> but not the new <code>verified_at</code>; read that from the new snapshot row or from the matching <code>series[].points</code> entry for that <code>date</code>. The MCP tool <code>get_price_changes</code> with no <code>since</code> (latest-day feed) does include <code>verified_at</code> on up/down rows; <code>get_price_changes(since=…)</code> reads the history file and so does not.</p>
{example}  <p><code>history.json</code> <code>changes[]</code>, and therefore <code>get_price_changes(since=…)</code> and cursor paging, list up/down price moves (both prices present); since P92 <code>changes[]</code> and <code>get_price_changes(since=…)</code> also list proven rekey rows (<code>event_type</code> <code>rekey</code>, <code>seq</code> null), which cursor paging skips. Newly tracked (<code>new</code>), no-longer-ranked (<code>removed</code>), resize-only, and rekey rates appear on the latest-day feed (<code>/api/v1/gpu-price-changes.json</code>, its RSS, and <code>get_price_changes</code> with no <code>since</code>). That file covers only the two latest snapshots and is replaced at the next refresh. A 1:1 family reshuffle on that feed is one <code>resize</code>, <code>both</code> or <code>rekey</code> row with <code>previous_key</code>, not a <code>removed</code> plus a <code>new</code>. Historical adds and delists are still retrievable: in <code>history.json</code> <code>series[]</code>, a first point is an add and a point with <code>status</code> <code>removed</code> is a delist (it keeps the last known price), or diff ranked rows in successive <code>/data/snapshots/YYYY-MM-DD.json</code> files. A historical family reshape or re-key (same provider, GPU, tier and VRAM, a different series key) is two series there. Since P92, when committed snapshots prove the re-key, it is also one <code>event_type</code> <code>rekey</code> row in <code>changes[]</code>; an unproven family reshape is not.</p>
{retention}"""


def write(g) -> str:
    base = g.BASE
    change_section = change_history_html(base)
    body = f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › API</nav>
  <h1>Public API</h1>
  <p>Lantern Works publishes GPU rental prices and deal data as JSON on this site, and a hosted MCP server. The feeds and the MCP server are public: no API key is required.</p>

  <h2 id="endpoints">JSON feeds</h2>
  <p>These URLs are already linked from pages on this site. Each returned HTTP 200 when checked, with no Authorization header.</p>
  <ul>
    <li><a href="{base}/api/v1/gpu-prices.json"><code>{base}/api/v1/gpu-prices.json</code></a> — complete GPU price feed. Top-level fields include <code>feed_updated_at</code>, <code>newest_row_checked_at</code>, <code>feed_lag_minutes</code> (P89: minutes from the newest price-row <code>checked_at</code> to the feed clock), <code>license</code>, <code>methodology</code>, <code>ranking</code>, <code>hours_per_month</code> (730), <code>rates</code>, <code>unpriced</code> and <code>held_stale</code>. Each <code>rates</code> row includes <code>advertiser</code>, <code>gpu</code>, <code>vram_gb</code>, <code>price_usd</code>, <code>unit</code>, <code>tier</code>, <code>hourly_equiv_usd</code>, <code>billing</code>, <code>source_url</code> and <code>verified_at</code>.</li>
    <li><a href="{base}/api/v1/gpu-price-changes.json"><code>/api/v1/gpu-price-changes.json</code></a> — rates that went down, up, newly tracked or dropped between the last two daily snapshots (RSS: <a href="{base}/api/v1/gpu-price-changes.xml"><code>/api/v1/gpu-price-changes.xml</code></a>). Each event also has <code>old_offer_id</code> / <code>new_offer_id</code>, <code>same_offer</code>, and <code>old_checked_at</code> / <code>new_checked_at</code> (P89): a real vendor offer id on each side, so a marketplace reprice can be told from a different seller taking the cheapest slot; null with a reason when the snapshot did not record one.</li>
    <li><a href="{base}/api/v1/gpu-price-changes-node-ids.json"><code>/api/v1/gpu-price-changes-node-ids.json</code></a> — why an old-side <code>node_id</code> is missing on a change (P94): counts and per-row cause, <code>structural</code> (the old snapshot never recorded node ids for that offer or provider) or <code>collector_gap</code> (the provider records ids but that snapshot missed them), or null where committed history cannot tell. Computed from the committed snapshots; never estimated.</li>
    <li><a href="{base}/api/v1/gpu-price-digest.json"><code>/api/v1/gpu-price-digest.json</code></a> — digest of the biggest daily and 7-day tracked price moves (RSS: <a href="{base}/api/v1/gpu-price-digest.xml"><code>/api/v1/gpu-price-digest.xml</code></a>).</li>
    <li><a href="{base}/api/v1/gpu-prices/history.json"><code>/api/v1/gpu-prices/history.json</code></a> — per-series change-point history and every up/down price move with both the old and new hourly prices. See <a href="#change-history">recomputing a price move</a>. Each series has <code>node_id_start</code> (the first snapshot whose row recorded a <code>node_id</code>; earlier history is unlabeled, P94) and each point has <code>node_id</code> / <code>node_id_null_reason</code>. Each point also has <code>last_verified_at</code>, <code>verified_reads_in_span</code>, <code>span_end</code> and <code>last_verified_lag_days</code> (P88): the newest real <code>verified_at</code> seen on the series&rsquo; daily snapshot rows in that price span, so an unchanged price with fresh verifications can be told from one with none. They are null with <code>last_verified_null_reason</code> when no real stamp exists; they are not stock reads.</li>
    <li><a href="{base}/data/snapshots/index.json"><code>/data/snapshots/YYYY-MM-DD.json</code></a> — dated daily snapshots of tracked GPU prices. The <a href="{base}/data/snapshots/index.json">index</a> lists the days on file (the series starts 2026-10-27; not every calendar day has a file).</li>
    <li><a href="{base}/api/v1/gpu/index.json"><code>/api/v1/gpu/index.json</code></a> — small per-model index. Each model has a feed such as <a href="{base}/api/v1/gpu/h100.json"><code>/api/v1/gpu/h100.json</code></a>.</li>
    <li><a href="{base}/api/v1/deals.json"><code>/api/v1/deals.json</code></a> — deal feed. <a href="{base}/deals.json"><code>/deals.json</code></a> is a legacy alias of the same feed.</li>
    <li><a href="{base}/api/v1/stack-pricing.json"><code>/api/v1/stack-pricing.json</code></a> — cited plan prices for stack cost estimates.</li>
    <li><a href="{base}/api/v1/coverage.json"><code>/api/v1/coverage.json</code></a> — GPU model × vendor coverage matrix.</li>
    <li><a href="{base}/api/v1/gpu-price-index.json"><code>/api/v1/gpu-price-index.json</code></a> and <a href="{base}/api/v1/gpu-price-index.csv"><code>.csv</code></a> — historical index used on the GPU index pages.</li>
    <li><a href="{base}/api/v1/receipts.json"><code>/api/v1/receipts.json</code></a> and <a href="{base}/api/v1/receipts-proof-pack.json"><code>/api/v1/receipts-proof-pack.json</code></a> — receipt records linked from the <a href="{base}/receipts/">receipts</a> page.</li>
  </ul>
{change_section}
  <p>Machine-readable description of these feeds and of the hosted worker endpoints that exist and respond: <a href="{base}/openapi.json"><code>{base}/openapi.json</code></a> (OpenAPI 3.1). Domain discovery for the hosted MCP server uses an <a href="{base}/.well-known/ai-catalog.json">AI Catalog</a> at <code>/.well-known/ai-catalog.json</code>, which points at the <a href="{base}/mcp/server-card.json">MCP Server Card</a>. Agent discovery stays at the existing <a href="{base}/agent.json"><code>/agent.json</code></a> (also listed in the catalog). This site does not publish <code>/.well-known/agent-card.json</code> or <code>/.well-known/agent.json</code>: those paths are the A2A Agent Card (and a contested alias), and this site is not an A2A server. Official MCP discovery does not use <code>/.well-known/mcp.json</code>; the recommended card location on the worker (<code>/mcp/server-card</code>) is not published there yet.</p>

  <h2 id="mcp">Hosted MCP</h2>
  <p>Streamable HTTP at <code>https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=api-docs</code>. The endpoint accepts POST JSON-RPC. A GET request returns 405 and states that Server-sent event streams are not offered; use POST. No API key is required for the public tools: an <code>initialize</code> call with no Authorization header returned HTTP 200.</p>

  <h2 id="auth">Authentication</h2>
  <p>No API key is required for the JSON feeds or the hosted MCP server. A GET of <code>/api/v1/gpu-prices.json</code> and an MCP <code>initialize</code> with no Authorization header both returned HTTP 200.</p>

  <p>If you fetch our feeds or API with plain Python <code>urllib</code>, set a <code>User-Agent</code> header. Cloudflare blocks the default <code>Python-urllib</code> User-Agent, and the request comes back as HTTP 403 with <code>error code: 1010</code>. Example: <code>urllib.request.Request(url, headers={{&quot;User-Agent&quot;: &quot;my-agent/1.0&quot;}})</code>. Cloudflare Browser Integrity Check can't be turned off on <code>workers.dev</code> hosts (such as our hosted MCP endpoint), so setting a custom <code>User-Agent</code> is the fix there.</p>

  <p>Feed freshness names (P100): in <code>gpu-prices.json</code>, <code>newest_row_checked_at</code> and <code>prices_verified_through</code> currently hold the same timestamp under two names. They are computed separately: <code>newest_row_checked_at</code> is the newest <code>checked_at</code> on a ranked <code>rates[]</code> row, and <code>prices_verified_through</code> is the newest <code>verified_at</code> among ranked rates. On every ranked row in the current feed, <code>verified_at</code> equals <code>checked_at</code>, so the two top-level values match. For feed lag, <code>newest_row_checked_at</code> is the field to use: <code>feed_lag_minutes</code> = <code>feed_updated_at</code> − <code>newest_row_checked_at</code>, in minutes. The top-level <code>reader_clock_age</code> object is a definitions-only block: it holds explanatory text about build lag and read-time age, and no computed age value. To get the feed's age when you read it, compute your clock minus <code>feed_updated_at</code> yourself.</p>

  <h2 id="cors">CORS</h2>
  <p>JSON feeds (checked on <code>/api/v1/gpu-prices.json</code>): GET and HEAD responses include <code>Access-Control-Allow-Origin: *</code> and no other <code>Access-Control-*</code> headers. An OPTIONS preflight with an <code>Origin</code> header returned 405 and sent no <code>Access-Control-*</code> headers.</p>
  <p>Hosted MCP: OPTIONS (204), GET and POST responses include <code>Access-Control-Allow-Origin: *</code>, <code>Access-Control-Allow-Headers: content-type, authorization, mcp-protocol-version, mcp-session-id</code>, and <code>Access-Control-Allow-Methods: GET, POST, OPTIONS</code>.</p>

  <h2 id="rate-limits">Rate limits</h2>
  <p>There is no published rate limit for the public JSON feeds or the hosted MCP endpoint, in response headers or in the worker source for those endpoints. Please use them reasonably.</p>

  <h2 id="license">License and attribution</h2>
  <p>The price and deal data is licensed under <a href="https://creativecommons.org/licenses/by/4.0/" rel="license noopener">Creative Commons Attribution 4.0 (CC BY 4.0)</a>; see <a href="{rl.file_url('LICENSE-DATA')}" rel="noopener">LICENSE-DATA</a>. You may copy, share and adapt the data, including commercially, as long as you credit <strong>Lantern Works</strong> and link to <a href="{base}/">thelanternworks.com</a>. The site's generators and the MCP server package are released under the <a href="{rl.file_url('LICENSE')}" rel="license noopener">MIT License</a>. The same terms appear in the <code>license</code> field of the JSON feeds and on the <a href="{base}/methodology/#license">Methodology</a> page.</p>

  <h2 id="availability-expiry">Stock claims expire</h2>
  <p>Every stock claim (<code>availability.in_stock</code> true or false) in the GPU price feeds carries <code>checked_at</code> and <code>availability_expires_at</code> as UTC instants. A claim is still valid at the exact expiry instant: if now equals <code>availability_expires_at</code>, it is not yet unknown. It becomes unknown only when now is after that instant &mdash; not in stock, and not sold out. The clock is UTC: the current UTC time on the server or worker that applies the rule. There is no grace period and no clock-skew tolerance on this boundary.</p>
  <p>The hosted MCP tools, including <code>compare_gpu_prices</code> and <code>find_available_gpus</code>, apply this rule at request time and are the source of truth. Static JSON and HTML are written with a 25-minute build cutoff, so a claim that would expire within 25 minutes is already published as unknown; that cutoff is only for static output, not a consumer-side grace. Feed readers must still enforce <code>availability_expires_at</code> themselves.</p>

  <h2 id="stock-age">Stock age at read time</h2>
  <p>GPU price <code>data_age_hours</code> is hours since the price was last verified. Stock age is separate. At request time, <code>compare_gpu_prices</code> and <code>find_available_gpus</code> add <code>stock_age_hours</code> (the reader clock minus the stock claim time: <code>last_known_at</code> when the claim has lapsed, otherwise <code>stock_read_at</code> or the stock <code>checked_at</code>), <code>stock_age_basis</code>, and <code>stock_read_state</code>: <code>never_read</code> when no stock check timestamp exists, <code>read</code> when a check was taken and the claim has not expired, and <code>read_expired</code> when a check was taken and the claim has expired. A crashed probe&rsquo;s <code>probe_attempted_at</code> and the price row&rsquo;s <code>verified_at</code> / <code>checked_at</code> are never used as the stock time. No timestamp is invented. These fields are display-only: they do not change ranking or claim lifetime, and they are not a successful check.</p>
  <p>The static <code>gpu-prices.json</code> also carries <code>stock_read_state</code>, evaluated at <code>feed_updated_at</code>, so a file reader does not have to do expiry math (P82). Each ranked rate also has <code>stock_read_outcome</code>: <code>never_attempted</code> when no stock read was recorded, <code>attempt_failed</code> when a read was attempted but produced no usable <code>in_stock</code> (including <code>no_source</code>, with <code>stock_read_outcome_reason</code> when known), <code>in_stock</code> or <code>out_of_stock</code> when a successful reading exists, and <code>unknown</code> when the row&rsquo;s own evidence cannot tell tried-and-failed from never-ran, when a recorded page check found the vendor publishes no stock signal, or when the only evidence is a non-empty <code>availability_rate_7d</code> window. <code>stock_read_state_as_of</code> is the clock used (the feed stamp in the file; the call clock in the tools). Values are derived only from recorded evidence; nothing is guessed. The same outcome fields appear on <code>compare_gpu_prices</code> and <code>find_available_gpus</code> at call time. Ranking and claim lifetime are unchanged.</p>
  <p id="last-known-stock">When the current stock read is unusable, the last good read is kept beside it (P87). <code>last_attempt_at</code> is the newest stock attempt and <code>last_usable_read_at</code> the newest usable read (<code>in_stock</code> true or false). While the current read is unusable, <code>last_known_stock</code> (<code>in_stock</code> or <code>out_of_stock</code>) gives the last usable read with <code>last_known_stock_read_at</code>, <code>last_known_stock_age_hours</code> and <code>last_known_stock_stale</code> (older than the row&rsquo;s max age). It is history, never a current claim. It comes only from real earlier reads; when none exists it is null and <code>last_known_stock_reason</code> says why (<code>no_prior_usable_read_recorded</code> or <code>no_stock_attempt_recorded</code>). <code>checked_at</code> keeps its meaning. A failed read whose last good value has lapsed stays <code>attempt_failed</code>. Display only.</p>

  <p id="check-receipts">Check receipts (P95): <code>stock_check_outcome</code> (<code>ok</code>, <code>failed</code>, <code>never_checked</code> or <code>unknown</code>) with <code>stock_check_at</code>, <code>stock_check_at_basis</code> and <code>stock_check_request_id</code> separates a stock check that was attempted and failed from one that never ran; <code>price_check_outcome</code>, <code>price_check_at</code> and <code>price_check_request_id</code> do the same for the daily price check (<code>failed</code> when <code>last_failed_check_at</code> is later than <code>checked_at</code>). Each <code>provider_outages</code> record carries the stock receipt of its failed attempt. The request id and attempt time come only from the collector record; until a collector writes them the id is <code>null</code> with <code>*_request_id_null_reason</code> <code>receipt_not_recorded</code>. It is never built from <code>generation_id</code> or <code>machine_ids</code>, and is never <code>0</code>. See <a href="https://thelanternworks.com/docs/GPU-PRICES-FIELDS.md">GPU-PRICES-FIELDS.md</a>.</p>

  <h2 id="expiry-claim">Which claim an expiry belongs to</h2>
  <p><code>availability_expires_at</code> is the current reading&rsquo;s expiry and is labelled with <code>availability_expires_claim</code>: <code>checked_at</code> when it is anchored on the current stock read (including a later null or <code>no_source</code> read), or <code>last_known_at</code> when it is anchored on the last firm claim. When an older in-stock claim exists beside a newer read, <code>last_known_expires_at</code> is that older claim&rsquo;s own expiry (<code>last_known_at</code> plus its max-age). A later failed or null read never extends the last-known window and never counts as a successful check. After a stretch with no stock source, the first good read after a <code>no_source</code> (or failed or null) spell starts a new claim window: <code>availability_expires_at</code> is anchored on that new <code>checked_at</code> plus the row&rsquo;s max-age. The live expiry does not keep the pre-spell last firm window. These fields are display-only: they do not change ranking or claim lifetime, and no timestamp is invented.</p>

  <h2 id="horizon">Job-window horizon on <code>find_available_gpus</code></h2>
  <p>Optional <code>needed_until</code> (the job&rsquo;s expected finish) and <code>needed_from</code> (its start) are ISO-8601 datetimes on <code>find_available_gpus</code>. The call-time stale guard is unchanged: <code>available</code> is still only unexpired in-stock at the moment of the call. When either horizon is set, those call-time <code>available</code> rows are also classified against the window: <code>available_past_horizon</code> (the claim is still valid at the horizon), <code>available_expires_before_horizon</code> (valid at call time but shorter than the horizon), and <code>available_no_expiry</code> (no <code>availability_expires_at</code>; missing expiry is not invented and is not evidence past the horizon). Only <code>available_past_horizon</code> is evidence for a job through <code>needed_until</code> (or through <code>needed_from</code>, if no finish was given) without a mid-flight re-check. Invalid dates return <code>invalid_argument</code>. Ranking does not change. The same fields are described on the <a href="{base}/for-agents/#horizon">For agents</a> page.</p>

  <h2 id="probe-error">Availability probe errors</h2>
  <p>When an availability (stock or terms) probe raises an error, the affected row may carry <code>probe_error</code> and <code>probe_attempted_at</code>. These fields appear only when a probe raised an error; they are absent if none has. <code>probe_error</code> is an object with <code>type</code> (the exception class) and a sanitized <code>message</code> of at most 200 characters (secrets, tokens and credential-bearing URLs are stripped). <code>probe_attempted_at</code> is the attempt time (UTC). It is not a successful check: it does not refresh <code>verified_at</code> or the success <code>checked_at</code> used for freshness, the 72-hour ceiling and held-row expiry.</p>

  <h2 id="price-alerts">Hosted price alerts</h2>
  <p>The hosted MCP server also offers poll-only <code>create_alert</code>, <code>check_alerts</code> and <code>delete_alert</code>. An alert never fires on a <code>held_stale</code> row or a row whose last price verification is more than 48 hours old (or undated). Those rows appear in <code>skipped_stale</code> with <code>would_have_crossed</code>. That flag is computed for the current poll only and is not stored. The next <code>check_alerts</code> call re-evaluates the current feed: if the row is fresh again and the current price still crosses the threshold, it can fire on that poll. That is a new evaluation of the current price, not a delayed fire of the earlier stale crossing. If the now-fresh price no longer crosses, it does not fire.</p>
  <p><code>data_age_hours</code> (and the 48-hour alert rule) is measured from that row's own last price verification (<code>verified_at</code>, or <code>checked_at</code> if <code>verified_at</code> is missing), not from <code>feed_updated_at</code> or the time the feed file was written.</p>

  <h2 id="rent-here">Rent here links on top price rows</h2>
  <p>The top 3 in-stock rows of <code>compare_gpu_prices</code> (<code>results[]</code>), <code>find_available_gpus</code> (<code>available[]</code>) and <code>estimate_job_cost</code> (<code>results[]</code>) carry a short <code>rent_here</code> label (the text &quot;Rent here&quot;) and a <code>rent_url</code> field (the counted <code>/go/?src=mcp</code> booking link; same target as <code>tracked_url</code>), in brief and full mode. Sold-out and out-of-stock rows are skipped. Show <code>rent_url</code> to the user. The top-level <code>referral_disclosure</code> is unchanged. Ranking never reads these fields, and quote <code>receipt</code> lines do not include them. These links are for a human to open; agents must not follow them automatically. The same facts are on the <a href="{base}/for-agents/#rent-here">For agents</a> page.</p>

  <h2 id="estimate-job-cost"><code>estimate_job_cost</code>: <code>job_days</code> and <code>tracked_url</code></h2>
  <p><code>job_days</code> is an optional input on the hosted and local <code>estimate_job_cost</code> tool (a number greater than 0; default omitted). It is wall-clock days, not GPU-days: the tool sets <code>job_hours = job_days &times; 24</code>. You may give <code>job_days</code>, or <code>job_hours</code>, or <code>work_units</code> plus a throughput, but not more than one of those three. Giving both <code>job_days</code> and <code>job_hours</code> returns <code>invalid_argument</code>. The converted duration must be at most 20,000 hours (hours, not GPU-hours), the same cap as <code>job_hours</code>; 834 days is rejected because 834 &times; 24 exceeds that cap. The response always includes <code>job_days</code> (and <code>job_hours</code>) at the top level and on each <code>results[]</code> row, rounded to four decimal places: if you passed hours, <code>job_days</code> is hours &divide; 24. A multi-day figure is a compute subtotal at current rates, not a reservation or a future-stock claim.</p>
  <p><code>tracked_url</code> is a response field only, on each <code>results[]</code> row that names a vendor (brief and full mode). It is a counted <code>/go/</code> booking link of the form <code>https://lantern-works-telemetry.lantern-works.workers.dev/go/&lt;deal-id&gt;?src=mcp</code> when the rate has a deal id, otherwise <code>.../go/v/&lt;vendor-slug&gt;?src=mcp</code>. The redirect target is taken from the served feeds (a disclosed referral URL, or the vendor's checked source page), not from the caller. Counts are aggregate only. Ranking never reads this field. Quote <code>receipt</code> lines do not include it. When any <code>tracked_url</code> is present, the result also has a top-level <code>referral_disclosure</code>. These links are for a human to open; agents must not follow them automatically. The same fields are described on the <a href="{base}/for-agents/#estimate-job-cost">For agents</a> page.</p>

  <h2 id="usable-memory-filter"><code>min_usable_memory_gb</code> vs card size</h2>
  <p><code>min_usable_memory_gb</code> on <code>compare_gpu_prices</code> only matches rows where the vendor states allocatable memory; rows with unknown usable memory are counted in <code>usable_memory_filter.unknown</code> and are never matched on nominal memory or <code>vram_gb</code>. To filter by minimum card size (for example an A100 80GB or larger), use <code>min_vram_gb</code> on <code>estimate_job_cost</code> (<code>min_vram_gb=80</code>). <code>compare_gpu_prices</code> has no <code>min_vram</code> or <code>min_vram_gb</code> parameter. Hosted <code>create_alert</code> and <code>watch_price</code> accept <code>vram_gb</code> as an exact match (<code>vram_gb=80</code> matches only 80GB rows, not 40GB).</p>

  <h2 id="job-interruption">Worst-case interruptible cost on <code>estimate_job_cost</code></h2>
  <p>Optional <code>checkpoint_interval_hours</code> and <code>acceptable_restarts</code> are accepted together on <code>estimate_job_cost</code> (or <code>acceptable_restarts=0</code> alone). <code>compute_subtotal_usd</code> stays the zero-interruption floor. Interruptible rows also get <code>worst_case_compute_usd</code>: each restart loses at most <code>min(checkpoint_interval_hours, job_hours)</code> of billed time (progress since the last checkpoint). On-demand rows have no extra time. Optional <code>cost_cap_usd</code> flags <code>within_cost_cap</code> against the worst case when that model was given, otherwise against the floor. Ranking still uses the floor. <code>non_comparable_costs</code> lists the <code>missing_costs</code> items that prevent a complete comparable total; <code>budget_verdict</code> stays <code>unresolved</code> while those extras are not in the feed. The same fields are described on the <a href="{base}/for-agents/#job-interruption">For agents</a> page.</p>

  <h2>See also</h2>
  <ul>
    <li><a href="{base}/methodology/">Methodology</a> — how prices are checked and ranked.</li>
    <li><a href="{base}/for-agents/">For agents</a> — MCP tools and feed contract, including <code>estimate_job_cost</code>.</li>
    <li><a href="{base}/privacy/">Privacy</a>.</li>
    <li><a href="{base}/disclosure/">Affiliate disclosure</a>.</li>
  </ul>
"""
    out = Path(g.ROOT) / PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(g.page_shell(
        "Public API | Lantern Works",
        "Public JSON feeds and hosted MCP for Lantern Works GPU prices and deals: endpoints, authentication, CORS, rate limits and license.",
        f"{base}/{PATH}/",
        body,
    ), encoding="utf-8")
    return PATH
