"""/api/: public JSON feeds and hosted MCP documentation."""
from __future__ import annotations

from pathlib import Path
import sys as _rl_sys
_rl_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402

PATH = "api"
ROOT = Path(__file__).resolve().parents[1]


def write(g) -> str:
    base = g.BASE
    body = f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › API</nav>
  <h1>Public API</h1>
  <p>Lantern Works publishes GPU rental prices and deal data as JSON on this site, and a hosted MCP server. The feeds and the MCP server are public: no API key is required.</p>

  <h2 id="endpoints">JSON feeds</h2>
  <p>These URLs are already linked from pages on this site. Each returned HTTP 200 when checked, with no Authorization header.</p>
  <ul>
    <li><a href="{base}/api/v1/gpu-prices.json"><code>{base}/api/v1/gpu-prices.json</code></a> — complete GPU price feed. Top-level fields include <code>feed_updated_at</code>, <code>license</code>, <code>methodology</code>, <code>ranking</code>, <code>hours_per_month</code> (730), <code>rates</code>, <code>unpriced</code> and <code>held_stale</code>. Each <code>rates</code> row includes <code>advertiser</code>, <code>gpu</code>, <code>vram_gb</code>, <code>price_usd</code>, <code>unit</code>, <code>tier</code>, <code>hourly_equiv_usd</code>, <code>billing</code>, <code>source_url</code> and <code>verified_at</code>.</li>
    <li><a href="{base}/api/v1/gpu-price-changes.json"><code>/api/v1/gpu-price-changes.json</code></a> — rates that went down, up, newly tracked or dropped between the last two daily snapshots (RSS: <a href="{base}/api/v1/gpu-price-changes.xml"><code>/api/v1/gpu-price-changes.xml</code></a>).</li>
    <li><a href="{base}/api/v1/gpu-price-digest.json"><code>/api/v1/gpu-price-digest.json</code></a> — digest of the biggest daily and 7-day tracked price moves (RSS: <a href="{base}/api/v1/gpu-price-digest.xml"><code>/api/v1/gpu-price-digest.xml</code></a>).</li>
    <li><a href="{base}/api/v1/gpu-prices/history.json"><code>/api/v1/gpu-prices/history.json</code></a> — daily price history.</li>
    <li><a href="{base}/data/snapshots/index.json"><code>/data/snapshots/YYYY-MM-DD.json</code></a> — dated daily snapshots of tracked GPU prices. The <a href="{base}/data/snapshots/index.json">index</a> lists the days on file (the series starts 2026-10-27; not every calendar day has a file).</li>
    <li><a href="{base}/api/v1/gpu/index.json"><code>/api/v1/gpu/index.json</code></a> — small per-model index. Each model has a feed such as <a href="{base}/api/v1/gpu/h100.json"><code>/api/v1/gpu/h100.json</code></a>.</li>
    <li><a href="{base}/api/v1/deals.json"><code>/api/v1/deals.json</code></a> — deal feed. <a href="{base}/deals.json"><code>/deals.json</code></a> is a legacy alias of the same feed.</li>
    <li><a href="{base}/api/v1/stack-pricing.json"><code>/api/v1/stack-pricing.json</code></a> — cited plan prices for stack cost estimates.</li>
    <li><a href="{base}/api/v1/coverage.json"><code>/api/v1/coverage.json</code></a> — GPU model × vendor coverage matrix.</li>
    <li><a href="{base}/api/v1/gpu-price-index.json"><code>/api/v1/gpu-price-index.json</code></a> and <a href="{base}/api/v1/gpu-price-index.csv"><code>.csv</code></a> — historical index used on the GPU index pages.</li>
    <li><a href="{base}/api/v1/receipts.json"><code>/api/v1/receipts.json</code></a> and <a href="{base}/api/v1/receipts-proof-pack.json"><code>/api/v1/receipts-proof-pack.json</code></a> — receipt records linked from the <a href="{base}/receipts/">receipts</a> page.</li>
  </ul>
  <p>Machine-readable description of these feeds and of the hosted worker endpoints that exist and respond: <a href="{base}/openapi.json"><code>{base}/openapi.json</code></a> (OpenAPI 3.1). Domain discovery for the hosted MCP server uses an <a href="{base}/.well-known/ai-catalog.json">AI Catalog</a> at <code>/.well-known/ai-catalog.json</code>, which points at the <a href="{base}/mcp/server-card.json">MCP Server Card</a>. Agent discovery stays at the existing <a href="{base}/agent.json"><code>/agent.json</code></a> (also listed in the catalog). This site does not publish <code>/.well-known/agent-card.json</code> or <code>/.well-known/agent.json</code>: those paths are the A2A Agent Card (and a contested alias), and this site is not an A2A server. Official MCP discovery does not use <code>/.well-known/mcp.json</code>; the recommended card location on the worker (<code>/mcp/server-card</code>) is not published there yet.</p>

  <h2 id="mcp">Hosted MCP</h2>
  <p>Streamable HTTP at <code>https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=api-docs</code>. The endpoint accepts POST JSON-RPC. A GET request returns 405 and states that Server-sent event streams are not offered; use POST. No API key is required for the public tools: an <code>initialize</code> call with no Authorization header returned HTTP 200.</p>

  <h2 id="auth">Authentication</h2>
  <p>No API key is required for the JSON feeds or the hosted MCP server. A GET of <code>/api/v1/gpu-prices.json</code> and an MCP <code>initialize</code> with no Authorization header both returned HTTP 200.</p>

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
