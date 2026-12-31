"""/privacy/: what Lantern Works stores, kept accurate to the code and PRIVACY.md."""
from __future__ import annotations

from pathlib import Path
import sys as _rl_sys
_rl_sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402

PATH = "privacy"
ROOT = Path(__file__).resolve().parents[1]


def write(g) -> str:
    base = g.BASE
    body = f"""  <nav class="crumbs"><a href="{base}/">Lantern Works</a> › Privacy</nav>
  <h1>Privacy</h1>
  <p>This page describes what Lantern Works stores. It matches the code in this repository and the longer notes in <a href="{rl.file_url('PRIVACY.md')}">PRIVACY.md</a> and <a href="{rl.file_url('docs/MEASUREMENT.md')}">docs/MEASUREMENT.md</a>.</p>

  <h2 id="mcp-telemetry">The MCP package (<code>lantern-works-deals-mcp</code>)</h2>
  <p>Telemetry is <strong>off by default</strong>. With nothing set, the server sends no telemetry and writes no telemetry file. Its only network requests fetch the public feeds, with <code>User-Agent: lantern-works-deals-mcp/&lt;version&gt;</code>.</p>
  <p>Set <code>LANTERN_TELEMETRY=1</code> to opt in to an anonymous tool-call counter. It is enabled only when the value is exactly <code>1</code>. At most once per UTC day the server sends only these fields: tool name (<code>t</code>), package version (<code>v</code>), UTC day (<code>d</code>), call count (<code>n</code>), a random install id (<code>install_id</code>) stored locally at <code>~/.config/lantern-works/install_id</code> (or <code>$XDG_CONFIG_HOME/lantern-works/install_id</code>; you can delete it), and <code>ref</code> from <code>LANTERN_REF</code> (or <code>none</code>). The install id is a random UUID; it is not derived from an IP, name or hostname, and the file is never written when telemetry is off. It does not send tool arguments, queries or results, IPs, names or hostnames. Local counts sit in a cache file until the day is over (at most 7 unsent days). Failures are ignored and never block a tool call.</p>
  <p>The collector stores the total per (day, tool, version) and, when a valid install id is present, per (day, install id, ref, tool, version). Its rate limiter keeps an in-memory hash and does not write IP addresses to storage. Public <code>/v1/stats</code> totals include distinct and returning installs (a returning install is an install id seen on two or more distinct UTC days in the stats window) and counts by ref; raw install ids are never published. To turn telemetry off, unset <code>LANTERN_TELEMETRY</code> or set it to anything other than <code>1</code>.</p>

  <h2 id="hosted">The hosted MCP endpoint</h2>
  <p>The hosted worker at <code>https://lantern-works-mcp.lantern-works.workers.dev</code> publishes counts at <a href="https://lantern-works-mcp.lantern-works.workers.dev/stats.json">/stats.json</a>. Call counts are anonymous daily totals. Distinct-caller counts use a daily-salted hash. Weekly repeat-caller counts use a pseudonymous, weekly-rotating id, described below.</p>
  <ul>
    <li><strong>Call counts</strong> are totals per UTC day, kind (feed, tool or initialize), path or tool name, <code>ref</code> tag, user-agent class and source class. Those rows do not include an IP address or the raw user agent.</li>
    <li><strong>Distinct-caller counts</strong> (for <code>/mcp</code> POSTs and successful feed fetches) store only a <strong>daily-salted SHA-256 hash of the IP address and user agent</strong>, together with the same coarse buckets. The raw IP and user agent are never stored, logged or returned. A random salt is created for each UTC day and deleted when that day ends, so hashes from different days cannot be linked. The hashes themselves are kept for 120 days, then deleted. House and CI traffic is not counted.</li>
    <li><strong>Weekly repeat-caller counts</strong> (on MCP <code>initialize</code>, with a <code>+call</code> mark on the same weekly id when the client later makes a <code>tools/call</code>, and only when a Worker secret is set) store a <strong>pseudonymous, weekly-rotating</strong> id: a 16-character HMAC-SHA256 of the MCP client name, the client version and a coarse network prefix (IPv4 /24 or IPv6 /48), keyed by that secret plus the ISO week, so the same client on the same network keeps the same id within a week, and stored ids cannot be linked across weeks. The raw IP, the prefix, the client name and the client version are never stored, logged or returned. Each stored row holds only the ISO week, the hash and the UTC days that hash was seen; stored ids are deleted after about 18 weeks. Public counts at <code>/stats.json</code> are, per ISO week, <code>distinct_callers</code> (how many distinct hashes) and <code>callers_3plus_days</code> (how many of those hashes were seen on 3 or more distinct UTC days). Our own traffic, CI, known bots, GitHub Actions, MCP Registry health checks (the <code>mcp-registry</code> or <code>registry-install</code> ref tag, or a registry-like client name), and the in-house testing bot (<code>house-dogfood</code> or client name <code>lw-house-dogfood-trial</code>) are not counted. <code>callers_3plus_days</code> only includes hashes that also made a <code>tools/call</code> that week. Weeks that began before those marks were recorded publish <code>callers_3plus_days</code> as null with <code>null_reason</code> <code>tools_call_evidence_not_recorded</code> (never 0), plus <code>callers_3plus_days_unfiltered_legacy</code> (the old any-request count). If the secret is not set, or no usable network prefix is available, nothing is recorded and the request is unchanged.</li>
    <li><strong>Demand counts</strong> (for hosted GPU tool calls) are totals per UTC day, tool, GPU family, region group, price tier and cheapest provider. The GPU family and region group are bucketed to fixed lists: a missing value is stored as <code>any</code>, and anything else as <code>other</code>. The price tier and provider describe the first result in our own answer, or <code>none</code> when there was none. These rows do not include an IP address, the raw user agent, a caller hash, the tool arguments or any free text. They are kept for 120 days. House and CI traffic and known bots are not counted.</li>
    <li><strong>Opt-in price watches:</strong> if you create a watch key, the worker stores a hash of the key, the webhook URL, an optional email, your watches and per-key daily counts. Call arguments are not stored.</li>
  </ul>

  <h2 id="website">This website</h2>
  <p>The site uses Cloudflare Web Analytics for page views; it sets no cookies. Clicks on search, compare, calculator and outbound links are counted as virtual page views under <code>/e/...</code>. Deal links (and the <code>tracked_url</code> field in the feed and MCP results) go through a <code>/go/&lt;deal-id&gt;</code> redirect on the telemetry worker. Vendor links use <code>/go/v/&lt;vendor-slug&gt;</code> (the slug is resolved only from the served GPU feed: a disclosed referral URL, else that vendor&rsquo;s checked source URL, else the redeem URL of the vendor&rsquo;s only deal; never a caller-supplied URL). Both add one to an aggregate counter per UTC day, deal id (vendor links are stored as <code>v:&lt;slug&gt;</code>), provider, <code>src</code> and <code>?ref=</code> tag, then redirect to that listed URL. The counter also keeps a coarse user-agent class (<code>ua_class</code>: browser, bot, script, prefetch or other) worked out from the User-Agent and prefetch headers at request time; the raw user agent is never stored, so automated fetches can be left out of the published click count. No IP address, cookie, user agent or other identifier is stored.</p>

  <p class="meta">More: <a href="{base}/methodology/">Methodology</a> · <a href="{base}/install/">Install the MCP server</a>{rl.sep_root_link('Source code')}</p>
"""
    out = Path(g.ROOT) / PATH / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(g.page_shell(
        "Privacy: what Lantern Works stores",
        "What Lantern Works stores: opt-in MCP telemetry, hosted daily-salted SHA-256 hashes of IP and user agent for distinct-caller counts, a pseudonymous weekly-rotating repeat-caller id on hosted initialize, and cookie-free site analytics.",
        f"{base}/{PATH}/",
        body,
    ), encoding="utf-8")
    return PATH
