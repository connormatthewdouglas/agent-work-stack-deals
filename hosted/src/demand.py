"""P8: daily aggregate demand counts from hosted GPU tool calls (no caller IDs, no raw arguments, no free text).

One counter per UTC day x tool x gpu_family x region_group x price_tier x cheapest_provider. Every dimension is a
fixed vocabulary or comes from our own published feed, never from the caller:
  - gpu_family: the requested GPU bucketed to GPU_FAMILIES, anything else 'other' (none given: 'any')
  - region_group: the requested region bucketed to REGION_GROUPS, anything else 'other' (none given: 'any')
  - price_tier / cheapest_provider: tier_class and provider of the first-ranked result in OUR answer ('none' if no result)
Every written row includes traffic_class (closed vocabulary). House includes src_class
github-actions (Actions runner CIDRs, see house_net.py). Headline counts are
SUM(n) WHERE traffic_class = 'external'. House, CI/QA/smoke/t<N>, known-bot, mcp-registry,
registry-install, the Trial bot client name, and
readonly-* rows stay in the table under their class (and on hits). Pre-migration rows are
traffic_class='legacy' and stay out of the headline until they age out (120 UTC days).
demand_shown stores a capped JSON array (max 5) of OUR shown result rows and prices.
Never raises. demand_shown is not attached to public /stats.json (pending privacy review).
"""
import json
import re
from datetime import datetime, timedelta, timezone

import callers

RETENTION_DAYS = 120  # same as hits and callers
TOOLS = ("compare_gpu_prices", "estimate_job_cost", "optimize_agent_stack")
GPU_ARG = {"compare_gpu_prices": ("gpu",), "estimate_job_cost": ("gpu_family", "gpu"), "optimize_agent_stack": ("gpu_model",)}

# (family label, normalized aliases). Longest/most specific first so A100 is not read as A10, L40S not as L40/L4.
GPU_FAMILIES = (
    ("GB300", ("GB300",)), ("GB200", ("GB200",)), ("GH200", ("GH200",)),
    ("B300", ("B300",)), ("B200", ("B200",)), ("H200", ("H200",)), ("H100", ("H100",)), ("H20", ("H20",)),
    ("A100", ("A100",)), ("A40", ("A40",)), ("A10", ("A10G", "A10")),
    ("L40S", ("L40S",)), ("L40", ("L40",)), ("L4", ("L4",)),
    ("RTX PRO 6000", ("RTXPRO6000", "PRO6000")), ("RTX PRO 5000", ("RTXPRO5000", "PRO5000")), ("RTX PRO 4500", ("RTXPRO4500", "PRO4500")),
    ("RTX PRO 4000", ("RTXPRO4000", "PRO4000")),
    ("RTX 6000 Ada", ("RTX6000ADA", "6000ADA")), ("RTX A6000", ("RTXA6000", "A6000")), ("RTX A5000", ("RTXA5000", "A5000")),
    ("RTX A4000", ("RTXA4000", "A4000")),
    ("RTX 5090", ("RTX5090", "5090")), ("RTX 4090", ("RTX4090", "4090")), ("RTX 3090", ("RTX3090", "3090")),
    ("V100", ("V100",)), ("T4", ("T4",)),
    ("MI355X", ("MI355X",)), ("MI325X", ("MI325X",)), ("MI300X", ("MI300X",)), ("MI250", ("MI250X", "MI250")),
)
# Suffixes allowed after a family alias (form factor / memory). Anything else makes the input 'other'.
_SUFFIX_RE = re.compile(r"^(SXM\d?|PCIE|NVL|NVLINK|HGX|DGX|\d{2,3}GB|GB|ADA|SUPER|TI|X)*$")
REGION_GROUPS = {
    "north-america": ("US", "CA", "NA", "NORTHAMERICA", "USA", "MX"),
    "europe": ("EU", "EUROPE", "UK", "GB", "DE", "FR", "NL", "FI", "SE", "NO", "IS", "PL", "ES", "IT", "IE", "CH", "AT", "BE", "DK", "PT", "CZ"),
    "asia-pacific": ("APAC", "ASIA", "AP", "JP", "SG", "KR", "IN", "HK", "TW", "AU", "NZ", "CN", "ID", "MY", "TH", "VN", "PH"),
    "south-america": ("SA", "LATAM", "BR", "AR", "CL", "CO", "PE"),
    "middle-east-africa": ("ME", "MEA", "AF", "AE", "IL", "ZA", "SAU", "QA"),
}
PRICE_TIERS = ("on-demand", "interruptible", "community", "marketplace", "reserved", "dedicated-monthly")
HOUSE_REF_RE = callers.HOUSE_REF_RE  # single source: callers.py (do not copy the house-ref list here)
_REGION_CODE_RE = re.compile(r"^[A-Z]{2,12}([-_][A-Z0-9]{1,12}){0,3}$")
_PROVIDER_RE = re.compile(r"^[^\x00-\x1f]{1,60}$")


# Closed vocabulary stored on demand.traffic_class (plus 'legacy' for pre-migration rows,
# never written by traffic_class()). Never the raw User-Agent or a free-text ref.
TRAFFIC_CLASSES = ("external", "mcp-registry", "readonly", "house", "ci", "known-bot")
HEADLINE_EXCLUDED = frozenset(c for c in TRAFFIC_CLASSES if c != "external")
SHOWN_CAP = 5


def today():
    return datetime.now(timezone.utc).date().isoformat()


def traffic_class(ref, ua_class, src_class, client_info=None) -> str:
    """Classify a call from the identifying fields already on hits: ref, ua_class, src_class.

    Priority: known-bot, house, ci, mcp-registry, readonly, else external.
    House uses callers.is_house() (same rule as daily/weekly caller counts), so pulse-check,
    job-cost-docs, qa-*, house-dogfood and clientInfo.name lw-house-dogfood-trial are house, not external.
    More-specific later classes still apply:
    ci (ref ci/qa/test/smoke/t<N>, or ua_class ci), mcp-registry (exact ref mcp-registry or
    registry-install), and readonly (ref prefix readonly-, including bare 'readonly-').
    src/ua house, src github-actions and house-* stay house.
    """
    ref = "" if ref is None else str(ref)
    ua = "" if ua_class is None else str(ua_class)
    src = "" if src_class is None else str(src_class)
    if ua == "known-bot":
        return "known-bot"
    if ua == "house" or src in ("house", "github-actions") or (
        callers.is_house(ref, src, client_info)
        and ua != "ci"
        and not ref.startswith("readonly-")
        and not (bool(HOUSE_REF_RE.match(ref)) and not ref.startswith("house-"))
    ):
        return "house"
    if ua == "ci" or bool(HOUSE_REF_RE.match(ref)):
        return "ci"
    if ref in callers.REGISTRY_REFS:
        return "mcp-registry"
    if ref.startswith("readonly-"):  # includes bare "readonly-" (empty suffix); same as site_stats.internal()
        return "readonly"
    return "external"


def excluded(ref, ua_class, src_class, client_info=None):
    """True when the call must not enter headline demand_daily (traffic_class is not external)."""
    return traffic_class(ref, ua_class, src_class, client_info) != "external"


def gpu_family(raw):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "any"
    if not isinstance(raw, str):
        return "other"
    n = re.sub(r"[^A-Z0-9]", "", raw.upper()[:40])
    n = re.sub(r"^(NVIDIA|AMD|INSTINCT|GEFORCE|TESLA)+", "", n)
    for label, aliases in GPU_FAMILIES:
        for a in aliases:
            if n.startswith(a) and _SUFFIX_RE.match(n[len(a):]):
                return label
    return "other"


def region_group(raw):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return "any"
    if not isinstance(raw, str):
        return "other"
    code = raw.strip().upper()[:40]
    if not _REGION_CODE_RE.match(code):  # only code-shaped input (US, eu-west-2, US-NE-1); free text is 'other'
        return "other"
    head = re.split(r"[-_]", code, maxsplit=1)[0]
    head = {"NORTH": "NORTHAMERICA"}.get(head, head)
    for g, codes in REGION_GROUPS.items():
        if head in codes:
            return g
    return "other"


def _first_row(out):
    if not isinstance(out, dict) or out.get("ok") is False:
        return None
    rows = out.get("results")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return rows[0]
    for line in out.get("lines") or []:  # optimize_agent_stack: the gpu line's choice
        if isinstance(line, dict) and line.get("component") == "gpu" and isinstance(line.get("choice"), dict):
            return line["choice"]
    return None


def price_tier(row):
    if row is None:
        return "none"
    t = str(row.get("tier_class") or "").lower()
    if t in PRICE_TIERS:
        return t
    txt = str(row.get("tier") or "").lower()
    for k in ("on-demand", "interruptible", "community", "marketplace", "reserved"):
        if k in txt or k.replace("-", " ") in txt:
            return k
    return "unknown" if not t and not txt else "other"


def cheapest_provider(row):
    if row is None:
        return "none"
    p = row.get("advertiser") or row.get("vendor")
    return p if isinstance(p, str) and _PROVIDER_RE.match(p) else "other"


def dims(tool, args, out):
    """The only values that are stored for one call. Never the raw arguments."""
    args = args if isinstance(args, dict) else {}
    raw = next((args.get(k) for k in GPU_ARG.get(tool, ()) if args.get(k) is not None), None)
    row = _first_row(out)
    return (tool, gpu_family(raw), region_group(args.get("region")), price_tier(row), cheapest_provider(row))


def _result_rows(tool, out):
    """Ordered result dicts from OUR answer, for the shown cap. Never caller text."""
    if not isinstance(out, dict) or out.get("ok") is False:
        return []
    if tool in ("compare_gpu_prices", "estimate_job_cost"):
        rows = out.get("results")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if tool == "optimize_agent_stack":
        for line in out.get("lines") or []:
            if not isinstance(line, dict) or line.get("component") != "gpu":
                continue
            rows = []
            if isinstance(line.get("choice"), dict):
                rows.append(line["choice"])
            rows.extend(r for r in (line.get("alternatives") or []) if isinstance(r, dict))
            return rows
    first = _first_row(out)
    return [first] if first else []


def _price_field(row):
    """Prefer hourly_usd from our result; otherwise compute_subtotal_usd. Omit if neither is a number."""
    for key in ("hourly_usd", "hourly_equiv_usd"):
        v = row.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return ("hourly_usd", v)
    v = row.get("compute_subtotal_usd")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return ("compute_subtotal_usd", v)
    return None


def shown_list(tool, out):
    """Up to SHOWN_CAP objects: rank, provider, price_tier, and a numeric price field when present."""
    items = []
    for i, row in enumerate(_result_rows(tool, out)[:SHOWN_CAP], start=1):
        item = {"rank": i, "provider": cheapest_provider(row), "price_tier": price_tier(row)}
        price = _price_field(row)
        if price:
            item[price[0]] = price[1]
        items.append(item)
    return items


def shown_json(tool, out) -> str:
    return json.dumps(shown_list(tool, out), separators=(",", ":"), ensure_ascii=True)


async def record(db, tool, args, out, ref, ua_class, src_class, day=None, client_info=None):
    if tool not in TOOLS:
        return
    try:
        day = day or today()
        cls = traffic_class(ref, ua_class, src_class, client_info)
        d = dims(tool, args, out)
        await db.prepare(
            "INSERT INTO demand(day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class, n) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1) "
            "ON CONFLICT(day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class) "
            "DO UPDATE SET n = n + 1"
        ).bind(day, *d, cls).run()
        shown = shown_json(tool, out)
        await db.prepare(
            "INSERT INTO demand_shown(day, tool, gpu_family, region_group, traffic_class, cheapest_provider, price_tier, shown, n) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1) "
            "ON CONFLICT(day, tool, gpu_family, region_group, traffic_class, cheapest_provider, price_tier, shown) "
            "DO UPDATE SET n = n + 1"
        ).bind(day, d[0], d[1], d[2], cls, d[4], d[3], shown).run()
    except Exception:
        pass  # counting never breaks a call (also before the migrations are applied)


def _get(r, k):
    return r[k] if isinstance(r, dict) else getattr(r, k)


async def stats(db, day=None, include_shown=False):
    """Headline demand_daily is traffic_class='external' only. demand_daily_by_class is all classes
    (including legacy). demand_shown is omitted unless include_shown=True (not for public /stats.json).
    Empty before the migrations are applied."""
    out = {"demand_daily": [],
           "demand_daily_by_class": [],
           "demand_headline_excludes": sorted(HEADLINE_EXCLUDED)}
    try:
        cut = (datetime.fromisoformat(day or today()).date() - timedelta(days=RETENTION_DAYS)).isoformat()
        await db.prepare("DELETE FROM demand WHERE day < ?").bind(cut).run()
        await db.prepare("DELETE FROM demand_shown WHERE day < ?").bind(cut).run()
        keys = ("day", "tool", "gpu_family", "region_group", "price_tier", "cheapest_provider", "traffic_class", "n")
        rows = (await db.prepare(
            "SELECT day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class, n FROM demand "
            "ORDER BY day DESC, n DESC LIMIT 5000"
        ).all()).results
        all_rows = [{k: _get(r, k) for k in keys} for r in rows]
        out["demand_daily_by_class"] = all_rows
        out["demand_daily"] = [{k: r[k] for k in keys if k != "traffic_class"} for r in all_rows if r["traffic_class"] == "external"]
        if include_shown:
            shown_keys = ("day", "tool", "gpu_family", "region_group", "traffic_class", "cheapest_provider", "price_tier", "shown", "n")
            srows = (await db.prepare(
                "SELECT day, tool, gpu_family, region_group, traffic_class, cheapest_provider, price_tier, shown, n "
                "FROM demand_shown ORDER BY day DESC, n DESC LIMIT 5000"
            ).all()).results
            out["demand_shown"] = [{k: _get(r, k) for k in shown_keys} for r in srows]
    except Exception:
        pass
    return out
