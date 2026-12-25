#!/usr/bin/env python3
"""Scaffolding for the six relaunch pages from Pulse's 2026-12-24 drafts (02, 03, 05-08).

Pages (registry: data/relaunch/pages.json):
  /reports/vendors/everxcloud/                      Pulse 02 (vendor sample report once EverXCloud rows are in the feed)
  /compare/everxcloud-gpu-prices/                   Pulse 03 (cleared copy drop-in)
  /compare/h100-vs-h200-vs-b200-hourly-cost/        Pulse 05 (template filled from the live feed)
  /compare/l40s-vs-rtx-5090-24-7-inference/         Pulse 06 (template filled from the live feed)
  /compare/a100-vs-h100-vs-l40s-hourly-cost/        Pulse 07 (template filled from the live feed)
  /compare/rtx-4090-vs-5090-vs-pro-6000-blackwell/  Pulse 08 (template filled from the live feed)

Publication guard: nothing is written unless a page is active.
  * vendor_report: active when the feed has EverXCloud rows AND no cleared copy is registered. The existing
    vendor sample report generator (scripts/vendor_sample_reports.py) writes that page; this module only
    checks it exists.
  * vendor_copy / copy: active only when the registry marks the copy "cleared" and the cleared markdown is
    in data/relaunch/copy/. Draft copy is never read from outside the repo.
  * template: active only when the registry marks the page "cleared"; tables are filled from the feed at
    build time with the same grouping rules as Pulse's generate_comparisons.py.
Inactive pages write nothing, and a stale copy of an inactive scaffold page is removed on the next build
(except /reports/vendors/everxcloud/, which the vendor sample report generator owns once EverXCloud lands).

The table logic below is ported from Pulse's generate_comparisons.py so the rendered tables match the
filled drafts 05-08 for the same feed.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))
from core import repo_links as _repo_links  # owner-name checks exempt only the public repo URL
BASE = "https://thelanternworks.com"
REGISTRY = ROOT / "data" / "relaunch" / "pages.json"
MARKER = "<!-- relaunch-scaffold -->"
PERSONAL_RE = re.compile(r"Connor|Frosty|Douglas(?!ville)|connormatthew|/workspace/|/home/", re.I)
DRAFT_RE = re.compile(r"\bDRAFT\b|\(not published\)|Proposed slug|Title tag \(proposed\)|\{\{|POST-UNFREEZE-REFRESH"
                      r"|generate_comparisons\.py|To refresh, run", re.I)
# Internal bot / team names must never reach public HTML (Bjorn ask-kstfzr, 2026-12-24).
BOT_RE = re.compile(r"\b(Scout|Gauge|Bjorn|Atrium|Pulse|Mart)\b")

STALE_HOURS = Decimal(48)  # DEGRADED_HOURS: the site-wide stale rule (Pulse drafts used 24 h)
MONTH_HOURS = 730
BUCKETS = [
    (("on-demand",), "On-demand"),
    (("interruptible",), "Spot / interruptible"),
    (("community", "marketplace"), "Community / marketplace"),
]
COMMIT_CLASSES = {"reserved", "dedicated-monthly"}
TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
DASH = "\u2014"
NY = ZoneInfo("America/New_York")


class ScaffoldError(SystemExit):
    pass


# --------------------------------------------------------------------------- registry / gates


def load_registry(path: Path | None = None) -> dict:
    return json.loads((path or REGISTRY).read_text(encoding="utf-8"))


def is_everx(name) -> bool:
    return "everx" in str(name or "").lower().replace(" ", "")


def everx_rows(feed: dict) -> list[dict]:
    rows = [r for r in feed.get("rates") or [] if is_everx(r.get("advertiser"))]
    held = [h for h in feed.get("held_stale") or [] if isinstance(h, dict) and is_everx(h.get("vendor"))]
    vendors = [v for v in feed.get("vendors") or [] if isinstance(v, dict) and is_everx(v.get("vendor"))]
    return rows or held or vendors


def everx_in_feed(feed: dict) -> bool:
    return bool(everx_rows(feed))


def _cleared_copy(page: dict, root: Path) -> Path | None:
    if page.get("copy_status") != "cleared" or not page.get("copy"):
        return None
    p = root / page["copy"]
    return p if p.is_file() else None


def page_state(page: dict, feed: dict, root: Path) -> str:
    """'inactive', 'vendor_report', 'vendor_copy', 'copy' or 'template'."""
    kind = page["render"]
    if kind == "vendor":
        if not everx_in_feed(feed):
            return "inactive"
        return "vendor_copy" if _cleared_copy(page, root) else "vendor_report"
    if kind == "copy":
        if not _cleared_copy(page, root):
            return "inactive"
        if page.get("requires_everxcloud") and not everx_in_feed(feed):
            return "inactive"
        return "copy"
    if kind == "template":
        if page.get("copy_status") != "cleared":
            return "inactive"
        tpl = root / page["template"]
        return "template" if tpl.is_file() else "inactive"
    raise ScaffoldError(f"relaunch registry: unknown render kind {kind!r}")


# --------------------------------------------------------------------------- Pulse table logic (ported)


def parse_ts(ts) -> datetime:
    return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc)


def et(ts) -> str:
    return parse_ts(ts).astimezone(NY).strftime("%b %-d, %Y, %-I:%M %p ET")


def dec(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))


def plain(v) -> str:
    s = format(dec(v).normalize(), "f")
    if "." not in s:
        s += ".00"
    elif len(s.split(".")[1]) < 2:
        s += "0"
    return s


def usd(v) -> str:
    return DASH if v is None else "$" + plain(v)


def q(v, places) -> str:
    return format(dec(v).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def vlabel(r) -> str:
    v = r["advertiser"]
    if is_everx(v):
        return v if "no referral" in v else (f"{v} (no referral)" if "everxcloud" in v.lower().replace(" ", "") else f"{v} (EverXCloud, no referral)")
    if r.get("affiliate"):
        return f"{v} (referral)"
    return v


def g05(r):
    gpu, ff = r.get("gpu", ""), r.get("form_factor", "")
    if gpu == "H100 PCIe" or (gpu == "H100" and ff == "PCIe"):
        return "H100 PCIe"
    if gpu == "H100 SXM" or (gpu == "H100" and ff == "SXM"):
        return "H100 SXM"
    if gpu in ("H100", "H100 NVLink"):
        return "H100 (form factor not stated)"
    if gpu == "H100 NVL":
        return "H100 NVL"
    if gpu in ("H200", "H200 SXM"):
        return "H200"
    if gpu == "H200 NVL":
        return "H200 NVL"
    if gpu == "B200":
        return "B200"
    return None


P05_MAIN = ["H100 PCIe", "H100 SXM", "H200", "B200"]
P05_OTHER = ["H100 (form factor not stated)", "H100 NVL", "H200 NVL"]
P06_MAIN = ["L40S", "RTX 5090"]


def g06(r):
    return r.get("gpu") if r.get("gpu") in P06_MAIN else None


def usable(r) -> bool:
    return (r.get("gpu_count") == 1 and r.get("hourly_equiv_usd") is not None
            and r.get("price_status", "listed") in ("listed", "marketplace"))


def price(r) -> Decimal:
    return dec(r["hourly_equiv_usd"])


def per_gb(r):
    v = r.get("vram_gb")
    return None if not v else price(r) / Decimal(int(v))


def bucket_rows(rows, classes):
    return sorted([r for r in rows if classes is None or r.get("tier_class") in classes],
                  key=lambda r: (price(r), r["advertiser"]))


def summary_table(groups, rows) -> str:
    lines = ["| GPU | Tier | Cheapest offer | $/GPU-hr | $/GB VRAM-hr | 100-hr compute-only | 730-hr compute-only | Ranked offers |",
             "|---|---|---|---|---|---|---|---|"]
    for g in groups:
        for classes, name in BUCKETS:
            sel = bucket_rows([x for x in rows if x["_group"] == g], classes)
            if sel:
                c = sel[0]
                pg = per_gb(c)
                lines.append("| " + " | ".join([g, name, vlabel(c), usd(price(c)),
                                               DASH if pg is None else "$" + q(pg, 4),
                                               usd(price(c) * 100), usd(price(c) * MONTH_HOURS), str(len(sel))]) + " |")
            else:
                lines.append(f"| {g} | {name} | no ranked row | {DASH} | {DASH} | {DASH} | {DASH} | 0 |")
    return "\n".join(lines)


def rows_table(groups, rows, classes) -> str:
    head = ["| GPU | Provider | Feed GPU name | VRAM | Tier (as listed) | $/GPU-hr | $/GB VRAM-hr | 100-hr compute-only | 730-hr compute-only | Last verified (UTC) |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    body = []
    for g in groups:
        sel = bucket_rows([x for x in rows if x["_group"] == g], classes)
        for r in sel:
            pg = per_gb(r)
            lv = r.get("last_verified") or ""
            body.append("| " + " | ".join([
                g, vlabel(r), r.get("gpu", ""), f"{r.get('vram_gb')} GB",
                (r.get("tier") or "").replace("|", "/"),
                usd(price(r)), DASH if pg is None else "$" + q(pg, 4),
                usd(price(r) * 100), usd(price(r) * MONTH_HOURS),
                lv[:10] if lv else DASH]) + " |")
        if not sel:
            body.append(f"| {g} | no ranked row | | | | | | | | |")
    return "\n".join(head + body)


def other_table_05(rows_all) -> str:
    lines = ["| GPU variant | Tier | Provider | Feed GPU name | $/GPU-hr | Note |", "|---|---|---|---|---|---|"]
    n = 0
    for g in P05_OTHER:
        for classes, name in BUCKETS:
            for r in bucket_rows([x for x in rows_all if x["_group"] == g and usable(x)], classes):
                lines.append(f"| {g} | {name} | {vlabel(r)} | {r.get('gpu')} | {usd(price(r))} | single-GPU offer; not counted in the H100 PCIe / H100 SXM / H200 rows |")
                n += 1
    multi = [x for x in rows_all if x["_group"] and x.get("gpu_count") != 1 and x.get("tier_class") not in COMMIT_CLASSES]
    note = f"\n\nMulti-GPU instance rows for these GPUs (gpu_count > 1), excluded from all tables above: {len(multi)}."
    if n == 0:
        return "No separate H100 / H200 variant rows in this feed." + note
    return "\n".join(lines) + note


def other_table_06(rows_all) -> str:
    sel = [x for x in rows_all if x["_group"] in P06_MAIN and x.get("tier_class") in COMMIT_CLASSES]
    multi = [x for x in rows_all if x["_group"] in P06_MAIN and x.get("gpu_count") != 1 and x.get("tier_class") not in COMMIT_CLASSES]
    note = f"\n\nMulti-GPU instance rows for L40S / RTX 5090 (gpu_count > 1), excluded from all tables above: {len(multi)}."
    if not sel:
        return "No reserved or dedicated-monthly rows for L40S or RTX 5090 in this feed." + note
    lines = ["| GPU | Provider | Plan type | Plan (as listed) | $/GPU-hr (hourly equivalent) | 730-hr compute-only |", "|---|---|---|---|---|---|"]
    for r in sorted(sel, key=lambda r: (r["_group"], price(r))):
        lines.append(f"| {r['_group']} | {vlabel(r)} | {r.get('tier_class')} | {(r.get('tier') or '').replace('|', '/')} | {usd(price(r))} | {usd(price(r) * MONTH_HOURS)} |")
    return "\n".join(lines) + note


P07_MAIN = ["A100 80 GB PCIe", "A100 80 GB SXM", "A100 80 GB (form factor not stated)", "H100 PCIe", "H100 SXM", "L40S"]
P07_OTHER = ["H100 (form factor not stated)", "H100 NVL"]
P08_MAIN = ["RTX 4090", "RTX 5090", "RTX PRO 6000 Blackwell"]
PRO6000_NAMES = {"RTX PRO 6000", "RTX PRO 6000 Workstation", "RTX PRO 6000 Max-Q", "RTX PRO 6000 Server",
                 "RTX PRO 6000 Blackwell", "RTX PRO 6000 Blackwell Workstation", "RTX PRO 6000 Blackwell Max-Q",
                 "RTX PRO 6000 Blackwell Server"}
LOOKALIKE_6000 = {"RTX 6000 Ada", "RTX A6000", "Quadro RTX 6000"}


def is_share(r) -> bool:
    g = (r.get("gpu") or "").lower()
    return (r.get("kind") == "gpu_share" or "share" in g or "slice" in g or "mig " in g
            or g.endswith(" mig"))


def vram(r):
    try:
        return int(r.get("vram_gb"))
    except (TypeError, ValueError):
        return None


def g07(r):
    gpu, ff = r.get("gpu", ""), r.get("form_factor", "")
    if is_share(r):
        for b, g in (("A100", None), ("H100", "H100 (form factor not stated)"), ("L40S", "L40S")):
            if gpu.startswith(b):
                if b == "A100":
                    return "A100 40 GB" if (vram(r) == 40 or "40 GB" in gpu) else "A100 80 GB (form factor not stated)"
                return g
    if gpu.startswith("A100"):
        if vram(r) == 40:
            return "A100 40 GB"
        if vram(r) != 80:
            return "A100 (VRAM not stated)"
        if gpu == "A100 PCIe" or ff == "PCIe":
            return "A100 80 GB PCIe"
        if gpu == "A100 SXM" or ff == "SXM":
            return "A100 80 GB SXM"
        return "A100 80 GB (form factor not stated)"
    if gpu == "L40S":
        return "L40S"
    h = g05(r)
    return h if h in ("H100 PCIe", "H100 SXM", "H100 (form factor not stated)", "H100 NVL") else None


def g08(r):
    gpu = r.get("gpu", "")
    if gpu in ("RTX 4090", "RTX 5090"):
        return gpu
    if is_share(r):
        for b in ("RTX 4090", "RTX 5090"):
            if gpu.startswith(b):
                return b
        if gpu.startswith("RTX PRO 6000"):
            return "RTX PRO 6000 Blackwell"
    if gpu in PRO6000_NAMES or gpu.startswith("RTX PRO 6000"):
        return "RTX PRO 6000 Blackwell" if vram(r) in (96, None) else "RTX PRO 6000 (unexpected VRAM)"
    if gpu in LOOKALIKE_6000:
        return "lookalike: " + gpu
    return None


def tier_name(tc):
    for classes, name in BUCKETS:
        if tc in classes:
            return name
    return tc


def sep_row(label, r, reason) -> str:
    vr = f"{r.get('vram_gb')} GB" if r.get("vram_gb") else DASH
    n = r.get("gpu_count")
    return (f"| {label} | {tier_name(r.get('tier_class'))} | {vlabel(r)} | {r.get('gpu')} | {vr} | "
            f"{n if n is not None else DASH} | {usd(price(r))} | {reason} |")


SEP_HEAD = ["| Group | Tier / plan | Provider | Feed GPU name | VRAM | GPUs in offer | $/GPU-hr | Why separated |",
            "|---|---|---|---|---|---|---|---|"]


def separated_rows_07(rows_all) -> str:
    out = []
    for r in rows_all:
        g = r["_group"]
        if not g or g == "A100 40 GB":
            continue
        if g in P07_OTHER:
            if usable(r) and r.get("tier_class") not in COMMIT_CLASSES and not is_share(r):
                out.append(sep_row(g, r, "H100 form factor not stated or H100 NVL; not counted in H100 PCIe / SXM"))
            elif r.get("tier_class") in COMMIT_CLASSES:
                out.append(sep_row(g, r, "reserved / monthly plan"))
            continue
        if is_share(r):
            out.append(sep_row(g, r, "shared-GPU slice, not a full GPU"))
        elif r.get("tier_class") in COMMIT_CLASSES:
            out.append(sep_row(g, r, "reserved / monthly plan"))
        elif r.get("gpu_count") != 1:
            out.append(sep_row(g, r, "multi-GPU instance"))
        elif g == "A100 (VRAM not stated)":
            out.append(sep_row(g, r, "A100 VRAM size not stated; not mixed with 40 GB or 80 GB"))
    if not out:
        return "No separated rows for these GPUs in this feed."
    return "\n".join(SEP_HEAD + sorted(out))


def a100_40_table(rows_all) -> str:
    sel = [r for r in rows_all if r["_group"] == "A100 40 GB"]
    if not sel:
        return "No A100 40 GB rows in this feed."
    out = []
    for r in sorted(sel, key=lambda r: (price(r), r["advertiser"])):
        why = []
        if r.get("tier_class") in COMMIT_CLASSES:
            why.append("reserved / monthly plan")
        if r.get("gpu_count") != 1:
            why.append("multi-GPU instance")
        if is_share(r):
            why.append("shared-GPU slice")
        out.append(sep_row("A100 40 GB", r, "; ".join(why) if why else "single-GPU A100 40 GB offer"))
    return "\n".join(SEP_HEAD + out)


def separated_rows_08(rows_all) -> str:
    out = []
    look = {}
    for r in rows_all:
        g = r["_group"]
        if not g:
            continue
        if g.startswith("lookalike: "):
            look[r.get("gpu")] = look.get(r.get("gpu"), 0) + 1
            continue
        if is_share(r):
            out.append(sep_row(g, r, "shared-GPU slice, not a full GPU"))
        elif r.get("tier_class") in COMMIT_CLASSES:
            out.append(sep_row(g, r, "reserved / monthly plan"))
        elif r.get("gpu_count") != 1:
            out.append(sep_row(g, r, "multi-GPU instance"))
        elif g == "RTX PRO 6000 (unexpected VRAM)":
            out.append(sep_row(g, r, "RTX PRO 6000 row without 96 GB; not mixed in"))
    note = ""
    if look:
        note = ("\n\nDifferent GPUs with similar names, excluded from every table on this page: "
                + "; ".join(f"{k} ({v} row" + ("" if v == 1 else "s") + ")" for k, v in sorted(look.items())) + ".")
    if not out:
        return "No separated rows for these GPUs in this feed." + note
    return "\n".join(SEP_HEAD + sorted(out)) + note


def everx_callout(d, rows_all, groups) -> str:
    everx_all = [r for r in d["rates"] if is_everx(r.get("advertiser"))]
    title = "### EverXCloud on this page"
    if not everx_all:
        return (title + "\n\n"
                f"> **EverXCloud: not yet in the Lantern Works feed** (`feed_updated_at` {d['feed_updated_at']}). "
                "Lantern Works has no affiliate or referral link with EverXCloud (no referral). "
                "When EverXCloud rows land in `gpu-prices.json`, the next build adds them "
                "to the tables above, marked \"(no referral)\", and replaces this note with the dated EverXCloud rows.")
    sel = [r for r in rows_all if is_everx(r.get("advertiser")) and r["_group"]]
    lines = [title, "",
             f"EverXCloud rows are in the Lantern Works feed dated `feed_updated_at` **{d['feed_updated_at']}** ({et(d['feed_updated_at'])}). "
             "Lantern Works has no affiliate or referral link with EverXCloud (no referral). EverXCloud rows are also included in the tables above.", ""]
    if not sel:
        lines.append("No EverXCloud rows for the GPUs on this page are in this feed.")
        return "\n".join(lines)
    lines += ["| Group | Tier / plan | Provider | Feed GPU name | VRAM | GPUs in offer | $/GPU-hr | In tier tables? |",
              "|---|---|---|---|---|---|---|---|"]
    for r in sorted(sel, key=lambda r: (str(r["_group"]), price(r))):
        full = (r["_group"] in groups and usable(r) and r.get("tier_class") not in COMMIT_CLASSES and not is_share(r))
        why = "no: different GPU" if r["_group"].startswith("lookalike: ") else "yes" if full else ("no: shared-GPU slice" if is_share(r) else
                                  "no: reserved / monthly plan" if r.get("tier_class") in COMMIT_CLASSES else
                                  "no: multi-GPU instance" if r.get("gpu_count") != 1 else "no: listed separately")
        vr = f"{r.get('vram_gb')} GB" if r.get("vram_gb") else DASH
        gl = r["_group"].split(": ", 1)[1] + " (different GPU, excluded)" if r["_group"].startswith("lookalike: ") else r["_group"]
        lines.append(f"| {gl} | {tier_name(r.get('tier_class'))} | {vlabel(r)} | {r.get('gpu')} | {vr} | {r.get('gpu_count')} | {usd(price(r))} | {why} |")
    return "\n".join(lines)


def feed_state(d, now):
    fu = parse_ts(d["feed_updated_at"])
    age_h = Decimal(str((now - fu).total_seconds())) / Decimal(3600)
    return age_h > STALE_HOURS, age_h


def status_line(d, stale, everx_count) -> str:
    state = "stale (older than 48 h)" if stale else "current (updated within the last 48 h)"
    ex = (f"EverXCloud rows in this feed: {everx_count} (included in the tables)." if everx_count
          else "EverXCloud is not yet in the Lantern Works feed, so no EverXCloud prices appear in the tables.")
    return (f"**Price data:** Lantern Works GPU price feed, `feed_updated_at` **{d['feed_updated_at']}** "
            f"({et(d['feed_updated_at'])}); feed status: {state}. {ex}")


def price_date_note(d, stale) -> str:
    if stale:
        return f"These are **not today's verified prices**; they are the prices recorded in the feed dated {d['feed_updated_at']}."
    return "The feed was updated within the last 48 hours."


def referral_disclosure(d, page_rows) -> str:
    ref_all = sorted({r["advertiser"] for r in d["rates"] if r.get("affiliate") and not is_everx(r["advertiser"])})
    ref_page = sorted({r["advertiser"] for r in page_rows if r.get("affiliate") and not is_everx(r["advertiser"])})
    everx = [r for r in d["rates"] if is_everx(r.get("advertiser"))]
    parts = []
    if ref_all:
        s = f"Some providers in the Lantern Works feed have referral links ({', '.join(ref_all)}), and Lantern Works may earn a commission if you sign up through them."
        if ref_page:
            s += f" On this page, rows from {', '.join(ref_page)} are marked \"(referral)\"."
        else:
            s += " No referral provider appears in the tables on this page."
        s += " Referral status never affects ranking."
        parts.append(s)
    else:
        parts.append("No provider in the current Lantern Works feed is flagged as a referral link.")
    ex = "EverXCloud: Lantern Works has no affiliate or referral link with EverXCloud. EverXCloud is covered independently, and Lantern Works earns no commission on clicks or sign-ups."
    if everx:
        ex += " EverXCloud rows in the tables are marked \"(no referral)\"."
    parts.append(ex)
    parts.append("See the [affiliate disclosure](https://thelanternworks.com/disclosure/).")
    return " ".join(parts)


def feed_freshness(d, stale, everx_rows) -> str:
    """Public feed-freshness metadata for the 'Feed freshness' section (same text as Pulse's refreshed generate_comparisons.py)."""
    ver = d.get("prices_verified_through") or d.get("newest_row_checked_at")
    lines = [f"- Source: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` **{d['feed_updated_at']}** ({et(d['feed_updated_at'])})."]
    if ver:
        lines.append(f"- Prices in this snapshot were verified through {ver} ({et(ver)}).")
    if stale:
        lines.append("- This snapshot is more than 48 hours old, so the prices above are dated snapshot prices, not today's prices.")
    else:
        lines.append("- This snapshot is less than 48 hours old.")
    lines.append("- Each table row shows when that price was last verified on the vendor's page or API. Prices can change after that, so check the vendor page before renting.")
    if everx_rows:
        lines.append(f"- EverXCloud rows in this feed: {everx_rows}. They appear in the tables marked \"(no referral)\".")
    return "\n".join(lines)


GROUPERS = {"p05": g05, "p06": g06, "p07": g07, "p08": g08}
MAINS = {"p05": P05_MAIN, "p06": P06_MAIN, "p07": P07_MAIN, "p08": P08_MAIN}
OTHERS = {"p05": other_table_05, "p06": other_table_06, "p07": separated_rows_07, "p08": separated_rows_08}


def fill_template(template: str, kind: str, d: dict, now: datetime) -> str:
    stale, age_h = feed_state(d, now)
    everx_count = sum(1 for r in d["rates"] if is_everx(r.get("advertiser")))
    rows_all = []
    for r in d["rates"]:
        if r.get("hourly_equiv_usd") is None:
            continue
        rr = dict(r)
        rr["_group"] = GROUPERS[kind](r)
        rows_all.append(rr)
    single = [r for r in rows_all if usable(r) and r.get("tier_class") not in COMMIT_CLASSES]
    if kind in ("p07", "p08"):
        single = [r for r in single if not is_share(r)]
    groups = MAINS[kind]
    page_rows = [r for r in rows_all if r["_group"]]
    vals = {
        "STALE_BANNER": "",  # no stale-feed banner on these pages; freshness is stated in "Feed freshness"
        "FEED_STATUS_LINE": status_line(d, stale, everx_count),
        "FEED_UPDATED_AT": d["feed_updated_at"],
        "FEED_UPDATED_AT_ET": et(d["feed_updated_at"]),
        "PRICE_DATE_NOTE": price_date_note(d, stale),
        "SUMMARY_TABLE": summary_table(groups, single),
        "ONDEMAND_TABLE": rows_table(groups, single, BUCKETS[0][0]),
        "SPOT_TABLE": rows_table(groups, single, BUCKETS[1][0]),
        "COMMUNITY_TABLE": rows_table(groups, single, BUCKETS[2][0]),
        "OTHER_VARIANTS_TABLE": OTHERS[kind](rows_all),
        "A100_40GB_TABLE": a100_40_table(rows_all) if kind == "p07" else "",
        "EVERX_CALLOUT": everx_callout(d, rows_all, groups) if kind in ("p07", "p08") else "",
        "REFERRAL_DISCLOSURE": referral_disclosure(d, page_rows),
        "FEED_FRESHNESS": feed_freshness(d, stale, everx_count),
    }
    unknown = sorted({t for t in TOKEN_RE.findall(template) if t not in vals})
    if unknown:
        raise ScaffoldError(f"relaunch template {kind}: unknown tokens {unknown}")
    out = TOKEN_RE.sub(lambda m: vals[m.group(1)], template)
    out = re.sub(r"\n\n\n+", "\n\n", out)
    return out


# --------------------------------------------------------------------------- EverXCloud comparison (Pulse 03), built from the live feed
# Ported from the comparison builder behind the cleared 2026-12-24 copy, so the page matches that copy for the
# same feed snapshot and is rebuilt from api/v1/gpu-prices.json on every generate_seo_pages.py run.

# (display name, canonical_model, LW gpu names allowed (None = any), vram)
EX_COMP = [
 ("H100 PCIe", "H100", ["H100 PCIe"], 80), ("H100 SXM", "H100", ["H100 SXM"], 80),
 ("H200", "H200", None, 141), ("H200 NVL", "H200 NVL", None, 141),
 ("B200", "B200", None, 180), ("B300", "B300", None, 288),
 ("A100 PCIe", "A100", ["A100 PCIe"], 80), ("A100 SXM", "A100", ["A100 SXM"], 80),
 ("A100 PCIe", "A100", ["A100 PCIe"], 40), ("A100 SXM", "A100", ["A100 SXM"], 40),
 ("L40S", "L40S", None, 48), ("L40", "L40", None, 48), ("L4", "L4", None, 24),
 ("RTX 3090", "RTX 3090", None, 24), ("RTX 4090", "RTX 4090", None, 24),
 ("RTX A6000", "RTX A6000", None, 48), ("RTX PRO 6000 Blackwell", "RTX PRO 6000", None, 96),
 ("RTX 6000 Ada", "RTX 6000 Ada", None, 48), ("A10", "A10", None, 24), ("A40", "A40", None, 48),
 ("GH200", "GH200", None, 96), ("RTX A4000", "RTX A4000", None, 16), ("Quadro RTX 6000", "Quadro RTX 6000", None, 24),
]
EX_NAME = {"RTX PRO 6000 Blackwell": ["RTX PRO 6000", "RTX PRO 6000 Blackwell"]}




def _ex_matches(r, name, canon, gpus, vram, everx):
    if r.get("hourly_equiv_usd") is None or r.get("gpu_count") != 1:
        return False
    if everx:
        names = EX_NAME.get(name, [name])
        if r.get("gpu") not in names:
            return False
    else:
        if r.get("canonical_model") != canon:
            return False
        if gpus is not None and r.get("gpu") not in gpus:
            return False
    return r.get("vram_gb") == vram


def _ex_label(r):
    v = r["advertiser"]
    return f"{v} (referral)" if r.get("affiliate") and not is_everx(r.get("advertiser")) else v


def _ex_peer_cell(rows):
    if not rows:
        return "no ranked row"
    rows = sorted(rows, key=lambda r: (dec(r["hourly_equiv_usd"]), r["advertiser"]))
    c = rows[0]
    ties = sorted({_ex_label(x) for x in rows if dec(x["hourly_equiv_usd"]) == dec(c["hourly_equiv_usd"])})
    n = len(rows)
    return f"{usd(c['hourly_equiv_usd'])} {' / '.join(ties)} ({c['gpu']}, {c['vram_gb']} GB); {n} row" + ("s" if n != 1 else "")


def _ex_cell(rows, region=False):
    if not rows:
        return "not listed"
    rows = sorted(rows, key=lambda r: dec(r["hourly_equiv_usd"]))
    c = rows[0]
    s = usd(c["hourly_equiv_usd"])
    if region and c.get("region") and c.get("region") != "unknown":
        s += f" ({c['region']})"
    return s


def build_everx_compare_md(d: dict) -> str:
    fu = d["feed_updated_at"]
    rates = d["rates"]
    ex_all = [r for r in rates if is_everx(r.get("advertiser"))]
    peers = [r for r in rates if not is_everx(r.get("advertiser"))]
    ex_checked = sorted({r.get("last_verified") for r in ex_all if r.get("last_verified")})
    ex_ref = any(r.get("affiliate") for r in ex_all)
    ref_vendors = sorted({r["advertiser"] for r in rates if r.get("affiliate") and not is_everx(r.get("advertiser"))})

    od_rows, spot_rows, used_ref = [], [], set()
    lower = {"EverXCloud Premium on-demand": [], "EverXCloud Marketplace on-demand": [], "EverXCloud Marketplace spot": []}
    for name, canon, gpus, vram in EX_COMP:
        exm = [r for r in ex_all if _ex_matches(r, name, canon, gpus, vram, True)]
        if not exm:
            continue  # only compare GPUs that EverXCloud has in this snapshot
        prem = [r for r in exm if r["tier_class"] == "on-demand" and "premium" in (r.get("tier") or "").lower()]
        mk = [r for r in exm if r["tier_class"] == "marketplace"]
        pm = [r for r in peers if _ex_matches(r, name, canon, gpus, vram, False)]
        p_od = [r for r in pm if r["tier_class"] == "on-demand"]
        p_cm = [r for r in pm if r["tier_class"] in ("community", "marketplace")]
        cm_txt = _ex_peer_cell(p_cm)
        if p_cm:
            lo = min(p_cm, key=lambda r: dec(r["hourly_equiv_usd"]))
            cm_txt += f" [{lo['tier_class']}]"
        for grp in p_od + p_cm:
            if grp.get("affiliate"):
                used_ref.add(grp["advertiser"])
        od_rows.append(f"| {name} {vram} GB | {_ex_cell(prem)} | {_ex_cell(mk, True)} | {_ex_peer_cell(p_od)} | {cm_txt} |")
        if prem and p_od:
            a = min(dec(r["hourly_equiv_usd"]) for r in prem); b = min(dec(r["hourly_equiv_usd"]) for r in p_od)
            if a < b:
                lower["EverXCloud Premium on-demand"].append(f"{name} {vram} GB")
        if mk and p_cm:
            a = min(dec(r["hourly_equiv_usd"]) for r in mk); b = min(dec(r["hourly_equiv_usd"]) for r in p_cm)
            if a < b:
                lower["EverXCloud Marketplace on-demand"].append(f"{name} {vram} GB")
        sp = [r for r in exm if r["tier_class"] == "interruptible"]
        if sp:
            p_sp = [r for r in pm if r["tier_class"] == "interruptible"]
            for grp in p_sp:
                if grp.get("affiliate"):
                    used_ref.add(grp["advertiser"])
            spot_rows.append(f"| {name} {vram} GB | {_ex_cell(sp, True)} | {_ex_peer_cell(p_sp)} |")
            if p_sp:
                a = min(dec(r["hourly_equiv_usd"]) for r in sp); b = min(dec(r["hourly_equiv_usd"]) for r in p_sp)
                if a < b:
                    lower["EverXCloud Marketplace spot"].append(f"{name} {vram} GB")

    # fees table from vendors[].extras (same snapshot)
    fee_names = ["EverXCloud"] + sorted({r["advertiser"] for r in rates if r["advertiser"] in ("RunPod", "Lambda", "Hyperstack", "Thunder Compute", "Massed Compute")})
    fee_lines = ["| Provider | Data transfer (egress) | Storage notes | Source date |", "|---|---|---|---|"]
    vmap = {v["vendor"]: v for v in d.get("vendors", [])}
    for vn in fee_names:
        v = vmap.get(vn)
        if not v:
            continue
        ex = v.get("extras") or {}
        eg, st = ex.get("egress") or {}, ex.get("storage") or {}
        nm = vn + (" (referral)" if vn in ref_vendors else "") + (" (no referral)" if vn == "EverXCloud" else "")
        dates = sorted({(x.get("checked_at") or "")[:10] for x in (eg, st) if x.get("checked_at")})
        fee_lines.append(f"| {nm} | {(eg.get('text') or 'Not recorded').replace('|', '/')} | {(st.get('text') or 'Not recorded').replace('|', '/')} | Lantern Works feed vendor extras, checked {', '.join(dates) if dates else 'date not recorded'} |")

    n_ex = len(ex_all)
    ex_checked_txt = ", ".join(f"{c} ({et(c)})" for c in ex_checked) if ex_checked else "not recorded"
    lower_txt = []
    for k, v in lower.items():
        lower_txt.append(f"- **{k}:** " + (f"lower listed price than the lowest other tracked provider in the same bucket for {', '.join(v)}." if v else "not lower than the lowest other tracked provider in any matched bucket."))

    # notes computed from this snapshot (same wording as the cleared 2026-12-24 copy when the feed matches it)
    notes = []
    listed = set()
    matched_ex = set()
    for name, canon, gpus, vram in EX_COMP:
        exm = [r for r in ex_all if _ex_matches(r, name, canon, gpus, vram, True)]
        if exm:
            listed.add(name)
            matched_ex.update(id(r) for r in exm)
    b300_other = sorted({(r["advertiser"], r.get("vram_gb")) for r in peers
                         if r.get("canonical_model") == "B300" and r.get("vram_gb") not in (None, 288)
                         and r.get("hourly_equiv_usd") is not None})
    for vend in sorted({v for v, _ in b300_other}):
        sizes = sorted({g for v, g in b300_other if v == vend})
        size_txt = " and ".join(f"{g} GB" for g in sizes) if len(sizes) < 3 else ", ".join(f"{g} GB" for g in sizes[:-1]) + f" and {sizes[-1]} GB"
        vend_short = vend.split(" (")[0]
        notes.append(f"- B300: {vend_short} lists a B300 row at {size_txt}, which is not matched to the 288 GB rows here.")
    if "RTX PRO 6000 Blackwell" in listed:
        notes.append('- RTX PRO 6000: other providers list "RTX PRO 6000", "RTX PRO 6000 Workstation", "RTX PRO 6000 Max-Q" and '
                     '"RTX PRO 6000 Server" rows (all 96 GB). The cell shows the lowest row and its feed GPU name.')
    mk_names = {r.get("gpu") for r in ex_all if r.get("tier_class") in ("marketplace", "interruptible")}
    absent = [g for g in ("RTX 4090", "RTX 5090") if g not in mk_names]
    if len(absent) == 2:
        notes.append("- EverXCloud Marketplace RTX 4090 and RTX 5090 are not in this snapshot.")
    elif absent:
        notes.append(f"- EverXCloud Marketplace {absent[0]} is not in this snapshot.")
    unmatched = sorted({f"{r.get('gpu')} ({r.get('vram_gb')} GB)" for r in ex_all
                        if id(r) not in matched_ex and r.get("hourly_equiv_usd") is not None and r.get("gpu_count") == 1})
    if unmatched:
        notes.append(f"- EverXCloud rows not matched to a comparison row on this page: {', '.join(unmatched)}.")
    notes.append("- Only GPUs that EverXCloud has in this snapshot are listed.")
    prem_spot = [r for r in ex_all if r.get("tier_class") == "interruptible" and "premium" in (r.get("tier") or "").lower()]
    prem_spot_note = ("EverXCloud Premium has no spot rows in this snapshot." if not prem_spot
                      else "EverXCloud Premium spot rows are not compared in this table.")

    spot_section = ("| GPU | EverXCloud Marketplace spot (no referral) | Other providers: cheapest single-GPU interruptible (spot) |\n|---|---|---|\n" + "\n".join(spot_rows)) if spot_rows else "No EverXCloud spot rows are in this snapshot."

    out = f'''---
title: "EverXCloud vs other GPU cloud providers: prices compared (Lantern Works feed, {parse_ts(fu).strftime("%b %-d, %Y")})"
meta_description: "EverXCloud Premium and Marketplace GPU prices compared with other tracked providers' on-demand, spot and community/marketplace rates, all from the Lantern Works GPU price feed dated {fu}."
h1: "EverXCloud vs other GPU cloud providers"
---

# EverXCloud vs other GPU cloud providers

**Price data:** all prices on this page, for EverXCloud and for the other providers, come from one snapshot of the Lantern Works GPU price feed ([gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json)), `feed_updated_at` **{fu}** ({et(fu)}). The EverXCloud rows in that snapshot were last verified {ex_checked_txt}. Because every price comes from the same snapshot, the columns can be compared directly. Prices change, so check the vendor page before you buy.

## How to read the tables

- Prices are USD per GPU-hour for a single GPU. Multi-GPU rows are excluded.
- **On-demand, spot/interruptible, and community/marketplace rows are never compared with each other.** EverXCloud Premium and EverXCloud Marketplace are also kept separate, as EverXCloud's own feed asks.
- EverXCloud listed prices include tax where applicable. Other providers' feed rates are GPU-hour price only and exclude taxes, so for some buyers the tax treatment differs.
- Matching: same GPU model and same VRAM. For H100 and A100, only rows whose GPU name states PCIe or SXM are matched to the PCIe or SXM row. Rows named just "H100" or "A100" (form factor not stated) are not assigned to either.
- The other-provider columns exclude EverXCloud and show the lowest ranked single-GPU row in that bucket, the provider, and how many ranked rows were in that cell.
- "Cheapest" on this page means cheapest among tracked providers, not the whole market.
- EverXCloud rows in the feed: {n_ex}. EverXCloud is covered independently: Lantern Works has no affiliate or referral link with EverXCloud.

## On-demand

| GPU (VRAM) | EverXCloud Premium on-demand (no referral) | EverXCloud Marketplace on-demand (no referral) | Other providers: cheapest single-GPU on-demand | Other providers: cheapest community / marketplace row (not on-demand) |
|---|---|---|---|---|
''' + "\n".join(od_rows) + f'''

Notes:

''' + "\n".join(notes) + f'''

**Lower listed price in the same snapshot, bucket by bucket:**

''' + "\n".join(lower_txt) + f'''

A lower listed hourly price does not include storage, egress, taxes or interruption risk. See the fees table below.

## Spot / interruptible

{spot_section}
''' + f'''

EverXCloud spot rows are Marketplace interruptible offers, which can be stopped at any time without notice and are billed until stopped (Lantern Works feed vendor extras for EverXCloud, checked {ex_checked[0][:10] if ex_checked else 'date not recorded'}). {prem_spot_note}

## Fees and terms side by side

''' + "\n".join(fee_lines) + f'''

These statements come from the `vendors[].extras` records in the same Lantern Works feed snapshot (`feed_updated_at` {fu}), each with its own checked date. EverXCloud's own FAQ (read 2026-12-24) says there is "no charge for data transfer into or out of your instances", that local disk is included, and that optional persistent volumes are billed separately at the price shown in the Portal.

## Referral disclosure

Some providers in the Lantern Works feed have referral links ({', '.join(ref_vendors)}), and Lantern Works may earn a commission if you sign up through them. Referral status never affects ranking. Rows from those providers are marked "(referral)" above. **EverXCloud:** Lantern Works has no affiliate or referral link with EverXCloud. EverXCloud is covered independently, and Lantern Works earns no commission on clicks or sign-ups; EverXCloud links are direct links{"" if not ex_ref else " (feed flag differs: check)"}. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## Sources

- Lantern Works GPU price feed: [https://thelanternworks.com/api/v1/gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), `feed_updated_at` {fu}, snapshot date {parse_ts(fu).strftime("%Y-%m-%d")}. Licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); attribution: Lantern Works (https://thelanternworks.com).
- EverXCloud terms: [FAQ](https://everxcloud.ai/en/faq), [Interruptible terms](https://everxcloud.ai/en/legal/interruptible), [SLA](https://everxcloud.ai/en/legal/sla), read 2026-12-24.
- Found a wrong price? [Report it](https://thelanternworks.com/report-price/).
'''
    return out


def everx_vendor_feed_values(d: dict) -> dict:
    """Live Lantern Works feed figures for the {{LW_*}} / {{EVERX_*}} tokens in the cleared EverXCloud vendor copy."""
    rates = d.get("rates") or []
    ex = [r for r in rates if is_everx(r.get("advertiser"))]
    counts: dict = {}
    for r in ex:
        counts[r.get("tier_class")] = counts.get(r.get("tier_class"), 0) + 1
    known = (("on-demand", "on-demand"), ("marketplace", "marketplace"), ("interruptible", "interruptible"))
    parts = [f"{counts[k]} {label}" for k, label in known if counts.get(k)]
    other = sum(v for k, v in counts.items() if k not in {k for k, _ in known})
    if other:
        parts.append(f"{other} other")
    return {
        "LW_FEED_UPDATED_AT": d["feed_updated_at"],
        "LW_FEED_UPDATED_AT_ET": et(d["feed_updated_at"]),
        "LW_RANKED_ROWS": str(len(rates)),
        "LW_VENDOR_COUNT": str(len({r.get("advertiser") for r in rates})),
        "EVERX_FEED_ROWS": str(len(ex)),
        "EVERX_FEED_TIER_BREAKDOWN": ", ".join(parts) if parts else "no tier breakdown",
    }


# --------------------------------------------------------------------------- markdown -> HTML


def split_front_matter(md: str) -> tuple[dict, str]:
    meta: dict = {}
    if md.startswith("---\n"):
        end = md.find("\n---", 4)
        if end != -1:
            for line in md[4:end].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"')
            md = md[end + 4:].lstrip("\n")
    return meta, md


def strip_draft_header(md: str) -> tuple[str, str]:
    """Remove the H1 and Pulse's draft header lines; return (h1, body)."""
    lines = md.splitlines()
    h1 = ""
    out = []
    for line in lines:
        if not h1 and line.startswith("# "):
            h1 = line[2:].strip()
            continue
        if re.match(r"^\*\*(Proposed slug|Slug|Status|Title tag \(proposed\)|Meta description \(proposed\)):\*\*", line):
            continue
        out.append(line)
    return h1, "\n".join(out).strip("\n")


def strip_draft_refresh_instructions(md: str) -> str:
    """Drop Pulse's 'To refresh, run:' block that names its offline generator script."""
    md = re.sub(r"\nTo refresh, run:\n+```.*?```\n+(The script refills[^\n]*\n)?", "\n", md, flags=re.S)
    return md


def md_to_html(gen, md: str) -> str:
    import reports_page
    md = re.sub(r"<!--.*?-->", "", md, flags=re.S)
    blocks: list[str] = []
    cur: list[str] = []
    mode = None

    def flush():
        nonlocal cur, mode
        if not cur:
            return
        if mode == "quote":
            inner = "\n".join(re.sub(r"^>\s?", "", x) for x in cur)
            blocks.append("<blockquote>\n  " + md_to_html(gen, inner) + "\n  </blockquote>")
        elif mode == "ol":
            items = [re.sub(r"^\s*\d+\.\s+", "", x) for x in cur]
            blocks.append("<ol>" + "".join(f"<li>{reports_page.inline(gen, x)}</li>" for x in items) + "</ol>")
        elif mode == "fence":
            code = "\n".join(cur)
            blocks.append(f"<pre><code>{gen.esc(code)}</code></pre>")
        else:
            chunk = "\n".join(cur)
            # reports_page.render maps '#'->h2, '##'->h3 ...; shift headings up one so '##' is h2.
            chunk = re.sub(r"^(#{2,4})(\s)", lambda m: m.group(1)[1:] + m.group(2), chunk, flags=re.M)
            blocks.append(reports_page.render(gen, chunk))
        cur, mode = [], None

    in_fence = False
    for line in md.splitlines():
        if line.startswith("```"):
            if in_fence:
                flush()
                in_fence = False
            else:
                flush()
                in_fence = True
                mode = "fence"
            continue
        if in_fence:
            cur.append(line)
            continue
        if line.startswith(">"):
            m = "quote"
        elif re.match(r"^\s*\d+\.\s+", line):
            m = "ol"
        else:
            m = "prose"
        if m != mode:
            flush()
            mode = m
        cur.append(line)
    flush()
    return "\n  ".join(b for b in blocks if b)


# --------------------------------------------------------------------------- page assembly


def build_clock(feed: dict) -> datetime:
    raw = os.environ.get("LW_AVAIL_NOW") or feed.get("feed_updated_at")
    return parse_ts(raw)


def breadcrumb_ld(items: list[tuple[str, str]]) -> str:
    data = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": u} for i, (n, u) in enumerate(items)]}
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def related_html(base: str, page: dict, active: dict[str, dict]) -> str:
    links = []
    for sid in page.get("related") or []:
        other = active.get(sid)
        if other:
            links.append(f'<li><a href="{base}/{other["path"]}/">{html.escape(other["link_text"])}</a></li>')
    hub = f'<li><a href="{base}/compare/">All comparisons</a></li>' if page["path"].startswith("compare/") else \
        f'<li><a href="{base}/reports/vendors/">All vendor sample reports</a></li>'
    return "  <h2>Related pages</h2>\n  <ul>" + "".join(links) + hub + "</ul>\n"


def price_block(page: dict, feed: dict) -> str:
    """Machine-readable lw-price-block (price-block/1) for compare pages, same shape as the vendor-vs-vendor pages.
    Only rows with both source_url and checked_at are listed."""
    kind = page.get("kind")
    items = []
    for r in feed.get("rates") or []:
        if r.get("hourly_equiv_usd") is None:
            continue
        if kind:
            if not GROUPERS[kind](r):
                continue
        elif not is_everx(r.get("advertiser")) and page["id"] == "everxcloud-compare":
            pass  # comparison page lists EverXCloud rows and the other providers' rows for the same GPUs
        checked = r.get("checked_at") or r.get("verified_at")
        if not r.get("source_url") or not checked:
            continue
        item = {"model": r.get("gpu"), "vendor": r.get("advertiser"), "tier": r.get("tier"),
                "form_factor": r.get("form_factor") or "not stated", "usd_per_hr": float(dec(r["hourly_equiv_usd"])),
                "quote_currency": r.get("quote_currency") or "USD", "checked_at": checked, "source_url": r["source_url"]}
        items.append(item)
    if page["id"] == "everxcloud-compare":
        models = {i["model"] for i in items if is_everx(i["vendor"])}
        base = lambda m: str(m or "").split(" ")[0]
        keep = {base(m) for m in models}
        items = [i for i in items if is_everx(i["vendor"]) or base(i["model"]) in keep]
    items.sort(key=lambda i: (str(i["model"]), i["usd_per_hr"], str(i["vendor"])))
    data = {"schema": "lantern-works-price-block/1", "feeds": [f"{BASE}/api/v1/gpu-prices.json"],
            "mcp": "compare_gpu_prices (brief mode)", "items": items}
    return '<script type="application/json" id="lw-price-block">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def render_page_html(gen, page: dict, h1: str, title: str, desc: str, body_md: str, active: dict, feed: dict | None = None) -> str:
    base = gen.BASE
    url = f"{base}/{page['path']}/"
    if page["path"].startswith("compare/"):
        crumbs = [("Home", f"{base}/"), ("Comparisons", f"{base}/compare/"), (h1, url)]
        crumb_html = (f'  <nav aria-label="Breadcrumb" class="crumbs"><a href="{base}/">Home</a> › '
                      f'<a href="{base}/compare/">Comparisons</a> › {gen.esc(h1)}</nav>\n')
    else:
        crumbs = [("Home", f"{base}/"), ("Reports", f"{base}/reports/"), ("Vendor sample reports", f"{base}/reports/vendors/"), (h1, url)]
        crumb_html = (f'  <p class="crumbs"><a href="{base}/">Home</a> · <a href="{base}/reports/">Reports</a> · '
                      f'<a href="{base}/reports/vendors/">Vendor sample reports</a> · {gen.esc(h1)}</p>\n')
    body = (MARKER + "\n" + crumb_html + "  <main>\n" + f"  <h1>{gen.esc(h1)}</h1>\n  " + md_to_html(gen, body_md) + "\n"
            + related_html(base, page, active) + "  </main>\n  "
            + ((price_block(page, feed) + "\n  ") if feed is not None and page["path"].startswith("compare/") else "")
            + breadcrumb_ld(crumbs) + "\n")
    out = gen.page_shell(title, desc, url, body)
    if PERSONAL_RE.search(_repo_links.strip_public_repo_urls(out)):
        raise ScaffoldError(f"personal or private path leaked into {page['path']}")
    if DRAFT_RE.search(body):
        raise ScaffoldError(f"draft marker left in {page['path']}; refusing to publish unreviewed copy")
    visible = html.unescape(re.sub(r"<[^>]+>", " ", out))
    hit = BOT_RE.search(visible) or BOT_RE.search(out)
    if hit:
        raise ScaffoldError(f"internal bot name {hit.group(0)!r} in {page['path']}; refusing to publish")
    return out


def check_cleared_copy_source(page: dict, path: Path) -> None:
    """Refuse draft markers or internal bot names in a cleared copy file, even when the page body is rebuilt from the feed."""
    _, raw = split_front_matter(path.read_text(encoding="utf-8"))  # front matter carries Pulse's draft status line
    raw = strip_draft_header(raw)[1]
    if DRAFT_RE.search(raw):
        raise ScaffoldError(f"draft marker left in {page['path']} copy; refusing to publish unreviewed copy")
    hit = BOT_RE.search(raw)
    if hit:
        raise ScaffoldError(f"internal bot name {hit.group(0)!r} in {page['path']} copy; refusing to publish")


def copy_page_parts(page: dict, path: Path, feed: dict | None = None) -> tuple[str, str, str, str]:
    if (page["id"] == "everxcloud-compare" and feed is not None
            and "lantern_works_feed_updated_at" in split_front_matter(path.read_text(encoding="utf-8"))[0]):
        # Rebuilt from the live feed on every build; the cleared copy file stays the publication gate.
        check_cleared_copy_source(page, path)
        meta, md = split_front_matter(build_everx_compare_md(feed))
        h1, body = strip_draft_header(md)
        return meta.get("h1") or h1, meta["title"], meta["meta_description"], body
    meta, md = split_front_matter(path.read_text(encoding="utf-8"))
    if page["id"] == "everxcloud-vendor" and feed is not None:
        vals = everx_vendor_feed_values(feed)

        def fill(t: str) -> str:
            return TOKEN_RE.sub(lambda m: vals.get(m.group(1), m.group(0)), t)
        meta = {k: fill(v) for k, v in meta.items()}
        md = fill(md)
    h1, body = strip_draft_header(md)
    h1 = meta.get("h1") or h1 or page["h1"]
    title = page.get("title") or meta.get("title") or h1
    desc = page.get("meta_description") or meta.get("meta_description") or title
    return h1, title, desc, strip_draft_refresh_instructions(body)


def template_page_parts(page: dict, root: Path, feed: dict, now: datetime) -> tuple[str, str, str, str]:
    tpl = (root / page["template"]).read_text(encoding="utf-8")
    filled = fill_template(tpl, page["kind"], feed, now)
    h1, body = strip_draft_header(filled)
    return h1 or page["h1"], page["title"], page["meta_description"], strip_draft_refresh_instructions(body)


def _remove_if_scaffold(path: Path) -> None:
    idx = path / "index.html"
    if idx.is_file() and MARKER in idx.read_text(encoding="utf-8"):
        shutil.rmtree(path)


def write_all(gen, root: Path | None = None, registry_path: Path | None = None, now: datetime | None = None) -> list[str]:
    """Write active relaunch pages. Returns sitemap paths (compare pages also join the /compare/ hub automatically)."""
    root = Path(root or gen.ROOT)
    reg_path = registry_path or (root / "data" / "relaunch" / "pages.json")
    if not reg_path.is_file():
        return []
    registry = load_registry(reg_path)
    feed = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"), parse_float=Decimal)
    now = now or build_clock(feed)
    states = {p["id"]: page_state(p, feed, root) for p in registry["pages"]}
    active = {p["id"]: p for p in registry["pages"] if states[p["id"]] != "inactive"}
    paths: list[str] = []
    for page in registry["pages"]:
        state = states[page["id"]]
        dest = root / page["path"]
        if state == "inactive":
            if page["render"] != "vendor" or not everx_in_feed(feed):
                _remove_if_scaffold(dest)
            continue
        if state == "vendor_report":
            if not (dest / "index.html").is_file():
                raise ScaffoldError(f"{page['path']}: EverXCloud is in the feed but its vendor sample report was not generated")
            paths.append(page["path"])  # already in the sitemap via vendor_sample_reports; harmless duplicate avoided below
            continue
        if state in ("copy", "vendor_copy"):
            h1, title, desc, body = copy_page_parts(page, _cleared_copy(page, root), feed)
        else:
            h1, title, desc, body = template_page_parts(page, root, feed, now)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "index.html").write_text(render_page_html(gen, page, h1, title, desc, body, active, feed), encoding="utf-8")
        paths.append(page["path"])
    llms_update(root, registry, active)
    # /reports/vendors/everxcloud/ is already listed by vendor_sample_reports.write_all (sample report or cleared copy).
    return [p for p in paths if p != "reports/vendors/everxcloud"]


def llms_update(root: Path, registry: dict, active: dict) -> None:
    """List active relaunch compare pages in llms.txt (GPU section when the page has a GPU price block).
    A relaunch entry is removed when its page is inactive, so the list matches the pages on disk."""
    path = root / "llms.txt"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    pages = [p for p in registry["pages"] if p["path"].startswith("compare/")]
    for p in pages:
        slug = p["path"].split("/", 1)[1]
        text = re.sub(rf"^- \[{re.escape(slug)}\]\({re.escape(BASE)}/{re.escape(p['path'])}/\)[^\n]*\n", "", text, flags=re.M)
    for p in pages:
        if p["id"] not in active or not (root / p["path"] / "index.html").is_file():
            continue
        page_html = (root / p["path"] / "index.html").read_text(encoding="utf-8")
        gpu = ('id="lw-price-block">' in page_html
               and "compare_gpu_prices" in page_html.split('id="lw-price-block">', 1)[1].split("</script>", 1)[0])
        slug = p["path"].split("/", 1)[1]
        if gpu:
            line = f"- [{slug}]({BASE}/{p['path']}/): GPU price block (model, vendor, usd_per_hr, checked_at, source_url)\n"
            head = "## GPU comparison pages\n"
        else:
            line = f"- [{slug}]({BASE}/{p['path']}/)\n"
            head = "## Tool and API comparison pages\n"
        if head not in text:
            continue
        pos = text.index(head) + len(head)
        while True:
            nl = text.find("\n", pos)
            cur = text[pos:nl + 1] if nl != -1 else ""
            m = re.match(r"- \[([^\]]+)\]", cur)
            if not m or m.group(1).lower() > slug:
                break
            pos = nl + 1
        text = text[:pos] + line + text[pos:]
    path.write_text(text, encoding="utf-8")


def vendor_hub_extra(root: Path | None = None) -> str:
    """Optional hub note; unused while inactive."""
    return ""
