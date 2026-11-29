"""Classify a request IP as house or GitHub Actions. The IP is only tested, never stored or logged."""
from __future__ import annotations

import ipaddress
import re

HOUSE_IPS_ENV = "HOUSE_IPS"  # Worker secret name; value is never written to D1 or logs
# src_class values that are our own traffic (box IPs, house UA, or GitHub Actions runners)
HOUSE_SRC_CLASSES = ("house", "github-actions")


def parse_house_ips(raw) -> list:
    """Parse HOUSE_IPS: comma, space, or newline separated IPs or CIDRs. Invalid tokens are skipped."""
    nets = []
    for tok in re.split(r"[\s,]+", str(raw or "").strip()):
        if not tok or tok.startswith("#"):
            continue
        tok = tok.split("#", 1)[0].strip()
        if not tok:
            continue
        try:
            if "/" in tok:
                nets.append(ipaddress.ip_network(tok, strict=False))
            else:
                addr = ipaddress.ip_address(tok)
                nets.append(ipaddress.ip_network(addr))
        except ValueError:
            continue
    return nets


def house_ips_from_env(env) -> list:
    raw = getattr(env, HOUSE_IPS_ENV, None) if env is not None else None
    return parse_house_ips(raw)


def as_ip(ip):
    """Parse an address; unwrap IPv4-mapped IPv6 (::ffff:a.b.c.d) to IPv4. Raises ValueError if invalid."""
    addr = ipaddress.ip_address((ip or "").strip())
    mapped = getattr(addr, "ipv4_mapped", None)
    return mapped if mapped is not None else addr


def in_house_ips(ip, env=None, networks=None) -> bool:
    """True when ip is in HOUSE_IPS (or the given networks). Never logs the address."""
    try:
        addr = as_ip(ip)
    except ValueError:
        return False
    for net in (networks if networks is not None else house_ips_from_env(env)):
        try:
            if addr in net:
                return True
        except Exception:
            continue
    return False


def gha_contains(gha, ip) -> bool:
    if gha is None:
        return False
    try:
        return bool(gha.contains(str(as_ip(ip))))
    except Exception:
        return False


def src_class(ip, ua_class, env=None, gha=None) -> str:
    """Request source class. House UA/CI, then HOUSE_IPS, then Actions CIDRs, else other.

    Priority matches entry._src_class. GitHub Actions stay tagged github-actions on hits;
    callers.is_house and demand.traffic_class treat that class as house so they are not
    counted as outside traffic. Works with pre- and post-0009 demand schemas.
    """
    if ua_class in ("house", "ci"):
        return "house"
    if in_house_ips(ip, env):
        return "house"
    if gha_contains(gha, ip):
        return "github-actions"
    return "other"
