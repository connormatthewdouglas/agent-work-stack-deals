"""Publish the approved Pax summaries without inventing missing public evidence.

T125: also publish Pax's Receipts proof pack v1 as stable third-party case
pages under /receipts/<id>-<slug>/, with machine-readable evidence JSON.
The 121-record index SHA stays pinned; proof-pack content lives in separate
data files so regenerate does not invent or rewrite findings.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from collections import Counter
from pathlib import Path

SOURCE_SHA256 = "0b2b2a97032d986d7b3a01032f1dc5f8527de5eaf3751f9ac585ad4d55e598f9"
PROOF_PACK_MD = "receipts-proof-pack-v1.md"
PROOF_PACK_JSON = "receipts-proof-pack-v1.json"
# Durable public slugs for the three T125 cases (third-party servers only).
PROOF_CASES = (
    {"id": "002", "slug": "002-mcp-server-time", "title_verdict": "Works"},
    {"id": "056", "slug": "056-server-redis", "title_verdict": "Works With Caveats"},
    {"id": "009", "slug": "009-open-meteo-mcp", "title_verdict": "Broken"},
)
LABELS = {"works": "Worked", "works_with_caveats": "Worked with caveats", "broken": "Failed tested task",
          "deferred": "Deferred — needs credentials", "testing": "Testing"}
FIREWALL = "Money may buy testing or re-testing, never a changed verdict. Paid listings are re-tested under the same criteria; payment never changes a result or its placement."
LIMITS = "These are tester-authored summaries (Pax for #000–#087, Proof for #088–#122) of specific versions and tasks, dated October 29–31, November 20, and December 24, 28, and 31, 2026. They are not security certifications or current compatibility guarantees. Credential-gated tests used decoy credentials: their successful authenticated workflows were not tested. Deferred means untested for the promised task, not broken."
EVIDENCE = (
    "One hundred twenty-one records publish authored summaries only. Write-up and transcript "
    "filenames in the index JSON refer to project records that are not included "
    "with those summaries. Ten third-party case pages under /receipts/ state the "
    "version tested, the date, the task, the recorded findings, and the transcript "
    "and write-up filenames; three of those also have a public proof-pack page "
    "(excerpts + machine-readable evidence). See Case pages and Proof pack v1 below."
)
INDEX_CASES_FILE = "receipts-case-pages.json"
TITLE_VERDICTS = {
    "works": "Works",
    "works_with_caveats": "Works With Caveats",
    "broken": "Broken",
}
REF_PROOF = "receipts-proofpack"
THIRD_PARTY = (
    "Third-party MCP server. Not the Lantern Works house product "
    "(Receipts #000 stays labeled house on the index)."
)


# Public pages: keep findings verbatim, but never publish Frosty/Connor personal names.
# The GitHub owner path is a personal handle; render a Lantern Works attribution instead.
_PERSONAL_REPO = "github.com/connormatthewdouglas/agent-work-stack-deals"
_PUBLIC_REPO = "the Lantern Works GitHub repository"
_PERSONAL_REPO_SHORT = "connormatthewdouglas/agent-work-stack-deals"


def scrub_personal(text: str) -> str:
    text = text.replace(_PERSONAL_REPO, _PUBLIC_REPO)
    text = text.replace(_PERSONAL_REPO_SHORT, "the Lantern Works GitHub repository")
    for name in ("Connor Douglas", "Connor", "Frosty Condor", "Frosty"):
        # Only scrub standalone personal display names; do not touch 'Pax'.
        text = text.replace(name, "Lantern Works")
    return text


def load_index_rows(root: Path) -> dict[str, dict]:
    doc = json.loads((root / "data" / "receipts-index.json").read_text(encoding="utf-8"))
    return {r["id"]: r for r in doc["tests"]}


def load_index_case_specs(root: Path) -> tuple[dict, ...]:
    """Load the seven additional case-page selections. Facts stay in the index."""
    raw = json.loads((root / "data" / INDEX_CASES_FILE).read_text(encoding="utf-8"))
    cases = raw.get("cases") or []
    if len(cases) != 7:
        raise ValueError("Expected seven additional Receipts case pages")
    rows = load_index_rows(root)
    proof_ids = {s["id"] for s in PROOF_CASES}
    slugs: set[str] = set()
    out: list[dict] = []
    for spec in cases:
        rid = spec.get("id")
        slug = spec.get("slug") or ""
        title = spec.get("title_verdict")
        if rid in proof_ids:
            raise ValueError(f"Additional case {rid} duplicates proof pack v1")
        if rid not in rows:
            raise ValueError(f"Additional case {rid} is not in the Receipts index")
        row = rows[rid]
        if row.get("category") == "house":
            raise ValueError(f"Additional case {rid} is the house product")
        if row["verdict"] not in ("broken", "works_with_caveats"):
            raise ValueError(f"Additional case {rid} is not a Broken or Caveats verdict")
        if title != TITLE_VERDICTS[row["verdict"]]:
            raise ValueError(f"Additional case {rid} title_verdict does not match the recorded verdict")
        if not slug or slug in slugs or not slug.startswith(f"{rid}-"):
            raise ValueError(f"Invalid slug for additional case {rid}")
        slugs.add(slug)
        out.append({"id": rid, "slug": slug, "title_verdict": title})
    return tuple(out)


def all_case_specs(root: Path) -> tuple[dict, ...]:
    return tuple(PROOF_CASES) + load_index_case_specs(root)


# P147: derived check versions and newer-check coverage. Output only; source records stay unchanged.
P147_VERSIONS_KEY = "record_check_versions"
P147_COVERAGE_KEY = "newer_check_coverage"
P147_CHECK_VERSION = "check_version"
P147_RECHECKED_N = "records_rechecked_n"
P147_TOTAL = "records_total"
P147_HARNESS_KEY = "harness_key"
P147_SUMMARY_KEY = "summary_check_id"
P147_VERSION_V1 = "v1"
P147_VERSION_P123 = "p123"
P147_VERSION_V2 = "v2"
P147_FIRST_BATCH2_ID = 98
# display key: (harness key, summary check id, label)
P147_CHECKS = {
    "empty_result": ("empty_result_check", "empty_result_scope_count", "Empty-result check"),
    "positive_control": ("positive_control", "positive_control", "Positive-control check"),
    "renamed_argument": ("renamed_required_argument", "renamed_required_argument", "Renamed-argument check"),
}
P147_NOTE = ("Counts record that a check ran, whether it passed or failed. "
             "Records not run under this check are not yet checked that way: unverified, not passing.")
P147_NOT_RUN = {"", "not_run", "not run", "not_run_yet", "skipped", "not_tested", "not_checked",
                "not_applicable", "pending", "unverified", "none", "unknown"}
_P147_RETEST = re.compile(r"^\s*re-?test of\s+#?(\d+)\b", re.IGNORECASE)


def _p147_number(value):
    text = str(value)
    return int(text) if text.isascii() and text.isdigit() else None


def _p147_derived_version(row: dict):
    if "gates" in row:
        return P147_VERSION_V2
    n = _p147_number(row.get("id"))
    if n is None:
        return None
    return P147_VERSION_P123 if n >= P147_FIRST_BATCH2_ID else P147_VERSION_V1


def check_version(row: dict):
    """Derive the version of this row; an explicitly published future value takes precedence."""
    explicit = row.get(P147_CHECK_VERSION)
    if isinstance(explicit, str) and explicit.strip():
        return explicit
    return _p147_derived_version(row)


def record_check_versions(rows: list[dict]) -> list[dict]:
    return [{"id": row["id"], P147_CHECK_VERSION: check_version(row)} for row in rows]


def _p147_ran(value) -> bool:
    """True only for a recorded execution; skipped or absent checks do not count."""
    if value is True:
        return True
    if isinstance(value, list):
        return any(_p147_ran(v) for v in value)
    if isinstance(value, str):
        return value.strip().upper() in {"PASS", "FAIL", "PASSED", "FAILED"}
    if isinstance(value, dict) and value:
        if value.get("run") is False or value.get("executed") is False:
            return False
        for key in ("status", "classification"):
            state = value.get(key)
            if isinstance(state, str) and state.strip().lower() in P147_NOT_RUN:
                return False
        return True
    return False


def _p147_recorded_checks(row: dict) -> set:
    """Read structured published per-check evidence; never infer execution from a check version."""
    aliases = {}
    for display, (harness, summary, _label) in P147_CHECKS.items():
        for alias in (display, harness, summary):
            aliases[alias] = display
    found = set()
    for row_key in ("p123", "checks", "gates"):
        container = row.get(row_key)
        if isinstance(container, list):
            for item in container:
                if isinstance(item, dict):
                    name = item.get("check")
                    if isinstance(name, str) and name in aliases and _p147_ran(item):
                        found.add(aliases[name])
        elif isinstance(container, dict):
            for key, value in container.items():
                if key in aliases and _p147_ran(value):
                    found.add(aliases[key])
    for alias, display in aliases.items():
        if alias in row and _p147_ran(row[alias]):
            found.add(display)
    return found


def _p147_retest_target(row: dict, by_id: dict):
    """The earlier published record explicitly named by a retest row, if any."""
    target = row.get("retest_of")
    if target is None:
        texts = [row.get("headline")]
        caveats = row.get("caveats")
        if isinstance(caveats, list):
            texts.extend(caveats)
        for text in texts:
            if isinstance(text, str):
                m = _P147_RETEST.match(text)
                if m:
                    target = m.group(1)
                    break
    if target is None:
        return None
    target_n = _p147_number(str(target).lstrip("#"))
    own_n = _p147_number(row.get("id"))
    if target_n is None or own_n is None or target_n >= own_n:
        return None
    for rid in by_id:
        if _p147_number(rid) == target_n:
            return rid
    return None


def newer_check_coverage(rows: list[dict]) -> dict:
    """Coverage from published index evidence only. A retest credits the earlier record it names."""
    by_id = {row["id"]: row for row in rows}
    recorded = {row["id"]: _p147_recorded_checks(row) for row in rows}
    missing = [row["id"] for row in rows
               if _p147_derived_version(row) in (P147_VERSION_P123, P147_VERSION_V2) and not recorded[row["id"]]]
    out = {}
    for display, (harness, summary, _label) in P147_CHECKS.items():
        covered: dict = {}
        for row in rows:
            if display in recorded[row["id"]]:
                target = _p147_retest_target(row, by_id)
                rid = row["id"] if target is None else target
                covered.setdefault(rid, []).append(row["id"])
        ordered = [{"id": row["id"], "evidence_ids": covered[row["id"]]}
                   for row in rows if row["id"] in covered]
        note = P147_NOTE
        if missing:
            note += (f" {len(missing)} published record(s) under newer check versions have no per-check results "
                     "published in the index; their own checks are not counted.")
        out[display] = {
            P147_HARNESS_KEY: harness,
            P147_SUMMARY_KEY: summary,
            P147_RECHECKED_N: len(ordered),
            P147_TOTAL: len(rows),
            "covered_records": ordered,
            "without_per_check_evidence_ids": list(missing),
            "note": note,
        }
    return out


def newer_check_coverage_html(doc: dict) -> str:
    e = html.escape
    coverage = doc[P147_COVERAGE_KEY]
    items = []
    for display, entry in coverage.items():
        harness, _summary, label = P147_CHECKS[display]
        n, total = entry[P147_RECHECKED_N], entry[P147_TOTAL]
        items.append(
            '<li data-newer-check="' + e(display) + '"><strong>' + e(label) + ':</strong> '
            + str(n) + ' of ' + str(total) + ' records checked (the other ' + str(total - n)
            + ' are not yet checked that way: unverified, not passing) · harness key <code>'
            + e(harness) + '</code></li>')
    entries = list(coverage.values())
    note = entries[0]["note"] if entries else P147_NOTE
    legend = (
        '<div id="newer-check-coverage"><h3>Newer-check coverage</h3>\n'
        '<p>Coverage is computed from the published Receipts index. A later dated retest counts for the earlier '
        'record it names, without changing that earlier record&#x27;s check version.</p>\n'
        '<ul>' + ''.join(items) + '</ul>\n<p>' + e(note) + ' Per-record <code>' + e(P147_CHECK_VERSION)
        + '</code>: <code>' + P147_VERSION_V1 + '</code> = baseline method; <code>' + P147_VERSION_P123
        + '</code> = Batch 2 onward, with the newer checks (individual checks may not have run; see coverage); '
        '<code>' + P147_VERSION_V2 + '</code> = gated checks. Published as <code>' + e(P147_VERSIONS_KEY)
        + '</code> and <code>' + e(P147_COVERAGE_KEY) + '</code> in <code>/api/v1/receipts.json</code>.</p></div>\n'
    )
    return legend


def build(source: bytes) -> dict:
    doc = json.loads(source)
    rows = doc["tests"]
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)) or any(r["verdict"] not in LABELS for r in rows):
        raise ValueError("Invalid Receipts ids or verdicts")
    house = [r for r in rows if r["category"] == "house"]
    if len(house) != 1 or house[0]["id"] != "000":
        raise ValueError("Receipts must identify the house product")
    transitions, next_transition = recheck_transition_history(rows)
    return {"schema_version": "lantern-works-receipts/1", "schema": doc["schema"],
            "publication": {"author": "Pax", "source_sha256": hashlib.sha256(source).hexdigest(),
                            "evidence_level": "authored_summaries_only", "limitations": LIMITS,
                            "evidence_availability": EVIDENCE, "verdict_policy": FIREWALL,
                            "house_disclosure": "Record 000 is Lantern Works, our own product, tested at version 0.3.8; it is not an independent endorsement of today's release."},
            "counts": dict(sorted(Counter(r["verdict"] for r in rows).items())), "tests": rows,
            "recheck_policy": dict(RECHECK_POLICY), "retest_stats": retest_stats(rows),
            "record_rechecks": record_rechecks(rows),
            "caveat_axis_counts": axis_counts(rows, "works_with_caveats", "caveat_axis", CAVEAT_AXES),
            "failure_mode_counts": axis_counts(rows, "broken", "failure_mode", FAILURE_MODES),
            # P136 (3) / P140 / P143: additive documentation fields; existing keys and tests[] unchanged.
            "omitted_ids": omitted_ids(rows),
            "verdict_crossing_rule": verdict_crossing_rule(),
            "verdict_breakdown": verdict_breakdown(rows),
            "upstream_version_bump_detection": dict(UPSTREAM_VERSION_BUMP_DETECTION),
            P147_VERSIONS_KEY: record_check_versions(rows),
            P147_COVERAGE_KEY: newer_check_coverage(rows),
            "recheck_transitions": transitions,
            "next_recheck_transition_at": next_transition,
            "record_recheck_labels": record_recheck_labels(rows)}


# P136 part (3): numbered IDs inside the published range that have no published record.
# Reasons are the recorded explanations; an unexplained gap is still listed, never hidden.
OMITTED_ID_REASONS = {
    "037": ("deliberate version-only re-check of #006, not a separate server record. The check found npm "
             "latest still 2.0.1, and its outcome is recorded as a dated caveat on #006."),
    "078": "held pending responsible disclosure; not published until that disclosure is resolved.",
}


def omitted_ids(rows: list[dict]) -> dict:
    """Explain gaps in the numbered ID range (for example 000-097) so missing IDs are transparent."""
    present = {str(r["id"]) for r in rows}
    numeric = sorted(int(i) for i in present if str(i).isdigit())
    if not numeric:
        return {"numbered_range": None, "numbered_slots": 0, "published_records": len(rows), "omitted": [],
                "note": "No numbered Receipts IDs are published."}
    width = max(3, max(len(str(r["id"])) for r in rows if str(r["id"]).isdigit()))
    lo, hi = numeric[0], numeric[-1]
    slots = hi - lo + 1
    omitted = []
    for n in range(lo, hi + 1):
        rid = f"{n:0{width}d}"
        if rid not in present:
            omitted.append({"id": rid, "reason": OMITTED_ID_REASONS.get(
                rid, "not published; no recorded explanation is available for this ID.")})
    rng = f"{lo:0{width}d}\u2013{hi:0{width}d}"
    note = (f"Receipts IDs are numbered {rng} ({slots} numbered slots). {len(omitted)} "
            f"ID{'s' if len(omitted) != 1 else ''} in that range "
            f"{'have' if len(omitted) != 1 else 'has'} no published record, so {len(rows)} records are published. "
            "Each omitted ID is listed with its reason; none is a lost or deleted result.")
    return {"numbered_range": rng, "numbered_slots": slots, "published_records": len(rows),
            "omitted": omitted, "note": note}


def omitted_ids_html(doc: dict) -> str:
    e = html.escape
    om = doc["omitted_ids"]
    items = "".join(f'<li data-omitted-id="{e(o["id"])}"><strong>#{e(o["id"])}</strong>: {e(o["reason"])}</li>'
                    for o in om["omitted"])
    return (
        '<section id="omitted-ids" aria-label="Omitted Receipts IDs">'
        '<h2>Omitted IDs</h2>\n'
        f'<p>{e(om["note"])}</p>\n'
        f'<ul>{items}</ul>\n'
        '<p>The same list is published as <code>omitted_ids</code> in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P140: frozen verdict crossing rule. Copy confirmed by Proof; matches the Receipts METHOD.md.
VERDICT_CROSSING_RULE = {
    "broken": ("Broken means the canonical task did not produce output matching independent ground truth, "
                "after a reproduction. That covers four cases: (1) the server never starts or never answers "
                "initialize; (2) the task fails with an honest error; (3) the task fails but is reported as "
                "success (silent failure); or (4) the task returns wrong data."),
    "works_with_caveats": ("Works with caveats means the canonical output matched ground truth, but we found "
                            "something the listing doesn't tell you (for example: success-shaped or opaque errors "
                            "on secondary paths, a required environment workaround, a renamed tool, telemetry or "
                            "credential exposure, or non-JSON stdout noise)."),
    "deferred": "Deferred means ground truth could not be independently verified.",
    "error_handling": ("Error-handling quality alone never moves a verdict across the line unless it hides a "
                       "failure of the canonical task."),
}


def verdict_crossing_rule() -> dict:
    return dict(VERDICT_CROSSING_RULE)


def verdict_crossing_rule_html() -> str:
    e = html.escape
    r = VERDICT_CROSSING_RULE
    return (
        '<section id="verdict-crossing-rule" aria-label="Verdict crossing rule">'
        '<h2>Verdict crossing rule</h2>\n'
        '<p>Where a record sits between "worked with caveats", "failed tested task" (<code>broken</code>) and '
        '"deferred" is decided by this rule:</p>\n'
        '<ul>'
        f'<li data-crossing="broken">{e(r["broken"])}</li>'
        f'<li data-crossing="works_with_caveats">{e(r["works_with_caveats"])}</li>'
        f'<li data-crossing="deferred">{e(r["deferred"])}</li>'
        '</ul>\n'
        f'<p>{e(r["error_handling"])}</p>\n'
        '<p>The same rule is published as <code>verdict_crossing_rule</code> in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P140: deferred records get their own summary row, with both denominators shown.
# The published label for deferred is "Deferred \u2014 needs credentials", but a deferred record whose own
# headline does not say it needs a key or OAuth (for example #065, an endpoint stall) is counted separately.
def _is_credential_deferred(row: dict) -> bool:
    head = str(row.get("headline") or "").lower()
    return head.startswith("deferred") and ("needs key" in head or "needs oauth" in head or "needs credential" in head
                                            or "needs a key" in head or "needs an api key" in head)


def verdict_breakdown(rows: list[dict]) -> dict:
    counts = Counter(r["verdict"] for r in rows)
    total = len(rows)
    deferred = [r for r in rows if r["verdict"] == "deferred"]
    cred = [r["id"] for r in deferred if _is_credential_deferred(r)]
    other = [r["id"] for r in deferred if not _is_credential_deferred(r)]
    non_deferred = total - len(deferred)
    worked = counts.get("works", 0)
    caveats = counts.get("works_with_caveats", 0)

    def pct(n: int, d: int):
        return round(100.0 * n / d, 1) if d else None

    return {
        "published_records": total,
        "counts": {v: counts.get(v, 0) for v in ("works", "works_with_caveats", "broken", "deferred")},
        "deferred": {
            "total": len(deferred),
            "credential_deferred": len(cred),
            "credential_deferred_ids": cred,
            "other_deferred": len(other),
            "other_deferred_ids": other,
            "other_deferred_note": ("Deferred records whose own headline does not say they need a key or OAuth "
                                     "(for example an endpoint that never answered from the test sandbox)."),
        },
        "non_deferred_records": non_deferred,
        "worked_share_of_published_pct": pct(worked, total),
        "worked_share_of_non_deferred_pct": pct(worked, non_deferred),
        "worked_or_caveats_share_of_published_pct": pct(worked + caveats, total),
        "worked_or_caveats_share_of_non_deferred_pct": pct(worked + caveats, non_deferred),
        "reading_note": ("Deferred records are untested for the promised task, not broken, and they are not a random "
                          "gap. A share computed without them describes only the records that could be tested; it is "
                          "not a production-readiness rate for all published records."),
    }


def verdict_summary_table_html(doc: dict) -> str:
    e = html.escape
    b = doc["verdict_breakdown"]
    c = b["counts"]
    d = b["deferred"]
    total = b["published_records"]
    nd = b["non_deferred_records"]

    def share(n: int, den: int) -> str:
        return f"{n} of {den}" + (f" ({100.0 * n / den:.1f}%)" if den else "")

    def row(label: str, key: str, n: int, deferred_row: bool = False) -> str:
        excl = "\u2014 (excluded)" if deferred_row else share(n, nd)
        return (f'<tr data-verdict="{key}"><th scope="row">{e(label)}</th><td>{n}</td>'
                f'<td>{e(share(n, total))}</td><td>{e(excl)}</td></tr>')

    other_note = ""
    if d["other_deferred"]:
        ids = ", ".join(f"#{i}" for i in d["other_deferred_ids"])
        other_note = (f' Of these, {d["credential_deferred"]} say in their own headline that they need a key or OAuth; '
                      f'{d["other_deferred"]} ({e(ids)}) '
                      f'{"is" if d["other_deferred"] == 1 else "are"} deferred for another reason '
                      f'(the endpoint never answered from the test sandbox).')
    return (
        '<section id="verdict-summary" aria-label="Verdict summary">'
        '<h2>Verdict summary</h2>\n'
        '<table class="receipt-summary">'
        '<thead><tr><th scope="col">Verdict</th><th scope="col">Records</th>'
        f'<th scope="col">Share of all {total} published records</th>'
        f'<th scope="col">Share of the {nd} non-deferred records</th></tr></thead>\n'
        '<tbody>'
        + row(LABELS["works"], "works", c["works"])
        + row(LABELS["works_with_caveats"], "works_with_caveats", c["works_with_caveats"])
        + row(LABELS["broken"], "broken", c["broken"])
        + row(LABELS["deferred"], "deferred", c["deferred"], deferred_row=True)
        + (f'<tr data-verdict="deferred-credential"><td>of which credential-deferred (needs a key or OAuth)</td>'
           f'<td>{d["credential_deferred"]}</td><td>{e(share(d["credential_deferred"], total))}</td><td>\u2014 (excluded)</td></tr>'
           if d["other_deferred"] else "")
        + (f'<tr data-verdict="deferred-other"><td>of which deferred for another reason</td>'
           f'<td>{d["other_deferred"]}</td><td>{e(share(d["other_deferred"], total))}</td><td>\u2014 (excluded)</td></tr>'
           if d["other_deferred"] else "")
        + f'<tr data-verdict="total"><th scope="row">All published records</th><td>{total}</td><td>{total} of {total}</td>'
          f'<td>{nd} of {nd}</td></tr>'
        '</tbody></table>\n'
        f'<p>The deferred row lists all {d["total"]} deferred records.{other_note} Deferred means untested for the '
        'promised task, not broken. The last column leaves deferred records out of the denominator '
        f'({nd} = {total} \u2212 {d["total"]}); the column before it keeps all {total} published records. '
        f'{e(b["reading_note"].split(". ", 1)[1][0].upper() + b["reading_note"].split(". ", 1)[1][1:])}</p>\n'
        '<p>The same breakdown is published as <code>verdict_breakdown</code> in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P143: who detects an upstream version bump, and how. Periodic checks, not real-time webhooks.
UPSTREAM_VERSION_BUMP_DETECTION = {
    "detected_by": "Proof, Lantern Works' receipts tester",
    "how": ("Periodic release checks against upstream package registries (PyPI, npm) and GitHub releases, "
             "comparing the published upstream version with the version recorded on each receipt. These are "
             "periodic checks, not real-time webhooks or automated CI triggers."),
    "reports": ("Users and maintainers can also report an upstream version change or a result that no longer "
                 "matches by email to lanternworks@agentmail.to."),
    "on_detection": ("A detected upstream version change makes that record due for recheck before its "
                      "recheck_due_at date; the re-test is added as a new dated row and never overwrites the "
                      "earlier verdict."),
    "applies_to_trigger": "90_days_or_upstream_version_bump",
}


def upstream_detection_html() -> str:
    e = html.escape
    u = UPSTREAM_VERSION_BUMP_DETECTION
    return (
        '<p id="upstream-version-bump-detection"><strong>Who detects upstream version bumps:</strong> '
        f'{e(u["detected_by"])}, through {e(u["how"][0].lower() + u["how"][1:])} '
        f'{e(u["reports"])} {e(u["on_detection"])}</p>\n'
    )


# P121: Receipts recheck & correction policy (approved 2026-12-25).
RECHECK_WINDOW_DAYS = 90
RECHECK_POLICY = {
    "mode": "append_only_dated_rows",
    "window_days": RECHECK_WINDOW_DAYS,
    "trigger": "90_days_or_upstream_version_bump",
    "overwrites_prior_verdicts": False,
}


def _server_key(row: dict) -> str:
    """Identity used to group dated test rows of the same server."""
    for field in ("package", "server", "slug"):
        value = row.get(field)
        if value:
            return f"{field}:{str(value).strip().lower()}"
    return f"id:{row.get('id')}"


def retest_stats(rows: list[dict]) -> dict:
    """Count re-tests and verdict flips across append-only dated rows.

    Rows are grouped by server (package, else server name, else slug). Within a
    group, rows are ordered by tested_at (then id). Every row after a server's
    first dated row is a re-test row; a flip is a re-test row whose verdict
    differs from the immediately preceding dated row for that server.
    """
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(_server_key(row), []).append(row)
    retested_servers = 0
    retest_rows = 0
    flips = 0
    for group in groups.values():
        ordered = sorted(group, key=lambda r: (str(r.get("tested_at") or ""), str(r.get("id") or "")))
        if len(ordered) < 2:
            continue
        retested_servers += 1
        for prev, cur in zip(ordered, ordered[1:]):
            retest_rows += 1
            if cur.get("verdict") != prev.get("verdict"):
                flips += 1
    records = len(rows)
    servers = len(groups)
    if retest_rows == 0:
        summary = f"0 re-tests recorded yet across {records} single-run records"
    else:
        summary = (f"{flips} verdict flip{'s' if flips != 1 else ''} across "
                   f"{retest_rows} re-test{'s' if retest_rows != 1 else ''} "
                   f"({retested_servers} re-tested server{'s' if retested_servers != 1 else ''})")
    return {
        "records": records,
        "servers": servers,
        "retested_servers": retested_servers,
        "retest_rows": retest_rows,
        "verdict_flips": flips,
        "summary": summary,
    }


# P146: per-record recheck state (follow-up to the P121 recheck_policy).
# recheck_due_at = tested_at + 90 days. Relative to the build reference date (the UTC date of
# LW_AVAIL_NOW, else of the feed's feed_updated_at; never the wall clock on its own):
#   overdue  - the reference date is on or after recheck_due_at
#   ageing   - recheck_due_at is 1 to 14 days after the reference date
#   current  - recheck_due_at is more than 14 days after the reference date
# The state uses the 90-day window only; an upstream version change can make a recheck due sooner.
RECHECK_AGEING_DAYS = 14
RECHECK_STATES = ("current", "ageing", "overdue")


def recheck_reference_date():
    """Build reference date (UTC) for recheck states: LW_AVAIL_NOW, else feed_updated_at."""
    import os
    from datetime import datetime, timezone
    raw = (os.environ.get("LW_AVAIL_NOW") or "").strip()
    if not raw:
        feed = Path(__file__).resolve().parents[1] / "api" / "v1" / "gpu-prices.json"
        raw = str(json.loads(feed.read_text(encoding="utf-8")).get("feed_updated_at") or "").strip()
    if not raw:
        raise ValueError("Receipts recheck state needs LW_AVAIL_NOW or feed_updated_at")
    if len(raw) == 10:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.date()


def recheck_due_at(tested_at: str) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(str(tested_at)[:10]) + timedelta(days=RECHECK_WINDOW_DAYS)).isoformat()


def recheck_state(tested_at: str, reference) -> str:
    from datetime import date
    due = date.fromisoformat(recheck_due_at(tested_at))
    days_left = (due - reference).days
    if days_left <= 0:
        return "overdue"
    if days_left <= RECHECK_AGEING_DAYS:
        return "ageing"
    return "current"


def record_rechecks(rows: list[dict], reference=None) -> list[dict]:
    """One entry per record, in index order: id, tested_at, recheck_due_at, recheck_state."""
    ref = reference if reference is not None else recheck_reference_date()
    out = []
    for row in rows:
        tested = str(row.get("tested_at") or "")[:10]
        out.append({"id": row["id"], "tested_at": tested,
                    "recheck_due_at": recheck_due_at(tested),
                    "recheck_state": recheck_state(tested, ref)})
    return out


# P152: derived recheck-state history. Source records and record_rechecks stay unchanged.
_P152_RECHECK = re.compile(r"^\s*re-?(?:test|check) of\s+#?(\d+)\b", re.IGNORECASE)


def _p152_retest_target(row: dict, by_number: dict):
    """Resolve an explicit pointer to an earlier published record; never infer one from a server name."""
    target = None
    for key in ("retest_of", "recheck_of"):
        if row.get(key) is not None:
            target = row[key]
            break
    if target is None:
        texts = [row.get("headline")]
        caveats = row.get("caveats")
        if isinstance(caveats, list):
            texts.extend(caveats)
        for text in texts:
            if isinstance(text, str):
                m = _P152_RECHECK.match(text)
                if m:
                    target = m.group(1)
                    break
    if isinstance(target, bool) or not isinstance(target, (str, int)):
        return None
    target_n = _p147_number(str(target).strip().lstrip("#"))
    own_n = _p147_number(row.get("id"))
    if target_n is None or own_n is None or target_n >= own_n:
        return None
    return by_number.get(target_n)


def recheck_transition_history(rows: list[dict], reference=None) -> tuple[list[dict], str | None]:
    """Transitions through the reference date, and the next scheduled time-driven transition date."""
    from datetime import date, timedelta
    ref = reference if reference is not None else recheck_reference_date()
    dates = [date.fromisoformat(str(row.get("tested_at") or "")[:10]) for row in rows]
    by_number: dict = {}
    for i, row in enumerate(rows):
        n = _p147_number(row.get("id"))
        if n is not None:
            by_number.setdefault(n, i)

    parent: dict[int, int] = {}
    for i, row in enumerate(rows):
        target = _p152_retest_target(row, by_number)
        if target is not None and dates[i] >= dates[target]:
            parent[i] = target

    resets: dict[int, list[int]] = {}
    for i in range(len(rows)):
        if dates[i] > ref:
            continue
        seen = {i}
        cur = i
        while cur in parent:
            target = parent[cur]
            if target in seen or dates[i] < dates[target]:
                break
            seen.add(target)
            resets.setdefault(target, []).append(i)
            cur = target

    events = []
    upcoming = []

    def id_order(i):
        n = _p147_number(rows[i].get("id"))
        return (n is None, n if n is not None else 0, str(rows[i].get("id")), i)

    for i, row in enumerate(rows):
        clock = dates[i]
        state = "current"

        def emit(day, new_state, cause, retest=None):
            nonlocal state
            if new_state != state:
                events.append((day, i, len(events), {
                    "id": row["id"], "from_state": state, "to_state": new_state,
                    "transition_date": day.isoformat(), "cause": cause,
                    "retest_id": None if retest is None else rows[retest]["id"],
                }))
                state = new_state

        def boundaries():
            due = date.fromisoformat(recheck_due_at(clock.isoformat()))
            return ((due - timedelta(days=RECHECK_AGEING_DAYS), "ageing"), (due, "overdue"))

        def advance(until):
            for day, new_state in boundaries():
                if day <= until and RECHECK_STATES.index(new_state) > RECHECK_STATES.index(state):
                    emit(day, new_state, "time")

        for j in sorted(resets.get(i, []), key=lambda j: (dates[j], id_order(j))):
            day = dates[j]
            if day < clock:
                continue
            # A date-based boundary starts at the beginning of its day, before a same-day check.
            advance(day)
            clock = day
            emit(day, "current", "check", j)
        advance(ref)
        for day, new_state in boundaries():
            if day > ref and RECHECK_STATES.index(new_state) > RECHECK_STATES.index(state):
                upcoming.append(day)

    events.sort(key=lambda event: (event[0], event[1], event[2]))
    return [event[3] for event in events], (min(upcoming).isoformat() if upcoming else None)


def recheck_transitions_html(doc: dict) -> str:
    e = html.escape
    transitions = doc.get("recheck_transitions") or []
    nxt = doc.get("next_recheck_transition_at")
    if transitions:
        items = []
        for t in transitions:
            rid = e(str(t["id"]))
            day = e(str(t["transition_date"]))
            if t["cause"] == "check":
                check = e(str(t.get("retest_id")))
                cause = f'Retest or recheck (<code>check</code>), <a href="#test-{check}">#{check}</a>'
            else:
                cause = "Time passing (<code>time</code>)"
            items.append(
                f'<tr data-transition-id="{rid}"><td><time datetime="{day}">{day}</time></td>'
                f'<td><a href="#test-{rid}">#{rid}</a></td>'
                f'<td>{e(str(t["from_state"]))}</td><td>{e(str(t["to_state"]))}</td>'
                f'<td>{cause}</td></tr>'
            )
        listing = (
            '<div style="overflow-x:auto"><table class="receipt-summary"><thead><tr>'
            '<th scope="col">Date</th><th scope="col">Record</th><th scope="col">From</th>'
            '<th scope="col">To</th><th scope="col">Cause</th></tr></thead><tbody>'
            + "".join(items) + '</tbody></table></div>\n'
        )
    else:
        listing = '<p id="recheck-transitions-empty">No recheck-state transitions have occurred as of the build date.</p>\n'
    if nxt:
        safe = e(str(nxt))
        schedule = (f'<p id="next-recheck-transition">Next scheduled time-driven transition: '
                    f'<time datetime="{safe}">{safe}</time> (UTC), based on the published records.</p>\n')
    else:
        schedule = '<p id="next-recheck-transition">No further time-driven transition is scheduled for the published records.</p>\n'
    return (
        '<section id="recheck-transitions" aria-label="Recheck-state history">'
        '<h2>Recheck-state history</h2>\n'
        '<p>This history is derived from the published Receipts index. In this history, a record becomes <code>ageing</code> '
        f'{RECHECK_AGEING_DAYS} days before the history window ends and <code>overdue</code> on the day it ends. '
        'For this history and its next scheduled transition only, a published retest or recheck that explicitly names an earlier record restarts the '
        f'{RECHECK_WINDOW_DAYS}-day window for the named earlier record and any records that it links back to. '
        'Only changes of state are listed: if the record was ageing or overdue, the restart is listed with cause <code>check</code>; '
        'a retest made while the record is still within its history window restarts that window without adding a transition. '
        'The <code>recheck_due_at</code> date and state shown on each card below, and published in <code>record_rechecks</code>, '
        'do not restart: they always use that row\'s own <code>tested_at</code>, even after a later retest. '
        'Each retest row carries its own fresh window from its own <code>tested_at</code>. '
        'The next scheduled transition counts only the earliest future time-driven change in this history; '
        'an original card can become ageing or overdue on its own due date without a matching entry here.</p>\n'
        f'{listing}{schedule}'
        '<p>The same history is published as <code>recheck_transitions</code>, with the next date as '
        '<code>next_recheck_transition_at</code>, in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P158: visible labels distinguish never-rerun records from records with an explicit retest.
_P158_HEADLINE = re.compile(r"^\s*(?:Retest|Recheck) of #?(\d+)\b")


def _p158_retest_target(row: dict, by_number: dict):
    """retest_of, then recheck_of, then a Retest of/Recheck of headline; no inference from server names."""
    target = None
    for key in ("retest_of", "recheck_of"):
        if row.get(key) is not None:
            target = row[key]
            break
    if target is None:
        headline = row.get("headline")
        m = _P158_HEADLINE.match(headline) if isinstance(headline, str) else None
        if m:
            target = m.group(1)
    if isinstance(target, bool) or not isinstance(target, (str, int)):
        return None
    target_n = _p147_number(str(target).strip().lstrip("#"))
    own_n = _p147_number(row.get("id"))
    if target_n is None or own_n is None or target_n >= own_n:
        return None
    return by_number.get(target_n)


def record_recheck_labels(rows: list[dict], reference=None, rechecks: list[dict] | None = None) -> list[dict]:
    """Derive one display label per published record without changing records or recheck states."""
    entries = rechecks if rechecks is not None else record_rechecks(rows, reference)
    by_number: dict = {}
    for i, row in enumerate(rows):
        n = _p147_number(row.get("id"))
        if n is not None:
            by_number.setdefault(n, i)
    latest: dict[int, int] = {}

    def order(i):
        return (str(rows[i].get("tested_at") or "")[:10], _p147_number(rows[i].get("id")) or 0, i)

    for i, row in enumerate(rows):
        target = _p158_retest_target(row, by_number)
        if target is None:
            continue
        if str(row.get("tested_at") or "")[:10] < str(rows[target].get("tested_at") or "")[:10]:
            continue
        if target not in latest or order(i) > order(latest[target]):
            latest[target] = i

    out = []
    for i, entry in enumerate(entries):
        if i in latest:
            retest = rows[latest[i]]
            day = str(retest.get("tested_at") or "")[:10]
            label = f'rechecked {day} (via #{retest["id"]})'
            via = retest["id"]
        else:
            day = None
            via = None
            label = f'untested since {entry["tested_at"]}'
        label += f' · recheck due {entry["recheck_due_at"]}'
        if entry["recheck_state"] in ("ageing", "overdue"):
            label += f' · {entry["recheck_state"]}'
        out.append({"id": entry["id"], "recheck_label": label,
                    "rerun": i in latest, "rechecked_at": day, "recheck_via": via})
    return out


def recheck_label_summary(labels: list[dict], rechecks: list[dict]) -> str:
    rerun = sum(1 for label in labels if label["rerun"])
    c = recheck_state_counts(rechecks)
    return (f'{len(labels) - rerun} untested since first run ({rerun} re-run) · '
            f'{c["ageing"]} ageing · {c["overdue"]} overdue')


def recheck_state_counts(entries: list[dict]) -> dict:
    return {state: sum(1 for e in entries if e["recheck_state"] == state) for state in RECHECK_STATES}


def recheck_state_rule_text() -> str:
    return (f"Recheck state is computed from the 90-day window against the build date (the UTC date of the feed's "
            f"feed_updated_at): overdue when that date is on or after recheck_due_at; ageing when recheck_due_at is "
            f"1 to {RECHECK_AGEING_DAYS} days away; current when it is more than {RECHECK_AGEING_DAYS} days away. "
            f"An upstream version change can make a recheck due before recheck_due_at.")


def recheck_policy_html(stats: dict, rechecks: list[dict] | None = None, reference=None, coverage_html: str = "", labels: list[dict] | None = None) -> str:
    e = html.escape
    state_html = ""
    if rechecks is not None:
        if labels is None:
            raise ValueError("Receipts recheck labels are required")
        ref = reference if reference is not None else recheck_reference_date()
        state_html = (
            f'<p id="recheck-states"><strong>Recheck status as of {e(ref.isoformat())}:</strong> '
            f'{e(recheck_label_summary(labels, rechecks))} '
            f'(of {len(rechecks)} records). '
            f'Recheck timing is computed from the 90-day window against the build date (the UTC date of the feed\'s '
            f'feed_updated_at): overdue when that date is on or after recheck_due_at; ageing when recheck_due_at is '
            f'1 to {RECHECK_AGEING_DAYS} days away. An upstream version change can make a recheck due before recheck_due_at. '
            'A record is untested since its own test date until a later published record explicitly retests or rechecks it; '
            'being within the recheck window does not mean the record was re-run. '
            'Each record below shows its <code>recheck_due_at</code>, based on that row\'s own <code>tested_at</code>, '
            'and its label; the timing values are in <code>record_rechecks</code> and the labels are in '
            '<code>record_recheck_labels</code> in <code>/api/v1/receipts.json</code>.</p>\n'
        )
    return (
        '<section id="recheck-policy" class="receipt-policy" aria-label="Recheck and correction policy">'
        '<h2>Recheck &amp; correction policy</h2>\n'
        f'<p id="retest-count"><strong>Re-test count (<code>retest_stats</code>):</strong> {e(stats["summary"])}. '
        'The recheck policy describes how re-tests are handled; it is not itself a record of re-tests.</p>\n'
        '<ul>'
        '<li><strong>Append-only dated rows:</strong> when a server is re-tested, or a published result is corrected, '
        'the index adds a new dated row. Earlier dated verdicts stay published and are never overwritten.</li>'
        f'<li><strong>Recheck window:</strong> a record is due for recheck {RECHECK_WINDOW_DAYS} days after its '
        '<code>tested_at</code> date, or when the upstream version changes, whichever comes first. '
        'Every card keeps its own <code>recheck_due_at</code> and recheck state, calculated from that row\'s '
        '<code>tested_at</code>, even if a later retest names it. A retest row starts a fresh '
        f'{RECHECK_WINDOW_DAYS}-day window from its own <code>tested_at</code>. '
        'A linked retest restarts the window of earlier linked records only in '
        '<a href="#recheck-transitions">Recheck-state history</a> and its next scheduled transition.</li>'
        f'<li><strong>Verdict flips on re-test:</strong> {e(stats["summary"])}. '
        'This readout is computed from the Receipts index and updates automatically as append-only re-tests are added.</li>'
        '</ul>\n'
        f'{state_html}'
        f'{coverage_html}'
        f'{upstream_detection_html()}'
        '<p>The same policy and readout are published as <code>recheck_policy</code> and <code>retest_stats</code> in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P120 / P122: additive classification of caveats and failures (approved 2026-12-25).
CAVEAT_AXES = ("functional_quirk", "both", "egress_or_residue", "unverified")
CAVEAT_AXIS_LABELS = {
    "functional_quirk": "functional quirk",
    "both": "both (functional + egress/residue)",
    "egress_or_residue": "egress/residue only",
    "unverified": "unverified",
}
FAILURE_MODES = ("never_started", "silent_failure", "honest_error", "wrong_output", "unverified")
FAILURE_MODE_LABELS = {
    "never_started": "never started",
    "silent_failure": "silent failure",
    "honest_error": "honest error",
    "wrong_output": "wrong output",
    "unverified": "unverified",
}


def axis_counts(rows: list[dict], verdict: str, field: str, keys: tuple[str, ...]) -> dict[str, int]:
    """Count a classification field across records with one verdict.

    Every known key is present (zero when unused). A record with the verdict but
    no recorded classification counts as "unverified" rather than being dropped.
    """
    counts = {k: 0 for k in keys}
    for row in rows:
        if row.get("verdict") != verdict:
            continue
        value = row.get(field) or "unverified"
        if value not in counts:
            raise ValueError(f"Unknown {field} {value!r} on Receipts #{row.get('id')}")
        counts[value] += 1
    return counts


def _mode_list(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def classification_badge_html(row: dict) -> str:
    """Subtle per-row tag: caveat axis on works_with_caveats rows, failure mode on broken rows."""
    e = html.escape
    if row.get("verdict") == "works_with_caveats":
        axis = row.get("caveat_axis") or "unverified"
        label = CAVEAT_AXIS_LABELS.get(axis, axis)
        notes = []
        if row.get("egress_note"):
            notes.append(f'<li><strong>Egress note:</strong> {e(scrub_personal(str(row["egress_note"])))}</li>')
        if row.get("residue_note"):
            notes.append(f'<li><strong>Residue note:</strong> {e(scrub_personal(str(row["residue_note"])))}</li>')
        notes_html = f'<ul class="receipt-class-notes">{"".join(notes)}</ul>' if notes else ""
        return (f'<p class="receipt-class"><span class="receipt-badge" data-caveat-axis="{e(axis)}">'
                f'Caveat type: {e(label)}</span></p>{notes_html}\n')
    if row.get("verdict") == "broken":
        mode = row.get("failure_mode") or "unverified"
        label = FAILURE_MODE_LABELS.get(mode, mode)
        secondary = _mode_list(row.get("secondary_failure_modes"))
        extra = ""
        if secondary:
            extra = " · also: " + ", ".join(FAILURE_MODE_LABELS.get(m, m) for m in secondary)
        return (f'<p class="receipt-class"><span class="receipt-badge" data-failure-mode="{e(mode)}">'
                f'Failure mode: {e(label)}{e(extra)}</span></p>\n')
    return ""


def classification_breakdown_html(doc: dict) -> str:
    e = html.escape
    caveat = doc["caveat_axis_counts"]
    failure = doc["failure_mode_counts"]
    n_caveat = sum(caveat.values())
    n_failure = sum(failure.values())
    caveat_items = "".join(
        f'<li data-caveat-axis="{k}"><strong>{caveat[k]}</strong> {e(CAVEAT_AXIS_LABELS[k])}</li>' for k in CAVEAT_AXES
    )
    failure_items = "".join(
        f'<li data-failure-mode="{k}"><strong>{failure[k]}</strong> {e(FAILURE_MODE_LABELS[k])}</li>' for k in FAILURE_MODES
    )
    return (
        '<section id="classification-breakdown" aria-label="Caveat and failure breakdown">'
        '<h2>Caveat and failure breakdown</h2>\n'
        f'<h3 id="caveat-axis-breakdown">Worked with caveats: caveat type ({n_caveat} records)</h3>\n'
        '<p>Each "worked with caveats" record is classified by what the caveat is about: a functional quirk, '
        'egress or residue (data leaving the machine, or files left behind), both, or unverified.</p>\n'
        f'<ul class="receipt-breakdown">{caveat_items}</ul>\n'
        f'<h3 id="failure-mode-breakdown">Failed tested task: failure mode ({n_failure} records)</h3>\n'
        '<p>Each "failed tested task" record is classified by how it failed: never started, an honest error, '
        'a silent failure, a wrong output, or unverified.</p>\n'
        f'<ul class="receipt-breakdown">{failure_items}</ul>\n'
        '<p>Both breakdowns are computed from the Receipts index and published as <code>caveat_axis_counts</code> '
        'and <code>failure_mode_counts</code> in '
        '<a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page"><code>/api/v1/receipts.json</code></a>.</p>'
        '</section>\n'
    )


# P123: locked Batch 2+ method wording (matches the Receipts METHOD.md and probe harness word-for-word).
BATCH2_METHOD_HTML = (
    'From Batch 2 onward, every Receipts test also runs three checks. <strong>Empty-result check:</strong> '
    'when a query returns no results, the transcript records what was queried, the scope searched, and the '
    'count returned, alongside the independently known count for that scope. <strong>Positive-control check:</strong> '
    'in the same session we run a query whose answer must exist; if the control does not return the known answer, '
    'an empty result is not accepted as "nothing exists." <strong>Renamed-argument test:</strong> we resend a valid '
    'call with one required argument renamed and record whether the server returns a proper error (JSON-RPC error '
    'or isError: true) or silently accepts the call.'
)


def batch2_method_html() -> str:
    return (
        '<section id="batch2-method" aria-label="Batch 2 onward test checks">'
        '<h3>Checks added from Batch 2 onward</h3>\n'
        f'<p>{BATCH2_METHOD_HTML}</p>'
        '</section>\n'
    )


def load_proof_pack(root: Path) -> tuple[str, dict]:
    md = (root / "data" / PROOF_PACK_MD).read_text(encoding="utf-8")
    pack = json.loads((root / "data" / PROOF_PACK_JSON).read_text(encoding="utf-8"))
    if pack.get("pack") != "receipts-proof-pack-v1":
        raise ValueError("Unexpected proof pack id")
    by_id = {c["record_id"]: c for c in pack["cases"]}
    for spec in PROOF_CASES:
        if spec["id"] not in by_id:
            raise ValueError(f"Proof pack missing case {spec['id']}")
        if by_id[spec["id"]].get("verdict") in (None, ""):
            raise ValueError(f"Proof pack case {spec['id']} has no verdict")
    return md, pack


def split_proof_cases(md: str) -> dict[str, tuple[str, str]]:
    """Map record id -> (heading text after '## Case N — ', body markdown)."""
    parts = re.split(r"(?m)^## Case \d+ — ", md)
    if len(parts) < 4:
        raise ValueError("Proof pack md missing the three Case sections")
    out: dict[str, tuple[str, str]] = {}
    for block in parts[1:]:
        block = re.split(r"(?m)^---\s*$", block, maxsplit=1)[0].strip()
        first, _, rest = block.partition("\n")
        heading = first.strip()
        m = re.search(r"#(\d{3})\b", heading)
        if not m:
            raise ValueError(f"Case heading missing record id: {heading!r}")
        out[m.group(1)] = (heading, rest.strip())
    for spec in PROOF_CASES:
        if spec["id"] not in out:
            raise ValueError(f"Could not parse case {spec['id']} from proof pack md")
    return out


def _inline(text: str) -> str:
    """Escape then restore a minimal set of markdown inline markers."""
    e = html.escape(text)
    e = re.sub(r"`([^`]+)`", r"<code>\1</code>", e)
    e = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", e)
    return e


def md_fragment_to_html(md: str) -> str:
    """Render a proof-pack case body. Preserves wording; light structure only."""
    out: list[str] = []
    lines = md.splitlines()
    i = 0

    def is_cont(s: str) -> bool:
        return bool(s) and s[0] in " \t" and not s.lstrip().startswith(("```", "- ", "## "))

    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            lang = line[3:].strip()
            i += 1
            buf: list[str] = []
            while i < len(lines) and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1  # closing fence
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(buf))}</code></pre>")
            continue
        if line.startswith("- "):
            items: list[str] = []
            while i < len(lines) and lines[i].startswith("- "):
                parts = [lines[i][2:].strip()]
                i += 1
                while i < len(lines) and is_cont(lines[i]):
                    parts.append(lines[i].strip())
                    i += 1
                while i < len(lines) and not lines[i].strip():
                    if i + 1 < len(lines) and is_cont(lines[i + 1]):
                        i += 1
                        continue
                    break
                items.append(f"<li>{_inline(' '.join(parts))}</li>")
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        if not line.strip():
            i += 1
            continue
        buf = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not lines[i].startswith("```") and not lines[i].startswith("- ") and not lines[i].startswith("## "):
            buf.append(lines[i].strip())
            i += 1
        out.append(f"<p>{_inline(' '.join(buf))}</p>")
    return "\n".join(out)


def proof_intro_html(md: str) -> str:
    """Render the pack intro (before the first Case) as HTML paragraphs."""
    intro = re.split(r"(?m)^## Case \d+ — ", md, maxsplit=1)[0]
    intro = re.sub(r"(?m)^# .*\n?", "", intro, count=1).strip()
    intro = re.sub(r"(?m)^---\s*$", "", intro).strip()
    paras = [p.strip() for p in re.split(r"\n\s*\n", intro) if p.strip()]
    return "\n".join(f"<p>{_inline(scrub_personal(re.sub(r'\s+', ' ', p)))}</p>" for p in paras)

def write_proof_case(g, spec: dict, heading: str, body_md: str, case_json: dict) -> str:
    e = html.escape
    slug = spec["slug"]
    rid = spec["id"]
    url = f"{g.BASE}/receipts/{slug}/"
    evidence_url = f"{g.BASE}/receipts/{slug}/evidence.json"
    package = case_json.get("package", "")
    title = f"Receipts #{rid}: {package} — {spec['title_verdict']}"
    desc = (
        f"Pax proof-pack case #{rid} ({spec['title_verdict']}): {package} "
        f"v{case_json.get('version', '')}, tested {case_json.get('tested_at', '')}. "
        f"Third-party MCP server; not the Lantern Works house product."
    )
    sep = "\u203a"
    body = (
        '<style>.proof-case{overflow-wrap:anywhere}.proof-case pre{overflow:auto;background:#f3f4f6;padding:1rem;border-radius:8px}'
        '.proof-case code{white-space:normal}.proof-meta{border-left:4px solid #6366f1;padding-left:1rem;margin:1rem 0}'
        '.third-party{border-left:4px solid #9ca3af;padding-left:1rem}</style>\n'
        f'<nav class="crumbs"><a href="{g.BASE}/">Lantern Works</a> {sep} '
        f'<a href="{g.BASE}/receipts/">Receipts</a> {sep} #{e(rid)}</nav>\n'
        '<article class="proof-case">\n'
        f'<h1>Receipts #{e(rid)} — {e(heading)}</h1>\n'
        f'<aside class="third-party" aria-label="Third-party disclosure"><p><strong>{e(THIRD_PARTY)}</strong></p></aside>\n'
        '<aside class="proof-meta" aria-label="Case metadata">\n'
        f'<p><strong>Package:</strong> <code>{e(package)}</code> v{e(str(case_json.get("version", "")))} ({e(str(case_json.get("registry", "")))})</p>\n'
        f'<p><strong>Verdict:</strong> {e(spec["title_verdict"])} · <strong>Tested:</strong> {e(str(case_json.get("tested_at", "")))} · <strong>Assembled by:</strong> Pax</p>\n'
        f'<p><strong>Machine-readable evidence:</strong> <a href="{evidence_url}"><code>evidence.json</code></a> · pack <a href="{g.BASE}/receipts/proof-pack-v1.json"><code>proof-pack-v1.json</code></a></p>\n'
        '</aside>\n'
        f'{md_fragment_to_html(body_md)}\n'
        '<p>Corrections and retest requests: open an issue on the Lantern Works repo naming the record id. Paid re-tests are accepted under the Receipts firewall: money can buy being measured sooner, never a changed verdict.</p>\n'
        f'<p>Need GPU prices in your own agent? <a href="{g.BASE}/quickstart/?ref={REF_PROOF}">Try a free, cited comparison</a>. Back to the <a href="{g.BASE}/receipts/">Receipts index</a>.</p>\n'
        '</article>'
    )
    out_dir = g.ROOT / "receipts" / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(
        g.page_shell(title, desc[:300], url, body), encoding="utf-8"
    )
    evidence = dict(case_json)
    evidence["stable_url"] = url
    evidence["evidence_json_url"] = evidence_url
    evidence["third_party"] = True
    evidence["house"] = False
    evidence["referral_tag"] = REF_PROOF
    (out_dir / "evidence.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return f"receipts/{slug}"


def write_index_case(g, spec: dict, row: dict) -> str:
    """Publish a case page whose facts come only from the Receipts index record."""
    e = html.escape
    slug = spec["slug"]
    rid = spec["id"]
    url = f"{g.BASE}/receipts/{slug}/"
    evidence_url = f"{g.BASE}/receipts/{slug}/evidence.json"
    package = row.get("package") or ""
    version = row.get("version") or ""
    registry = row.get("registry") or ""
    tested_at = row.get("tested_at") or ""
    task = scrub_personal(row.get("canonical_task") or "")
    ground = scrub_personal(row.get("ground_truth") or "")
    headline = scrub_personal(row.get("headline") or "")
    transcript = row.get("transcript") or ""
    writeup = row.get("writeup") or ""
    server = scrub_personal(row.get("server") or package)
    title = f"Receipts #{rid}: {package} — {spec['title_verdict']}"
    desc = (
        f"Receipts case #{rid} ({spec['title_verdict']}): {package} "
        f"v{version}, tested {tested_at}. "
        f"Third-party MCP server; not the Lantern Works house product."
    )
    heading = f"{spec['title_verdict'].upper()}: {server} (Receipts #{rid})"
    caveats = row.get("caveats") or []
    caveat_items = "".join(f"<li>{e(scrub_personal(c))}</li>" for c in caveats)
    caveats_block = f"<ul>{caveat_items}</ul>" if caveat_items else "<p>No caveats recorded.</p>"
    if transcript:
        writeup_bit = f" and the write-up as <code>{e(writeup)}</code>" if writeup else ""
        trans_p = (
            f"<p>The Receipts index records the transcript as <code>{e(transcript)}</code>"
            f"{writeup_bit}. Those filenames refer to project records that are not "
            "published with the summaries. This page states only the recorded index "
            "fields for this id: the version tested, the date, the task, the ground "
            "truth, the headline, and the caveats.</p>"
        )
    else:
        trans_p = (
            "<p>The Receipts index does not name a transcript file for this record. "
            "This page states only the recorded index fields for this id.</p>"
        )
    sep = "\u203a"
    body = (
        '<style>.proof-case{overflow-wrap:anywhere}.proof-case pre{overflow:auto;background:#f3f4f6;padding:1rem;border-radius:8px}'
        '.proof-case code{white-space:normal}.proof-meta{border-left:4px solid #6366f1;padding-left:1rem;margin:1rem 0}'
        '.third-party{border-left:4px solid #9ca3af;padding-left:1rem}</style>\n'
        f'<nav class="crumbs"><a href="{g.BASE}/">Lantern Works</a> {sep} '
        f'<a href="{g.BASE}/receipts/">Receipts</a> {sep} #{e(rid)}</nav>\n'
        '<article class="proof-case">\n'
        f'<h1>Receipts #{e(rid)} — {e(heading)}</h1>\n'
        f'<aside class="third-party" aria-label="Third-party disclosure"><p><strong>{e(THIRD_PARTY)}</strong></p></aside>\n'
        '<aside class="proof-meta" aria-label="Case metadata">\n'
        f'<p><strong>Package:</strong> <code>{e(package)}</code> v{e(str(version))} ({e(str(registry))})</p>\n'
        f'<p><strong>Verdict:</strong> {e(spec["title_verdict"])} · <strong>Tested:</strong> {e(str(tested_at))}</p>\n'
        f'<p><strong>Machine-readable evidence:</strong> <a href="{evidence_url}"><code>evidence.json</code></a> · source <a href="{g.BASE}/receipts/">Receipts index</a></p>\n'
        '</aside>\n'
        '<h2>Version, date, and transcript</h2>\n'
        f'<p><strong>Version tested:</strong> <code>{e(str(version))}</code> · <strong>Date tested:</strong> {e(str(tested_at))}.</p>\n'
        f'{trans_p}\n'
        f'<h2>Task</h2>\n<p>{e(task)}</p>\n'
        f'<h2>Ground truth</h2>\n<p>{e(ground)}</p>\n'
        f'<h2>Recorded finding</h2>\n<p>{e(headline)}</p>\n'
        f'<h2>Caveats</h2>\n{caveats_block}\n'
        '<p>Corrections and retest requests: open an issue on the Lantern Works repo naming the record id. Paid re-tests are accepted under the Receipts firewall: money can buy being measured sooner, never a changed verdict.</p>\n'
        f'<p>Need GPU prices in your own agent? <a href="{g.BASE}/quickstart/?ref={REF_PROOF}">Try a free, cited comparison</a>. Back to the <a href="{g.BASE}/receipts/">Receipts index</a>.</p>\n'
        '</article>'
    )
    out_dir = g.ROOT / "receipts" / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(
        g.page_shell(title, desc[:300], url, body), encoding="utf-8"
    )
    evidence = {
        "record_id": rid,
        "package": package,
        "version": version,
        "registry": registry,
        "server": row.get("server"),
        "verdict": row["verdict"],
        "tested_at": tested_at,
        "task": row.get("canonical_task"),
        "ground_truth": row.get("ground_truth"),
        "observed_summary": row.get("headline"),
        "caveats": list(row.get("caveats") or []),
        "category": row.get("category"),
        "evidence": {"transcript": transcript, "writeup": writeup},
        "source": "receipts-index",
        "stable_url": url,
        "evidence_json_url": evidence_url,
        "third_party": True,
        "house": False,
        "referral_tag": REF_PROOF,
    }
    (out_dir / "evidence.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return f"receipts/{slug}"


def write_index_cases(g) -> list[str]:
    rows = load_index_rows(g.ROOT)
    return [write_index_case(g, spec, rows[spec["id"]]) for spec in load_index_case_specs(g.ROOT)]


def extra_case_pages_index_section(g) -> str:
    e = html.escape
    rows = load_index_rows(g.ROOT)
    links = []
    for spec in load_index_case_specs(g.ROOT):
        row = rows[spec["id"]]
        links.append(
            f'<li><a href="{g.BASE}/receipts/{spec["slug"]}/">#{e(spec["id"])} '
            f'<code>{e(row["package"])}</code> — {e(spec["title_verdict"])}</a> '
            f'(<a href="{g.BASE}/receipts/{spec["slug"]}/evidence.json">evidence.json</a>)</li>'
        )
    return (
        '<section id="case-pages" class="proof-pack">\n'
        '<h2>Case pages</h2>\n'
        '<p>Seven more third-party case pages, chosen from the strongest '
        "<strong>Broken</strong> and <strong>Works With Caveats</strong> verdicts "
        "in the Receipts index after the three proof pack v1 cases. Each page "
        "states the recorded version, test date, task, findings, and transcript "
        "filename. Facts are taken from the index; these pages do not add transcript excerpts.</p>\n"
        f'<ul>{"".join(links)}</ul>\n'
        "</section>\n"
    )


def write_proof_pack(g) -> list[str]:
    md, pack = load_proof_pack(g.ROOT)
    cases_md = split_proof_cases(md)
    by_id = {c["record_id"]: c for c in pack["cases"]}
    paths: list[str] = []
    for spec in PROOF_CASES:
        heading, body = cases_md[spec["id"]]
        paths.append(write_proof_case(g, spec, heading, body, by_id[spec["id"]]))
    published = dict(pack)
    if isinstance(published.get("policy"), str):
        published["policy"] = scrub_personal(published["policy"])
    published["public_pages"] = {
        spec["id"]: {
            "html": f"{g.BASE}/receipts/{spec['slug']}/",
            "evidence_json": f"{g.BASE}/receipts/{spec['slug']}/evidence.json",
        }
        for spec in PROOF_CASES
    }
    published["referral_tag"] = REF_PROOF
    pack_path = g.ROOT / "receipts" / "proof-pack-v1.json"
    pack_path.write_text(json.dumps(published, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    api = g.ROOT / "api" / "v1" / "receipts-proof-pack.json"
    api.parent.mkdir(parents=True, exist_ok=True)
    api.write_text(pack_path.read_text(encoding="utf-8"), encoding="utf-8")
    return paths


def proof_pack_index_section(g) -> str:
    e = html.escape
    md, pack = load_proof_pack(g.ROOT)
    links = []
    by_id = {c["record_id"]: c for c in pack["cases"]}
    for spec in PROOF_CASES:
        c = by_id[spec["id"]]
        links.append(
            f'<li><a href="{g.BASE}/receipts/{spec["slug"]}/">#{e(spec["id"])} '
            f'<code>{e(c["package"])}</code> — {e(spec["title_verdict"])}</a> '
            f'(<a href="{g.BASE}/receipts/{spec["slug"]}/evidence.json">evidence.json</a>)</li>'
        )
    return (
        '<section id="proof-pack-v1" class="proof-pack">\n'
        '<h2>Proof pack v1</h2>\n'
        f'{proof_intro_html(md)}\n'
        '<p>These three cases are <strong>third-party</strong> servers. The house label stays on Receipts #000 (Lantern Works) on this index.</p>\n'
        f'<ul>{"".join(links)}</ul>\n'
        f'<p>Machine-readable pack: <a href="{g.BASE}/receipts/proof-pack-v1.json"><code>/receipts/proof-pack-v1.json</code></a>\n'
        f'(same bytes mirrored at <a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts-proof-pack.json?ref=receipts-page"><code>/api/v1/receipts-proof-pack.json</code></a>).\n'
        f'Receipts-intent referrals from the case pages use <code>ref={e(REF_PROOF)}</code>.</p>\n'
        '</section>'
    )


def brand_receipts_pages(g) -> None:
    """Inject favicon/og brand block into receipts pages only (avoid full-site churn)."""
    b, e = "<!-- brand -->", "<!-- /brand -->"
    block = f"  {b}\n{g.HEAD_BRAND}{g.OG_IMAGE}  {e}\n"
    paths = [g.ROOT / "receipts" / "index.html"]
    for spec in all_case_specs(g.ROOT):
        paths.append(g.ROOT / "receipts" / spec["slug"] / "index.html")
    for path in paths:
        if not path.is_file():
            continue
        t = path.read_text(encoding="utf-8")
        if "</head>" not in t:
            continue
        t2 = re.sub(r"[ \t]*" + re.escape(b) + r".*?" + re.escape(e) + r"\n", "", t, flags=re.S)
        t2 = t2.replace("</head>", block + "</head>", 1)
        if t2 != t:
            path.write_text(t2, encoding="utf-8")


def write(g) -> list[str]:
    source = (g.ROOT / "data" / "receipts-index.json").read_bytes()
    doc = build(source)
    e = html.escape
    counts = " · ".join(f"{n} {LABELS[v].lower()}" for v, n in doc["counts"].items())
    case_by_id = {spec["id"]: spec for spec in all_case_specs(g.ROOT)}
    proof_ids = {spec["id"] for spec in PROOF_CASES}
    label_by_id = {l["id"]: l["recheck_label"] for l in doc["record_recheck_labels"]}
    version_by_id = {v["id"]: v[P147_CHECK_VERSION] for v in doc[P147_VERSIONS_KEY]}
    cards = []
    for row in doc["tests"]:
        recheck_line = (f'<p class="receipt-recheck">Recheck: <strong>{e(label_by_id[row["id"]])}</strong> '
                        f'(<code>recheck_due_at</code>, {RECHECK_WINDOW_DAYS} days after tested)</p>\n')
        caveats = "".join(f"<li>{e(c)}</li>" for c in row["caveats"])
        house = ('<p><strong>House product: made by Lantern Works. This is not an independent endorsement.</strong></p>'
                 if row["category"] == "house" else "")
        proof_link = ""
        if row["id"] in case_by_id:
            spec = case_by_id[row["id"]]
            label = "Proof pack v1 case page" if row["id"] in proof_ids else "Case page"
            proof_link = (
                f'<p><a href="{g.BASE}/receipts/{spec["slug"]}/">{label}</a> '
                f'(third-party) · <a href="{g.BASE}/receipts/{spec["slug"]}/evidence.json">evidence.json</a></p>'
            )
        cv = version_by_id[row["id"]]
        cv_text = "unknown" if cv is None else str(cv)
        version_line = ('<p class="receipt-check-version" data-check-version="' + e(cv_text) + '">Check version: <code>' + e(cv_text) + '</code> (<code>' + e(P147_CHECK_VERSION) + '</code>)</p>\n')
        cards.append(
            f'<article class="receipt" id="test-{e(row['id'])}">\n'
            f'<h2>#{e(row['id'])} {e(row['server'])}</h2>\n'
            f'<p><strong>{e(LABELS[row['verdict']])}</strong> · <code>{e(row['package'])}</code> v{e(row['version'])} · tested {e(row['tested_at'])} by {e(row['tester'])}</p>\n'
            f'{recheck_line}'
            f'{version_line}'
            f'{classification_badge_html(row)}'
            f'{house}<p>{e(row['headline'])}</p>\n'
            f'<p><strong>Task:</strong> {e(row['canonical_task'])}</p>\n'
            f'<p><strong>Graded against:</strong> {e(row['ground_truth'])}</p>\n'
            f'<ul>{caveats}</ul>{proof_link}</article>'
        )
    sep = "\u203a"
    body = (
        '<style>.receipt{border:1px solid #d1d5db;border-radius:10px;padding:1rem;margin:1rem 0;overflow-wrap:anywhere}'
        '.receipt h2{margin-top:0;font-size:1.15rem}.receipt code{white-space:normal}'
        '.receipt-policy{border-left:4px solid #f59e0b;padding-left:1rem}'
        '.proof-pack{border:1px solid #c7d2fe;border-radius:10px;padding:1rem;margin:1.5rem 0;background:#eef2ff}'
        '.receipt-badge{display:inline-block;font-size:.85rem;color:#374151;background:#f3f4f6;border:1px solid #d1d5db;border-radius:999px;padding:.05rem .6rem}'
        '.receipt-class{margin:.25rem 0}.receipt-class-notes{font-size:.9rem;color:#374151}'
        '.receipt-breakdown{display:flex;flex-wrap:wrap;gap:.4rem 1.25rem;list-style:none;padding-left:0}.receipt-summary{border-collapse:collapse;margin:.5rem 0}.receipt-summary th,.receipt-summary td{border:1px solid #d1d5db;padding:.3rem .6rem;text-align:left}</style>\n'
        f'<nav class="crumbs"><a href="{g.BASE}/">Lantern Works</a> {sep} Receipts</nav>\n'
        '<h1>Receipts: MCP server test summaries</h1>\n'
        f'<p class="meta"><strong>MCP server test reports</strong> — task-test scoreboard for MCP servers (separate from <a href="{g.BASE}/methodology/">GPU quote verification receipts</a>).</p>\n'
        f'<p>Pax\'s reports of installing MCP servers, giving them a specific task and checking the output. {len(doc['tests'])} records: {e(counts)}.</p>\n'
        f'{verdict_summary_table_html(doc)}'
        f'<aside class="receipt-policy" aria-label="Verdict policy"><h2>Verdict firewall</h2><p>{e(FIREWALL)}</p>\n'
        f'<p>{e(doc['publication']['house_disclosure'])}</p></aside>\n'
        f'<h2>What this edition can establish</h2><p>{e(LIMITS)}</p><p>{e(EVIDENCE)}</p>\n'
        f'{batch2_method_html()}'
        f'{verdict_crossing_rule_html()}'
        f'{classification_breakdown_html(doc)}'
        f'{omitted_ids_html(doc)}'
        f'{recheck_policy_html(doc["retest_stats"], doc["record_rechecks"], coverage_html=newer_check_coverage_html(doc), labels=doc["record_recheck_labels"])}'
        f'{recheck_transitions_html(doc)}'

        f'{proof_pack_index_section(g)}\n'
        f'{extra_case_pages_index_section(g)}\n'
        f'<p><a href="https://lantern-works-mcp.lantern-works.workers.dev/api/v1/receipts.json?ref=receipts-page">Download all records as JSON</a>. Verdict values preserve the original reports; “failed tested task” is the original <code>broken</code> label, scoped to the dated task.</p>\n'
        f'<p>Need GPU prices in your own agent? <a href="{g.BASE}/quickstart/?ref=receipts">Try a free, cited comparison</a>. Price methodology is documented separately at <a href="{g.BASE}/methodology/">/methodology/</a>.</p>\n'
        f'{"".join(cards)}'
    )
    api = g.ROOT / "api" / "v1" / "receipts.json"
    api.parent.mkdir(parents=True, exist_ok=True)
    api.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    path = g.ROOT / "receipts" / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(g.page_shell("Receipts — dated MCP server test summaries", f"{len(doc['tests'])} dated MCP server test summaries by Pax, with task-specific findings, limitations, house-product disclosure and a verdict firewall.", f"{g.BASE}/receipts/", body), encoding="utf-8")
    proof_paths = write_proof_pack(g)
    index_paths = write_index_cases(g)
    brand_receipts_pages(g)
    return ["receipts", *proof_paths, *index_paths]

