---
title: "Spot instance interruptions: what Verda and SaladCloud publish (read Nov 28, 2026)"
meta_description: "Do spot or interruptible GPU instances get a warning before they stop? Verda publishes no interruption rate or notice; SaladCloud publishes one vendor-run test (182 reallocations in 7 days). Sourced to each vendor's own pages."
slug: /hidden-costs/spot-interruption-verda-saladcloud/
h1: "Spot instance interruptions: what Verda and SaladCloud publish (read Nov 28, 2026)"
feed_updated_at: 2026-11-28T20:40:25Z
vendor_pages_read: 2026-11-28
---

# Spot instance interruptions: what Verda and SaladCloud publish (read Nov 28, 2026)

Spot and interruptible GPU instances cost less because the provider can take them back. How often, and with what warning, is rarely published. This page reports only what Verda and SaladCloud state on their own pages and docs, read on 2026-11-28 (a Lantern Works research read, not a live check). Quotes are verbatim.

**Short answer:** Verda spot: no interruption rate, notice period or SLA published as of 2026-11-28; its docs say spot can be evicted at any point without warning. SaladCloud: no warning and no uptime guarantee, but Salad published numbers from one test it ran itself.

## Verda spot instances

| Item | What Verda publishes | Source (read 2026-11-28) |
|---|---|---|
| Eviction policy | "Spot instances are only available for reduced Pay As You Go pricing because they can be evicted by Verda at any point without warning." | [Verda docs](https://docs.verda.com/instances/create-an-instance/) |
| Notice before stop | Verda staff on Verda's own forum, Nov 4, 2025 (about serverless containers on spot): "we do not have that sigterm feature as Spot Instance is set up as 'First come first serve' so they can be deleted immediately without warning." Staff recommend Dynamic or Fixed Price for work that cannot be interrupted. | [Verda forum](https://forum.verda.com/t/serverless-container-spot-instances-sigterm/) |
| What triggers eviction | Verda staff on the forum, May 7, 2026: "Spot instance will run as long as there aren't any on-demand request for that specific instance." Asked about B300 spot interruption metrics, staff pointed to the status page rather than giving numbers. | [Verda forum](https://forum.verda.com/t/b300-spot-uptime) |
| Spot price level | Spot is listed at about half of on-demand (see the feed table below). | [Verda pricing](https://verda.com/pricing) |
| Numeric interruption rate | No published statement found as of 2026-11-28. | — |
| SLA for spot | No published statement found as of 2026-11-28 (the SLA and terms pages could not be read as text, so this is not confirmed). | — |

A user report on Verda's forum (Sep 2025) said volumes attached to pre-empted spot instances were deleted instead of detached; Verda support asked for instance IDs. This is a user report, not a Verda statement, and Verda published no fix in the thread read. [Forum thread](https://forum.verda.com/t/volumes-attached-to-pre-empted-spot-instances-being-deleted/60).

## SaladCloud nodes

| Item | What SaladCloud publishes | Source (read 2026-11-28) |
|---|---|---|
| General policy | "the nodes powering our network can disconnect at any time, stopping container instances… we automatically reallocate these instances to a new node as quickly as possible… maintaining constant uptime requires multiple replicas" | [Salad docs: priority pricing](https://docs.salad.com/container-engine/explanation/billing-pricing/priority-pricing) |
| Notice | "Machines can be interrupted without warning at unpredictable times"; "no minimum uptime guarantees"; "No advance notification events (unlike AWS spot instances)" | [Salad docs: architecture](https://docs.salad.com/container-engine/explanation/core-concepts/architectural-overview) |
| Priority levels | Four levels: High, Medium, Low, Lowest (batch). "At the highest priority level, your container group instances will not be interrupted by other workloads," but they are still reallocated if the node disconnects. | [Salad docs: priority pricing](https://docs.salad.com/container-engine/explanation/billing-pricing/priority-pricing) |
| Billing when interrupted | Billing stops when an instance stops or is preempted; image download and allocation are not billed. | [Salad docs: billing](https://docs.salad.com/container-engine/explanation/billing-pricing/billing) |
| SLA | None published for node uptime ("no minimum uptime guarantees"). | [Salad docs: architecture](https://docs.salad.com/container-engine/explanation/core-concepts/architectural-overview) |

### SaladCloud's own published test

Salad's docs report one test it ran in 2025: 100 instances for 7 days, first 2 hours excluded ([Salad docs: service performance](https://docs.salad.com/container-engine/explanation/core-concepts/service-performance)).

- **182 reallocations over 168 h**, an average of **1.1 per hour** (max 6/h), falling from over 45 per day to under 15 per day across the week.
- 282 instance runs. **25 of 100** ran the full 7 days uninterrupted.
- Average uptime across all runs: **60 h**. Average uptime of interrupted runs: **35 h**.
- Startup: 50% online by 10 min, 80% by 20 min, 90% by 40 min.

Limits of those numbers: one vendor-run test, no priority level stated, and run before SaladCloud's November 2026 price changes. Our reading, not a Salad claim: plan for checkpoints and replicas, and for tens of minutes to restart after an interruption.

## Spot next to on-demand in the price feed

Rates from the Lantern Works GPU price feed, last updated **Nov 28, 2026, 3:40 PM ET (2026-11-28 20:40 UTC)** (a dated snapshot, not today's verified prices). Each row has its own price date. **GPU-hour price only.** On-demand and spot/interruptible are separate rows, never averaged.

| Vendor | GPU | Tier | $/GPU-hr | Price date (ET) | Source | Referral |
|---|---|---|---|---|---|---|
| Verda (formerly DataCrunch) | H100 SXM | On-demand instance (1x GPU) | $5.293 | Nov 28, 2026, 1:02 PM ET | [Vendor page](https://verda.com/pricing) | No |
| Verda (formerly DataCrunch) | H100 SXM | Spot instance (1x GPU) | $2.647 | Nov 28, 2026, 1:02 PM ET | [Vendor page](https://verda.com/pricing) | No |
| SaladCloud | RTX 4090 | Lowest (Batch) priority, interruptible | $0.16 | Nov 28, 2026, 1:01 PM ET | [Vendor page](https://salad.com/pricing) | No |

Verda's spot H100 rate is 50% of its on-demand rate in this snapshot ($2.647 vs $5.293). The SaladCloud row is its lowest (batch) priority, interruptible tier. "Cheapest" anywhere on this site means cheapest among tracked providers. None of the rows above is a referral link; some other vendors in the feed are (see the [affiliate disclosure](https://thelanternworks.com/disclosure/)).

## Data and license

- Price data: [Lantern Works GPU price feed](https://thelanternworks.com/api/v1/gpu-prices.json), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution: Lantern Works (https://thelanternworks.com).
- Interruption statements: each vendor's own pages as linked, read 2026-11-28. Times labelled ET are America/New_York.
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

### Example call: spot and community H100 rates, labelled

After install, call `compare_gpu_prices` with `{ "gpu": "H100", "on_demand_only": false }` to include spot and community rows, each labelled by tier. The result gives GPU-hour rates only; it does not model interruptions.

JSON without an MCP client: [gpu-prices.json](https://thelanternworks.com/api/v1/gpu-prices.json), [history.json](https://thelanternworks.com/api/v1/gpu-prices/history.json), and the [API docs](https://thelanternworks.com/api/).
