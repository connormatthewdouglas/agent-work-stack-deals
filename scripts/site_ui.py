"""Shared site navigation plus homepage search/filter/compare UI (static, progressive enhancement).

Without JavaScript the homepage is the full, ordered list of deals and the filter form stays hidden;
with JavaScript the form filters the cards in place and up to 3 deals can be compared side by side.
"""
from __future__ import annotations

import re
import sys
from html import escape
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

NAV_ITEMS = [
    ("", "Home"),
    ("gpu/price-comparison/", "GPU price comparison"),
    ("tools/gpu-cost-calculator/", "GPU calculator"),
    ("coverage/", "GPU coverage"),
    ("stack/", "Plan a stack"),
    ("tools/stack-optimizer/", "Stack optimizer"),
    ("install/", "Install (MCP)"),
    ("methodology/", "Methodology"),
    ("for-agents/", "For agents"),
    ("changelog/", "Changelog"),
]

DEALS_NAV_ITEMS = [
    ("deals/", "Other deals"),
    ("ai-agent-tool-deals/", "Deal categories"),
]

SECTIONS = {"ai-agent-tool-deals/": ("compare/", "categories/", "guides/"), "gpu/price-comparison/": ("gpu/",)}

CSS = """
    details.quote summary { cursor: pointer; color: #1a4d8f; }
    details.quote[open] summary { display: none; }
    .brandbar { display: flex; align-items: center; flex-wrap: wrap; gap: .25rem .75rem; padding: .6rem 0 .4rem; border-top: 4px solid #f59e0b; }
    .brand { display: inline-flex; align-items: center; gap: .4rem; font-weight: 800; font-size: 1.15rem; color: #111827; text-decoration: none; }
    .brand img { border-radius: 4px; }
    .brand-tag { font-size: .85rem; color: #555; }
    .tscroll { overflow-x: auto; -webkit-overflow-scrolling: touch; max-width: 100%; }
    .tscroll table.sticky1 th:first-child, .tscroll table.sticky1 td:first-child { position: sticky; left: 0; background: #fff; z-index: 1; box-shadow: 1px 0 0 #ddd; }
    .tscroll table.sticky1 th:first-child { background: #f3f3f3; }
    @media (max-width: 640px) {
      .rates-cards table, .rates-cards tbody, .rates-cards tr, .rates-cards td { display: block; width: 100%; }
      .rates-cards thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
      .rates-cards tr { border: 1px solid #ddd; border-radius: 8px; margin: 0 0 .75rem; padding: .25rem .5rem; background: #fff; }
      .rates-cards tr[hidden] { display: none; }
      .howto .rates-cards td { border: 0; border-bottom: 1px solid #eee; padding: .22rem 0; overflow-wrap: anywhere; display: flex; justify-content: space-between; align-items: baseline; gap: .5rem; font-size: .88rem; }
      .rates-cards td:last-child { border-bottom: 0; }
      .rates-cards td::before { content: attr(data-label); flex: 0 0 auto; font-size: .74rem; color: #555; font-weight: 600; }
      .rates-cards tr.stock-silent { background-color: #f5f5f4; background-image: repeating-linear-gradient(-45deg, rgba(0,0,0,0.07) 0 6px, transparent 6px 12px); border-left: 3px dashed #44403c; }
      .rates-cards tr.stock-stale { background: #fff7ed; border-left: 3px dotted #9a3412; }
      .rates-cards tr.no-stock-reading,
      .rates-cards tr.stock-never-read { background: #f1f5f9; border-left: 3px solid #444; }
      .stock-status-badge { white-space: normal; }
    }
    .sitenav { display: flex; flex-wrap: wrap; gap: .25rem .9rem; font-size: .9rem; padding: .5rem 0 .4rem; border-bottom: 0; margin-bottom: 0; }
    .sitenav-deals { font-size: .85rem; padding-top: .15rem; padding-bottom: .75rem; border-bottom: 1px solid #ddd; margin-bottom: 1rem; }
    .sitenav a { margin: 0; }
    .sitenav a[aria-current] { font-weight: 700; color: #111; text-decoration: none; }
    .skip { position: absolute; left: -999px; } .skip:focus { left: 1rem; top: 1rem; background: #fff; padding: .4rem; z-index: 9; }
    #filters { background: #fff; border: 1px solid #ddd; border-radius: 10px; padding: .75rem 1rem; margin: 1rem 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr)); gap: .5rem .9rem; align-items: end; }
    #filters label { display: flex; flex-direction: column; font-size: .85rem; gap: .2rem; }
    #filters label.check { flex-direction: row; align-items: center; gap: .4rem; }
    #filters input[type=search], #filters select, #filters input[type=number] { font: inherit; padding: .3rem .4rem; }
    #filters .wide { grid-column: 1 / -1; }
    .cmp-pick { font-size: .85rem; margin-left: .5rem; }
    #cmp-tray { position: sticky; bottom: 0; background: #111; color: #eee; padding: .6rem 1rem; border-radius: 8px 8px 0 0; display: flex; gap: .75rem; align-items: center; flex-wrap: wrap; }
    #cmp-tray button { font: inherit; }
    #cmp-view table { width: 100%; border-collapse: collapse; background: #fff; font-size: .9rem; }
    #cmp-view th, #cmp-view td { border: 1px solid #ddd; padding: .4rem .5rem; text-align: left; vertical-align: top; }
    #cmp-view th[scope=row] { background: #f3f3f3; width: 9rem; }
    [hidden] { display: none !important; }
    .visually-hidden { position: absolute !important; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
    .gpu-filter-bar { background: #fff; border: 1px solid #ddd; border-radius: 10px; padding: .75rem .9rem; margin: .75rem 0 1rem; display: grid; grid-template-columns: repeat(auto-fit, minmax(9.5rem, 1fr)); gap: .5rem .75rem; align-items: end; }
    .gpu-filter-bar label { display: flex; flex-direction: column; font-size: .82rem; font-weight: 600; color: #333; gap: .2rem; }
    .gpu-filter-bar label.check { flex-direction: row; align-items: center; gap: .4rem; font-weight: 500; padding: .35rem 0; }
    .gpu-filter-bar input[type=search], .gpu-filter-bar select { font: inherit; font-weight: 400; padding: .42rem .5rem; border: 1px solid #ccc; border-radius: 6px; background: #fff; min-height: 2.2rem; }
    .gpu-filter-status { grid-column: 1 / -1; margin: 0; font-size: .85rem; color: #444; }
    .rates-pager { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; margin: .75rem 0 1.25rem; }
    .rates-pager button { font: inherit; font-size: .9rem; font-weight: 600; padding: .5rem .9rem; border-radius: 8px; border: 1px solid #111827; background: #111827; color: #fff; cursor: pointer; min-height: 2.4rem; }
    .rates-pager button.secondary { background: #fff; color: #111827; }
    .rates-pager .pager-meta { font-size: .85rem; color: #555; }
    details.model-summary { background: #fff; border: 1px solid #ddd; border-radius: 10px; padding: .75rem 1rem; margin: 1.25rem 0; }
    details.model-summary > summary { cursor: pointer; font-weight: 700; list-style: revert; }
    details.model-summary > summary h2 { display: inline; font-size: 1.15rem; margin: 0; }
    .job-pricer { background: #fff; border: 1px solid #ddd; border-top: 3px solid #f59e0b; border-radius: 12px; padding: 1rem 1.1rem; margin: .9rem 0 1.35rem; }
    .job-pricer-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: .25rem .75rem; margin-bottom: .75rem; }
    .job-pricer-head h2 { margin: 0; font-size: 1.2rem; }
    .job-pricer-head .stamp { font-size: .8rem; color: #555; }
    .job-pricer-ctrl { display: grid; grid-template-columns: repeat(auto-fit, minmax(8.5rem, 1fr)); gap: .6rem .75rem; align-items: end; margin-bottom: .85rem; }
    .job-pricer-ctrl label { display: flex; flex-direction: column; font-size: .82rem; font-weight: 600; color: #333; gap: .2rem; }
    .job-pricer-ctrl select, .job-pricer-ctrl input { font: inherit; font-weight: 400; padding: .45rem .55rem; border: 1px solid #ccc; border-radius: 6px; background: #fff; min-height: 2.35rem; box-sizing: border-box; width: 100%; }
    .job-pricer-actions { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
    .job-pricer-primary { display: inline-flex; align-items: center; justify-content: center; padding: .5rem .85rem; border-radius: 8px; background: #111827; color: #fff; text-decoration: none; font-size: .88rem; font-weight: 600; min-height: 2.35rem; box-sizing: border-box; }
    .job-pricer-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr)); gap: .75rem; margin-bottom: .7rem; }
    .job-card { border: 1px solid #ddd; border-radius: 10px; padding: .8rem .9rem; background: #fafafa; }
    .job-card.stock-ok { border-color: #16a34a; background: #f0fdf4; }
    .job-card-tag { font-size: .75rem; font-weight: 700; text-transform: uppercase; letter-spacing: .03em; color: #555; margin-bottom: .25rem; }
    .job-card.stock-ok .job-card-tag { color: #166534; }
    .job-card-row { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: .35rem; }
    .job-card-price { font-size: 1.55rem; font-weight: 800; font-variant-numeric: tabular-nums; color: #111; }
    .job-card h3 { font-size: 1rem; margin: .25rem 0 .15rem; }
    .job-card small { display: block; font-size: .82rem; color: #444; margin-bottom: .35rem; overflow-wrap: anywhere; }
    .job-card a { font-size: .84rem; font-weight: 600; }
    .job-pricer-note { margin: .35rem 0 .5rem; font-size: .9rem; font-weight: 600; color: #111; }
    .job-pricer-hint { margin: .25rem 0 .5rem; font-size: .8rem; color: #555; }
    .job-mcp-box { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; background: #111827; color: #eee; padding: .6rem .75rem; border-radius: 8px; border-left: 4px solid #f59e0b; }
    .job-mcp-box code { flex: 1 1 14rem; background: transparent; color: #eee; padding: 0; font-size: .82rem; overflow-wrap: anywhere; }
    .job-mcp-box button { font: inherit; font-size: .82rem; font-weight: 600; padding: .35rem .7rem; border-radius: 6px; border: 1px solid #6b7280; background: #1f2937; color: #fff; cursor: pointer; min-height: 2rem; }
    /* Homepage: calculator directly under a compact hero; nav rows collapse into Menu on phones. */
    details.home-nav { margin: 0; }
    details.home-nav > summary { display: none; }
    details.home-nav > nav { display: flex; }
    body.home header.home-hero { margin: 0; }
    body.home header.home-hero h1 { margin: .9rem 0 .6rem; }
    .home-intro { margin: .4rem 0 1.2rem; }
    .fa-quick { display: grid; gap: .7rem; margin: .6rem 0 1rem; }
    .fa-step { border: 1px solid #ddd; border-radius: 10px; background: #fff; padding: .6rem .8rem .2rem; }
    .fa-step h3 { margin: 0 0 .3rem; font-size: 1rem; }
    .fa-step p { margin: .3rem 0; }
    .fa-step .codebox { margin: .35rem 0 .6rem; }
    .fa-step .codebox pre, details.fa-ref pre { white-space: pre-wrap; overflow-wrap: anywhere; }
    .fa-step .codebox pre code { background: transparent; color: inherit; padding: 0; }
    table.fa-cheat { width: 100%; }
    details.fa-ref { border: 1px solid #ddd; border-radius: 10px; background: #fff; padding: .55rem .9rem; margin: .6rem 0; }
    details.fa-ref > summary { cursor: pointer; font-weight: 700; }
    details.fa-ref > summary h2, details.fa-ref > summary h3 { display: inline; font-size: 1.05rem; margin: 0; }
    @media (max-width: 640px) {
      body.home .brandbar { padding: .35rem 0 .25rem; }
      body.home .brand-tag { display: none; }
      body.home details.home-nav { border-bottom: 1px solid #ddd; margin-bottom: .4rem; }
      body.home details.home-nav > summary { display: list-item; cursor: pointer; font-weight: 600; padding: .35rem 0; }
      body.home details.home-nav > nav { padding: .2rem 0 .45rem; }
      body.home details.home-nav > nav.sitenav-deals { border-bottom: 0; margin-bottom: 0; padding-bottom: .45rem; }
      body.home header.home-hero h1 { font-size: 1.35rem; line-height: 1.25; margin: .55rem 0 .5rem; }
      body.home .job-pricer { margin-top: .3rem; padding: .75rem .8rem; }
      body.home .job-pricer-head { margin-bottom: .5rem; }
      body.home .job-pricer-ctrl { grid-template-columns: 1.6fr 1fr 1fr; gap: .4rem .5rem; margin-bottom: .6rem; }
      body.home .job-pricer-actions { grid-column: 1 / -1; }
      body.home .job-pricer-cards { gap: .5rem; }
    }
"""


def star_link() -> str:
    """Header "Star on GitHub" anchor. The href comes from core/repo_links.py (GITHUB), not a second copy."""
    root_path = str(ROOT_DIR)
    if root_path not in sys.path:
        sys.path.insert(0, root_path)
    from core import repo_links
    # root_url() is the repo home in github mode and None in self mode; in self mode the anchor is
    # only used to find and remove a link left by an earlier github-mode build, so fall back to GITHUB.
    href = repo_links.root_url() or repo_links.GITHUB
    return f'<a class="gh-star" href="{href}" rel="noopener">Star on GitHub</a>'


def __getattr__(name: str):
    # site_ui.STAR_LINK stays available to callers/tests, derived from repo_links at lookup time.
    if name == "STAR_LINK":
        return star_link()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_BRANDBAR = re.compile(r'(<header class="brandbar">)(.*?)(</header>)', re.S)


def inject_github_star(root: Path) -> int:
    """Add the header "Star on GitHub" link to every generated page that has the shared brand bar.

    Only when REPO_LINKS=github. In self mode nothing is added and any earlier link is removed, because
    no generated page may link to the GitHub repo then (tests/test_repo_links.py). Runs after every page
    writer, since the vendor sample and relaunch page writers reject that URL while they build a page.
    Idempotent: an existing link is removed before it is re-added.
    """
    root_path = str(ROOT_DIR)
    if root_path not in sys.path:
        sys.path.insert(0, root_path)
    from core import repo_links
    show = repo_links.root_url() is not None
    link = star_link()
    # Remove the link for either mode's markup, so a stale link never survives a flip back to self.
    stale = {link, f'<a class="gh-star" href="{repo_links.GITHUB}" rel="noopener">Star on GitHub</a>'}

    def fix(m):
        inner = m.group(2)
        for s in stale:
            inner = inner.replace(s, "")
        return m.group(1) + inner + (link if show else "") + m.group(3)

    n = 0
    skip = {".git", "node_modules", ".github", "mcp_server", "tests", "examples", "plugins", "skills"}
    for f in sorted(Path(root).rglob("*.html")):
        rel = f.relative_to(root).parts
        if rel[0] in skip:
            continue
        t = f.read_text(encoding="utf-8")
        if 'class="brandbar"' not in t:
            continue
        t2 = _BRANDBAR.sub(fix, t, count=1)
        if t2 != t:
            f.write_text(t2, encoding="utf-8")
            n += 1
    return n


def nav_html(base: str, canonical: str = "") -> str:
    def links(items):
        out = []
        for path, label in items:
            href = f"{base}/{path}"
            rel = canonical[len(base) + 1:] if canonical.startswith(base + "/") else None
            if rel is not None and rel.rstrip("/") == path.rstrip("/"):
                cur = ' aria-current="page"'
            elif rel and path and any(rel.startswith(pre) for pre in SECTIONS.get(path, ())):
                cur = ' aria-current="true"'
            else:
                cur = ""
            out.append(f'<a href="{href}"{cur}>{escape(label)}</a>')
        return "".join(out)
    return ('  <a class="skip" href="#content">Skip to content</a>\n'
            f'  <header class="brandbar"><a class="brand" href="{base}/"><img src="{base}/favicon-32.png" alt="" width="22" height="22" />Lantern Works</a>'
            '<span class="brand-tag">GPU prices, refreshed regularly, with each price\'s age shown</span></header>\n'
            f'  <nav class="sitenav" aria-label="Site">{links(NAV_ITEMS)}</nav>\n'
            f'  <nav class="sitenav sitenav-deals" aria-label="Deals">{links(DEALS_NAV_ITEMS)}</nav>\n')


OFFER_LABELS = {
    "verified_discount": "Vendor discount",
    "free_tier": "Free tier",
    "listed_discount": "Listed discount (unverified)",
    "trial": "Trial",
    "standard_referral": "Standard signup",
    "credit_only_referral": "Signup credit",
}


def filter_form_html(categories: list[str], offer_types: list[str]) -> str:
    cats = "".join(f'<option value="{escape(c)}">{escape(c)}</option>' for c in categories)
    offers = "".join(f'<option value="{escape(o)}">{escape(OFFER_LABELS.get(o, o))}</option>' for o in offer_types)
    return f"""  <form id="filters" role="search" aria-label="Search and filter deals" hidden onsubmit="return false">
    <label class="wide">Search deals <input id="f-q" type="search" placeholder="e.g. proxies, H100, email API" autocomplete="off"></label>
    <label>Category <select id="f-cat"><option value="">All</option>{cats}</select></label>
    <label>Offer type <select id="f-offer"><option value="">All</option>{offers}</select></label>
    <label>Max price (USD) <input id="f-max" type="number" min="0" step="any" inputmode="decimal" placeholder="any"></label>
    <label class="check"><input id="f-free" type="checkbox"> Free tier only</label>
    <label class="check"><input id="f-ver" type="checkbox"> Verified only</label>
    <p class="wide" style="margin:0"><span id="f-count" aria-live="polite"></span> · <a id="f-link" href="./">Link to these results</a></p>
  </form>
  <noscript><p class="meta">Search, filters and side-by-side compare need JavaScript. All deals are listed below by category, and the <a href="/ai-agent-tool-deals/">comparison pages</a> work without it.</p></noscript>
  <section id="cmp-view" hidden aria-labelledby="cmp-h" tabindex="-1"><h2 id="cmp-h">Side-by-side comparison</h2><div id="cmp-table" class="tscroll"></div></section>
  <div id="cmp-tray" hidden role="region" aria-label="Compare selection"><span id="cmp-n"></span><button type="button" id="cmp-go">Compare side by side</button><button type="button" id="cmp-clear">Clear</button></div>
"""


HOME_JS = r"""  <script>
(()=>{
  const $=id=>document.getElementById(id), cards=[...document.querySelectorAll("article.deal")], form=$("filters");
  if(!form||!cards.length) return;
  form.hidden=false;
  const q=new URLSearchParams(location.search), map={q:"f-q",cat:"f-cat",offer:"f-offer",max:"f-max"};
  for(const [k,id] of Object.entries(map)) if(q.get(k)) $(id).value=q.get(k);
  if(q.get("free")==="1") $("f-free").checked=true; if(q.get("verified")==="1") $("f-ver").checked=true;
  const txt=new Map(cards.map(c=>[c,c.textContent.toLowerCase()]));
  function apply(){
    const s=$("f-q").value.trim().toLowerCase(), cat=$("f-cat").value, off=$("f-offer").value, max=parseFloat($("f-max").value), fr=$("f-free").checked, ve=$("f-ver").checked;
    let n=0;
    for(const c of cards){
      const d=c.dataset, p=d.price===""?NaN:+d.price;
      const ok=(!s||s.split(/\s+/).every(w=>txt.get(c).includes(w)))&&(!cat||d.category===cat)&&(!off||d.offer===off)
        &&(isNaN(max)||(!isNaN(p)&&p<=max))&&(!fr||d.free==="1")&&(!ve||d.verified==="1");
      c.hidden=!ok; if(ok) n++;
    }
    for(const sec of document.querySelectorAll("main section")) sec.hidden=![...sec.querySelectorAll("article.deal")].some(a=>!a.hidden);
    $("f-count").textContent=`${n} of ${cards.length} deals shown`;
    const p=new URLSearchParams();
    for(const [k,id] of Object.entries(map)) if($(id).value) p.set(k,$(id).value);
    if(fr)p.set("free","1"); if(ve)p.set("verified","1");
    $("f-link").href=p.toString()?"?"+p:"./";
  }
  let t; form.addEventListener("input",()=>{ apply(); clearTimeout(t); t=setTimeout(()=>{ if($("f-q").value.trim()) document.dispatchEvent(new CustomEvent("lw:search",{detail:{active:true}})); },1200); }); apply();
  // compare up to 3
  const picked=[];
  for(const c of cards){
    const l=document.createElement("label"); l.className="cmp-pick";
    l.innerHTML=`<input type="checkbox"> Compare<span class="visually-hidden"> ${c.querySelector("h2 a").textContent}</span>`;
    const box=l.firstChild;
    box.addEventListener("change",()=>{
      if(box.checked){ if(picked.length>=3){box.checked=false; $("cmp-n").textContent="You can compare up to 3 deals."; return;} picked.push(c); }
      else picked.splice(picked.indexOf(c),1);
      $("cmp-tray").hidden=!picked.length; $("cmp-n").textContent=`${picked.length} selected (max 3)`; $("cmp-go").disabled=picked.length<2;
    });
    c.querySelector(".meta").append(l);
  }
  const esc=s=>String(s??"").replace(/[&<>"]/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
  $("cmp-clear").onclick=()=>{for(const c of picked) c.querySelector(".cmp-pick input").checked=false; picked.length=0; $("cmp-tray").hidden=true; $("cmp-view").hidden=true;};
  $("cmp-go").onclick=()=>{
    const rows=[["Deal",c=>`<a href="${esc(c.querySelector("h2 a").href)}">${esc(c.querySelector("h2 a").textContent)}</a>`],
      ["Vendor",c=>esc(c.dataset.advertiser)],["Category",c=>esc(c.dataset.category)],["Offer",c=>esc(c.dataset.offerLabel)],
      ["Price",c=>c.dataset.price===""?esc(c.dataset.priceLabel||"Pricing on vendor site"):"$"+esc(c.dataset.price)+(c.dataset.unit?" / "+esc(c.dataset.unit):"")],
      ["Free tier",c=>c.dataset.free==="1"?"Yes":"Not listed"],["Verified",c=>c.dataset.verifiedAt?esc(c.dataset.verifiedAt.slice(0,10)):"<em>unverified</em>"],
      ["Link type",c=>c.dataset.affiliate==="true"?"affiliate (rel=sponsored)":"public"],["Details",c=>esc(c.querySelector(".instructions")?.textContent||"")]];
    $("cmp-table").innerHTML=`<table><thead><tr><td></td>${picked.map(c=>`<th scope="col">${esc(c.dataset.advertiser)}</th>`).join("")}</tr></thead><tbody>${rows.map(([h,f])=>`<tr><th scope="row">${h}</th>${picked.map(c=>`<td>${f(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    document.dispatchEvent(new CustomEvent("lw:event",{detail:"compare"}));
    $("cmp-view").hidden=false; $("cmp-view").focus(); $("cmp-view").scrollIntoView({block:"start"});
  };
})();
  </script>
"""


# Privacy-safe usage counts through the existing Cloudflare Web Analytics beacon, which has no custom events
# but counts SPA route changes as page views (history.pushState / popstate). Each event becomes one aggregate
# page view of a virtual path: /e/out/<deal-id>/ (or /e/out/h-<vendor-hostname>/ for outbound links without a deal id), /e/search/, /e/calculator/, /e/compare/, /e/ref/<ref>/ (the landing ?ref= channel tag only). No cookies,
# storage, identifiers or other query values are sent; search terms are never recorded. Emitted only with the beacon.
# Deal links (data-deal) are also sent through the telemetry worker's /go/<id>?src=site redirect at click time
# (aggregate day x deal x src x ref count in D1, then 302 to the deal's stored redeem_url).
TRACK_JS = r"""  <script>
(()=>{
  const seen=new Set();
  // push a virtual route (counted once), then step back so history and the address bar are unchanged
  function lwTrack(name, then){
    if(seen.has(name)){ if(then) then(); return; } seen.add(name);
    let done=false; const fin=()=>{ if(done) return; done=true; removeEventListener("popstate",fin); if(then) then(); };
    try{ history.pushState(history.state,"","/e/"+name+"/"); addEventListener("popstate",fin); history.back(); setTimeout(fin,400); }
    catch(e){ fin(); }
  }
  window.lwTrack=lwTrack;
  let bypass=false;
  document.addEventListener("click",ev=>{
    const a=ev.target.closest&&ev.target.closest("a[href]"); if(!a||bypass) return;
    try{ const o=new URL(a.href,location.href);  // T51: tag outbound vendor links (utm_source=lanternworks) at click time
      if(/^https?:$/.test(o.protocol)&&o.hostname!==location.hostname&&!/(^|\.)thelanternworks\.com$/.test(o.hostname)&&!o.searchParams.has("utm_source")){ o.searchParams.set("utm_source","lanternworks"); a.href=o.href; } }catch(e){}
    let id;
    if(a.dataset.deal){ id="out/"+a.dataset.deal.replace(/[^a-z0-9-]/gi,"");
      // route deal links through the counted /go/ redirect (302 to the same stored redeem_url, utm_source kept; aggregate count only)
      const g=new URL("https://lantern-works-telemetry.lantern-works.workers.dev/go/"+id.slice(4)); g.searchParams.set("src","site");
      try{ const r=new URLSearchParams(location.search).get("ref"); if(r&&/^[a-z0-9][a-z0-9_-]{0,31}$/.test(r)) g.searchParams.set("ref",r); }catch(e){}
      a.href=g.href; }
    else {  // outbound vendor link without a deal id (GPU tables): count by hostname only, never path or query
      let u; try{ u=new URL(a.href,location.href); }catch(e){ return; }
      if(!/^https?:$/.test(u.protocol)||u.hostname===location.hostname||/(^|\.)thelanternworks\.com$/.test(u.hostname)) return;
      id="out/h-"+u.hostname.toLowerCase().replace(/^www\./,"").replace(/[^a-z0-9-]/g,"-").slice(0,60);
    }
    const sameTab=ev.button===0&&!ev.metaKey&&!ev.ctrlKey&&!ev.shiftKey&&!ev.altKey&&a.target!=="_blank";
    if(!sameTab){ lwTrack(id); return; }
    ev.preventDefault();
    lwTrack(id,()=>{ bypass=true; a.click(); bypass=false; });  // native navigation keeps rel/referrer behaviour
  },true);
  // rel055: a landing ?ref= channel tag (same pattern the hosted worker accepts) counts once as /e/ref/<ref>/; nothing else from the query is sent
  try{ const r=new URLSearchParams(location.search).get("ref"); if(r&&/^[a-z0-9][a-z0-9_-]{0,31}$/.test(r)) lwTrack("ref/"+r); }catch(e){}
  document.addEventListener("lw:search",ev=>{ if(ev.detail&&ev.detail.active) lwTrack("search"); });
  document.addEventListener("lw:event",ev=>lwTrack(String(ev.detail).replace(/[^a-z0-9-]/gi,"")));
})();
  </script>
"""
