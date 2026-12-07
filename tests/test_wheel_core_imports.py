"""Every `core` import in mcp_server/ must work in the installed wheel, where core ships as
lantern_works_deals_mcp.core (CI "Package builds and installs", check_benchmark_asset.py --installed).

A bare `from core...` / `import core...` is allowed only in the `except ImportError` branch of a module-level
try that imports from lantern_works_deals_mcp (the fallback pattern at the top of mcp_server/server.py).
P93 added a bare lazy `from core.reader_clock_age import ...` inside a function; the repo tests passed but the
installed wheel returned internal_error ModuleNotFoundError.
"""
import ast
from pathlib import Path

import pytest

MCP_DIR = Path(__file__).resolve().parents[1] / "mcp_server"

# Pre-existing lazy bare imports on main b7d260b8f (before this fix). They are NOT wheel-safe: in the installed
# wheel get_price_trend, get_price_moves and find_available_gpus return internal_error ModuleNotFoundError, and
# did so before P93 too. They predate P93/P92 and are left for a separate fix; do not add to this list.
# (file, module imported from, name imported)
KNOWN_PREEXISTING = {
    ("server.py", "core", "gpu_history"),
    ("server.py", "core.ids", "rate_id"),
    ("server.py", "core", "gpu_digest"),
    ("server.py", "core.gpu_digest", "DigestError"),
    ("server.py", "core.offer_identity", "feed_lag_fields"),
}


def _is_core(name: str | None) -> bool:
    return name == "core" or bool(name and name.startswith("core."))


def _fallback_except_nodes(tree: ast.Module) -> set[int]:
    """ids of nodes inside `except ImportError` handlers of module-level tries that import lantern_works_deals_mcp."""
    ok: set[int] = set()
    for node in tree.body:
        if not isinstance(node, ast.Try):
            continue
        body_imports_pkg = any(
            isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "lantern_works_deals_mcp"
            for stmt in node.body for n in ast.walk(stmt)
        ) or any(
            isinstance(n, ast.Import) and any(a.name.split(".")[0] == "lantern_works_deals_mcp" for a in n.names)
            for stmt in node.body for n in ast.walk(stmt)
        )
        if not body_imports_pkg:
            continue
        for h in node.handlers:
            names = [h.type] if h.type is not None else []
            if isinstance(h.type, ast.Tuple):
                names = list(h.type.elts)
            if any(isinstance(x, ast.Name) and x.id in ("ImportError", "ModuleNotFoundError") for x in names):
                for stmt in h.body:
                    for n in ast.walk(stmt):
                        ok.add(id(n))
    return ok


def bare_core_imports(path: Path) -> list[tuple[str, str, str | None, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    allowed = _fallback_except_nodes(tree)
    found = []
    for n in ast.walk(tree):
        if id(n) in allowed:
            continue
        if isinstance(n, ast.ImportFrom) and n.level == 0 and _is_core(n.module):
            for a in n.names:
                found.append((path.name, n.module, a.name, n.lineno))
        elif isinstance(n, ast.Import):
            for a in n.names:
                if _is_core(a.name):
                    found.append((path.name, a.name, a.name, n.lineno))
    return found


def _files():
    return sorted(p for p in MCP_DIR.rglob("*.py") if "__pycache__" not in p.parts)


def _bare():
    out = []
    for p in _files():
        out.extend(bare_core_imports(p))
    return out


def test_no_new_bare_core_imports_in_mcp_server():
    offenders = [f"{f}:{lineno} imports {n} from {m}" for f, m, n, lineno in _bare()
                 if (f, m, n) not in KNOWN_PREEXISTING]
    assert not offenders, (
        "bare core imports in mcp_server/ break the installed wheel (core is lantern_works_deals_mcp.core there); "
        "use the module-level try/except fallback:\n" + "\n".join(offenders)
    )


def test_known_preexisting_list_has_no_stale_entries():
    present = {(f, m, n) for f, m, n, _ in _bare()}
    stale = [k for k in KNOWN_PREEXISTING if k not in present]
    assert not stale, f"remove fixed entries from KNOWN_PREEXISTING: {stale}"


def test_reader_clock_age_is_imported_via_fallback():
    src = (MCP_DIR / "server.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    allowed = _fallback_except_nodes(tree)
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
            and any(a.name == "reader_clock_age" for a in n.names)]
    assert hits, "reader_clock_age not imported"
    for n in hits:
        pkg = (n.module or "").split(".")[0]
        assert pkg == "lantern_works_deals_mcp" or id(n) in allowed, ast.unparse(n)


def test_detector_flags_a_lazy_bare_import(tmp_path):
    f = tmp_path / "server.py"
    f.write_text(
        "try:\n"
        "    from lantern_works_deals_mcp.core import deals\n"
        "except ImportError:\n"
        "    from core import deals\n"
        "def f():\n"
        "    from core.reader_clock_age import reader_clock_age_fields\n"
    )
    hits = bare_core_imports(f)
    assert [(h[1], h[2], h[3]) for h in hits] == [("core.reader_clock_age", "reader_clock_age_fields", 6)]


@pytest.mark.parametrize("src", [
    "try:\n    from lantern_works_deals_mcp.core import deals\nexcept ImportError:\n    from core import deals\n",
    "try:\n    import lantern_works_deals_mcp.telemetry\nexcept ImportError:\n    import core.telemetry\n",
])
def test_detector_accepts_fallback_pattern(tmp_path, src):
    f = tmp_path / "server.py"
    f.write_text(src)
    assert bare_core_imports(f) == []
