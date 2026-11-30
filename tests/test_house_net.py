"""HOUSE_IPS + GitHub Actions CIDR classification (IP is tested, never stored)."""
import asyncio
import importlib.util
import ipaddress
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hosted" / "src"))
import house_net as H  # noqa: E402
import callers as C  # noqa: E402
import demand as D  # noqa: E402

from test_callers import FakeD1, rec, IP, UA  # noqa: E402

DOC_V4 = "192.0.2.10"
DOC_V4_OTHER = "198.51.100.20"
DOC_V6 = "2001:db8::aa"
GHA_SAMPLE = "198.51.100.20"


class _Env:
    def __init__(self, raw=""):
        self.HOUSE_IPS = raw


class _Gha:
    def __init__(self, cidr="198.51.100.0/24"):
        self.net = ipaddress.ip_network(cidr)

    def contains(self, ip):
        return ipaddress.ip_address(ip) in self.net


def test_parse_house_ips_accepts_ips_cidrs_and_skips_junk():
    nets = H.parse_house_ips("192.0.2.10, 2001:db8::/32\n# comment\nnot-an-ip, 203.0.113.0/24")
    addrs = {str(n) for n in nets}
    assert "192.0.2.10/32" in addrs
    assert "2001:db8::/32" in addrs
    assert "203.0.113.0/24" in addrs
    assert H.parse_house_ips("") == [] and H.parse_house_ips(None) == []


def test_in_house_ips_matches_secret_list_not_others():
    env = _Env("192.0.2.10, 2001:db8::/32")
    assert H.in_house_ips("192.0.2.10", env)
    assert H.in_house_ips("2001:db8::1", env)
    assert not H.in_house_ips("198.51.100.20", env)
    assert not H.in_house_ips("not-an-ip", env)
    assert not H.in_house_ips("192.0.2.10", _Env(""))  # unset/empty secret


def test_in_house_ips_unwraps_ipv4_mapped():
    env = _Env("192.0.2.10, 2001:db8::/32")
    assert H.in_house_ips("::ffff:192.0.2.10", env)
    assert not H.in_house_ips("::ffff:198.51.100.20", env)
    # native IPv6 is unchanged
    assert H.in_house_ips("2001:db8::1", env)


def test_src_class_order_ua_then_house_ips_then_gha():
    gha = _Gha()
    env = _Env("192.0.2.0/24")
    # UA house/ci wins even if the IP is neither list
    assert H.src_class("203.0.113.1", "house", env, gha) == "house"
    assert H.src_class("203.0.113.1", "ci", env, gha) == "house"
    # HOUSE_IPS before Actions (a box IP must not be tagged github-actions)
    assert H.src_class("192.0.2.10", "other", env, gha) == "house"
    # Actions CIDR
    assert H.src_class("198.51.100.20", "other", _Env(""), gha) == "github-actions"
    # IPv4-mapped IPv6 of an Actions address is still github-actions
    assert H.gha_contains(gha, "::ffff:198.51.100.20")
    assert H.src_class("::ffff:198.51.100.20", "other", _Env(""), gha) == "github-actions"
    assert not H.gha_contains(gha, "::ffff:192.0.2.10")
    # missing gha module (local tests without a build) is not an error
    assert H.src_class("198.51.100.20", "other", _Env(""), None) == "other"
    assert H.src_class("203.0.113.1", "mcp:python-sdk", _Env(""), gha) == "other"


def test_entry_wires_house_net_with_env_before_hash():
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    assert "import house_net" in src
    assert "house_net.src_class(ip, uac, env=env, gha=gha_ranges)" in src
    assert "cls = (uac, _src_class(request, uac, self.env))" in src
    # classify uses cf-connecting-ip only as input; the header value is not written to SQL
    assert "INSERT" not in src[src.index("def _src_class"):src.index("async def _hit")]
    assert src.count("await callers.record(") == 2


def test_github_actions_and_box_ip_are_house_for_callers_and_demand():
    assert C.is_house("none", "github-actions") is True
    assert C.is_house("lobehub", "github-actions") is True
    assert C.is_house("install", "other") is False
    assert D.traffic_class("none", "other", "github-actions") == "house"
    assert D.excluded("none", "other", "github-actions") is True
    # box IP path is src_class=house (set at the edge)
    assert D.traffic_class("none", "mcp:python-sdk", "house") == "house"


def test_record_skips_actions_and_house_before_hashing():
    db = FakeD1()
    rec(db, "2026-11-10", src="github-actions", ip="198.51.100.20")
    rec(db, "2026-11-10", src="house", ip="192.0.2.10")
    rec(db, "2026-11-10", src="other", ip=IP)  # a real outside caller, still hashed
    assert db.c.execute("SELECT COUNT(*) FROM callers").fetchone()[0] == 1
    dump = db.dump()
    assert "198.51.100.20" not in dump and "192.0.2.10" not in dump and IP not in dump
    assert UA.split("/")[0] not in dump or "secret-ua-marker" not in dump


def test_gen_gha_ranges_merges_and_contains(tmp_path):
    spec = importlib.util.spec_from_file_location("gen_gha_ranges", ROOT / "hosted" / "gen_gha_ranges.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    cidrs = ["192.0.2.0/25", "192.0.2.128/25", "2001:db8::/32"]
    ranges = gen.merge_action_cidrs(cidrs)
    assert ranges[4] == [[int(ipaddress.ip_address("192.0.2.0")), int(ipaddress.ip_address("192.0.2.255"))]]
    fixture = tmp_path / "meta.json"
    fixture.write_text(json.dumps({"actions": cidrs}))
    out = tmp_path / "gha_ranges.py"
    assert gen.main(["--from-file", str(fixture), "--output", str(out)]) == 0
    # load generated module
    spec2 = importlib.util.spec_from_file_location("gha_ranges_out", out)
    mod = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mod)
    assert mod.contains("192.0.2.10") and mod.contains("2001:db8::1")
    assert mod.contains("::ffff:192.0.2.10")
    assert not mod.contains("198.51.100.20") and not mod.contains("not-an-ip")
    assert not mod.contains("::ffff:198.51.100.20")
