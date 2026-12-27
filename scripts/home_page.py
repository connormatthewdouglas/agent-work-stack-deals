"""Homepage: GPU price comparison for agents, refreshed regularly, with each price's age shown. Everything numeric is computed from the feed
(core.gpu.build_rates over deals.json + data/gpu_pricing/), and a small script refreshes the spread from
/api/v1/gpu-prices.json in the browser. The deals directory lives at /deals/ (old /?q=… and /#cat-… links
are forwarded there)."""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.availability_rate import overlay_published_rates, rate_phrase, zero_of_n_phrase  # noqa: E402
HERO = "Find the cheapest GPU rental, compared across tracked providers"
IDENTITY = (
    "Lantern Works tracks GPU rental prices from cloud providers, links each one to the vendor's own page, "
    "and shows how old every price is. Agents can query the same data through a free JSON API and MCP server."
)
TITLE = "Cheapest GPU prices, {checked_short} | Lantern Works"  # dated, never "today" (SEO audit 6.1)
DESC = ("Cheapest H100, A100 and RTX 4090 rentals ({checked_short}), compared across tracked cloud providers. "
        "Each price links the vendor and shows its age.")
SPREAD = (("h100", "H100"), ("a100", "A100"), ("rtx-4090", "RTX 4090"))
# Canonical series memory (same figures as scripts/gpu_index.py INDEX_GPUS). When a
# family lists more than one stated VRAM size, the homepage row keeps only this size
# so an A100 40GB is never the "cheapest A100" and is never mixed into the median.
SERIES_VRAM = {"h100": 80, "a100": 80, "rtx-4090": 24}
INSTALL_UVX = "uvx lantern-works-deals-mcp"
INSTALL_PIP = "pip install lantern-works-deals-mcp"


def gpu_mem_label(r: dict) -> str:
    """Name the memory size when it is stated and not already in the GPU name."""
    g = r.get("gpu") or ""
    v = r.get("vram_gb")
    if v and f"{v}GB" not in g.replace(" ", ""):
        return f"{g} {v}GB"
    return g


def unmix_family_vram(slug: str, rows: list[dict]) -> list[dict]:
    """Do not mix distinct stated memory sizes in one family headline (A100 40GB vs 80GB).

    One stated size: keep only that size (unknown VRAM is not assumed to match).
    Several stated sizes: keep the canonical series size when present, else the largest.
    No stated sizes: leave the rows unchanged.
    """
    stated = [r for r in rows if r.get("vram_gb") is not None]
    sizes = {r["vram_gb"] for r in stated}
    if not sizes:
        return rows
    if len(sizes) == 1:
        keep = next(iter(sizes))
    else:
        canon = SERIES_VRAM.get(slug)
        keep = canon if canon in sizes else max(sizes)
    return [r for r in rows if r.get("vram_gb") == keep]


def _eligibility_js() -> str:
    sys.path.insert(0, str(ROOT / "scripts")) if str(ROOT / "scripts") not in sys.path else None
    from embed_page import eligibility_js  # noqa: E402
    return eligibility_js()


def spread(rates: list[dict]) -> list[dict]:
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    sys.path.insert(0, str(ROOT / "scripts")) if str(ROOT / "scripts") not in sys.path else None
    from core.money import usd  # noqa: E402
    from core.gpu import family_of
    from gpu_pages import headline_eligible  # noqa: E402
    out = []
    for slug, name in SPREAD:
        oos = lambda r: isinstance(r.get("availability"), dict) and r["availability"].get("in_stock") is False
        # Same rule as compare/estimate (#163): core.data_age.lead_key, fresh on-demand first.
        from core.data_age import lead_key
        rs = [r for r in rates if family_of(r["gpu"]) == slug and r.get("hourly_equiv_usd") is not None
              and headline_eligible(r)]
        rs = unmix_family_vram(slug, rs)
        rs = sorted(rs, key=lambda r: (*lead_key(r, prefer_on_demand=True), oos(r), r["hourly_equiv_usd"], r["advertiser"], r["gpu"]))
        if not rs:
            continue
        lo = next((r for r in rs if not oos(r)), rs[0])
        in_stock = [r for r in rs if not oos(r)]
        od = lambda r: (r.get("tier_class") or "on-demand") == "on-demand"
        fresh = lambda r: not lead_key(r, prefer_on_demand=True)[0]
        od_stock = [r for r in in_stock if od(r)]
        fresh_od = [r for r in od_stock if fresh(r)]
        universe = ([r for r in rs if od(r) and fresh(r)] if fresh_od
                    else ([r for r in rs if od(r)] if od_stock else rs))
        stat_rows = fresh_od or od_stock or in_stock or rs
        skipped = next((r for r in universe if oos(r) and r["hourly_equiv_usd"] < lo["hourly_equiv_usd"]), None)
        caveat = ""
        if skipped is not None:
            ca = skipped["availability"].get("checked_at")
            zero = zero_of_n_phrase(skipped.get("availability_rate_7d"))
            caveat = (f'{skipped["advertiser"]} {usd(skipped["hourly_equiv_usd"])} '
                      + (zero or "out of stock when checked")
                      + (f" at {ca}" if ca and not zero else (f" (last check {ca})" if ca and zero else "")))
        vals = sorted(r["hourly_equiv_usd"] for r in stat_rows)
        n_oos = len(universe) - len(stat_rows)
        excluded = [r for r in universe if r not in stat_rows]
        zeros = [zero_of_n_phrase(r.get("availability_rate_7d")) for r in excluded]
        if n_oos and zeros and all(zeros):
            oos_n_label = f"{n_oos} not observed in stock in trailing checks, excluded"
        elif n_oos:
            oos_n_label = f"{n_oos} out of stock excluded"
        else:
            oos_n_label = ""
        sizes = {r.get("vram_gb") for r in rs if r.get("vram_gb") is not None}
        display = name
        if len(sizes) == 1:
            v = next(iter(sizes))
            if f"{v}GB" not in name.replace(" ", ""):
                display = f"{name} {v}GB"
        out.append({"slug": slug, "name": display, "n": len(vals), "n_oos": n_oos, "vendors": len({r["advertiser"] for r in universe}),
                    "min": vals[0], "median": statistics.median(vals), "max": vals[-1],
                    "cheapest_vendor": lo["advertiser"], "cheapest_gpu": gpu_mem_label(lo), "cheapest_tier": lo.get("tier"),
                    "checked": (lo.get("verified_at") or lo.get("checked_at") or "")[:10], "source_url": lo.get("source_url"),
                    "oos_caveat": caveat, "cheapest_price": lo["hourly_equiv_usd"], "oos_n_label": oos_n_label})
    return out


JS = """  <script>
  (function(){
  const FAM={"h100":"H100","a100":"A100","rtx-4090":"RTX 4090"};
  const SERIES_VRAM={h100:80,a100:80,"rtx-4090":24}; // scripts/gpu_index.py INDEX_GPUS; same as home_page.SERIES_VRAM
  function fam(g){for(const k in FAM){const n=FAM[k];if(g===n||g.startsWith(n+" "))return k}return null}
  function unmix(k,rows){const stated=rows.filter(r=>r.vram_gb!=null);const sizes=[...new Set(stated.map(r=>r.vram_gb))];if(!sizes.length)return rows;if(sizes.length>1){const canon=SERIES_VRAM[k];const keep=(canon!=null&&sizes.includes(canon))?canon:Math.max(...sizes);return rows.filter(r=>r.vram_gb===keep);}return rows.filter(r=>r.vram_gb===sizes[0]);}
  function memLabel(r){const g=r.gpu||"";const v=r.vram_gb;if(v!=null&&!g.includes(v+"GB")&&!g.includes(v+" GB"))return g+" "+v+"GB";return g;}
  const m=v=>"$"+v.toFixed(2);
""" + _eligibility_js() + """  fetch("/api/v1/gpu-prices.json",{cache:"no-cache"}).then(r=>r.ok?r.json():null).then(d=>{
    if(!d||!Array.isArray(d.rates))return;
    const c=document.querySelectorAll("[data-live-count]");c.forEach(e=>e.textContent=d.rates.length);
    const now=Date.parse(d.feed_updated_at||"")||Date.now();
    const ageH=r=>{const raw=r.verified_at||r.checked_at;if(!raw)return null;const t=Date.parse(raw);return Number.isNaN(t)?null:(now-t)/3600000;};
    const leadKey=r=>{const h=ageH(r);return [(h==null||h>48)?1:0, (r.tier_class||"on-demand")!=="on-demand"?1:0];}; // core.data_age.lead_key(..., prefer_on_demand=True); 48=DEGRADED_HOURS
    for(const k in FAM){
      const oos=r=>r.availability&&r.availability.in_stock===false?1:0;
      const allElig=unmix(k,d.rates.filter(r=>fam(r.gpu)===k&&r.hourly_equiv_usd!=null&&headlineEligible(r))).sort((a,b)=>{const ka=leadKey(a),kb=leadKey(b);return ka[0]-kb[0]||ka[1]-kb[1]||oos(a)-oos(b)||a.hourly_equiv_usd-b.hourly_equiv_usd||(a.advertiser||"").localeCompare(b.advertiser||"");});
      const inStock=allElig.filter(r=>!oos(r));
      const odStock=inStock.filter(r=>(r.tier_class||"on-demand")==="on-demand");
      const freshOd=odStock.filter(r=>!leadKey(r)[0]);
      const stat=freshOd.length?freshOd:(odStock.length?odStock:(inStock.length?inStock:allElig));
      const universe=freshOd.length?allElig.filter(r=>(r.tier_class||"on-demand")==="on-demand"&&!leadKey(r)[0]):(odStock.length?allElig.filter(r=>(r.tier_class||"on-demand")==="on-demand"):allElig);
      const lo=inStock[0]||allElig[0];
      const row=document.querySelector(`tr[data-fam="${k}"]`);if(!row||!stat.length||!lo)continue;
      const v=stat.map(r=>r.hourly_equiv_usd).sort((a,b)=>a-b),mid=v.length%2?v[(v.length-1)/2]:(v[v.length/2-1]+v[v.length/2])/2;
      (row.querySelector(".lo strong")||row.querySelector(".lo")).textContent=m(v[0]);row.querySelector(".med").textContent=m(mid);row.querySelector(".hi").textContent=m(v[v.length-1]);
      const excluded=universe.filter(r=>!stat.includes(r));
      const allZero=excluded.length&&excluded.every(r=>{const ar=r.availability_rate_7d;return ar&&ar.in_stock_checks===0&&ar.known_checks>0;});
      const x=universe.length-stat.length;row.querySelector(".n").textContent=stat.length+(x?" ("+x+(allZero?" not observed in stock in trailing checks, excluded":" out of stock excluded")+")":"");row.querySelector(".who").textContent=lo.advertiser+" ("+memLabel(lo)+", "+(lo.tier||"")+")";
    }
  }).catch(()=>{});
  })();
  </script>
"""

REDIRECT_JS = r"""  <script>
  // Old homepage deal-directory links (/?q=…, /?cat=…, /#cat-…) now live at /deals/.
  (function(){const s=location.search,h=location.hash;if(/[?&](q|cat|offer|max|free|verified)=/.test(s)||/^#cat-/.test(h))location.replace("/deals/"+s+h)})();
  </script>
"""


def movers_heading(previous_date, current_date) -> str:
    """Honest heading for the homepage movers section.

    Exactly one day between the baseline snapshot and the current snapshot: "What moved since yesterday".
    More than one day: "What moved since <baseline date>". Missing, unparseable, same-day or reversed
    dates: "Recent price moves"."""
    from datetime import date

    def parse(v):
        if v is None or isinstance(v, bool):
            return None
        try:
            return date.fromisoformat(str(v).strip()[:10])
        except ValueError:
            return None

    a, b = parse(previous_date), parse(current_date)
    if a is None or b is None:
        return "Recent price moves"
    span = (b - a).days
    if span == 1:
        return "What moved since yesterday"
    if span > 1:
        return f"What moved since {a.isoformat()}"
    return "Recent price moves"


def _mover_gpu_count(c: dict):
    n = c.get("gpu_count")
    if isinstance(n, bool) or n is None:
        return None
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _mover_vram(c: dict):
    """Stated VRAM from the series key (vendor|gpu|tier|vram|gpu_count), when numeric."""
    parts = str(c.get("key") or "").split("|")
    if len(parts) >= 5 and parts[3].strip().isdigit():
        return parts[3].strip()
    return None


def mover_config_labels(rows: list[dict]) -> list[str]:
    """Config labels for displayed mover rows, aligned with `rows`.

    The row title names only the GPU and vendor, so rows that share (vendor, gpu) can look like
    duplicates (e.g. the 1x, 2x and 4x Runcrate RTX A4000 instances). For each such group, label every
    row with its GPU count ("1×", "2×", ...); if GPU counts tie inside the group, add the stated VRAM
    and then the tier/plan label until the group's labels are distinct. Rows whose (vendor, gpu) is
    unique among the displayed rows get "" and stay unchanged.
    """
    from collections import defaultdict

    groups: dict = defaultdict(list)
    for i, c in enumerate(rows):
        groups[(c.get("vendor"), c.get("gpu"))].append(i)
    labels = [""] * len(rows)

    def detail(c: dict, level: int) -> str:
        out = []
        n = _mover_gpu_count(c)
        if n is not None:
            out.append(f"{n}×")
        if level >= 2:
            v = _mover_vram(c)
            g = (c.get("gpu") or "").replace(" ", "")
            if v and f"{v}GB" not in g:
                out.append(f"{v}GB")
        if level >= 3 and c.get("tier"):
            out.append(str(c["tier"]))
        return ", ".join(out)

    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        chosen = None
        for level in (1, 2, 3):
            cand = [detail(rows[i], level) for i in idxs]
            if all(cand) and len(set(cand)) == len(cand):
                chosen = cand
                break
        if chosen is None:
            # Nothing in the row tells them apart: fall back to the series key so rows are still distinct.
            chosen = [detail(rows[i], 3) or str(rows[i].get("key") or "") for i in idxs]
            if len(set(chosen)) != len(chosen):
                chosen = [str(rows[i].get("key") or j) for j, i in enumerate(idxs)]
        for i, lab in zip(idxs, chosen):
            labels[i] = lab
    return labels


def mover_title(c: dict, label: str, base_title: str) -> str:
    """Insert a config label after the GPU name in a change title ("RTX A4000 (2×) at Runcrate ...")."""
    if not label:
        return base_title
    g = c.get("gpu") or ""
    if g and base_title.startswith(g):
        return f"{g} ({label})" + base_title[len(g):]
    return f"{base_title} ({label})"



JOB_PRICER_MODELS = (
    ("h100", "H100", 80),
    ("a100", "A100", 80),
    ("a100", "A100", 40),
    ("h200", "H200", 141),
    ("b200", "B200", 180),
    ("l40s", "L40S", 48),
    ("rtx-5090", "RTX 5090", 32),
    ("rtx-4090", "RTX 4090", 24),
)


def _short_utc(ts: str | None) -> str:
    if not ts:
        return ""
    s = str(ts).replace("T", " ")
    if s.endswith("Z"):
        s = s[:-1]
    elif "+" in s:
        s = s.split("+", 1)[0]
    return s[:16] + " UTC" if len(s) >= 16 else s


def _stock_badge(r: dict, confirmed: bool) -> str:
    av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
    if confirmed:
        detail = str(av.get("detail") or "")
        refresh = str(av.get("refresh") or "")
        if "StatusText" in detail or "vendor-labelled" in refresh.lower():
            return "Vendor label"
        return "Automated check"
    if av.get("in_stock") is True and not av.get("availability_stale"):
        return "Stock reported"
    if av.get("availability_stale"):
        return "Stock expired"
    return "Stock not reported"


def job_pricer_options(rates: list[dict], base: str) -> list[dict]:
    """Build live 'Price a GPU job' presets separating lowest listed vs stock reported at check."""
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    sys.path.insert(0, str(ROOT / "scripts")) if str(ROOT / "scripts") not in sys.path else None
    from core.data_age import lead_key
    from core.gpu import family_of
    from gpu_pages import headline_eligible  # noqa: E402

    out = []
    for slug, fam_name, vram in JOB_PRICER_MODELS:
        rs = [
            r for r in rates
            if family_of(r.get("gpu") or "") == slug
            and r.get("vram_gb") == vram
            and r.get("hourly_equiv_usd") is not None
            and (r.get("tier_class") or "on-demand") == "on-demand"
            and headline_eligible(r)
            and not (isinstance(r.get("availability"), dict) and r["availability"].get("in_stock") is False)
        ]
        if not rs:
            continue
        rs = sorted(rs, key=lambda r: (*lead_key(r, prefer_on_demand=True), r["hourly_equiv_usd"], r["advertiser"], r["gpu"]))
        lo = rs[0]
        stock_rs = [
            r for r in rs
            if isinstance(r.get("availability"), dict)
            and r["availability"].get("in_stock") is True
            and not r["availability"].get("availability_stale")
        ]
        st = stock_rs[0] if stock_rs else None
        compare_url = (
            f"{base}/gpu/cheapest-{slug}-rental/"
            if (ROOT / "gpu" / f"cheapest-{slug}-rental").is_dir()
            else f"{base}/gpu/price-comparison/"
        )

        def _pack(r: dict, confirmed: bool) -> dict:
            av = r.get("availability") if isinstance(r.get("availability"), dict) else {}
            return {
                "vendor": r["advertiser"],
                "gpu": gpu_mem_label(r),
                "tier": r.get("tier") or "On-demand",
                "hourly": round(float(r["hourly_equiv_usd"]), 4),
                "verified_at": _short_utc(r.get("verified_at") or r.get("checked_at")),
                "stock_checked_at": _short_utc(av.get("stock_read_at") or av.get("checked_at")) if confirmed else "",
                "stock_label": _stock_badge(r, confirmed),
                "source_url": r.get("source_url") or compare_url,
            }

        out.append({
            "id": f"{slug}-{vram}",
            "label": f"{fam_name} · {vram} GB",
            "gpu_family": fam_name,
            "min_vram_gb": vram,
            "count": len(rs),
            "compare_url": compare_url,
            "lowest": _pack(lo, False),
            "in_stock": _pack(st, True) if st else None,
        })
    return out


def _job_pricer_html(options: list[dict], base: str, esc, fresh: str) -> str:
    if not options:
        return ""
    d = options[0]
    gpus, hours = 1, 8
    lo = d["lowest"]
    st = d["in_stock"]
    lo_total = lo["hourly"] * gpus * hours
    lo_detail = f'${lo["hourly"]:.2f}/h × {gpus} GPU × {hours} h' + (f' · Price checked {lo["verified_at"]}' if lo["verified_at"] else "")
    if st:
        st_total = st["hourly"] * gpus * hours
        st_price = f"${st_total:.2f}"
        st_vendor = st["vendor"]
        st_badge = st["stock_label"]
        st_detail = (
            f'${st["hourly"]:.2f}/h × {gpus} GPU × {hours} h'
            + (f' · Price checked {st["verified_at"]}' if st["verified_at"] else "")
            + (f' · Stock checked {st["stock_checked_at"]}' if st["stock_checked_at"] else "")
        )
        st_link = f'<a id="jp-st-src" href="{esc(st["source_url"])}" rel="noopener">Check vendor pricing ↗</a>'
        if st["vendor"] == lo["vendor"] and abs(st["hourly"] - lo["hourly"]) < 0.001:
            note = "The lowest listed on-demand offer also reported stock at the last check."
        else:
            diff = st_total - lo_total
            note = (
                f'Lowest listed is {lo["vendor"]} (${lo_total:.2f}); '
                f'the cheapest option with a positive stock signal is {st["vendor"]} (${st_total:.2f}, '
                f'${diff:.2f} more for this job).'
            )
    else:
        st_price = "—"
        st_vendor = "No positive stock signal"
        st_badge = "Unknown"
        st_detail = "No tracked provider reported fresh on-demand stock in this snapshot. Confirm capacity on the vendor page."
        st_link = '<a id="jp-st-src" href="#" rel="noopener" hidden>Check vendor pricing ↗</a>'
        note = "No provider reported fresh on-demand stock for this GPU in this snapshot; confirm availability before renting."

    opts_html = "".join(
        f'<option value="{esc(o["id"])}"{" selected" if i == 0 else ""}>{esc(o["label"])}</option>'
        for i, o in enumerate(options)
    )
    mcp_cmd = f'estimate_job_cost(gpu_family="{d["gpu_family"]}", min_vram_gb={d["min_vram_gb"]}, gpus_per_job={gpus}, job_hours={hours})'
    calc_url = f'{base}/tools/gpu-cost-calculator/?gpu={d["gpu_family"]}&gpus={gpus}&hours={hours}&vram={d["min_vram_gb"]}&tier=on-demand'
    payload = json.dumps(options, separators=(",", ":")).replace("</", "<\\/")
    return f"""  <section class="job-pricer" aria-labelledby="job-pricer-heading">
    <div class="job-pricer-head">
      <h2 id="job-pricer-heading">Price a GPU job</h2>
      <span class="stamp">Live feed · newest price check {esc(fresh)}</span>
    </div>
    <div class="job-pricer-ctrl">
      <label>GPU model<select id="jp-gpu">{opts_html}</select></label>
      <label>GPUs<input id="jp-gpus" type="number" min="1" max="64" step="1" value="{gpus}" inputmode="numeric"></label>
      <label>Hours<input id="jp-hours" type="number" min="1" max="730" step="1" value="{hours}" inputmode="numeric"></label>
      <div class="job-pricer-actions">
        <a class="job-pricer-primary" id="jp-compare" href="{esc(d["compare_url"])}">Full comparison →</a>
      </div>
    </div>
    <div class="job-pricer-cards">
      <div class="job-card">
        <div class="job-card-tag">Lowest listed</div>
        <div class="job-card-row"><span class="job-card-price" id="jp-lo-price">${lo_total:.2f}</span><span class="badge" id="jp-lo-badge">{esc(lo["stock_label"])}</span></div>
        <h3 id="jp-lo-vendor">{esc(lo["vendor"])}</h3>
        <small id="jp-lo-detail">{esc(lo_detail)}</small>
        <a id="jp-lo-src" href="{esc(lo["source_url"])}" rel="noopener">Check vendor pricing ↗</a>
      </div>
      <div class="job-card stock-ok">
        <div class="job-card-tag">Stock reported at check</div>
        <div class="job-card-row"><span class="job-card-price" id="jp-st-price">{esc(st_price)}</span><span class="badge" id="jp-st-badge">{esc(st_badge)}</span></div>
        <h3 id="jp-st-vendor">{esc(st_vendor)}</h3>
        <small id="jp-st-detail">{esc(st_detail)}</small>
        {st_link}
      </div>
    </div>
    <p class="job-pricer-note" id="jp-note" aria-live="polite">{esc(note)}</p>
    <p class="job-pricer-hint">Compute subtotal only (on-demand rates; excludes storage, egress and taxes). <a id="jp-calc" href="{esc(calc_url)}">Open full GPU cost calculator</a> · <a href="{base}/gpu/price-comparison/">Compare all tracked GPUs</a>.</p>
    <div class="job-mcp-box">
      <code id="jp-cmd">{esc(mcp_cmd)}</code>
      <button type="button" id="jp-copy">Copy MCP call</button>
    </div>
    <script id="job-pricer-data" type="application/json">{payload}</script>
  </section>
"""


JOB_PRICER_JS = """  <script>
  (function(){
    const el=id=>document.getElementById(id);
    const dataEl=el("job-pricer-data");
    if(!dataEl)return;
    let opts=[];
    try{opts=JSON.parse(dataEl.textContent||"[]");}catch{return;}
    const byId=Object.fromEntries(opts.map(o=>[o.id,o]));
    const fmt=v=>"$"+v.toFixed(2);
    const baseCalc=el("jp-calc")?el("jp-calc").getAttribute("href").split("?")[0]:"/tools/gpu-cost-calculator/";
    function render(){
      const o=byId[el("jp-gpu").value]||opts[0];
      if(!o)return;
      const gRaw=Number(el("jp-gpus").value);
      const hRaw=Number(el("jp-hours").value);
      const ok=Number.isInteger(gRaw)&&gRaw>=1&&gRaw<=64&&Number.isInteger(hRaw)&&hRaw>=1&&hRaw<=730;
      el("jp-copy").disabled=!ok;
      if(!ok){
        el("jp-note").textContent="Enter a whole number of GPUs (1–64) and whole hours (1–730).";
        el("jp-lo-price").textContent="—";
        el("jp-st-price").textContent="—";
        el("jp-cmd").textContent="Waiting for valid GPU count and hours";
        return;
      }
      const g=gRaw, h=hRaw, lo=o.lowest, st=o.in_stock;
      const loTot=lo.hourly*g*h;
      const unitLbl=g+" GPU"+(g===1?"":"s")+" × "+h+" h";
      el("jp-lo-price").textContent=fmt(loTot);
      el("jp-lo-badge").textContent=lo.stock_label;
      el("jp-lo-vendor").textContent=lo.vendor;
      el("jp-lo-detail").textContent=fmt(lo.hourly)+"/h × "+unitLbl+(lo.verified_at?" · Price checked "+lo.verified_at:"");
      el("jp-lo-src").href=lo.source_url;
      el("jp-lo-src").hidden=false;
      if(st){
        const stTot=st.hourly*g*h;
        el("jp-st-price").textContent=fmt(stTot);
        el("jp-st-badge").textContent=st.stock_label;
        el("jp-st-vendor").textContent=st.vendor;
        el("jp-st-detail").textContent=fmt(st.hourly)+"/h × "+unitLbl+(st.verified_at?" · Price checked "+st.verified_at:"")+(st.stock_checked_at?" · Stock checked "+st.stock_checked_at:"");
        el("jp-st-src").href=st.source_url;
        el("jp-st-src").hidden=false;
        let msg=(st.vendor===lo.vendor&&Math.abs(st.hourly-lo.hourly)<0.001)
          ?"The lowest listed on-demand offer also reported stock at the last check."
          :"Lowest listed is "+lo.vendor+" ("+fmt(loTot)+"); the cheapest option with a positive stock signal is "+st.vendor+" ("+fmt(stTot)+", "+fmt(stTot-loTot)+" more for this job).";
        if(g>1)msg+=" Multi-GPU jobs: confirm single-node topology and quantity at the provider.";
        el("jp-note").textContent=msg;
      }else{
        el("jp-st-price").textContent="—";
        el("jp-st-badge").textContent="Unknown";
        el("jp-st-vendor").textContent="No positive stock signal";
        el("jp-st-detail").textContent="No tracked provider reported fresh on-demand stock in this snapshot. Confirm capacity on the vendor page.";
        el("jp-st-src").hidden=true;
        el("jp-note").textContent="No provider reported fresh on-demand stock for this GPU in this snapshot; confirm availability before renting."+(g>1?" Multi-GPU jobs: confirm single-node topology and quantity at the provider.":"");
      }
      el("jp-compare").href=o.compare_url;
      const q=new URLSearchParams({gpu:o.gpu_family,gpus:String(g),hours:String(h),vram:String(o.min_vram_gb),tier:"on-demand"});
      if(el("jp-calc"))el("jp-calc").href=baseCalc+"?"+q.toString();
      el("jp-cmd").textContent='estimate_job_cost(gpu_family="'+o.gpu_family+'", min_vram_gb='+o.min_vram_gb+', gpus_per_job='+g+', job_hours='+h+')';
    }
    ["jp-gpu","jp-gpus","jp-hours"].forEach(id=>{const n=el(id);if(n){n.addEventListener("input",render);n.addEventListener("change",render);}});
    const homeNav=document.querySelector("details.home-nav");
    if(homeNav&&window.matchMedia){
      const mq=window.matchMedia("(max-width: 640px)");
      const syncNav=()=>{homeNav.open=!mq.matches;};
      syncNav();
      if(mq.addEventListener)mq.addEventListener("change",syncNav);
    }
    const copyBtn=el("jp-copy");
    if(copyBtn){
      copyBtn.addEventListener("click",async()=>{
        const txt=el("jp-cmd").textContent||"";
        try{await navigator.clipboard.writeText(txt);copyBtn.textContent="Copied";}
        catch{const r=document.createRange();r.selectNodeContents(el("jp-cmd"));const s=window.getSelection();s.removeAllRanges();s.addRange(r);copyBtn.textContent="Selected";}
        setTimeout(()=>{copyBtn.textContent="Copy MCP call";},1800);
      });
    }
  })();
  </script>
"""


def _home_nav(nav: str) -> str:
    """Homepage only: put the two shared nav rows in a <details> that starts collapsed on phones
    (keeps the calculator above the fold) and is shown open on wider screens."""
    start = nav.find('  <nav class="sitenav"')
    if start < 0:
        return nav
    end = nav.rfind("</nav>") + len("</nav>")
    inner = nav[start:end]
    return (nav[:start] + '  <details class="home-nav" open>\n    <summary>Menu</summary>\n' + inner
            + "\n  </details>\n" + nav[end:].lstrip("\n"))


def write(gen, deals: list[dict], feed_updated: str) -> Path:
    sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
    from core.money import usd  # noqa: E402
    from core.gpu import build_rates
    from core.gpu_changes import build_changes, change_title
    esc, BASE = gen.esc, gen.BASE
    rates = overlay_published_rates(build_rates(deals)["rates"])
    count = gen.live_rate_count()
    from core.gpu import vendor_counts_label
    vendors = vendor_counts_label(rates)  # T76: "25 priced sources (23 instance vendors; ...)"
    fresh = max(((r.get("verified_at") or "")[:10] for r in rates), default="")
    rows = "".join(
        f'<tr data-fam="{s["slug"]}"><th scope="row"><a href="{BASE}/gpu/{("cheapest-" + s["slug"] + "-rental/") if (ROOT / "gpu" / ("cheapest-" + s["slug"] + "-rental")).is_dir() else "price-comparison/"}">{esc(s["name"])}</a></th>'
        f'<td class="lo"><strong>{usd(s["min"])}</strong>{f' <small class="oos">(excl. {esc(s["oos_caveat"])})</small>' if s["oos_caveat"] else ""}</td><td class="med">${s["median"]:.2f}</td><td class="hi">${s["max"]:.2f}</td>'
        f'<td class="n">{s["n"]}{f" ({esc(s['oos_n_label'])})" if s.get("oos_n_label") else ""}</td><td class="who">{esc(s["cheapest_vendor"])} ({esc(s["cheapest_gpu"])}, {esc(s["cheapest_tier"] or "")})</td></tr>'
        for s in spread(rates))
    ch = build_changes()
    moved = [c for c in ch["changes"] if c["change"] in ("down", "up")][:5]
    moved_labels = mover_config_labels(moved)
    moved_html = ("<ul>" + "".join(f'<li><a href="{esc(c["source_url"] or BASE + "/gpu/")}" rel="noopener">{esc(mover_title(c, lab, change_title(c)))}</a></li>' for c, lab in zip(moved, moved_labels)) + "</ul>") if moved else "<p>No tracked rate moved between the last two daily snapshots.</p>"
    counts = ch["counts"]
    moved_bits = [f"{counts['down']} down", f"{counts['up']} up"]
    if counts.get("composition"):
        moved_bits.append(f"{counts['composition']} composition (not a price move)")
    if counts.get("mixed"):
        moved_bits.append(f"{counts['mixed']} mixed (not a price move)")
    if counts.get("unknown"):
        moved_bits.append(f"{counts['unknown']} composition unknown (not classified as a price move)")
    moved_bits += [f"{counts['new']} newly tracked", f"{counts['removed']} no longer ranked"]
    moved_meta = ", ".join(moved_bits)
    import checked_dates
    _checked = checked_dates.checked_phrase(rates, feed_updated)
    _cs = checked_dates.checked_range_short(rates, feed_updated)
    title = TITLE.format(checked_short=f"checked {_cs}" if _cs else "checked dates shown")
    desc = DESC.format(checked_short=f"checked {_cs}" if _cs else "checked dates shown")
    body = f"""  <header class="home-hero">
    <h1>{esc(HERO)}</h1>
  </header>
  <main id="content">
{_job_pricer_html(job_pricer_options(rates, BASE), BASE, esc, fresh)}  <section class="home-intro" aria-label="About these prices">
    <p>{esc(IDENTITY)}</p>
    <p>Hourly GPU rental prices, with the quote, source link and check date for every rate. <strong><span data-live-count>{count}</span> rates</strong> from {esc(vendors)}, newest check {esc(fresh)}. "Cheapest" always means cheapest among tracked providers.</p>
    <p class="meta"><small>{__import__("gpu_pages").rate_count_note(gen, deals)}</small></p>
  </section>
  <section aria-labelledby="spread">
    <h2 id="spread">Today's spread (per GPU-hour, USD)</h2>
    <div class="tscroll"><table class="howto"><thead><tr><th>GPU</th><th>Cheapest</th><th>Median</th><th>Highest</th><th>Rates</th><th>Cheapest offer</th></tr></thead>
    <tbody>{rows}</tbody></table></div>
    <p><a href="{BASE}/gpu/price-comparison/"><strong>Compare all GPU prices →</strong></a> · <a href="{BASE}/gpu/">GPU pages by model</a> · <a href="{BASE}/tools/gpu-cost-calculator/">cost calculator</a> · <a href="{BASE}/api/v1/gpu-prices/history.json">price history (JSON)</a></p>
  </section>
  <section aria-labelledby="install">
    <h2 id="install">Give your agent live GPU prices</h2>
    <pre>{esc(INSTALL_UVX)}</pre>
    <p>or <code>{esc(INSTALL_PIP)}</code>. Free MCP server, read-only, no API key. Lead tool: <code>compare_gpu_prices</code> (with <code>include_history</code> for price history). <a href="{BASE}/install/">Setup for Claude, Cursor, VS Code and more</a>.</p>
    <p><a href="{BASE}/quickstart/">Get your first cited quote with Python — no package installation</a> · <a href="{BASE}/integrate/">Add GPU prices to your agent or README</a>.</p>
  </section>
  <section aria-labelledby="moved">
    <h2 id="moved">{esc(movers_heading(ch.get("previous_date"), ch.get("date")))}</h2>
    <p class="meta">Snapshot {esc(str(ch["previous_date"]))} → {esc(str(ch["date"]))}: {esc(moved_meta)}.</p>
    {moved_html}
    <p><a href="{BASE}/api/v1/gpu-price-changes.json">Price changes (JSON)</a> · <a href="{BASE}/api/v1/gpu-price-changes.xml">RSS</a> · <a href="{BASE}/api/v1/gpu-prices.json">all rates (JSON)</a></p>
  </section>
  <section aria-labelledby="more">
    <h2 id="more">Also on Lantern Works</h2>
    <p><a href="{BASE}/deals/">Agent work-stack deals</a>: compute, scraping and unblock, search APIs, email, hosting. <a href="{BASE}/tools/stack-optimizer/">Stack optimizer</a> · <a href="{BASE}/for-agents/">For agents</a> (JSON feed, schema).</p>
    <p><a href="{BASE}/receipts/">Receipts (MCP server test reports): dated test summaries of MCP servers, with methods and limits</a> — separate from GPU quote verification receipts.</p>
  </section>
  </main>
"""
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name='impact-site-verification' value='594aa2cb-9310-430a-8577-b47b45c91f8f'>
  <meta name="impact-site-verification" content="594aa2cb-9310-430a-8577-b47b45c91f8f" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(desc)}" />
  <meta name="robots" content="index,follow" />
  <link rel="canonical" href="{BASE}/" />
  <link rel="alternate" type="application/rss+xml" title="GPU price changes" href="{BASE}/api/v1/gpu-price-changes.xml" />
{gen.social_meta(title, desc, f"{BASE}/")}
  <script type="application/ld+json">
{gen.homepage_json_ld(deals, home=True)}
  </script>
  <style>{gen.CSS}</style>
{REDIRECT_JS}</head>
<body class="home">
{_home_nav(gen.site_ui.nav_html(BASE, BASE + "/"))}{body}
{JS}{JOB_PRICER_JS}  <footer><p>Prices are refreshed regularly, with each price's age shown; confirm on the vendor page before you rent. Some result links are referral links (marked); Lantern Works may earn a commission. That never changes ranking or your price. <a href="{BASE}/disclosure/">Affiliate disclosure</a>.</p>
    <p><strong>Lantern Works</strong> · <a href="{BASE}/gpu/">GPU prices</a> · <a href="{BASE}/deals/">Deals</a> · <a href="{BASE}/lanternworks/">About</a> · <a href="{BASE}/changelog/">Changelog</a> · <a href="{BASE}/privacy/">Privacy</a> · <a href="{BASE}/api/">API</a> · <a href="{BASE}/pro/">Lantern Pro</a> · Contact <a href="{BASE}/report-price/">report a price or correction</a></p>
  </footer>
{gen.analytics_snippet()}</body>
</html>
"""
    path = ROOT / "index.html"
    path.write_text(html_doc, encoding="utf-8")
    return path
