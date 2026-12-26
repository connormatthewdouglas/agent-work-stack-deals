# Lantern Works GPU Prices: cloud GPU rental prices for agents, over MCP and JSON

Free MCP server for GPU cloud rental prices, price changes and deals. The local uvx package is read-only; the hosted endpoint adds optional price watches and alerts. Ask one question, get cited prices that compare cloud GPU rental prices (H100, H200, A100, L40S, RTX 4090/5090 and more) across tracked providers, cheapest first. Every price links to the vendor's own page and shows when it was checked. No API key. "Cheapest" always means cheapest among tracked providers, not the whole market.

[![PyPI](https://img.shields.io/pypi/v/lantern-works-deals-mcp)](https://pypi.org/project/lantern-works-deals-mcp/) [![Python](https://img.shields.io/pypi/pyversions/lantern-works-deals-mcp)](https://pypi.org/project/lantern-works-deals-mcp/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![MCP Registry](https://img.shields.io/badge/MCP_Registry-com.thelanternworks%2Flantern--works--deals-blue)](https://registry.modelcontextprotocol.io/v0/servers/com.thelanternworks%2Flantern-works-deals/versions/latest) [![Data: CC BY 4.0](https://img.shields.io/badge/data-CC_BY_4.0-lightgrey)](LICENSE-DATA)

[![connormatthewdouglas/agent-work-stack-deals MCP server](https://glama.ai/mcp/servers/connormatthewdouglas/agent-work-stack-deals/badges/score.svg)](https://glama.ai/mcp/servers/connormatthewdouglas/agent-work-stack-deals)

[![Install in Cursor](https://cursor.com/deeplink/mcp-install-dark.svg)](https://cursor.com/en/install-mcp?name=lantern-works-gpu-prices&config=eyJ1cmwiOiJodHRwczovL2xhbnRlcm4td29ya3MtbWNwLmxhbnRlcm4td29ya3Mud29ya2Vycy5kZXYvbWNwP3JlZj1yZWFkbWUtY3Vyc29yLWJ1dHRvbiJ9) [![Install in VS Code](https://img.shields.io/badge/VS_Code-Install_MCP_server-0098FF)](https://vscode.dev/redirect/mcp/install?name=lantern-works-gpu-prices&config=%7B%22type%22%3A%22http%22%2C%22url%22%3A%22https%3A//lantern-works-mcp.lantern-works.workers.dev/mcp%3Fref%3Dreadme-vscode-button%22%7D)

<!-- LIVE_GPU_PRICES_START -->
## Live GPU prices

Cheapest tracked rate per GPU, from the public feed (feed updated 2026-12-26T03:02:57Z). Same headline each model's rental page on [thelanternworks.com](https://thelanternworks.com/gpu/?ref=readme) names as cheapest among tracked providers; spot, marketplace and interruptible rates are included when they are the lowest, and the offer type is shown. Stock status is the feed's own availability reading for that row: "unknown" means no current stock signal, not sold out. Prices are not real-time; confirm on the vendor's page before you rent.

| GPU | Cheapest tracked provider | $/hr | Stock status | Checked at |
|---|---|---|---|---|
| H100 | Verda (formerly DataCrunch) (H100 SXM, Spot instance (1x GPU)) | $2.27/hr | unknown (stale availability, last checked 2026-12-25 21:50 ET) | 2026-12-25T19:35:08Z |
| H200 | Verda (formerly DataCrunch) (H200 SXM, Spot instance (1x GPU)) | $3.19/hr | unknown | 2026-12-25T19:35:08Z |
| B200 | Verda (formerly DataCrunch) (B200, Spot instance (1x GPU)) | $3.762/hr | unknown | 2026-12-25T21:24:15Z |
| A100 | Verda (formerly DataCrunch) (A100 SXM, Spot instance (1x GPU)) | $0.604/hr | unknown (stale availability, last checked 2026-12-25 21:50 ET) | 2026-12-25T19:35:08Z |
| RTX 5090 | Lium (RTX 5090, Marketplace spot node (interruptible; lowest minimum bill)) | $0.49/hr | available when checked | 2026-12-26T02:33:06Z |

One line: `curl -s https://thelanternworks.com/api/v1/gpu-prices.json` for the JSON feed, or `uvx lantern-works-deals-mcp` for the MCP server.

**Star to bookmark live GPU prices.**
<!-- LIVE_GPU_PRICES_END -->

## What an agent gets in one call

| Call | What comes back |
|---|---|
| `estimate_job_cost(gpu_family="A100", job_hours=8)` | The cost of one job (not per hour) across tracked providers, with assumptions, missing costs and a re-openable quote (`rebuild_quote`). Recommended first call. |
| `compare_gpu_prices(gpu="H100")` | Rental prices for that model across tracked providers, cheapest first, each with `source_url`, `checked_at` and its data age. Stale prices are flagged and never ranked ahead of fresh ones. |
| `find_available_gpus(gpu="H100", gpus=8)` | Who has N x that GPU with a current in-stock check. Stock claims expire; unknown stock is never reported as available. |
| `create_alert(...)` / `check_alerts(...)` | Poll-only price alerts (hosted endpoint only): no webhook, email or account. An alert never fires on a stale price. |
| `get_price_changes(...)`, `get_price_trend(...)`, `compare_gpu_prices(include_history=true)` | What moved since a date, 7- and 30-day trends, and per-rate price history from daily snapshots. |

Prices are read from vendors' public pages and APIs and re-checked on a schedule; they are not real-time. Confirm on the vendor's page before you spend. Some result links are referral links; Lantern Works may earn a commission, and that never changes ranking.

## Install (copy and paste)

Hosted, nothing to install (Streamable HTTP):

```bash
claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme"
```

Local (stdio, Python 3.10+, PyPI package `lantern-works-deals-mcp`):

```bash
claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp
```

Any other MCP client: add the URL `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme`, or run `uvx lantern-works-deals-mcp`. Per-client config (Claude Desktop, Cursor, VS Code, Windsurf, Cline, Codex) is [below](#connect-your-client). No MCP client? Read the JSON directly: [api/v1/gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), or the small per-model feeds at [api/v1/gpu/index.json](https://thelanternworks.com/api/v1/gpu/index.json).

Then make this first call (copy and paste):

```
estimate_job_cost(gpu_family="A100", job_hours=8)
```

It returns the cost of one 8-hour A100 job among tracked providers — a compute subtotal, not an hourly rate — lowest current compute subtotal first, each with the vendor source page and check time. Review assumptions and missing_costs (storage, egress, taxes). Prices change; the call always uses the current feed. You can also ask in plain language: *"What would 8 hours on an A100 cost?"*

![Lantern Works: live GPU rental prices compared across tracked providers](docs/assets/demo.gif)

[thelanternworks.com](https://thelanternworks.com/?ref=readme) · [Public API docs](https://thelanternworks.com/api/?ref=readme) · [Methodology](https://thelanternworks.com/methodology/?ref=readme) · [Receipts](https://lantern-works-mcp.lantern-works.workers.dev/receipts/?ref=receipts-readme)

## Connect your client

Hosted URL: `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme` (`?ref=` only tags which snippet was used). Local command: `uvx lantern-works-deals-mcp` (or `pip install lantern-works-deals-mcp`, then `lantern-works-deals-mcp`).

**Claude Code**
```bash
claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-claude-code"
# or local stdio:
claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp
```

**Claude Desktop**: `claude_desktop_config.json` (Settings → Developer → Edit Config). Or add the hosted URL under Settings → Connectors → Add custom connector: `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-claude-desktop`
```json
{ "mcpServers": { "lantern-works-deals": { "command": "uvx", "args": ["lantern-works-deals-mcp"] } } }
```

**Cursor**: `~/.cursor/mcp.json` or `.cursor/mcp.json` (or use the button above)
```json
{ "mcpServers": { "lantern-works-gpu-prices": { "url": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-cursor" } } }
```

**VS Code (GitHub Copilot agent mode)**: `.vscode/mcp.json`
```json
{ "servers": { "lantern-works-gpu-prices": { "type": "http", "url": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-vscode" } } }
```

**Windsurf (now Devin Desktop)**: `~/.config/devin/mcp_config.json` (older Windsurf builds: `~/.codeium/windsurf/mcp_config.json`)
```json
{ "mcpServers": { "lantern-works-gpu-prices": { "serverUrl": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-windsurf" } } }
```

**Cline**: `cline_mcp_settings.json` (MCP Servers → Configure)
```json
{ "mcpServers": { "lantern-works-gpu-prices": { "type": "streamableHttp", "url": "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-cline" } } }
```

**OpenAI Codex CLI**
```bash
codex mcp add lantern-works-deals -- uvx lantern-works-deals-mcp
```

**Any other MCP client**: stdio `uvx lantern-works-deals-mcp`, or Streamable HTTP `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme-other`. More clients: https://thelanternworks.com/install/?ref=readme

## Get your first quote — no installation or API key

Python 3.10+, standard library only. [Read the example](examples/first_quote.py), then download and run it:

```sh
curl --fail --location https://raw.githubusercontent.com/connormatthewdouglas/agent-work-stack-deals/main/examples/first_quote.py --output first_quote.py
python3 first_quote.py --gpu 'H100 SXM' --hours 100 --ref readme
```

This calls the public hosted MCP: three on-demand rates checked within 24 hours, then a 100-hour, one-GPU compute estimate with sources, assumptions, missing costs and a receipt. It creates no purchase or watch. Use `--qa` for internal tests.

[Client setup](https://thelanternworks.com/install/?ref=readme) · [Quickstart](https://thelanternworks.com/quickstart/?ref=readme) · [Agent manifest](https://thelanternworks.com/agent.json) · [Small per-model JSON feeds](https://thelanternworks.com/api/v1/gpu/index.json) · [Add this to your README or dataset](docs/INTEGRATING.md)

- **GPU prices:** [thelanternworks.com](https://thelanternworks.com/?ref=readme) · [/gpu/](https://thelanternworks.com/gpu/?ref=readme) · JSON [api/v1/gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json) · history [api/v1/gpu-prices/history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json) · what moved since yesterday [api/v1/gpu-price-changes.json](https://thelanternworks.com/api/v1/gpu-price-changes.json) ([RSS](https://thelanternworks.com/api/v1/gpu-price-changes.xml)) · biggest daily/weekly moves [api/v1/gpu-price-digest.json](https://thelanternworks.com/api/v1/gpu-price-digest.json) ([RSS](https://thelanternworks.com/api/v1/gpu-price-digest.xml))
- **GPU coverage:** which GPU models each vendor is tracked for (in stock, priced, not listed): [/coverage/](https://thelanternworks.com/coverage/?ref=readme) · JSON [api/v1/coverage.json](https://thelanternworks.com/api/v1/coverage.json)
- **Deals directory:** [thelanternworks.com/deals/](https://thelanternworks.com/deals/?ref=readme) · [About](https://thelanternworks.com/lanternworks/?ref=readme)
- **Agent feed (JSON, no auth):** [thelanternworks.com/api/v1/deals.json](https://thelanternworks.com/api/v1/deals.json) · also at [`/deals.json`](https://thelanternworks.com/deals.json) (after deploy, a copy of the served api/v1 feed; in `REPO_LINKS=self` that feed is not identical to the source `deals.json` file)
- **Stack pricing:** [api/v1/stack-pricing.json](https://thelanternworks.com/api/v1/stack-pricing.json)
- **Query CLI:** `python3 query_deals.py --category unblock --max-price 20` (filter contract: [USAGE.md](USAGE.md))
- **MCP test summaries:** [Receipts](https://lantern-works-mcp.lantern-works.workers.dev/receipts/?ref=receipts-readme) · [JSON](https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-readme) (dated findings, separate from job-price receipts)

Contact: [lanternworks@agentmail.to](mailto:lanternworks@agentmail.to)

## MCP server (v0.6.10, read-only, stdio)

Free, read-only, no API key. Package [`lantern-works-deals-mcp`](https://pypi.org/project/lantern-works-deals-mcp/) on PyPI; MCP Registry name `io.github.connormatthewdouglas/lantern-works-deals`. Built on the official Python MCP SDK.

Tool counts: **12** in the local package (stdio, below); **19** on the hosted endpoint (the same 12 plus `create_watch_key`, `watch_price`, `list_watches`, `delete_watch`, and the poll-only price alerts `create_alert`, `check_alerts`, `delete_alert`).

The full tool contracts, eligibility and stale-price rules, hosted endpoint, alert delivery, throughput data, and the feed contract and deploy gate are in [docs/CONTRACT.md](docs/CONTRACT.md). Arguments, errors, data sources and tests: [mcp_server/README.md](mcp_server/README.md).

## Tools (12 in the local package, read-only)

| Tool | What it does |
|---|---|
| `estimate_job_cost` | Cost of one GPU job among tracked providers, cheapest first, including multi-day multi-GPU jobs (`job_days` or `job_hours`) with tracked `/go/` booking links. |
| `compare_gpu_prices` | Hourly rental prices for a GPU model across tracked providers, cheapest first. When a result includes `availability_rate_7d`, `window_days` is the planned window and `observed_hours` is the actual coverage (`coverage_note` when coverage is shorter). The output also carries file-level `availability_window_summary` (no-window counts by reason, plus when current windows began) and `content_build_id`. |
| `find_available_gpus` | Who has N × GPU confirmed in stock right now (never from stale, static-label, no_source, or 7-day stock rates). |
| `get_price_changes` | GPU price moves among tracked providers, newest first. |
| `get_price_trend` | 7-day and 30-day price trend for one `rate_id` (existing snapshots; never from stale/held/sold_out/no_source rows). |
| `get_price_moves` | Biggest daily or 7-day tracked GPU price moves (`period=daily\|weekly`; held/stale days excluded). |
| `optimize_stack` | Cheapest tracked plan per usage line, with sources. |
| `optimize_agent_stack` | Cheapest cited option per component from a plain-text agent description. |
| `rebuild_quote` | Reopen a past quote and revalidate it against today's feed. |
| `search_deals` | Search the deals feed by text, category, offer type, price and tags. |
| `compare_deals` | Compare 2-5 deals by id, best customer value first. |
| `get_deal` | Return the full public record for one deal id. |

Hosted endpoint only (7 more, 19 in total): `create_alert`, `check_alerts` and `delete_alert` (poll-only price alerts) and `create_watch_key`, `watch_price`, `list_watches` and `delete_watch` (opt-in price watches with a webhook). Details: [docs/CONTRACT.md](docs/CONTRACT.md).

Keywords: MCP server, Model Context Protocol, GPU prices, cloud GPU pricing, GPU rental price comparison, H100 / H200 / A100 / L40S / RTX 4090 / RTX 5090 hourly price, GPU cost estimate, price history, AI infrastructure costs, Claude, Cursor, VS Code Copilot, Windsurf, Cline.

Quickstart: ask for `compare_gpu_prices(gpu="H100")`, then the next day call `get_price_changes(since="<data_checked_at date>")` to see what moved. The feed rebuilds once a day (about 10:23 UTC). Every price shows its own `checked_at`/`verified_at`, and `compare_gpu_prices` and `optimize_agent_stack` return `data_checked_at` and `next_refresh_utc`.

## Run locally / Docker / privacy

Docker: `docker build -t lantern-works-deals-mcp . && docker run -i --rm lantern-works-deals-mcp` (the root [`Dockerfile`](Dockerfile) installs the pinned PyPI release and runs the stdio server). Without uv: `pip install lantern-works-deals-mcp`, then use `"command": "lantern-works-deals-mcp"`. Other clients: https://thelanternworks.com/install/?ref=readme · Skill: `npx skills add connormatthewdouglas/agent-work-stack-deals`.

Telemetry is **off by default**. `LANTERN_TELEMETRY=1` opts in to an anonymous daily count of tool calls. What is sent: tool name (`t`), package version (`v`), UTC day (`d`), call count (`n`), a random install id (`install_id`) stored locally at `~/.config/lantern-works/install_id` (or `$XDG_CONFIG_HOME/lantern-works/install_id`; deletable), and `ref` from `LANTERN_REF` (or `none`). No arguments, IPs, names or hostnames. See [PRIVACY.md](PRIVACY.md).

Hosted endpoint (no install): `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme`. Privacy and caller-count detail: [docs/CONTRACT.md](docs/CONTRACT.md), [PRIVACY.md](PRIVACY.md) and [/privacy/](https://thelanternworks.com/privacy/).

![Terminal demo: cheapest H100 for 100 hours via compare_gpu_prices](docs/demo/cheapest-h100-100h.gif)

Demo (live data, 2026-10-28): the MCP server answers "cheapest H100 for 100 hours?". It shows 100-hour totals for the cheapest, next and most expensive tracked rates, each with its source and check time, and labels referral links. Recording: [docs/demo/cheapest-h100-100h.cast](docs/demo/cheapest-h100-100h.cast) · script: [docs/demo/demo.py](docs/demo/demo.py).

Framework examples: [LangGraph](examples/langgraph-cheapest-h100/) (cheapest H100), [CrewAI](examples/crewai-cheapest-gpu/) and [OpenAI Agents SDK](examples/openai-agents-cheapest-gpu/) (cheapest GPU for a described job), [Stack optimizer](examples/stack-optimizer/) (describe your agent, get the cheapest cited stack via `optimize_agent_stack`), [GPU price watcher](examples/gpu-price-watcher/) (what moved since a date via `get_price_changes`, cron-ready), [GPU price monitor](examples/gpu-price-monitor/) (price-drop alerts from the history API). All examples: [examples/](examples/). Some tool results include referral links (`affiliate: true`).

## Report a wrong price

See a price that doesn't match the vendor's page, or an offer you can't rent? [Open a wrong-price report](https://github.com/connormatthewdouglas/agent-work-stack-deals/issues/new?template=wrong-price.yml). Agents can prefill it from a feed row; see [docs/REPORT-WRONG-PRICE.md](docs/REPORT-WRONG-PRICE.md).

## License

- Code: MIT, see [LICENSE](LICENSE).
- Field reference for `canonical_model`, `form_factor`, `availability_rate_7d` (`window_days` = planned window, `observed_hours` = actual coverage), file-level `availability_window_summary`, and `content_build_id` in `gpu-prices.json`: [docs/GPU-PRICES-FIELDS.md](docs/GPU-PRICES-FIELDS.md).
- Price and deal data (`deals.json`, `api/v1/*.json` including `gpu-prices.json`, the price history and change feed, `data/gpu_pricing/`): [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), see [LICENSE-DATA](LICENSE-DATA). Attribution: "Lantern Works" with a link to https://thelanternworks.com. Every JSON feed carries these terms in its `license` field.
