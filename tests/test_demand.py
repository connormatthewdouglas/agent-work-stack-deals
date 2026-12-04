"""P8: daily aggregate demand counters (hosted/src/demand.py) on a sqlite-backed fake D1."""
import asyncio
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hosted" / "src"))
import demand as D  # noqa: E402


class _Stmt:
    def __init__(self, c, sql):
        self.c, self.sql, self.args = c, sql, ()

    def bind(self, *a):
        self.args = a
        return self

    async def all(self):
        return types.SimpleNamespace(results=[dict(r) for r in self.c.execute(self.sql, self.args).fetchall()])

    async def run(self):
        self.c.execute(self.sql, self.args)
        self.c.commit()


class FakeD1:
    def __init__(self, migrate=True):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        base = (ROOT / "hosted" / "schema.sql").read_text()
        if not migrate:
            base = "\n".join(l for l in base.splitlines() if "demand" not in l)
        self.c.executescript(base)
        # schema.sql already has the post-0010 shape; 0005 is a no-op (CREATE IF NOT EXISTS on the new PK).
        # Do not re-run 0009 here: it is a one-shot rebuild and would rewrite traffic_class to 'legacy'.

    def prepare(self, sql):
        return _Stmt(self.c, sql)


def run(c):
    return asyncio.run(c)


@pytest.mark.parametrize("raw,fam", [
    ("H100", "H100"), ("h100 sxm", "H100"), ("NVIDIA H100 80GB PCIe", "H100"), ("H100 NVL", "H100"), ("A100", "A100"),
    ("a10g", "A10"), ("L40S", "L40S"), ("L4", "L4"), ("RTX 4090", "RTX 4090"), ("4090", "RTX 4090"), ("RTX PRO 6000", "RTX PRO 6000"),
    ("RTX 6000 Ada", "RTX 6000 Ada"), ("MI300X", "MI300X"), ("B200", "B200"), (None, "any"), ("", "any"),
    ("H100 please email me at someone@example.com", "other"), ("my-secret-cluster", "other"), ("A100'; DROP TABLE demand;--", "other"),
    (123, "other"), ("x" * 5000, "other")])
def test_gpu_family_buckets_free_text_to_other(raw, fam):
    assert D.gpu_family(raw) == fam


@pytest.mark.parametrize("raw,g", [("US", "north-america"), ("us-east-1", "north-america"), ("US-NE-1", "north-america"),
                                   ("EU", "europe"), ("eu-west-2", "europe"), ("ap-southeast-1", "asia-pacific"), ("JP", "asia-pacific"),
                                   (None, "any"), ("my office in Springfield", "other"), ("zz-9", "other")])
def test_region_group(raw, g):
    assert D.region_group(raw) == g


def test_record_stores_only_bucketed_aggregates():
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand", "hourly_usd": 2.5}]}
    secret = "ZZ-secret-free-text-42"  # synthetic canary string: the test asserts it is never stored
    for _ in range(3):
        run(D.record(db, "compare_gpu_prices", {"gpu": "h100 sxm", "region": "us-east-1", "note": secret}, out, "lobehub", "mcp:claude", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": secret, "region": secret}, {"ok": False, "error": {"code": "x", "message": secret}},
                 "none", "other", "other", day="2026-11-10"))
    # tagged (written, not in headline): house, CI, bots, registry, readonly
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "none", "house", "house", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "house-t139", "other", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "t41", "other", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "none", "known-bot", "other", day="2026-11-10"))
    # headline exclusions still omit these from demand_daily (frozen day)
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "mcp-registry", "mcp:python-sdk", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "readonly-murmur", "other", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "qa", "other", "other", day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "A100"}, out, "smoke", "other", "other", day="2026-11-10"))
    run(D.record(db, "search_deals", {"query": secret}, {"ok": True}, "none", "other", "other", day="2026-11-10"))
    st = run(D.stats(db, day="2026-11-10"))
    assert st["demand_headline_excludes"] == sorted(D.HEADLINE_EXCLUDED)
    rows = st["demand_daily"]
    assert sorted((r["gpu_family"], r["region_group"], r["price_tier"], r["cheapest_provider"], r["n"]) for r in rows) == [
        ("H100", "north-america", "on-demand", "Hyperstack", 3), ("other", "other", "none", "none", 1)]
    dump = json.dumps(rows) + json.dumps([list(r) for r in db.c.execute("SELECT * FROM demand").fetchall()])
    assert secret not in dump and "lobehub" not in dump and "claude" not in dump  # no args, refs or client ids stored
    cols = [r[1] for r in db.c.execute("PRAGMA table_info(demand)").fetchall()]
    assert cols == ["day", "tool", "gpu_family", "region_group", "price_tier", "cheapest_provider", "traffic_class", "n"]
    by_class = {(r["traffic_class"], r["gpu_family"]): r["n"] for r in st["demand_daily_by_class"]}
    assert by_class[("external", "H100")] == 3 and by_class[("house", "A100")] == 2
    assert by_class[("ci", "A100")] == 3 and by_class[("known-bot", "A100")] == 1
    assert by_class[("mcp-registry", "A100")] == 1 and by_class[("readonly", "A100")] == 1


def test_estimate_and_agent_stack_dims():
    est = {"ok": True, "results": [{"vendor": "Hyperstack", "tier": "On-demand", "rank": 1}]}
    assert D.dims("estimate_job_cost", {"gpu_family": "H100", "region": "EU"}, est) == ("estimate_job_cost", "H100", "europe", "on-demand", "Hyperstack")
    assert D.dims("estimate_job_cost", {"gpu": "a100"}, {"ok": True, "results": []})[1:] == ("A100", "any", "none", "none")
    st = {"ok": True, "lines": [{"component": "gpu", "choice": {"vendor": "RunPod"}}]}
    assert D.dims("optimize_agent_stack", {"description": "free text never read", "gpu_model": "RTX 4090"}, st)[1:] == ("RTX 4090", "any", "unknown", "RunPod")


def test_never_raises_before_migration_and_stats_empty():
    db = FakeD1(migrate=False)
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, {"ok": True}, "none", "other", "other"))
    assert run(D.stats(db)) == {"demand_daily": [], "demand_daily_by_class": [], "demand_headline_excludes": sorted(D.HEADLINE_EXCLUDED)}


def test_retention_drops_old_days():
    db = FakeD1()
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, {"ok": True}, "none", "other", "other", day="2026-06-01"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, {"ok": True}, "none", "other", "other", day="2026-11-10"))
    assert [r["day"] for r in run(D.stats(db, day="2026-11-10"))["demand_daily"]] == ["2026-11-10"]


def test_house_rule_matches_callers():
    import callers as C
    assert D.HOUSE_REF_RE is C.HOUSE_REF_RE
    # Residual is_house refs (not ci / readonly / mcp-registry) are traffic_class=house.
    for ref in ("pulse-check", "job-cost-docs", "qa-gauge", "qa-"):
        assert C.is_house(ref, "other"), ref
        assert D.traffic_class(ref, "other", "other") == "house", ref
    # Nothing is_house() flags is classified as external (ci and readonly keep their own tags).
    for ref in ("pulse-check", "job-cost-docs", "qa-gauge", "qa", "qa-", "readonly-murmur",
                "readonly-", "smoke", "ci", "house-x", "t41"):
        assert C.is_house(ref, "other"), ref
        assert D.traffic_class(ref, "other", "other") != "external", ref
    assert not C.is_house("core-verify", "other")
    assert D.traffic_class("core-verify", "other", "other") == "external"


def test_entry_wires_demand_after_counting():
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    assert "import demand" in src and "await demand.record(env.DB, name, args, out, ref, *cls, client_info=info)" in src
    assert "**await demand.stats(self.env.DB)" in src


@pytest.mark.parametrize("ref,ua,src,cls", [
    ("none", "mcp:python-sdk", "other", "external"),
    ("lobehub", "mcp:claude", "other", "external"),
    ("job-cost-docs", "other", "other", "house"),
    ("pulse-check", "other", "other", "house"),
    ("qa-gauge", "other", "other", "house"),
    ("qa-", "other", "other", "house"),
    ("mcp-registry", "mcp:python-sdk", "other", "mcp-registry"),
    ("mcp-registry", "other", "other", "mcp-registry"),
    ("registry-install", "mcp:python-sdk", "other", "mcp-registry"),
    ("registry-install", "other", "other", "mcp-registry"),
    ("house-dogfood", "mcp:python-sdk", "other", "house"),
    ("readonly-murmur", "other", "other", "readonly"),
    ("readonly-p38", "browser", "other", "readonly"),
    ("readonly-", "other", "other", "readonly"),  # bare prefix, empty suffix; matches site_stats.internal()
    ("core-verify", "other", "other", "external"),  # no sender evidence it is house
    ("house-gauge", "other", "other", "house"),
    ("none", "house", "house", "house"),
    ("none", "house", "other", "house"),
    ("ci", "ci", "house", "house"),  # src/ua house wins over ci ref
    ("ci", "ci", "other", "ci"),
    ("qa", "other", "other", "ci"),
    ("test", "other", "other", "ci"),
    ("smoke", "other", "other", "ci"),
    ("t118-verify", "other", "other", "ci"),
    ("none", "ci", "other", "ci"),
    ("none", "known-bot", "other", "known-bot"),
    ("mcp-registry", "known-bot", "other", "known-bot"),  # bot wins over registry
    ("none", "other", "github-actions", "house"),  # Actions runner CIDRs are house, not external
])
def test_traffic_class_and_headline_exclusion(ref, ua, src, cls):
    assert D.traffic_class(ref, ua, src) == cls
    assert D.excluded(ref, ua, src) is (cls != "external")
    assert cls in D.TRAFFIC_CLASSES


def test_bare_readonly_hyphen_matches_site_stats_internal():
    sys.path.insert(0, str(ROOT / "scripts"))
    import site_stats as S
    assert S.internal("readonly-") is True
    assert D.traffic_class("readonly-", "other", "other") == "readonly"
    assert D.excluded("readonly-", "other", "other") is True


def test_registry_and_readonly_are_tagged_not_in_headline():
    """Frozen clock: day is passed in, never wall clock. Registry/readonly/CI are written
    with their traffic_class but omitted from headline demand_daily."""
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand"}]}
    day = "2026-11-28"
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "mcp-registry", "mcp:python-sdk", "other", day=day))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "readonly-murmur", "other", "other", day=day))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "ci", "ci", "other", day=day))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "mcp:python-sdk", "other", day=day))
    st = run(D.stats(db, day=day))
    rows = st["demand_daily"]
    assert len(rows) == 1 and rows[0]["n"] == 1 and rows[0]["cheapest_provider"] == "Hyperstack"
    assert rows[0]["day"] == day
    classes = {r["traffic_class"]: r["n"] for r in st["demand_daily_by_class"]}
    assert classes == {"mcp-registry": 1, "readonly": 1, "ci": 1, "external": 1}


def test_bare_readonly_is_tagged_and_core_verify_is_headline():
    """Frozen clock. Bare readonly- is traffic_class=readonly (not headline); core-verify stays external."""
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand"}]}
    day = "2026-11-12"
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "readonly-", "other", "other", day=day))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "core-verify", "other", "other", day=day))
    st = run(D.stats(db, day=day))
    rows = st["demand_daily"]
    assert len(rows) == 1 and rows[0]["n"] == 1 and rows[0]["day"] == day
    classes = {r["traffic_class"]: r["n"] for r in st["demand_daily_by_class"]}
    assert classes == {"readonly": 1, "external": 1}


def test_demand_shown_caps_five_and_upserts_identical_sets():
    """Frozen clock. shown is a capped JSON array of our rows; identical sets increment n."""
    db = FakeD1()
    results = [
        {"advertiser": "Hyperstack", "tier_class": "on-demand", "hourly_usd": 2.5},
        {"advertiser": "RunPod", "tier_class": "on-demand", "hourly_usd": 2.89},
        {"advertiser": "Lambda", "tier_class": "on-demand", "hourly_usd": 3.1},
        {"advertiser": "Vast.ai", "tier_class": "interruptible", "hourly_usd": 1.2},
        {"advertiser": "CoreWeave", "tier_class": "on-demand", "hourly_usd": 4.0},
        {"advertiser": "ShouldDrop", "tier_class": "on-demand", "hourly_usd": 9.9},
    ]
    out = {"ok": True, "results": results}
    day = "2026-11-28"
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "other", "other", day=day))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "other", "other", day=day))
    shown = run(D.stats(db, day=day, include_shown=True))["demand_shown"]
    assert len(shown) == 1 and shown[0]["n"] == 2 and shown[0]["traffic_class"] == "external"
    arr = json.loads(shown[0]["shown"])
    assert len(arr) == 5 and arr[0] == {"rank": 1, "provider": "Hyperstack", "price_tier": "on-demand", "hourly_usd": 2.5}
    assert arr[1]["provider"] == "RunPod" and arr[-1]["provider"] == "CoreWeave"
    assert all("ShouldDrop" not in json.dumps(x) for x in arr)
    assert "demand_shown" not in run(D.stats(db, day=day))  # omitted from the public stats payload


def test_demand_shown_job_cost_and_stack_and_smoke_is_ci():
    """estimate_job_cost stores compute_subtotal_usd when there is no hourly; stack uses choice+alternatives.
    ref=smoke is traffic_class=ci and IS written (so a smoke call is a valid post-apply check)."""
    db = FakeD1()
    day = "2026-11-28"
    est = {"ok": True, "results": [
        {"vendor": "Hyperstack", "tier": "On-demand", "compute_subtotal_usd": 20.0},
        {"vendor": "RunPod", "tier": "On-demand", "compute_subtotal_usd": 24.5},
    ]}
    run(D.record(db, "estimate_job_cost", {"gpu_family": "H100"}, est, "none", "other", "other", day=day))
    stack = {"ok": True, "lines": [{"component": "gpu", "choice": {"vendor": "RunPod", "hourly_usd": 0.4},
                                    "alternatives": [{"vendor": "Vast.ai", "hourly_usd": 0.5}]}]}
    run(D.record(db, "optimize_agent_stack", {"gpu_model": "RTX 4090"}, stack, "smoke", "other", "other", day=day))
    rows = run(D.stats(db, day=day, include_shown=True))["demand_shown"]
    by_tool = {r["tool"]: r for r in rows}
    est_arr = json.loads(by_tool["estimate_job_cost"]["shown"])
    assert est_arr[0] == {"rank": 1, "provider": "Hyperstack", "price_tier": "on-demand", "compute_subtotal_usd": 20.0}
    assert by_tool["optimize_agent_stack"]["traffic_class"] == "ci"
    st_arr = json.loads(by_tool["optimize_agent_stack"]["shown"])
    assert [x["provider"] for x in st_arr] == ["RunPod", "Vast.ai"]
    headline_tools = {r["tool"] for r in run(D.stats(db, day=day))["demand_daily"]}
    assert headline_tools == {"estimate_job_cost"}  # smoke/ci is not headline


def test_demand_shown_retention_matches_demand():
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand", "hourly_usd": 2.5}]}
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "other", "other", day="2026-06-01"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "other", "other", day="2026-11-10"))
    st = run(D.stats(db, day="2026-11-10", include_shown=True))
    assert [r["day"] for r in st["demand_daily"]] == ["2026-11-10"]
    assert [r["day"] for r in st["demand_shown"]] == ["2026-11-10"]


def _old_demand_db():
    """Pre-0009 schema with sample rows, as a local sqlite stand-in for D1."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript((ROOT / "hosted" / "migrations" / "0005_demand.sql").read_text())
    c.executemany(
        "INSERT INTO demand(day, tool, gpu_family, region_group, price_tier, cheapest_provider, n) VALUES (?,?,?,?,?,?,?)",
        [
            ("2026-11-16", "compare_gpu_prices", "H100", "any", "on-demand", "Hyperstack", 79),
            ("2026-11-16", "compare_gpu_prices", "H100", "any", "on-demand", "Lambda", 17),
            ("2026-11-28", "estimate_job_cost", "any", "any", "none", "none", 5),
        ],
    )
    c.commit()
    return c


def test_0009_copies_rows_as_legacy_and_preserves_counts():
    c = _old_demand_db()
    before = c.execute("SELECT COUNT(*) FROM demand").fetchone()[0]
    assert before == 3
    c.executescript((ROOT / "hosted" / "migrations" / "0009_demand_traffic_class.sql").read_text())
    after = c.execute("SELECT COUNT(*) FROM demand").fetchone()[0]
    assert after == before
    cols = [r[1] for r in c.execute("PRAGMA table_info(demand)").fetchall()]
    assert "traffic_class" in cols
    classes = {r[0] for r in c.execute("SELECT DISTINCT traffic_class FROM demand")}
    assert classes == {"legacy"}
    n_sum = c.execute("SELECT SUM(n) FROM demand").fetchone()[0]
    assert n_sum == 79 + 17 + 5
    c.executescript((ROOT / "hosted" / "migrations" / "0010_demand_shown.sql").read_text())
    assert c.execute("SELECT COUNT(*) FROM demand_shown").fetchone()[0] == 0
    # demand still intact after 0010
    assert c.execute("SELECT COUNT(*) FROM demand").fetchone()[0] == before


def test_0009_aborts_if_already_applied_and_does_not_drop():
    c = _old_demand_db()
    c.executescript((ROOT / "hosted" / "migrations" / "0009_demand_traffic_class.sql").read_text())
    c.execute("UPDATE demand SET traffic_class='external' WHERE cheapest_provider='Hyperstack'")
    c.commit()
    before = list(c.execute("SELECT cheapest_provider, traffic_class, n FROM demand ORDER BY cheapest_provider").fetchall())
    try:
        c.executescript((ROOT / "hosted" / "migrations" / "0009_demand_traffic_class.sql").read_text())
        raise AssertionError("re-apply should abort")
    except sqlite3.IntegrityError:
        pass
    after = list(c.execute("SELECT cheapest_provider, traffic_class, n FROM demand ORDER BY cheapest_provider").fetchall())
    assert after == before
    assert any(r[1] == "external" for r in after)


def test_0009_aborts_on_count_mismatch_without_dropping_demand():
    c = _old_demand_db()
    # Replay the copy, then violate the guard the way a partial copy would.
    sql = (ROOT / "hosted" / "migrations" / "0009_demand_traffic_class.sql").read_text()
    # Run through the INSERT, stop before the guard, add a phantom v2 row, then run the guard+drop.
    head, _, rest = sql.partition("CREATE TABLE _0009_count_guard")
    c.executescript(head)
    assert c.execute("SELECT COUNT(*) FROM demand").fetchone()[0] == 3
    assert c.execute("SELECT COUNT(*) FROM demand_v2").fetchone()[0] == 3
    c.execute(
        "INSERT INTO demand_v2(day, tool, gpu_family, region_group, price_tier, cheapest_provider, traffic_class, n) "
        "VALUES ('2026-11-01','compare_gpu_prices','H100','any','on-demand','Phantom','legacy',1)"
    )
    c.commit()
    try:
        c.executescript("CREATE TABLE _0009_count_guard" + rest)
        raise AssertionError("mismatch should abort before DROP")
    except sqlite3.IntegrityError:
        pass
    # Original demand still present; drop did not run.
    assert c.execute("SELECT COUNT(*) FROM demand").fetchone()[0] == 3
    assert "demand" in {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def test_pulse_check_job_cost_docs_and_qa_star_write_as_house():
    """Frozen clock. is_house residual refs land as house on both demand and demand_shown, not headline."""
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand", "hourly_usd": 2.5}]}
    day = "2026-11-28"
    for ref in ("pulse-check", "job-cost-docs", "qa-gauge"):
        run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, ref, "other", "other", day=day))
    st = run(D.stats(db, day=day, include_shown=True))
    assert st["demand_daily"] == []
    classes = {r["traffic_class"]: r["n"] for r in st["demand_daily_by_class"]}
    assert classes == {"house": 3}
    shown = st["demand_shown"]
    assert len(shown) == 1 and shown[0]["traffic_class"] == "house" and shown[0]["n"] == 3
    assert "Hyperstack" in shown[0]["shown"]


def test_house_dogfood_client_name_is_house_demand():
    assert D.traffic_class("none", "mcp:python-sdk", "other", {"name": "lw-house-dogfood-trial"}) == "house"
    assert D.excluded("none", "mcp:python-sdk", "other", {"name": "lw-house-dogfood-trial"}) is True
    assert D.traffic_class("install", "other", "other", {"name": "lw-house-dogfood-trial"}) == "house"
    assert D.traffic_class("none", "mcp:python-sdk", "other", {"name": "cursor"}) == "external"
    assert D.traffic_class("registry-install", "mcp:python-sdk", "other") == "mcp-registry"
    db = FakeD1()
    out = {"ok": True, "results": [{"advertiser": "Hyperstack", "tier_class": "on-demand", "hourly_usd": 2.5}]}
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "none", "mcp:python-sdk", "other",
                 day="2026-11-10", client_info={"name": "lw-house-dogfood-trial"}))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "house-dogfood", "mcp:python-sdk", "other",
                 day="2026-11-10"))
    run(D.record(db, "compare_gpu_prices", {"gpu": "H100"}, out, "registry-install", "mcp:python-sdk", "other",
                 day="2026-11-10"))
    st = run(D.stats(db, day="2026-11-10"))
    assert st["demand_daily"] == []
    classes = {r["traffic_class"]: r["n"] for r in st["demand_daily_by_class"]}
    assert classes["house"] == 2 and classes["mcp-registry"] == 1
