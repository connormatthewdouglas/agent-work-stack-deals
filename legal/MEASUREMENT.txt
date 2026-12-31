# Usage measurement (T51)

The hosted worker (`https://lantern-works-mcp.lantern-works.workers.dev`) keeps anonymous daily counters in the `hits` table. They are public at `/stats.json` under `hits`.

- **Key:** UTC day × kind (`feed`, `tool`, `initialize`) × path or tool name (or the MCP `clientInfo.name` for `initialize`) × `ref` × `ua_class` × `src_class`.
- **Not stored (hits table):** no IP address, user agent, arguments or per-caller identifier. The IP is only tested against GitHub's published Actions ranges (`src_class`), which are baked into the bundle on each deploy from api.github.com/meta. The `weekly_callers` table stores a weekly-rotating HMAC caller hash, not a raw identifier.
- **Retention:** at least 90 days; rows older than 120 days are pruned.
- **Distinct callers (`callers_daily`, `callers` in `/stats.json`):** privacy: only a daily-salted SHA-256 hash of IP + user agent is kept (the random salt lives in D1 for its UTC day only, then is deleted, and is never logged or returned); the raw IP and user agent are never stored. Counts are per UTC day × kind (`feed`, `mcp`) × `ref` × `ua_class` × `src_class`; house traffic (`src_class=house` or `github-actions`, or a house `ref` such as `ci`, `qa`, `test`, `smoke`, `house-*`, `t<N>`) is not counted. A request is also `src_class=house` when `CF-Connecting-IP` is in the `HOUSE_IPS` Worker secret, and `src_class=github-actions` when that IP is in the GitHub Actions runner CIDRs (from `api.github.com/meta` `actions`, baked into the worker at deploy). Classification happens before any hash is written; the raw IP is never stored. ASN matching is not used (Actions share Azure ASNs).
- **Weekly repeat callers (`weekly_callers` in `/stats.json`):** on the MCP `initialize` handshake (and, to mark tool use, on `tools/call`), if the `CALLER_ID_SECRET` Worker secret is set, the worker stores only `(iso_week, hash, distinct UTC days seen)`. The hash is a 16-character HMAC-SHA256 of `clientInfo.name | clientInfo.version |` a coarse network prefix (IPv4 /24 or IPv6 /48 from `CF-Connecting-IP`), keyed by the secret plus the ISO week string. The raw IP, the prefix and the client name are never stored, logged or returned. A hash that made at least one `tools/call` that week is marked in `days_seen` (a `+call` suffix; no schema change). `/stats.json` adds per ISO week `distinct_callers` (all stored hashes) and `callers_3plus_days` (hashes seen on 3 or more distinct UTC days that also made a `tools/call` that week; initialize-only hashes are omitted from `callers_3plus_days`). A week is covered by that tools/call rule only if it begins after the earliest ISO week that contains any `+call` mark (`days_seen` also lists initialize days, so the exact first mark calendar day is not recoverable). Weeks that are not covered publish `callers_3plus_days` as null with `null_reason` `tools_call_evidence_not_recorded` (never 0, which would mean nobody returned) and `callers_3plus_days_unfiltered_legacy` (the old any-request 3+ day count already stored, not a corrected figure). A 0 appears only on a covered week when evidence was recorded and no hash qualified. Stored ids are deleted after about 18 weeks. House and CI traffic, known bots, GitHub Actions (`src_class=github-actions`), MCP Registry health checks (`ref=mcp-registry` or `ref=registry-install`, or a client name that looks like the registry probe), and the in-house testing bot (`ref=house-dogfood` or `clientInfo.name` `lw-house-dogfood-trial`) are not counted. If the secret is unset, nothing is recorded and the request is unaffected.
- **Demand counts (`demand_daily` in hosted and site `/stats.json`, P8):** for hosted GPU tool calls (`compare_gpu_prices`, `estimate_job_cost`, `optimize_agent_stack`), totals per UTC day × tool × GPU family × region group × price tier × cheapest provider. The GPU family and region group are bucketed to fixed lists, and anything else is stored as `other`. The price tier and provider describe the first result in our own answer. These rows do not include an IP address, the raw user agent, a caller hash, the tool arguments or any free text. Kept for 120 days. House and CI traffic and known bots are not counted.
- **Opt-in MCP telemetry installs (`installs` in the telemetry worker `/v1/stats`, and `installs_by_ref` / `distinct_installs` / `returning_installs` in site `/stats.json`):** only when the installed client sets `LANTERN_TELEMETRY=1` (off by default). The client sends `t` (tool), `v` (version), `d` (UTC day), `n` (count), a random `install_id` (a UUID stored at `~/.config/lantern-works/install_id` or `$XDG_CONFIG_HOME/lantern-works/install_id`, deletable; never generated when telemetry is off) and `ref` from `LANTERN_REF` (or `none`). No IP, name or hostname is sent or stored. The collector keeps install rows so it can aggregate; public `/v1/stats` and site `/stats.json` publish aggregates only, never the raw install id. **Returning** means an install id observed on two or more distinct UTC days in the stats window (site `/stats.json` uses 120 days). Weekly `returning_installs` counts install ids seen in that ISO week that meet this 2+ day definition in the same window (the other day may fall outside the week). Test rows (`version=0.0.0`) are excluded.
- **ua_class:** `house` (lantern-works-gauge, lantern-works-qa, lantern-works-t41), `ci` (lantern-works-ci), `known-bot`, `mcp:<client>` (for example `mcp:lantern-works-pypi`, `mcp:claude`, `mcp:cursor`, `mcp:python-sdk`, `mcp:node`), `browser` or `other`.
- **src_class:** `house` (house or CI user agent), `github-actions` (the IP is in GitHub's Actions ranges) or `other`.

## Feeds through the worker

`GET /api/v1/<file>.json` and `/deals.json` on the worker return the same bytes as the site and are counted. They accept an optional `?ref=<tag>` (`[a-z0-9_-]`, max 32). Only 200 responses are counted, so unknown paths can't grow the table. Tool rows use known tool names only. `initialize` rows use a fixed client vocabulary: `mcp:*`, `other` or `none`.

Fetches straight from thelanternworks.com (GitHub Pages) cannot be counted, because Pages has no request logs.

## Per-key activity

When a pricing tool is called with an opt-in watch key (`Authorization: Bearer` or `api_key`), the key's weekly `pricing_calls` appear in `watches.weekly_per_key`. The key is shown only as an HMAC label. A missing or bad key never fails the pricing call.

## Tag your own traffic (house, never counted as outside use)

| Who | ref | User-Agent |
|---|---|---|
| CI (GitHub Actions) | `ref=ci` | `lantern-works-ci` |
| Release maintainer QA scripts, including MCP python-sdk (`streamablehttp_client(url + "?ref=qa", headers={"User-Agent": "lantern-works-qa"})`) | `ref=qa` | `lantern-works-qa` |
| T41 release gate (live mode reads `/api/v1/*.json` through the worker) | `ref=t41` | `lantern-works-ci/1 (T41 release gate; ref=t41)` |
| QA scripts | `ref=qa` or `ref=t41` | `lantern-works-gauge` (please set this in your own scripts) |
| GitHub Actions runners (any UA/ref) | (not required) | Classified by `CF-Connecting-IP` in the baked `api.github.com/meta` `actions` CIDRs (`src_class=github-actions`) |
| Box / other house egress | (not required) | Classified by `CF-Connecting-IP` in the `HOUSE_IPS` Worker secret (`src_class=house`). A release maintainer sets the secret; the raw IP is not in git. |

## User agents of our own clients

- **PyPI client:** `lantern-works-deals-mcp/<version> (pypi-client)`.
- **Hosted worker's fetches:** `lantern-works-deals-mcp/<version> (hosted-worker)`.

## Outbound links

Links to vendors on the site get `utm_source=lanternworks` at click time, unless the link already has a `utm_source`. The feeds, and `deals.json` in particular, are unchanged.
