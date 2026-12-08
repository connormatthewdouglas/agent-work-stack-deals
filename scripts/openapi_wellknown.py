"""Generate /openapi.json, the AI Catalog, and the MCP Server Card from published files.

Hooked from generate_seo_pages.py. Do not hand-edit the generated JSON.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "https://thelanternworks.com"
WORKER = "https://lantern-works-mcp.lantern-works.workers.dev"
MCP_URL = WORKER + "/mcp"
# Official Server Card $schema URL required by the card format. As of 2026-11-29
# that URL itself 404s; the schema lives in modelcontextprotocol/ext-server-card.
SERVER_CARD_SCHEMA = "https://static.modelcontextprotocol.io/schemas/v1/server-card.schema.json"
CARD_PATH = "mcp/server-card.json"
CATALOG_PATH = ".well-known/ai-catalog.json"
OPENAPI_PATH = "openapi.json"
# Registry / card identifier (pattern namespace/name). Live serverInfo.name is
# "lantern-works-deals" (FastMCP); clients should prefer the live handshake.
CARD_NAME = "io.github.connormatthewdouglas/lantern-works-deals"

# Site JSON/XML/CSV documented from /api/ and the published /api/v1 tree.
# Descriptions match the public /api/ page; do not invent query parameters.
SITE_FEEDS: list[tuple[str, str, str]] = [
    ("/api/v1/gpu-prices.json", "application/json",
     "Complete GPU price feed. Top-level fields include feed_updated_at, license, methodology, ranking, hours_per_month (730), rates, unpriced and held_stale."),
    ("/api/v1/gpu-price-changes.json", "application/json",
     "Rates that went down, up, newly tracked or dropped between the last two daily snapshots."),
    ("/api/v1/gpu-price-changes.xml", "application/xml",
     "RSS of /api/v1/gpu-price-changes.json."),
    ("/api/v1/gpu-price-changes-node-ids.json", "application/json",
     "Why an old-side node_id is missing on a change: structural versus collector_gap counts and per-row cause (P94)."),
    ("/api/v1/gpu-price-digest.json", "application/json",
     "Digest of the biggest daily and 7-day tracked price moves."),
    ("/api/v1/gpu-price-digest.xml", "application/xml",
     "RSS of /api/v1/gpu-price-digest.json."),
    ("/api/v1/gpu-prices/history.json", "application/json",
     "Daily price history."),
    ("/api/v1/gpu/index.json", "application/json",
     "Small per-model index. Each model has a feed at /api/v1/gpu/{model}.json."),
    ("/api/v1/deals.json", "application/json",
     "Deal feed."),
    ("/deals.json", "application/json",
     "Legacy alias of /api/v1/deals.json. After deploy the published bytes are the api/v1 copy."),
    ("/api/v1/stack-pricing.json", "application/json",
     "Cited plan prices for stack cost estimates."),
    ("/api/v1/coverage.json", "application/json",
     "GPU model × vendor coverage matrix."),
    ("/api/v1/gpu-price-index.json", "application/json",
     "Historical GPU price index used on the GPU index pages."),
    ("/api/v1/gpu-price-index.csv", "text/csv",
     "CSV of /api/v1/gpu-price-index.json."),
    ("/api/v1/receipts.json", "application/json",
     "Receipt records linked from the receipts page."),
    ("/api/v1/receipts-proof-pack.json", "application/json",
     "Receipts proof pack linked from the receipts page."),
    ("/schema.json", "application/json",
     "JSON Schema for the deals feed."),
    ("/agent.json", "application/json",
     "Lantern Works agent discovery document (schema lantern-works-agent-discovery/1). Not an A2A Agent Card."),
    ("/openapi.json", "application/json",
     "This OpenAPI 3.1 description."),
    ("/.well-known/ai-catalog.json", "application/ai-catalog+json",
     "AI Catalog (specVersion 0.9, release candidate for v1.0) listing the MCP Server Card and the existing /agent.json discovery document."),
    ("/mcp/server-card.json", "application/mcp-server-card+json",
     "MCP Server Card (SEP-2127) for the hosted streamable-HTTP endpoint. Tools are not listed here; they come from the live MCP session."),
]


def _tested_version() -> str:
    from core.deals import VERSION
    return VERSION


def gpu_model_slugs(root: Path | None = None) -> list[str]:
    root = root or ROOT
    index = json.loads((root / "api/v1/gpu/index.json").read_text(encoding="utf-8"))
    slugs = []
    for row in index.get("models") or []:
        if isinstance(row, dict) and row.get("slug"):
            slugs.append(str(row["slug"]))
    slugs = sorted(set(slugs))
    # Also include any published per-model file, so the spec cannot miss a file
    # that is on disk but not yet in the index (and vice versa is tested).
    on_disk = sorted(
        p.stem for p in (root / "api/v1/gpu").glob("*.json") if p.name != "index.json"
    )
    return sorted(set(slugs) | set(on_disk))


def site_file_for(path: str, root: Path | None = None) -> Path:
    root = root or ROOT
    return root / path.lstrip("/")


def build_server_card() -> dict:
    version = _tested_version()
    return {
        "$schema": SERVER_CARD_SCHEMA,
        "name": CARD_NAME,
        "title": "Lantern Works",
        "description": (
            "Cited GPU rental prices and deals for agents. Public JSON feeds and a hosted "
            "MCP server; no API key for read-only queries. Streamable HTTP; GET on /mcp "
            "returns 405 (SSE streams are not offered). Live serverInfo.name is "
            "lantern-works-deals; this card's name is the MCP Registry identifier."
        ),
        "version": version,
        "websiteUrl": BASE + "/install/",
        "remotes": [
            {
                "type": "streamable-http",
                "url": MCP_URL,
            }
        ],
    }


def build_ai_catalog() -> dict:
    version = _tested_version()
    return {
        "specVersion": "0.9",
        "host": {
            "displayName": "Lantern Works",
            "documentationUrl": BASE + "/api/",
        },
        "entries": [
            {
                "identifier": "urn:air:thelanternworks.com:mcp:lantern-works-deals",
                "version": version,
                "type": "application/mcp-server-card+json",
                "url": f"{BASE}/{CARD_PATH}",
                "description": "Hosted Lantern Works MCP server (streamable HTTP).",
            },
            {
                "identifier": "urn:air:thelanternworks.com:agent-discovery:lantern-works",
                "type": "application/vnd.lantern-works.agent-discovery+json",
                "url": BASE + "/agent.json",
                "description": (
                    "Existing site discovery document at /agent.json "
                    "(schema lantern-works-agent-discovery/1). This is not an A2A Agent Card; "
                    "the site does not serve an A2A endpoint, so /.well-known/agent-card.json "
                    "is not published."
                ),
            },
        ],
    }


def _json_object_schema(description: str, properties: list[str] | None = None) -> dict:
    schema: dict = {"type": "object", "description": description, "additionalProperties": True}
    if properties:
        schema["properties"] = {name: {"type": "object"} if False else {} for name in properties}
        # Keep property names only; types vary and must not be over-claimed.
        schema["properties"] = {name: {} for name in properties}
    return schema


def _get_op(summary: str, media: str, schema: dict | None = None) -> dict:
    content_schema = schema or {"description": summary}
    return {
        "summary": summary,
        "security": [],
        "responses": {
            "200": {
                "description": summary,
                "content": {media: {"schema": content_schema}},
            }
        },
    }


def build_openapi(root: Path | None = None) -> dict:
    root = root or ROOT
    slugs = gpu_model_slugs(root)
    paths: dict = {}

    feed_keys = {
        "/api/v1/gpu-prices.json": [
            "schema", "license", "feed_updated_at", "hours_per_month", "ranking",
            "methodology", "rates", "unpriced", "held_stale",
        ],
        "/api/v1/gpu-price-changes.json": [
            "schema", "license", "date", "previous_date", "changes", "counts",
        ],
        "/api/v1/gpu-price-digest.json": [
            "schema", "license", "daily", "weekly",
        ],
        "/api/v1/gpu-prices/history.json": [
            "schema", "license", "first_snapshot", "last_snapshot", "series",
        ],
        "/api/v1/gpu/index.json": [
            "schema", "license", "feed_updated_at", "models",
        ],
        "/api/v1/deals.json": [
            "schema_version", "feed_version", "updated_at", "query", "deals", "license",
        ],
        "/deals.json": [
            "schema_version", "feed_version", "updated_at", "query", "deals", "license",
        ],
        "/api/v1/stack-pricing.json": [
            "schema", "license", "feed_updated_at", "needs", "offers",
        ],
        "/api/v1/coverage.json": [
            "schema", "license", "feed_updated_at", "vendors", "models", "counts",
        ],
        "/api/v1/gpu-price-index.json": [
            "name", "version", "license", "unit", "history",
        ],
        "/api/v1/receipts.json": [
            "schema_version", "schema", "publication", "counts", "tests",
        ],
        "/api/v1/receipts-proof-pack.json": [
            "assembled_at", "cases", "pack", "policy",
        ],
        "/agent.json": [
            "schema", "name", "mcp", "feeds", "tools", "decision_rules",
        ],
    }

    for path, media, summary in SITE_FEEDS:
        schema = None
        if media.endswith("json") or media.endswith("+json"):
            schema = _json_object_schema(summary, feed_keys.get(path))
        else:
            schema = {"type": "string", "description": summary}
        item = {"get": _get_op(summary, media, schema)}
        # Confirm the file is in the tree (except we also generate catalog/card/openapi
        # in this same run; they may not exist yet when we build the spec).
        if path not in ("/openapi.json", f"/{CATALOG_PATH}", f"/{CARD_PATH}"):
            if not site_file_for(path, root).is_file():
                raise FileNotFoundError(f"OpenAPI site path has no published file: {path}")
        paths[path] = item

    # Per-model GPU feeds: one templated path, enum of slugs that exist on disk.
    paths["/api/v1/gpu/{model}.json"] = {
        "get": {
            "summary": "Per-model GPU price feed (one file per slug listed in /api/v1/gpu/index.json).",
            "security": [],
            "parameters": [
                {
                    "name": "model",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string", "enum": slugs},
                    "description": "Model slug from /api/v1/gpu/index.json (for example h100).",
                }
            ],
            "responses": {
                "200": {
                    "description": "Per-model GPU price feed.",
                    "content": {
                        "application/json": {
                            "schema": _json_object_schema("Per-model GPU price feed.")
                        }
                    },
                }
            },
        }
    }

    worker = {"url": WORKER, "description": "Hosted MCP worker (different origin from the site)."}
    paths["/"] = {
        "servers": [worker],
        "get": _get_op(
            "Plain-text description of the hosted MCP endpoint.",
            "text/plain",
            {"type": "string"},
        ),
    }
    paths["/version"] = {
        "servers": [worker],
        "get": {
            "summary": "Hosted MCP package version and the git commit the worker was built from.",
            "security": [],
            "responses": {
                "200": {
                    "description": "JSON object with version and build.",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["version", "build"],
                                "properties": {
                                    "version": {"type": "string"},
                                    "build": {"type": "string"},
                                },
                                "additionalProperties": True,
                            }
                        }
                    },
                }
            },
        },
    }
    paths["/mcp"] = {
        "servers": [worker],
        "post": {
            "summary": "Hosted MCP endpoint: POST JSON-RPC (streamable HTTP). No API key for public tools.",
            "description": (
                "GET returns 405 and states that server-sent event streams are not offered. "
                "Optional query parameter ref is a caller attribution tag used in public counts; "
                "it is not authentication."
            ),
            "security": [],
            "parameters": [
                {
                    "name": "ref",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "string"},
                    "description": "Optional caller attribution tag for public counts. Not authentication.",
                }
            ],
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "description": "MCP JSON-RPC request body.",
                            "additionalProperties": True,
                        }
                    }
                },
            },
            "responses": {
                "200": {
                    "description": "MCP JSON-RPC response (streamable HTTP).",
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "additionalProperties": True}
                        }
                    },
                },
                "405": {
                    "description": "Returned for GET: SSE streams are not offered; use POST.",
                    "content": {"text/plain": {"schema": {"type": "string"}}},
                },
            },
        },
        "get": {
            "summary": "Not supported. Returns 405; SSE streams are not offered.",
            "security": [],
            "responses": {
                "405": {
                    "description": "Plain-text message telling the caller to use POST.",
                    "content": {"text/plain": {"schema": {"type": "string"}}},
                }
            },
        },
    }
    paths["/stats"] = {
        "servers": [worker],
        "get": _get_op(
            "HTML page of anonymous public hosted-MCP call counts.",
            "text/html",
            {"type": "string"},
        ),
    }
    paths["/stats.json"] = {
        "servers": [worker],
        "get": _get_op(
            "Anonymous aggregate hosted-MCP call counts per UTC day, tool and ref (schema lantern-works-hosted-mcp-stats/1). Different from the site's /stats.json.",
            "application/json",
            _json_object_schema("Hosted MCP public counts.", ["schema", "note", "rows"]),
        ),
    }
    paths["/api/v1/receipts.json"]["get"]["description"] = (
        paths["/api/v1/receipts.json"]["get"]["summary"]
        + " Also served by the hosted worker at the same path."
    )
    # Worker also serves the receipts JSON. Document via an operation note rather than
    # a duplicate path (OpenAPI paths are relative to a server). Add a sibling under
    # a distinct operation by using servers on a copied structure? Same path exists
    # on both origins. Record both servers on that path.
    paths["/api/v1/receipts.json"]["servers"] = [
        {"url": BASE, "description": "Static file on the site."},
        {"url": WORKER, "description": "Same receipts index on the hosted worker."},
    ]
    paths["/receipts/"] = {
        "servers": [worker],
        "get": {
            "summary": "Redirects to https://thelanternworks.com/receipts/.",
            "security": [],
            "responses": {
                "302": {
                    "description": "Location: https://thelanternworks.com/receipts/ (query string preserved when present).",
                }
            },
        },
    }

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Lantern Works public API",
            "summary": "Public JSON feeds on thelanternworks.com and the hosted MCP worker.",
            "description": (
                "Machine-readable description of the public Lantern Works HTTP API. "
                "The JSON feeds on this site are static files: GET only, no API key. "
                "The hosted MCP server is on a separate origin and is streamable HTTP "
                "(POST JSON-RPC to /mcp). This document only lists endpoints that exist "
                "and respond. It is not a promise of query parameters, request bodies, "
                "or fields beyond what the published files and the /api/ page already state. "
                "Price and deal data is CC BY 4.0; credit Lantern Works."
            ),
            "version": "1.0.0",
            "license": {
                "name": "CC BY 4.0 (data); MIT (generators and MCP package)",
                "url": BASE + "/methodology/#license",
            },
        },
        "externalDocs": {"description": "Human-readable API documentation", "url": BASE + "/api/"},
        "servers": [
            {"url": BASE, "description": "Public static JSON feeds and docs on the site."},
        ],
        "paths": paths,
        "security": [],
        "tags": [
            {"name": "feeds", "description": "Static JSON, XML and CSV files on the site."},
            {"name": "hosted-mcp", "description": "Hosted worker at lantern-works-mcp.lantern-works.workers.dev."},
        ],
    }


def write(g=None) -> list[str]:
    """Write the three generated discovery/API documents. Returns site-relative paths."""
    documents = {
        OPENAPI_PATH: build_openapi(ROOT),
        CATALOG_PATH: build_ai_catalog(),
        CARD_PATH: build_server_card(),
    }
    written: list[str] = []
    for rel, doc in documents.items():
        out = ROOT / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(rel)
    return written


if __name__ == "__main__":
    for p in write():
        print(p)
