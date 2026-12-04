"""/report-price/: wrong-price report page.

REPO_LINKS=self is gated by LW_REPORT_FORM_LIVE (or site_config.json REPORT_FORM_LIVE;
the env var wins). Off by default: the page is published as a coming-soon state and does
not post. On: a small vanilla JS form posts to the hosted worker and prefills from query
params. GitHub mode keeps the older prefilled GitHub issue-form flow.

Deep link when the form is live:
  /report-price/?rate_id=...&series_key=...&provider=...&gpu=...&tier=...&price_seen=...&observed_at=...&reason=...&note=...
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlencode
import sys as _sys

_sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402
from core.report_issue import form_live  # noqa: E402

PATH = "report-price"
REPO = "https://github.com/connormatthewdouglas/agent-work-stack-deals"
TEMPLATE = "wrong-price.yml"
# GitHub issue-form field ids (github mode only).
FIELDS = ("vendor", "gpu", "shown_price", "observed_price", "source_url", "page_url", "deal_id", "observed_at", "notes")
# On-site form fields (must match the hosted POST /report-price contract).
FORM_FIELDS = ("rate_id", "series_key", "provider", "gpu", "tier", "price_seen", "observed_at", "reason", "note")
REASONS = ("wrong_price", "out_of_stock", "wrong_link", "other")
NOTE_MAX = 500
ENDPOINT = "https://lantern-works-mcp.lantern-works.workers.dev/report-price"
WORKER_ORIGIN = "https://lantern-works-mcp.lantern-works.workers.dev"


def issue_url(**vals: str) -> str:
    """Python twin of the github-mode page's JS, used by tests and for no-JS fallback links."""
    q = {"template": TEMPLATE, "title": f"[wrong price] {vals.get('vendor', '')} {vals.get('gpu', '')}".strip()}
    q.update({k: v for k, v in vals.items() if k in FIELDS and v})
    return f"{REPO}/issues/new?{urlencode(q)}"


def prefill_from_query(params: dict[str, str]) -> dict[str, str]:
    """Map query params onto the on-site form fields (first value only; unknown keys ignored)."""
    out: dict[str, str] = {}
    for k in FORM_FIELDS:
        v = params.get(k)
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        s = str(v).strip()
        if s:
            out[k] = s
    if out.get("note") and len(out["note"]) > NOTE_MAX:
        out["note"] = out["note"][:NOTE_MAX]
    return out


GITHUB_JS = """<script>
(function(){
const REPO=%(repo)s, TPL=%(tpl)s, f=document.getElementById("rp"), out=document.getElementById("rp-link"), st=document.getElementById("rp-status");
const $=id=>document.getElementById(id); let rows=[];
const key=r=>[r.deal_id,r.gpu,r.vram_gb,r.tier,r.gpu_count].join("|");
const label=r=>r.gpu+(r.vram_gb?" "+r.vram_gb+" GB":"")+" · "+r.tier+(r.gpu_count>1?" · "+r.gpu_count+"x":"");
function vendors(){const s=$("rp-vendor");const vs=[...new Set(rows.map(r=>r.advertiser))].sort((a,b)=>a.localeCompare(b));
 s.textContent=""; const o0=document.createElement("option"); o0.value=""; o0.textContent="Choose vendor"; s.appendChild(o0);
 vs.forEach(function(v){const o=document.createElement("option"); o.textContent=v; s.appendChild(o);});}
function gpus(){const v=$("rp-vendor").value,s=$("rp-row");const rs=rows.filter(r=>r.advertiser===v);
 s.textContent=""; const o0=document.createElement("option"); o0.value=""; o0.textContent="Choose GPU"; s.appendChild(o0);
 rs.forEach(function(r){const o=document.createElement("option"); o.value=key(r); o.textContent=label(r); s.appendChild(o);}); pick();}
function pick(){const r=rows.find(x=>key(x)===$("rp-row").value);
 $("rp-shown").value=r&&r.hourly_equiv_usd!=null?r.hourly_equiv_usd:"";$("rp-src").value=r?(r.source_url||""):"";build();}
function build(){const r=rows.find(x=>key(x)===$("rp-row").value);const v=$("rp-vendor").value;
 const gpu=r?label(r):"";const q=new URLSearchParams({template:TPL,title:("[wrong price] "+v+" "+(r?r.gpu:"")).trim()});
 const add=(k,x)=>{if(x)q.set(k,x)};add("vendor",v);add("gpu",gpu);add("shown_price",$("rp-shown").value);
 add("observed_price",$("rp-obs").value);add("source_url",$("rp-src").value);add("page_url",$("rp-page").value);
 add("deal_id",r?r.deal_id:"");add("observed_at",new Date().toISOString());add("notes",$("rp-notes").value);
 out.href=REPO+"/issues/new?"+q.toString();}
f.addEventListener("input",build);$("rp-vendor").addEventListener("change",gpus);$("rp-row").addEventListener("change",pick);
fetch("/api/v1/gpu-prices.json").then(r=>r.json()).then(d=>{rows=(d.rates||[]);vendors();
 const p=new URLSearchParams(location.search);$("rp-page").value=p.get("page")||document.referrer||"";
 const m=rows.find(r=>r.deal_id===p.get("deal_id")&&(!p.get("gpu")||r.gpu===p.get("gpu"))&&(!p.get("tier")||r.tier===p.get("tier"))&&(!p.get("vram_gb")||String(r.vram_gb)===p.get("vram_gb")));
 if(m){$("rp-vendor").value=m.advertiser;gpus();$("rp-row").value=key(m);pick();}
 st.textContent="Loaded "+rows.length+" tracked rates from the live feed ("+(d.feed_updated_at||"")+").";build();})
 .catch(function(){st.textContent="Couldn't load the live feed; type the details on GitHub instead.";});
build();
})();
</script>
"""


LIVE_JS = """<script>
(function(){
const ENDPOINT=%(endpoint)s, FIELDS=%(fields)s, NOTE_MAX=%(note_max)s;
const form=document.getElementById("rp"), st=document.getElementById("rp-status");
const thanks=document.getElementById("rp-thanks"), sent=document.getElementById("rp-sent");
const $=function(id){return document.getElementById(id);};
function setStatus(msg){st.textContent=msg;}
function prefill(){
  const p=new URLSearchParams(location.search);
  FIELDS.forEach(function(k){
    const el=$("rp-"+k); if(!el) return;
    const v=p.get(k); if(v) el.value=v;
    const max=el.maxLength;
    if(max>0 && el.value.length>max) el.value=el.value.slice(0,max);
  });
  if(!$("rp-observed_at").value) $("rp-observed_at").value=new Date().toISOString();
  if(!$("rp-reason").value) $("rp-reason").value="wrong_price";
}
function payload(){
  const out={};
  FIELDS.forEach(function(k){
    const el=$("rp-"+k); let v=el?String(el.value||"").trim():"";
    if(k==="price_seen"){
      if(!v){ out[k]=null; return; }
      const n=Number(v);
      out[k]=Number.isFinite(n)?n:v;
      return;
    }
    if(k==="note" && v.length>NOTE_MAX) v=v.slice(0,NOTE_MAX);
    out[k]=v||null;
  });
  if(!out.observed_at) out.observed_at=new Date().toISOString();
  return out;
}
function showSent(data){
  sent.textContent="";
  const ul=document.createElement("ul");
  FIELDS.forEach(function(k){
    const v=data[k];
    if(v==null || v==="") return;
    const li=document.createElement("li");
    const strong=document.createElement("strong");
    strong.textContent=k+": ";
    li.appendChild(strong);
    li.appendChild(document.createTextNode(String(v)));
    ul.appendChild(li);
  });
  sent.appendChild(ul);
}
function fieldError(body){
  if(body && body.error && body.error.message) return String(body.error.message);
  return "Please check the fields and try again.";
}
form.addEventListener("submit", function(ev){
  ev.preventDefault();
  const data=payload();
  if(!data.rate_id && !data.series_key){
    setStatus("rate_id or series_key is required");
    $("rp-rate_id").focus();
    return;
  }
  if(data.note && String(data.note).length>NOTE_MAX){
    setStatus("note must be at most "+NOTE_MAX+" characters");
    return;
  }
  setStatus("Sending…");
  fetch(ENDPOINT, {method:"POST", headers:{"content-type":"application/json"}, body:JSON.stringify(data)})
    .then(function(res){
      return res.text().then(function(t){
        var body=null;
        try{ body=t?JSON.parse(t):null; }catch(e){ body=null; }
        return {status:res.status, body:body};
      });
    })
    .then(function(r){
      if(r.status===201){
        form.hidden=true;
        thanks.hidden=false;
        showSent(data);
        setStatus("Thank you. Your report was received.");
        thanks.focus();
        return;
      }
      if(r.status===400){ setStatus(fieldError(r.body)); return; }
      if(r.status===429){ setStatus("too many reports, try later"); return; }
      setStatus("try later");
    })
    .catch(function(){ setStatus("try later"); });
});
prefill();
})();
</script>
"""


def _coming_soon_body(base: str) -> str:
    docs = rl.file_url("docs/REPORT-WRONG-PRICE.md")
    return f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › <a href="{base}/methodology/">Methodology</a> › Report a wrong price</nav>
  <h1>Report a wrong GPU price</h1>
  <p>Saw a different price on a vendor's page than the one Lantern Works shows? It is re-checked by hand against the vendor's own page, and nothing changes in the feed until it is verified there (see <a href="{base}/methodology/">how prices are checked</a>).</p>
  <p><strong>The public report form is coming soon.</strong> This page is not taking submissions yet. When it opens, it will post only public price fields to Lantern Works' hosted worker. No email or contact details are collected. The worker stores no raw IP or user agent; it keeps a salted daily hash of IP and user agent for abuse control. Any note is stored as plain text (never as HTML). The process is written up in <a href="{docs}">REPORT-WRONG-PRICE</a>.</p>
  <h2 id="fields">What a report will contain</h2>
  <ul>
    <li>A <code>rate_id</code> or <code>series_key</code> (at least one) so the row can be found again</li>
    <li><strong>Provider</strong>, <strong>GPU</strong>, <strong>tier</strong> and the <strong>price you saw</strong> (a number, USD per GPU-hour)</li>
    <li>When you checked (<code>observed_at</code>, an ISO time) and a reason: wrong price, out of stock, wrong link, or other</li>
    <li>An optional plain-text note (at most 500 characters)</li>
  </ul>
"""


def _live_form_body(base: str) -> str:
    docs = rl.file_url("docs/REPORT-WRONG-PRICE.md")
    reasons = "\n".join(
        f'      <option value="{r}">{r.replace("_", " ")}</option>' for r in REASONS
    )
    js = LIVE_JS % {
        "endpoint": json.dumps(ENDPOINT),
        "fields": json.dumps(list(FORM_FIELDS)),
        "note_max": str(NOTE_MAX),
    }
    return f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › <a href="{base}/methodology/">Methodology</a> › Report a wrong price</nav>
  <h1>Report a wrong GPU price</h1>
  <p>Saw a different price on a vendor's page than the one Lantern Works shows? Tell us and it will be re-checked by hand against the vendor's own page. Nothing changes in the feed until it is verified there (see <a href="{base}/methodology/">how prices are checked</a>).</p>
  <p>This form posts to Lantern Works' hosted worker. No GitHub account or email is required. We do not collect an email address or contact details. The worker stores no raw IP or user agent; it keeps a salted daily hash of IP and user agent for abuse control. An optional note is stored as plain text only (never rendered as HTML), at most 500 characters. See <a href="{docs}">what a report stores</a>.</p>
  <form id="rp" class="report-form" action="#" method="post" novalidate>
    <p id="rp-status" class="meta" role="status" aria-live="polite"></p>
    <p>Identify the row with a <code>rate_id</code> or a <code>series_key</code> (at least one is required). Links from a price row or an MCP result fill these in.</p>
    <p>
      <label for="rp-rate_id">Rate id</label>
      <input id="rp-rate_id" name="rate_id" autocomplete="off" maxlength="200" spellcheck="false">
    </p>
    <p>
      <label for="rp-series_key">Series key</label>
      <input id="rp-series_key" name="series_key" autocomplete="off" maxlength="200" spellcheck="false">
    </p>
    <p>
      <label for="rp-provider">Provider</label>
      <input id="rp-provider" name="provider" autocomplete="off" maxlength="200">
    </p>
    <p>
      <label for="rp-gpu">GPU</label>
      <input id="rp-gpu" name="gpu" autocomplete="off" maxlength="200">
    </p>
    <p>
      <label for="rp-tier">Tier</label>
      <input id="rp-tier" name="tier" autocomplete="off" maxlength="200">
    </p>
    <p>
      <label for="rp-price_seen">Price you saw (USD per GPU-hour)</label>
      <input id="rp-price_seen" name="price_seen" type="number" inputmode="decimal" step="any" min="0" max="1000000">
    </p>
    <p>
      <label for="rp-observed_at">When you saw it (ISO time; defaults to now)</label>
      <input id="rp-observed_at" name="observed_at" autocomplete="off" maxlength="200" spellcheck="false" placeholder="2026-12-04T12:00:00Z">
    </p>
    <p>
      <label for="rp-reason">Reason</label>
      <select id="rp-reason" name="reason" required>
{reasons}
      </select>
    </p>
    <p>
      <label for="rp-note">Note (optional, plain text, at most 500 characters)</label>
      <textarea id="rp-note" name="note" rows="4" maxlength="500"></textarea>
    </p>
    <p><button type="submit">Submit report</button></p>
  </form>
  <div id="rp-thanks" hidden tabindex="-1">
    <h2>Thank you</h2>
    <p>Your report was received. Here is what was sent:</p>
    <div id="rp-sent"></div>
  </div>
  <noscript><p>JavaScript is required to send a report from this page. The fields and data handling are described in <a href="{docs}">REPORT-WRONG-PRICE</a>.</p></noscript>
  <h2 id="fields">What a report contains</h2>
  <ul>
    <li>A <code>rate_id</code> or <code>series_key</code> (at least one)</li>
    <li><strong>Provider</strong>, <strong>GPU</strong>, <strong>tier</strong> and the <strong>price you saw</strong></li>
    <li>When you checked and a reason (wrong price, out of stock, wrong link, or other)</li>
    <li>An optional plain-text note (never HTML)</li>
  </ul>
  <style>.report-form label{{display:block;margin:.2em 0;font-weight:600}}.report-form p{{margin:.7em 0;max-width:36em}}.report-form select,.report-form input,.report-form textarea,.report-form button{{width:100%;max-width:32em;box-sizing:border-box;font:inherit;padding:.45em;display:block}}.report-form button{{width:auto;padding:.5em 1em;margin-top:.2em;cursor:pointer}}</style>
{js}"""


def _github_form_body(base: str) -> str:
    fallback = issue_url()
    return f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › <a href="{base}/methodology/">Methodology</a> › Report a wrong price</nav>
  <h1>Report a wrong GPU price</h1>
  <p>Saw a different price on a vendor's page than the one Lantern Works shows? Tell us and it will be re-checked by hand against the vendor's own page. Nothing changes in the feed until it is verified there (see <a href="{base}/methodology/">how prices are checked</a>).</p>
  <p>This form doesn't send anything by itself: it opens a prefilled issue on GitHub (a free GitHub account is needed) that you review and submit. Reports are public, so don't include account or billing details.</p>
  <form id="rp" class="report-form" onsubmit="return false">
    <p id="rp-status" class="meta">Loading tracked rates from the live feed…</p>
    <label>Vendor<br><select id="rp-vendor"><option value="">Choose vendor</option></select></label>
    <label>GPU and tier<br><select id="rp-row"><option value="">Choose GPU</option></select></label>
    <label>Price we show (USD per GPU-hour)<br><input id="rp-shown" inputmode="decimal" readonly></label>
    <label>Price you saw (USD, with its unit)<br><input id="rp-obs" placeholder="e.g. 2.49/hr per GPU"></label>
    <label>Vendor page URL where you saw it<br><input id="rp-src" type="url" placeholder="https://"></label>
    <label>Lantern Works page you were on<br><input id="rp-page" type="url"></label>
    <label>Notes (region, min GPUs, spot or on-demand…)<br><textarea id="rp-notes" rows="3"></textarea></label>
    <p><a id="rp-link" class="btn" href="{fallback}" rel="noopener" target="_blank">Open prefilled report on GitHub</a></p>
  </form>
  <noscript><p>JavaScript is off: <a href="{fallback}">open the blank report form on GitHub</a>.</p></noscript>
  <h2 id="fields">What a report contains</h2>
  <ul>
    <li><strong>Vendor</strong>, <strong>GPU</strong> (with VRAM and tier) and the feed <code>deal_id</code></li>
    <li><strong>Shown price</strong>: our <code>hourly_equiv_usd</code> for that row, read from the live feed</li>
    <li><strong>Observed price</strong> and the <strong>source URL</strong> where you saw it, plus when you checked</li>
  </ul>
  <p class="meta">Agents and scripts can open the same report directly: <code>{REPO}/issues/new?template={TEMPLATE}&amp;vendor=…&amp;gpu=…&amp;shown_price=…&amp;observed_price=…&amp;source_url=…</code></p>
  <style>.report-form label{{display:block;margin:.6em 0;max-width:100%}}.report-form select,.report-form input,.report-form textarea{{width:100%;max-width:32em;box-sizing:border-box;font:inherit;padding:.35em}}.report-form .btn{{display:inline-block;padding:.5em .9em;border:1px solid currentColor;border-radius:6px;text-decoration:none}}</style>
{GITHUB_JS % {"repo": json.dumps(REPO), "tpl": json.dumps(TEMPLATE)}}"""


def write(g) -> str:
    base = g.BASE
    if rl.is_self() and form_live():
        body = _live_form_body(base)
        desc = "Saw a different GPU rental price on a vendor's page? Send a short report so Lantern Works re-checks it against the vendor's own page. No email or account is required."
    elif rl.is_self():
        body = _coming_soon_body(base)
        desc = "The public form to report a wrong GPU price is coming soon. Lantern Works re-checks reported prices against the vendor's own page."
    else:
        body = _github_form_body(base)
        desc = "Saw a different GPU rental price on a vendor's page? Open a prefilled report so Lantern Works re-checks it against the vendor's own page."
    out = Path(g.ROOT) / PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(g.page_shell("Report a wrong GPU price | Lantern Works",
                                desc,
                                f"{base}/{PATH}/", body), encoding="utf-8")
    return PATH
