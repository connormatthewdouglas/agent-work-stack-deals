"""OpenAPI spec and well-known discovery cards match published files and routes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import openapi_wellknown as ow  # noqa: E402
from core.deals import VERSION as PACKAGE_VERSION  # noqa: E402

FORBIDDEN_WELL_KNOWN = (
    ".well-known/agent.json",
    ".well-known/agent-card.json",
    ".well-known/mcp.json",
    ".well-known/mcp/server-card.json",
    ".well-known/mcp/server-card",
)


def test_generated_files_match_builder():
    assert json.loads((ROOT / ow.OPENAPI_PATH).read_text()) == ow.build_openapi(ROOT)
    assert json.loads((ROOT / ow.CATALOG_PATH).read_text()) == ow.build_ai_catalog()
    assert json.loads((ROOT / ow.CARD_PATH).read_text()) == ow.build_server_card()


def test_openapi_is_3_1_and_get_only_for_static_files():
    spec = json.loads((ROOT / "openapi.json").read_text())
    assert spec["openapi"].startswith("3.1")
    assert spec["servers"][0]["url"] == ow.BASE
    worker_paths = {"/", "/version", "/mcp", "/stats", "/stats.json", "/receipts/"}
    for path, item in spec["paths"].items():
        methods = {m for m in item if m in {"get", "put", "post", "patch", "delete"}}
        if path == "/mcp":
            assert methods == {"get", "post"}
            assert item["get"]["responses"]["405"]
            assert "post" in item
            assert item["servers"][0]["url"] == ow.WORKER
            continue
        if path in worker_paths:
            assert methods == {"get"}
            assert item["servers"][0]["url"] == ow.WORKER
            continue
        assert methods == {"get"}, path
        if path == "/api/v1/receipts.json":
            urls = {s["url"] for s in item.get("servers", [])}
            assert ow.BASE in urls and ow.WORKER in urls


def test_openapi_site_paths_exist_as_files():
    spec = json.loads((ROOT / "openapi.json").read_text())
    slugs = set(ow.gpu_model_slugs(ROOT))
    site_paths = []
    for path, item in spec["paths"].items():
        servers = [s["url"] for s in item.get("servers", spec.get("servers", []))]
        if servers == [ow.WORKER]:
            continue
        if path == "/api/v1/gpu/{model}.json":
            enum = item["get"]["parameters"][0]["schema"]["enum"]
            assert set(enum) == slugs
            for slug in slugs:
                f = ROOT / "api/v1/gpu" / f"{slug}.json"
                assert f.is_file(), f
            continue
        rel = path.lstrip("/")
        assert (ROOT / rel).is_file(), path
        site_paths.append(path)
    # Every published /api/v1 file is in the spec (templated models count).
    published = {p.relative_to(ROOT).as_posix() for p in (ROOT / "api/v1").rglob("*") if p.is_file()}
    covered = set()
    for path in spec["paths"]:
        if path.startswith("/api/v1/gpu/") and path.endswith("{model}.json"):
            covered.update(f"api/v1/gpu/{s}.json" for s in slugs)
            continue
        if path.startswith("/api/v1/"):
            covered.add(path.lstrip("/"))
    assert published <= covered, f"published files missing from OpenAPI: {sorted(published - covered)}"
    assert covered <= published, f"OpenAPI lists missing api/v1 files: {sorted(covered - published)}"
    assert "/deals.json" in spec["paths"]
    assert (ROOT / "deals.json").is_file()


def test_openapi_does_not_invent_nonexistent_site_or_forbidden_paths():
    spec = json.loads((ROOT / "openapi.json").read_text())
    for bad in ("/.well-known/agent.json", "/.well-known/agent-card.json",
                "/.well-known/mcp.json", "/.well-known/mcp/server-card.json",
                "/health", "/healthz"):
        assert bad not in spec["paths"]
    for rel in FORBIDDEN_WELL_KNOWN:
        assert not (ROOT / rel).exists()


def test_server_card_and_catalog_are_honest():
    card = json.loads((ROOT / ow.CARD_PATH).read_text())
    assert card["$schema"] == ow.SERVER_CARD_SCHEMA
    assert card["name"] == ow.CARD_NAME
    assert card["version"] == PACKAGE_VERSION
    assert card["remotes"][0]["type"] == "streamable-http"
    assert card["remotes"][0]["url"] == ow.MCP_URL
    assert "tools" not in card and "resources" not in card and "prompts" not in card
    assert "repository" not in card  # GitHub repo is hidden; don't advertise a 404
    catalog = json.loads((ROOT / ow.CATALOG_PATH).read_text())
    assert catalog["specVersion"] == "0.9"
    types = {e["type"]: e for e in catalog["entries"]}
    assert types["application/mcp-server-card+json"]["url"] == f"{ow.BASE}/{ow.CARD_PATH}"
    agent = types["application/vnd.lantern-works.agent-discovery+json"]
    assert agent["url"] == ow.BASE + "/agent.json"
    assert (ROOT / "agent.json").is_file()
    # Don't claim A2A.
    assert all(e["type"] != "application/a2a-agent-card+json" for e in catalog["entries"])


def test_api_page_and_sitemap_and_headers_cover_new_docs():
    api = (ROOT / "api" / "index.html").read_text(encoding="utf-8")
    assert f'href="{ow.BASE}/openapi.json"' in api
    assert "/.well-known/ai-catalog.json" in api
    assert "/mcp/server-card.json" in api
    assert "/agent.json" in api
    sm = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for loc in ("/openapi.json", "/.well-known/ai-catalog.json", "/mcp/server-card.json"):
        assert f"<loc>{ow.BASE}{loc}</loc>" in sm
    headers = (ROOT / "_headers").read_text(encoding="utf-8")
    assert "application/ai-catalog+json" in headers
    assert "application/mcp-server-card+json" in headers
    assert "/openapi.json" in headers


def test_existing_plugin_manifest_untouched():
    # lhm.plugin.json stays the LobeHub/marketplace manifest; we don't copy or contradict it.
    assert (ROOT / "lhm.plugin.json").is_file()
    plugin = json.loads((ROOT / "lhm.plugin.json").read_text())
    card = json.loads((ROOT / ow.CARD_PATH).read_text())
    assert plugin.get("cloudEndpoint") or plugin.get("homepage")
    # Card must not reuse the plugin file or claim to be it.
    assert plugin != card
