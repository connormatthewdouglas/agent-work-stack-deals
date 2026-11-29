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
    s = asyncio.run(P.stats(db, day="2026-11-29"))
    assert s["n"] == 2 and s["by_reason"]["wrong_price"] == 1 and s["by_reason"]["wrong_link"] == 1
    blob = json.dumps(s)
    assert "secret note" not in blob and IP not in blob and "secret-ua-marker" not in blob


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
