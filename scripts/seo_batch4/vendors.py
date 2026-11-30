#!/usr/bin/env python3
"""Per-vendor egress facts for batch 4. Quotes must appear in sources/refetch/*.txt."""
from __future__ import annotations

ACCESS_DATE = "2026-11-29"  # live re-read
PRIOR_READ = "2026-11-28"  # prior Lantern Works research read
HUB = "/hidden-costs/gpu-egress-fees/"
H100_PAGE = "/hidden-costs/h100-100-hour-true-cost/"
REFERRAL_VENDORS = ["RunPod", "Thunder Compute", "Ucartz", "Vast.ai"]

# display_bucket labels used on pages
BUCKET_ORDER = ["on-demand", "community", "spot", "marketplace", "reserved"]

VENDORS = [
    {
        "key": "hyperstack",
        "name": "Hyperstack",
        "advertiser": "Hyperstack",
        "slug": "/hidden-costs/does-hyperstack-charge-egress/",
        "title": "Does Hyperstack charge for egress? (read Nov 29, 2026)",
        "meta": "Hyperstack's pricing page (read 2026-11-29) lists egress/ingress traffic as free and says there are no extra bandwidth charges. H100 rates included.",
        "short": (
            "No, not on the terms its own pricing page states. The page lists “Egress/Ingress traffic Free” in its other-services table, "
            "and a FAQ on the same page says there are no additional charges for bandwidth or data transfer."
        ),
        "urls": ["https://www.hyperstack.cloud/gpu-pricing"],
        "quotes": [
            {"text": "Egress/Ingress traffic Free", "file": "hyperstack.txt", "url": "https://www.hyperstack.cloud/gpu-pricing", "where": "Other Services table"},
            {"text": "Do you charge for bandwidth/data transfer? No, there are no additional charges for bandwidth or data transfer.", "file": "hyperstack.txt", "url": "https://www.hyperstack.cloud/gpu-pricing", "where": "FAQ"},
        ],
        "prior": f"A {PRIOR_READ} research read of the same page had the same wording (the live table text has no colon after “traffic”).",
        "scope": [
            "These statements are on the GPU pricing page and its FAQ; that page does not limit them to a named region.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["$0.08/GB", "gpuperhour"],
        "answer_kind": "free",
        "show": "h100",
        "referral_vendor": False,
    },
    {
        "key": "runpod",
        "name": "RunPod",
        "advertiser": "RunPod",
        "slug": "/hidden-costs/does-runpod-charge-egress/",
        "title": "Does RunPod charge for egress? (read Nov 29, 2026)",
        "meta": "RunPod's Pods pricing and billing docs (read 2026-11-29) say there are no fees for data ingress, egress, or data transfer. H100 rates included.",
        "short": (
            "Not on the terms its Pods docs state. The Pods pricing doc says Pods are billed for compute and storage “with no fees for data ingress or egress.” "
            "The billing doc says compute and storage “are billed per second, with no fees for data transfer.” The public pricing page does not mention egress."
        ),
        "urls": ["https://docs.runpod.io/pods/pricing", "https://docs.runpod.io/accounts-billing/billing", "https://www.runpod.io/pricing"],
        "quotes": [
            {"text": "Pods are billed by the second for compute and storage, with no fees for data ingress or egress.", "file": "runpod_pods_pricing.txt", "url": "https://docs.runpod.io/pods/pricing", "where": "Pods pricing doc"},
            {"text": "All compute and storage charges are billed per second, with no fees for data transfer.", "file": "runpod_billing.txt", "url": "https://docs.runpod.io/accounts-billing/billing", "where": "Billing doc"},
        ],
        "prior": f"A {PRIOR_READ} research read quoted the same two documentation sentences. A re-read of https://www.runpod.io/pricing on {ACCESS_DATE} still has no egress statement; this page cites the docs, not that pricing page.",
        "scope": [
            "The quoted sentences are about Pods (compute and storage billing). They do not name Secure Cloud or Community Cloud separately; this page does not assume the terms differ by cloud type, and it does not invent a split the docs do not make.",
            "The public pricing page is not the source of the no-fee claim.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "free",
        "show": "h100",
        "referral_vendor": True,
        "offer_note": "credit-only",
    },
    {
        "key": "lambda",
        "name": "Lambda",
        "advertiser": "Lambda",
        "slug": "/hidden-costs/does-lambda-charge-egress/",
        "title": "Does Lambda charge for egress? (read Nov 29, 2026)",
        "meta": "Lambda's instances page (read 2026-11-29) says “Transparent pricing with no egress fees.” Quotes, scope, and this vendor's H100 rates.",
        "short": (
            "Not on the terms its instances page states. That page says “Transparent pricing with no egress fees.” "
            "The same page also has a storage bullet about keeping files attached between sessions without incurring egress fees; that bullet is about that storage feature, not a separate price list."
        ),
        "urls": ["https://lambda.ai/instances", "https://lambda.com/instances"],
        "quotes": [
            {"text": "Transparent pricing with no egress fees.", "file": "lambda_ai_instances.txt", "url": "https://lambda.com/instances", "where": "instances page (lambda.ai/instances redirects here)"},
            {"text": "Keep datasets, checkpoints, and outputs attached between sessions and scale up or down without re-uploading data or incurring egress fees.", "file": "lambda_ai_instances.txt", "url": "https://lambda.com/instances", "where": "Easy storage bullet, same page"},
        ],
        "prior": f"A {PRIOR_READ} research read quoted “Transparent pricing with no egress fees.” from https://lambda.ai/instances. A {ACCESS_DATE} fetch of that URL redirected to https://lambda.com/instances, where the same sentence is still present. A re-read of https://lambda.com/pricing on {ACCESS_DATE} has no egress statement; this page cites the instances page.",
        "scope": [
            "The no-egress-fee sentence is on the GPU instances page, not on lambda.com/pricing.",
            "The storage bullet is quoted only as it appears, about attached storage between sessions.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "free",
        "show": "h100",
        "referral_vendor": False,
    },
    {
        "key": "coreweave",
        "name": "CoreWeave",
        "advertiser": "CoreWeave",
        "slug": "/hidden-costs/does-coreweave-charge-egress/",
        "title": "Does CoreWeave charge for egress? (read Nov 29, 2026)",
        "meta": "CoreWeave's pricing page (read 2026-11-29) lists data transfer to the internet and within CoreWeave as free, and says storage has no egress fees.",
        "short": (
            "Not on the terms its pricing page states in the Networking table: “Data transfer between CoreWeave and internet Free” and “Data transfer within CoreWeave Free.” "
            "The Storage section of the same page also says “no ingress, egress, or transfer fees,” and lists “Egress and Input Output Operations per Second - Free” on storage products."
        ),
        "urls": ["https://www.coreweave.com/pricing"],
        "quotes": [
            {"text": "Data transfer between CoreWeave and internet Free", "file": "coreweave.txt", "url": "https://www.coreweave.com/pricing", "where": "Networking pricing table"},
            {"text": "Data transfer within CoreWeave Free", "file": "coreweave.txt", "url": "https://www.coreweave.com/pricing", "where": "Networking pricing table"},
            {"text": "With no ingress, egress, or transfer fees", "file": "coreweave.txt", "url": "https://www.coreweave.com/pricing", "where": "Storage section"},
            {"text": "Egress and Input Output Operations per Second - Free", "file": "coreweave.txt", "url": "https://www.coreweave.com/pricing", "where": "Storage product table"},
        ],
        "prior": (
            f"A {PRIOR_READ} research read of the same URL quoted only the storage-section wording and noted that the statement sat in the storage section. "
            f"A {ACCESS_DATE} re-read of the same page also includes the Networking pricing table quoted above. This page does not claim the vendor changed a published rate; it records an official statement on the live page that was not in the earlier write-up."
        ),
        "scope": [
            "The internet and intra-CoreWeave transfer lines are from the Networking table. The “no ingress, egress, or transfer fees” sentence and the “Egress and Input Output Operations per Second - Free” line are from the Storage section.",
            "A “Zero Egress Migration” line on the same site is about moving data to CoreWeave and is not used here as a statement about outbound instance transfer.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["$0.08/GB", "gpuperhour"],
        "answer_kind": "free",
        "show": "h100_or_note",
        "referral_vendor": False,
    },
    {
        "key": "vast-ai",
        "name": "Vast.ai",
        "advertiser": "Vast.ai",
        "slug": "/hidden-costs/does-vast-ai-charge-egress/",
        "title": "Does Vast.ai charge for egress? (read Nov 29, 2026)",
        "meta": "Vast.ai docs (read 2026-11-29) say data transfer costs vary by host, cover upload and download, and are charged per byte. No single rate.",
        "short": (
            "Yes, but not at a single published rate. The docs say data transfer costs vary by host, include both upload and download traffic, and that charges apply per byte transferred. "
            "They tell you to review bandwidth rates during instance selection."
        ),
        "urls": ["https://docs.vast.ai/guides/instances/pricing"],
        "quotes": [
            {"text": "Data transfer costs vary by host and include both upload and download traffic. Charges apply per byte transferred.", "file": "vast_docs.txt", "url": "https://docs.vast.ai/guides/instances/pricing", "where": "Bandwidth section"},
            {"text": "Review bandwidth rates during instance selection as these can significantly impact total costs for data-intensive workloads.", "file": "vast_docs.txt", "url": "https://docs.vast.ai/guides/instances/pricing", "where": "Bandwidth section"},
        ],
        "prior": f"A {PRIOR_READ} research read quoted the same “vary by host” / “per byte transferred” wording from https://docs.vast.ai/documentation/instances/pricing. A {ACCESS_DATE} fetch of that URL redirected to https://docs.vast.ai/guides/instances/pricing; the wording is unchanged.",
        "scope": [
            "There is no single $/GB figure on the cited docs page. This page does not invent one, and it does not use per-offer API rates as a vendor-wide price.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "priced",
        "show": "other",
        "referral_vendor": True,
        "offer_note": "standard referral",
    },
    {
        "key": "verda",
        "name": "Verda",
        "advertiser": "Verda (formerly DataCrunch)",
        "slug": "/hidden-costs/does-verda-charge-egress/",
        "title": "Does Verda charge for egress? (read Nov 29, 2026)",
        "meta": "No published statement found as of 2026-11-29 for Verda instance egress. Object storage egress is stated as free; that is storage, not instances.",
        "short": (
            f"No published statement found as of {ACCESS_DATE} for GPU-instance egress. The pricing and billing docs pages re-read on that date do not state an instance egress fee or a no-fee policy. "
            "Verda's object-storage page does say egress, ingress and API requests are free; that statement is about object storage, not instances."
        ),
        "urls": ["https://verda.com/pricing", "https://verda.com/object-storage", "https://docs.verda.com/account/billing/pricing-and-billing/"],
        "quotes": [
            {"text": "Pay for the data you store. Egress, ingress and API requests are free, with no subscription or minimum commitment.", "file": "verda_object_storage.txt", "url": "https://verda.com/object-storage", "where": "object-storage page (storage, not instances)"},
        ],
        "none_pages": [
            ("https://verda.com/pricing", "pricing page"),
            ("https://docs.verda.com/account/billing/pricing-and-billing/", "pricing and billing docs"),
        ],
        "prior": (
            f"A {PRIOR_READ} research read also found no instance-egress statement on the pricing, docs or FAQ pages then fetched, and quoted the object-storage page as “Egress, ingress and API requests are free.” "
            f"A {ACCESS_DATE} re-read still finds no instance statement. The docs URL https://docs.verda.com/welcome-to-verda/pricing-and-billing/ now redirects to https://docs.verda.com/account/billing/pricing-and-billing/. "
            "The live object-storage sentence is slightly longer than the earlier excerpt but is the same policy."
        ),
        "scope": [
            f"“No published statement found as of {ACCESS_DATE}” means the instance pages and billing docs re-read did not mention GPU-instance egress. It does not mean instance egress is free.",
            "The object-storage quote is not applied to instances.",
            "Third-party pages that describe Verda egress are not used here.",
        ],
        "must_not": ["getdeploying", "powergpu", "Free and unlimited"],
        "answer_kind": "none",
        "show": "h100",
        "referral_vendor": False,
    },
    {
        "key": "digitalocean",
        "name": "DigitalOcean",
        "advertiser": "DigitalOcean GPU Droplets",
        "slug": "/hidden-costs/does-digitalocean-charge-egress/",
        "title": "Does DigitalOcean charge for egress? (read Nov 29, 2026)",
        "meta": "DigitalOcean GPU Droplets include a transfer allowance (15,000 GiB on the H100 plan). Extra outbound transfer is $0.01/GiB. Read 2026-11-29.",
        "short": (
            "Yes, beyond a published allowance. The GPU Droplets pricing page lists a transfer amount on each plan, including 15,000 GiB on the NVIDIA HGX H100 plan (and on H200, MI300X and MI325X) and 10,000 GiB on L40S, RTX 6000 Ada and RTX 4000 Ada. "
            "DigitalOcean's bandwidth docs say each Droplet plan includes free outbound data transfer and that additional outbound transfer is billed at $0.01 per GiB; inbound transfer to Droplets is free. Those docs discuss Droplet plans in general and do not use the words “GPU Droplets.”"
        ),
        "urls": ["https://www.digitalocean.com/pricing/gpu-droplets", "https://docs.digitalocean.com/platform/billing/bandwidth/"],
        "quotes": [
            {"text": "Transfer 15,000 GiB", "file": "do_gpu.txt", "url": "https://www.digitalocean.com/pricing/gpu-droplets", "where": "GPU Droplets pricing, including the NVIDIA HGX H100 plan (extracted table text)", "normalize": True},
            {"text": "Each Droplet plan includes an amount of free outbound data transfer. Additional outbound transfer is billed at $0.01 per GiB. Inbound transfer to Droplets is free.", "file": "do_bandwidth.txt", "url": "https://docs.digitalocean.com/platform/billing/bandwidth/", "where": "Bandwidth billing docs, Droplets section"},
        ],
        "prior": f"A {PRIOR_READ} research read had the same $0.01/GiB overage and the 15,000 GiB allowance for H100/H200/MI300X. The {ACCESS_DATE} re-read of the same GPU Droplets pricing page also lists 15,000 GiB on MI325X and 10,000 GiB on RTX 4000 Ada (as well as on L40S and RTX 6000 Ada). The bandwidth docs page itself is marked “Last verified 17 Nov 2026.”",
        "scope": [
            "The 15,000 GiB and 10,000 GiB figures are plan allowances on the GPU Droplets pricing page, not a promise that every GPU Droplet has the same amount.",
            "The $0.01/GiB overage sentence is the general Droplet bandwidth rule; the bandwidth docs do not separately name GPU Droplets.",
            "The docs also say transfer allowance is pooled at the team level and does not roll over; this page does not restate every pooling rule.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "priced",
        "show": "h100",
        "referral_vendor": False,
    },
    {
        "key": "aws",
        "name": "AWS",
        "advertiser": "Amazon Web Services",
        "slug": "/hidden-costs/does-aws-charge-egress/",
        "title": "Does AWS charge for egress? (read Nov 29, 2026)",
        "meta": "AWS charges for data transfer out. 100 GB/month is free (except China and GovCloud). N. Virginia internet-out rates start at $0.09/GB. Read 2026-11-29.",
        "short": (
            "Yes. The EC2 on-demand pricing page says AWS customers receive 100 GB of free data transfer out to the internet each month, aggregated across all AWS services and regions except China and GovCloud. "
            "Beyond that, internet-out rates vary by region. This page quotes only US East (N. Virginia) from AWS's own data-transfer price map: $0.09/GB for the next 10 TB, then $0.085, $0.07 and $0.05/GB in the later tiers."
        ),
        "urls": [
            "https://aws.amazon.com/ec2/pricing/on-demand/",
            "https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/datatransfer/USD/current/datatransfer.json",
        ],
        "quotes": [
            {"text": "AWS customers receive 100 GB of free data transfer out to the internet free each month, aggregated across all AWS Services and Regions (except China and GovCloud).", "file": "aws_ec2.txt", "url": "https://aws.amazon.com/ec2/pricing/on-demand/", "where": "Data Transfer section"},
        ],
        "aws_map": True,
        "prior": (
            f"A {PRIOR_READ} research read had the same 100 GB/month free wording and the same US East (N. Virginia) tier prices from the same official price map. "
            f"A {ACCESS_DATE} re-read matches those figures. The price-map file's own publication stamp is 2026-11-19 (ingestion 2026-11-20). The static HTML of the EC2 page does not include the $0.09 table as extractable text; those rates are taken from the official map, not invented from a screenshot."
        ),
        "scope": [
            "The 100 GB monthly free transfer is the EC2 page's own wording and excludes China and GovCloud.",
            "The $0.09 / $0.085 / $0.07 / $0.05 figures are US East (N. Virginia) “DataTransfer External Outbound” tiers only. Other regions have their own rows in the same map and are not quoted here.",
            "Inter-region transfer is a separate charge and is not priced on this page.",
            "This feed snapshot has no AWS H100 row; the compute table below is the feed's only AWS row (an A10G instance in US East (N. Virginia)), not an H100.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "priced",
        "show": "other",
        "referral_vendor": False,
    },
    {
        "key": "thunder-compute",
        "name": "Thunder Compute",
        "advertiser": "Thunder Compute",
        "slug": "/hidden-costs/does-thunder-compute-charge-egress/",
        "title": "Does Thunder Compute charge for egress? (read Nov 29, 2026)",
        "meta": "Thunder Compute's pricing page (read 2026-11-29) lists data egress as “No egress fees” at $0.00/GB. A FAQ on the same page agrees. H100 rates included.",
        "short": (
            "No, not on the terms its pricing page states. The page lists “Data egress” as “No egress fees” at $0.00/GB. "
            "A FAQ on the same page asks whether Thunder Compute charges data egress fees and answers, “No, Thunder Compute does not bill for data egress.”"
        ),
        "urls": ["https://www.thundercompute.com/pricing"],
        "quotes": [
            {"text": "Data egress No egress fees $0.00 /GB", "file": "thunder.txt", "url": "https://www.thundercompute.com/pricing", "where": "pricing table (extracted text)", "normalize": True},
            {"text": "Does Thunder Compute charge data egress fees? No, Thunder Compute does not bill for data egress.", "file": "thunder.txt", "url": "https://www.thundercompute.com/pricing", "where": "FAQ"},
        ],
        "prior": f"A {PRIOR_READ} research read quoted “Data egress: No egress fees $0.00/GB” from the same URL. The {ACCESS_DATE} re-read still has that table line (extracted here without the colon) and also has the FAQ sentence above, which was not in the earlier excerpt.",
        "scope": [
            "Both quotes are from the Thunder Compute pricing page. The page does not limit the no-fee line to a named region.",
            "Third-party egress tables are not used here.",
        ],
        "must_not": ["gpuperhour"],
        "answer_kind": "free",
        "show": "h100",
        "referral_vendor": True,
        "offer_note": "credit-only",
    },
    {
        "key": "nebius",
        "name": "Nebius",
        "advertiser": "Nebius",
        "slug": "/hidden-costs/does-nebius-charge-egress/",
        "title": "Does Nebius charge for egress? (read Nov 29, 2026)",
        "meta": "Nebius lists compute networking egress/ingress as free (read 2026-11-29). Object storage Standard egress is $0.0150/GiB, a separate line.",
        "short": (
            "For compute networking, not on the terms its prices page states: “Networking: Egress/Ingress traffic” is listed as “Free.” "
            "Object storage is separate: Standard egress traffic is $0.0150/GiB. The same table lists Intelligent and Enhanced object-storage egress traffic as free; the Intelligent line is marked *** (“Check the documentation for details”). Those object-storage lines are not the compute-networking policy."
        ),
        "urls": ["https://nebius.com/prices"],
        "quotes": [
            {"text": "Networking: Egress/Ingress traffic Free", "file": "nebius.txt", "url": "https://nebius.com/prices", "where": "Other services / networking", "normalize": True},
            {"text": "Object storage — Standard (egress traffic) $0.0150 GiB", "file": "nebius.txt", "url": "https://nebius.com/prices", "where": "Object storage table", "normalize": True},
            {"text": "Object storage — Intelligent (egress traffic) Free", "file": "nebius.txt", "url": "https://nebius.com/prices", "where": "Object storage table", "normalize": True, "after": "The prices page marks this Intelligent line with ***. The footnote for *** is “Check the documentation for details.”"},
            {"text": "Object storage — Enhanced (egress traffic) Free", "file": "nebius.txt", "url": "https://nebius.com/prices", "where": "Object storage table", "normalize": True},
        ],
        "prior": (
            f"A {PRIOR_READ} research read quoted “Networking: Egress/Ingress traffic – Free” and “object storage Standard egress $0.015/GiB.” "
            f"The {ACCESS_DATE} re-read still lists compute networking egress/ingress as free and Standard object-storage egress as $0.0150/GiB. "
            "The Intelligent and Enhanced object-storage egress-as-free lines are quoted here because they are on the live table; they are not a change to the compute-networking line."
        ),
        "scope": [
            "Compute networking free is not a claim that every Nebius product has free egress. Object storage Standard egress is a priced line.",
            "Third-party tables that mix the object-storage price into compute egress are not used here.",
        ],
        "must_not": ["gpuperhour", "1 TB free"],
        "answer_kind": "free_compute_priced_storage",
        "show": "h100",
        "referral_vendor": False,
    },
]


def norm(s: str) -> str:
    return " ".join(s.split())


def by_key(key: str) -> dict:
    return next(v for v in VENDORS if v["key"] == key)
