---
title: "Does Nebius charge for egress? (read Nov 29, 2026)"
meta_description: "Nebius lists compute networking egress/ingress as free (read 2026-11-29). Object storage Standard egress is $0.0150/GiB, a separate line."
slug: /hidden-costs/does-nebius-charge-egress/
h1: "Does Nebius charge for egress?"
feed_updated_at: 2026-12-16T03:33:40Z
vendor_pages_read: 2026-11-29
---

# Does Nebius charge for egress?

**Short answer:** For compute networking, not on the terms its prices page states: “Networking: Egress/Ingress traffic” is listed as “Free.” Object storage is separate: Standard egress traffic is $0.0150/GiB. The same table lists Intelligent and Enhanced object-storage egress traffic as free; the Intelligent line is marked *** (“Check the documentation for details”). Those object-storage lines are not the compute-networking policy.

## What Nebius's page says

> Networking: Egress/Ingress traffic Free

Source: [https://nebius.com/prices](https://nebius.com/prices), read 2026-11-29 (Other services / networking).

> Object storage — Standard (egress traffic) $0.0150 GiB

Source: [https://nebius.com/prices](https://nebius.com/prices), read 2026-11-29 (Object storage table).

> Object storage — Intelligent (egress traffic) Free

Source: [https://nebius.com/prices](https://nebius.com/prices), read 2026-11-29 (Object storage table). The prices page marks this Intelligent line with ***. The footnote for *** is “Check the documentation for details.”

> Object storage — Enhanced (egress traffic) Free

Source: [https://nebius.com/prices](https://nebius.com/prices), read 2026-11-29 (Object storage table).

A 2026-11-28 research read quoted “Networking: Egress/Ingress traffic – Free” and “object storage Standard egress $0.015/GiB.” The 2026-11-29 re-read still lists compute networking egress/ingress as free and Standard object-storage egress as $0.0150/GiB. The Intelligent and Enhanced object-storage egress-as-free lines are quoted here because they are on the live table; they are not a change to the compute-networking line.

## Scope

- Compute networking free is not a claim that every Nebius product has free egress. Object storage Standard egress is a priced line.
- Third-party tables that mix the object-storage price into compute egress are not used here.

## This vendor's rates in the Lantern Works feed

This vendor's single-GPU H100 rows in the snapshot (all of them, not a hand-picked subset). Prices are a dated snapshot of the Lantern Works GPU price feed, last updated **Dec 15, 2026, 10:33 PM ET (2026-12-16 03:33 UTC)**, not today's verified prices. Each row has its own price date. **GPU-hour price only:** taxes and extra resources are not in these rates. Spot, community, marketplace and on-demand are kept in separate tables. Times labelled ET are America/New_York.

### On-demand

| GPU | Tier | $/GPU-hr | Price date (ET) | GPUs in row | Source | Referral |
|---|---|---|---|---|---|---|
| H100 | On-demand | $4.50 | Dec 14, 2026, 10:02 AM ET | 1 | [Vendor page](https://nebius.com/prices) | No |

## Referral disclosure

Some rows in the feed link to a vendor with a referral link: RunPod, Thunder Compute, Ucartz, Vast.ai. This vendor's rows above are not marked as referral links. Lantern Works may earn a commission if you sign up through them. That never changes the price you pay, and affiliate status is not a ranking factor. See the [affiliate disclosure](https://thelanternworks.com/disclosure/).

## See also

- [Do GPU cloud providers charge for egress? (34 vendors)](/hidden-costs/gpu-egress-fees/)
- [True cost of 100 hours on an H100](/hidden-costs/h100-100-hour-true-cost/)

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- Egress statements: each vendor's own pages as linked, read 2026-11-29.
- Found a wrong statement or price? [Report it](https://thelanternworks.com/report-price/).

## Get these prices from the MCP server

Copy-paste install (no API key). More clients are on the [Install (MCP)](https://thelanternworks.com/install/) page. The hosted URL's `?ref=` tag only marks which snippet was used.

Hosted endpoint (Streamable HTTP):

```bash
claude mcp add --transport http lantern-works-gpu-prices "https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme"
```

Local (stdio, via `uvx`):

```bash
claude mcp add lantern-works-deals -- uvx lantern-works-deals-mcp
```

You can also run `uvx lantern-works-deals-mcp` as the local command, or add the hosted URL `https://lantern-works-mcp.lantern-works.workers.dev/mcp?ref=readme` in any MCP client.

### Example call: tracked H100 on-demand rates

After install, call `compare_gpu_prices` with `{ "gpu": "H100", "on_demand_only": true }`. It returns GPU-hour rates among tracked providers, not this vendor's egress terms. Check the quotes above before you add data-transfer costs.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
