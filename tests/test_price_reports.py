"""POST /report-price storage: validation, rate limit, missing-table 503, no IP stored, CORS."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hosted" / "src"))
import price_reports as P  # noqa: E402
import callers as C  # noqa: E402

IP, UA = "203.0.113.77", "Mozilla/5.0 secret-ua-marker"


class _Stmt:
    def __init__(self, c, sql):
        self.c, self.sql, self.args = c, sql, ()

    def bind(self, *a):
        # workerd D1: a Python None arrives as JS undefined and is rejected.
        if any(x is None for x in a):
            raise TypeError("D1 bind() rejects Python None (arrives as JS undefined)")
        self.args = a
        return self

    async def all(self):
        return types.SimpleNamespace(results=[dict(r) for r in self.c.execute(self.sql, self.args).fetchall()])

    async def run(self):
        self.c.execute(self.sql, self.args)
        self.c.commit()


class FakeD1:
    def __init__(self, *, schema=True, migrate=True):
        self.c = sqlite3.connect(":memory:")
        self.c.row_factory = sqlite3.Row
        if schema:
            self.c.executescript((ROOT / "hosted" / "schema.sql").read_text())
        if migrate and not schema:
            # apply additive 0011 on a schema that does not yet have the table
            base = (ROOT / "hosted" / "schema.sql").read_text()
            for line in base.splitlines():
                if line.strip() and "price_reports" not in line:
                    self.c.execute(line)
            self.c.executescript((ROOT / "hosted" / "migrations" / "0011_price_reports.sql").read_text())
        elif migrate and schema:
            # 0011 must be idempotent on top of schema.sql
            self.c.executescript((ROOT / "hosted" / "migrations" / "0011_price_reports.sql").read_text())

    def prepare(self, sql):
        return _Stmt(self.c, sql)

    def dump(self):
        out = []
        for (t,) in self.c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            out += [dict(r) for r in self.c.execute(f"SELECT * FROM {t}").fetchall()]
        return out


def rec(db, fields=None, **kw):
    f = {
        "rate_id": "lambda:H100-SXM:on-demand",
        "provider": "Lambda",
        "gpu": "H100 SXM",
        "tier": "On-Demand Cloud",
        "price_seen": 2.49,
        "observed_at": "2026-11-29T12:00:00Z",
        "reason": "wrong_price",
        "note": "listed price is higher on the vendor page",
    }
    if fields:
        f.update(fields)
    kw.setdefault("ip", IP)
    kw.setdefault("ua", UA)
    kw.setdefault("ua_class", "browser")
    kw.setdefault("src_class", "other")
    kw.setdefault("ref", "")
    kw.setdefault("day", "2026-11-29")
    return asyncio.run(P.record(db, f, **kw))


def test_0011_is_additive_and_idempotent():
    sql = (ROOT / "hosted" / "migrations" / "0011_price_reports.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS price_reports" in sql
    assert "CREATE INDEX IF NOT EXISTS price_reports_day_h" in sql
    assert "CREATE INDEX IF NOT EXISTS price_reports_created_at" in sql
    schema = (ROOT / "hosted" / "schema.sql").read_text()
    assert "price_reports" in schema
    db = FakeD1(schema=False, migrate=True)  # 0011 applied to pre-0011 schema
    names = {r[0] for r in db.c.execute("SELECT name FROM sqlite_master WHERE type IN ('table','index')").fetchall()}
    assert "price_reports" in names and "price_reports_day_h" in names
    db.c.executescript(sql)  # second apply is a no-op
    rec(db)


def test_validate_requires_rate_id_or_series_key_and_closed_reason():
    with pytest.raises(P.ReportError) as e:
        P.validate({"reason": "wrong_price"})
    assert e.value.status == 400 and e.value.code == "invalid_argument"
    with pytest.raises(P.ReportError) as e:
        P.validate({"rate_id": "x", "reason": "nope"})
    assert e.value.code == "invalid_argument" and "reason" in e.value.message
    out = P.validate({"series_key": "lium|H200|spot|141", "reason": "out_of_stock"})
    assert out["series_key"] and out["rate_id"] is None and out["reason"] == "out_of_stock"


def test_note_strips_control_characters_and_rejects_over_500():
    out = P.validate({"rate_id": "x", "reason": "other", "note": "line1\nline2\x00\x07  ok"})
    assert out["note"] == "line1 line2 ok" and "\n" not in out["note"]
    with pytest.raises(P.ReportError) as e:
        P.validate({"rate_id": "x", "reason": "other", "note": "n" * (P.NOTE_MAX + 1)})
    assert e.value.status == 400


def test_email_and_ip_in_body_are_not_stored():
    data = P.parse_body("application/json", json.dumps({
        "rate_id": "x", "reason": "wrong_price", "email": "a@b.c", "contact": "hi", "ip": "1.2.3.4", "note": "ok",
    }))
    assert "email" not in data and "contact" not in data and "ip" not in data
    db = FakeD1()
    rec(db, {"rate_id": "x", "reason": "wrong_price", "note": "ok"}, ip="203.0.113.77")
    blob = json.dumps(db.dump())
    assert "203.0.113.77" not in blob
    assert "secret-ua-marker" not in blob
    assert "a@b.c" not in blob
    cols = [r[1] for r in db.c.execute("PRAGMA table_info(price_reports)").fetchall()]
    assert "ip" not in cols and "email" not in cols and "contact" not in cols and "ua" not in cols
    row = dict(db.c.execute("SELECT * FROM price_reports").fetchone())
    assert row["h"] and row["h"] != "203.0.113.77"
    assert row["src_class"] == "other" and row["traffic_class"] == "external"
    assert "<" not in (row["note"] or "")


def test_house_and_ci_reports_are_stored_with_traffic_class():
    db = FakeD1()
    rec(db, ua_class="house", src_class="house", ref="pulse-check", ip="198.51.100.1")
    rec(db, ua_class="ci", src_class="other", ref="smoke", ip="198.51.100.2")
    classes = {tuple(r) for r in db.c.execute("SELECT src_class, traffic_class FROM price_reports").fetchall()}
    assert ("house", "house") in classes
    assert ("other", "ci") in classes


def test_rate_limit_is_five_per_hash_per_day():
    db = FakeD1()
    ids = [rec(db, {"rate_id": f"r{i}", "reason": "wrong_price"}) for i in range(P.LIMIT)]
    assert len(set(ids)) == P.LIMIT
    with pytest.raises(P.ReportError) as e:
        rec(db, {"rate_id": "r-overflow", "reason": "wrong_price"})
    assert e.value.status == 429 and e.value.code == "rate_limited"
    # a different IP (different hash) is still accepted
    rec(db, {"rate_id": "other-ip", "reason": "wrong_link"}, ip="198.51.100.9")
    # a new UTC day resets the limit
    rec(db, {"rate_id": "next-day", "reason": "wrong_price"}, day="2026-11-30")


def test_missing_table_returns_503():
    db = FakeD1(schema=True, migrate=False)
    db.c.execute("DROP TABLE price_reports")
    db.c.commit()
    with pytest.raises(P.ReportError) as e:
        rec(db)
    assert e.value.status == 503 and e.value.code == "report_store_unavailable"


def test_bind_rejects_python_none():
    db = FakeD1()
    with pytest.raises(TypeError, match="rejects Python None"):
        db.prepare("INSERT INTO price_reports(id, created_at, day, reason, h) VALUES (?, ?, ?, ?, ?)").bind(
            "pr_x", "2026-11-29T00:00:00Z", "2026-11-29", None, "h"
        )


def test_optional_fields_omitted_insert_sql_nulls():
    """A valid sparse body (rate_id + reason + note) must not bind Python None.

    That is the payload shape of the post-deploy verify, and the live 503
    report_store_unavailable after 0011: D1 rejects None and record() used to
    wrap that as a missing store.
    """
    db = FakeD1()
    fields = P.validate({"rate_id": "smoke-verify", "reason": "other", "note": "post-deploy verify"})
    assert fields["series_key"] is None and fields["provider"] is None
    assert fields["gpu"] is None and fields["tier"] is None
    assert fields["price_seen"] is None and fields["observed_at"] is None
    rid = asyncio.run(P.record(db, fields, ip=IP, ua=UA, ua_class="browser", src_class="other", day="2026-11-29"))
    assert rid.startswith("pr_")
    row = dict(db.c.execute("SELECT * FROM price_reports").fetchone())
    assert row["rate_id"] == "smoke-verify" and row["reason"] == "other"
    assert row["note"] == "post-deploy verify"
    for col in ("series_key", "provider", "gpu", "tier", "price_seen", "observed_at"):
        assert row[col] is None, col
    assert row["h"] and len(row["h"]) == 64


def test_cors_allows_the_site_origin():
    assert P.REPORT_CORS["access-control-allow-origin"] == "https://thelanternworks.com"
    assert "POST" in P.REPORT_CORS["access-control-allow-methods"]
    assert "OPTIONS" in P.REPORT_CORS["access-control-allow-methods"]
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    assert 'path.rstrip("/") == "/report-price"' in src
    assert "price_reports.submit" in src
    assert "price_reports.REPORT_CORS" in src


def test_json_and_form_encoded_parse_and_submit():
    db = FakeD1()
    body = json.dumps({"rate_id": "x", "reason": "wrong_price", "price_seen": "2.5"})
    fields = P.validate(P.parse_body("application/json", body))
    assert fields["price_seen"] == 2.5
    fields = P.validate(P.parse_body("application/x-www-form-urlencoded",
                                     "rate_id=y&reason=other&note=hello"))
    assert fields["rate_id"] == "y" and fields["note"] == "hello"
    rid = asyncio.run(P.record(db, fields, ip=IP, ua=UA, ua_class="browser", src_class="other", day="2026-11-29"))
    assert rid.startswith("pr_")


def test_stats_are_counts_by_reason_only():
    db = FakeD1()
    rec(db, {"rate_id": "a", "reason": "wrong_price", "note": "secret note"})
    rec(db, {"rate_id": "b", "reason": "wrong_link"}, ip="198.51.100.2")
    rec(db, {"rate_id": "house", "reason": "other"}, ua_class="house", src_class="house", ref="pulse-check", ip="198.51.100.3")
    s = asyncio.run(P.stats(db, day="2026-11-29"))
    assert s["n"] == 2 and s["by_reason"]["wrong_price"] == 1 and s["by_reason"]["wrong_link"] == 1
    assert s["by_reason"]["other"] == 0  # house is stored but not published
    assert "external" in s["note"]
    blob = json.dumps(s)
    assert "secret note" not in blob and IP not in blob and "secret-ua-marker" not in blob
    assert db.c.execute("SELECT COUNT(*) FROM price_reports").fetchone()[0] == 3


class _Req:
    def __init__(self, method="POST", body="", headers=None):
        self.method = method
        self.headers = headers or {}
        self._body = body

    async def text(self):
        return self._body


class _Env:
    def __init__(self, db):
        self.DB = db


def _submit(db, method="POST", body="", headers=None):
    env = _Env(db)
    req = _Req(method, body, headers or {"content-type": "application/json"})
    return asyncio.run(P.submit(req, env, ua_class="browser", src_class="other"))


def test_submit_cors_and_status_codes():
    db = FakeD1()
    st, body, headers = _submit(db, method="OPTIONS")
    assert st == 204 and headers["access-control-allow-origin"] == "https://thelanternworks.com"
    st, body, headers = _submit(db, body=json.dumps({"rate_id": "x", "reason": "wrong_price"}),
                                headers={"content-type": "application/json", "cf-connecting-ip": IP, "user-agent": UA})
    assert st == 201 and body["ok"] is True and body["id"].startswith("pr_")
    assert headers["access-control-allow-origin"] == "https://thelanternworks.com"
    st, body, headers = _submit(db, body="{}", headers={"content-type": "application/json", "cf-connecting-ip": IP, "user-agent": UA})
    assert st == 400 and body["error"]["code"] == "invalid_argument"
    for i in range(P.LIMIT - 1):
        _submit(db, body=json.dumps({"rate_id": f"r{i}", "reason": "other"}),
                headers={"content-type": "application/json", "cf-connecting-ip": IP, "user-agent": UA})
    st, body, headers = _submit(db, body=json.dumps({"rate_id": "overflow", "reason": "other"}),
                                headers={"content-type": "application/json", "cf-connecting-ip": IP, "user-agent": UA})
    assert st == 429 and body["error"]["code"] == "rate_limited"
    st, body, headers = _submit(FakeD1(), method="GET")
    assert st == 405

def test_note_redacts_email_phone_url_and_ips():
    out = P.validate({"rate_id": "x", "reason": "other", "note": (
        "saw https://example.com/p?x=1 and www.vendor.example/x, "
        "email me at ada@example.com, call +1 555-123-4567, "
        "host 203.0.113.77 and 2001:db8::ff00:42:8329, "
        "checked 2026-11-29T12:00:00Z still wrong"
    )})
    note = out["note"]
    assert "https://example.com" not in note and "www.vendor.example" not in note
    assert "ada@example.com" not in note
    assert "555-123-4567" not in note and "+1" not in note.replace("+00", "")
    assert "203.0.113.77" not in note and "2001:db8" not in note
    assert "ff00:42:8329" not in note  # compressed IPv6 tail must not remain
    assert "[url]" in note and "[email]" in note and "[phone]" in note and "[ip]" in note
    assert "2026-11-29T12:00:00Z" in note  # ISO timestamp is not an IP
    db = FakeD1()
    rec(db, {"rate_id": "x", "reason": "other", "note": "contact ada@example.com at 203.0.113.77"})
    stored = db.c.execute("SELECT note FROM price_reports").fetchone()[0]
    assert "ada@example.com" not in stored and "203.0.113.77" not in stored
    assert "[email]" in stored and "[ip]" in stored


def test_price_seen_bounds_and_negative_dollar_is_400():
    assert P.validate({"rate_id": "x", "reason": "wrong_price", "price_seen": 0.01})["price_seen"] == 0.01
    assert P.validate({"rate_id": "x", "reason": "wrong_price", "price_seen": 1_000_000})["price_seen"] == 1_000_000
    for bad in (0, -1, 1_000_000.01, "-$3", "$-3", "-3"):
        with pytest.raises(P.ReportError) as e:
            P.validate({"rate_id": "x", "reason": "wrong_price", "price_seen": bad})
        assert e.value.status == 400 and e.value.code == "invalid_argument"


def test_observed_at_rejects_more_than_one_day_future():
    from datetime import datetime, timedelta, timezone
    ok = (datetime.now(timezone.utc) + timedelta(hours=23)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    assert P.validate({"rate_id": "x", "reason": "wrong_price", "observed_at": ok})["observed_at"] == ok
    future = (datetime.now(timezone.utc) + timedelta(days=1, minutes=2)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with pytest.raises(P.ReportError) as e:
        P.validate({"rate_id": "x", "reason": "wrong_price", "observed_at": future})
    assert e.value.status == 400 and "future" in e.value.message


def test_body_over_8kb_is_413():
    db = FakeD1()
    huge = "n" * (P.MAX_BODY + 1)
    st, body, _ = _submit(db, body=huge, headers={"content-type": "application/json", "content-length": str(len(huge))})
    assert st == 413 and body["error"]["code"] == "invalid_argument"
    st, body, _ = _submit(db, body=huge, headers={"content-type": "application/json"})
    assert st == 413
    # a thrown body read never becomes a 500
    class Boom:
        method = "POST"
        headers = {"content-type": "application/json"}
        async def text(self):
            raise RuntimeError("boom")
    st, body, _ = asyncio.run(P.submit(Boom(), _Env(db), ua_class="browser", src_class="other"))
    assert st == 400 and body["error"]["code"] == "invalid_argument" and st != 500

def test_note_redacts_ipv6_candidates_exactly():
    """Candidate tokens are validated with ipaddress.ip_address; the whole token (and its tail) go."""
    cases = [
        ("2001:0db8:85a3:0000:0000:8a2e:0370:7334", "host [ip] end"),  # full
        ("2001:db8::ff00:42:8329", "host [ip] end"),  # compressed
        ("::ffff:192.0.2.1", "host [ip] end"),  # leading ::, mapped v4
        ("::1", "host [ip] end"),  # leading ::
        ("2001:db8::", "host [ip] end"),  # trailing ::
        ("fe80::1", "host [ip] end"),
        ("fe80::1%eth0", "host [ip] end"),  # zone id
        ("192.0.2.1", "host [ip] end"),  # IPv4
        ("203.0.113.77", "host [ip] end"),
        # Trailing sentence punctuation is put back, not swallowed or left on the address.
        ("2001:db8::1.", "host [ip]. end"),
        ("::1.", "host [ip]. end"),
        ("fe80::1.", "host [ip]. end"),
        ("2001:db8::ff00:42:8329.", "host [ip]. end"),
        ("::ffff:192.0.2.1.", "host [ip]. end"),
        ("::1,", "host [ip], end"),
        ("::1)", "host [ip]) end"),
        ("(::1)", "host ([ip]) end"),
    ]
    for raw, expected in cases:
        got = P.redact_note(f"host {raw} end")
        # The address itself (no trailing punct) must be gone, including any compressed tail.
        core = raw.strip("()").rstrip(".,:)")
        assert core not in got, (raw, got)
        if "::" in core:
            tail = core.split("::")[-1]
            if tail:
                assert tail not in got, (raw, tail, got)
        last = core.rstrip(":").split(":")[-1].split("%")[0]
        if last and last != core:
            assert last not in got, (raw, last, got)
        assert got == expected, (raw, got, expected)
    for ts in ("12:30:45", "12:00:00", "2026-11-29T12:00:00Z"):
        got = P.redact_note(f"checked {ts} still")
        assert got == f"checked {ts} still"
        assert ts in got


def test_note_redacts_compact_and_international_phones():
    assert P.redact_note("call 5551234567 now") == "call [phone] now"
    assert P.redact_note("call +15551234567 now") == "call [phone] now"
    assert P.redact_note("call +44 20 7946 0958 now") == "call [phone] now"
    assert P.redact_note("call 555-123-4567 now") == "call [phone] now"
    assert P.redact_note("ext 123.4567 end") == "ext 123.4567 end"
    assert P.redact_note("vendor runpod-123-4567 end") == "vendor runpod-123-4567 end"
    assert "123.4567" in P.redact_note("ext 123.4567 end")
    assert "runpod-123-4567" in P.redact_note("vendor runpod-123-4567 end")


def test_note_redacts_obfuscated_emails():
    assert P.redact_note("write name [at] domain [dot] com please") == "write [email] please"
    assert P.redact_note("write name (at) domain (dot) com please") == "write [email] please"
    assert P.redact_note("write name {at} domain {dot} com please") == "write [email] please"
    assert P.redact_note("write name [at] domain dot com please") == "write [email] please"
    assert "name [at] domain [dot] com" not in P.redact_note("write name [at] domain [dot] com please")
    # Spaces around @.
    assert P.redact_note("write ada @ example.com please") == "write [email] please"
    assert "ada @ example.com" not in P.redact_note("write ada @ example.com please")
    # Bare " at " is not an email: vendor names in price reports must stay.
    assert P.redact_note("listed at runpod.io today") == "listed at runpod.io today"
    assert P.redact_note("available at vast.ai today") == "available at vast.ai today"
    assert P.redact_note("price at lambda.cloud today") == "price at lambda.cloud today"
    assert P.redact_note("write name at domain.com please") == "write name at domain.com please"
    assert P.redact_note("priced at 3.50 still") == "priced at 3.50 still"
    assert "runpod.io" in P.redact_note("listed at runpod.io today")
    assert "vast.ai" in P.redact_note("available at vast.ai today")
    assert "lambda.cloud" in P.redact_note("price at lambda.cloud today")
    assert "3.50" in P.redact_note("priced at 3.50 still")


def test_house_price_report_classified_as_house():
    """HOUSE_IPS (src_class=house) and house refs are stored as traffic_class=house, not external."""
    db = FakeD1()
    rec(db, {"rate_id": "r-ips", "reason": "other"}, src_class="house", ref="none", ip="198.51.100.1")
    rec(db, {"rate_id": "r-ref", "reason": "other"}, src_class="other", ref="house-dogfood", ip="198.51.100.2")
    rec(db, {"rate_id": "r-pulse", "reason": "other"}, src_class="other", ref="pulse-check", ip="198.51.100.3")
    rec(db, {"rate_id": "r-trial", "reason": "other"}, src_class="other", ref="none",
        client_info={"name": "lw-house-dogfood-trial"}, ip="198.51.100.4")
    rec(db, {"rate_id": "r-ext", "reason": "other"}, src_class="other", ref="none", ip="198.51.100.5")
    rows = list(db.c.execute("SELECT rate_id, src_class, traffic_class FROM price_reports ORDER BY rate_id").fetchall())
    got = {r[0]: (r[1], r[2]) for r in rows}
    assert got["r-ips"] == ("house", "house")
    assert got["r-ref"] == ("other", "house")
    assert got["r-pulse"] == ("other", "house")
    assert got["r-trial"] == ("other", "house")
    assert got["r-ext"] == ("other", "external")
    s = asyncio.run(P.stats(db, day="2026-11-29"))
    assert s["n"] == 1 and s["by_reason"]["other"] == 1  # only the external row is published


def test_submit_passes_trial_client_name():
    """submit() classifies a report as house when the body carries the Trial client name (not stored)."""
    db = FakeD1()
    body = json.dumps({
        "rate_id": "lambda:H100-SXM:on-demand",
        "reason": "other",
        "clientInfo": {"name": "lw-house-dogfood-trial", "version": "1"},
    })
    st, out, _ = _submit(db, body=body, headers={
        "content-type": "application/json", "cf-connecting-ip": "198.51.100.40", "user-agent": UA,
    })
    assert st == 201 and out["ok"] is True
    row = dict(db.c.execute("SELECT src_class, traffic_class, note FROM price_reports").fetchone())
    assert row["src_class"] == "other" and row["traffic_class"] == "house"
    blob = json.dumps(db.dump())
    assert "lw-house-dogfood-trial" not in blob
    s = asyncio.run(P.stats(db, day="2026-11-29"))
    assert s["n"] == 0
