#!/usr/bin/env python3
"""Durable per-vendor observation staging outside the worktree (Recovery step 3, Dec 24 QA handoff).

Box data jobs share one worktree (/workspace/lanternworks/repo). When a job fails its gate,
lw_job.sh resets that tree, which discards the fresh per-vendor files the run wrote, including
those of healthy vendors. A later job (e.g. scout-import or lium-collect) then rebuilds from the
stale committed files. This tool keeps validated per-vendor observations in a durable directory
so they survive failed runs and can be re-applied before the next candidate build.

Staging dir: $LW_VENDOR_STAGING_DIR or /workspace/lanternworks/staging/vendors
Quarantine:  $LW_OBSERVATION_QUARANTINE or /workspace/lanternworks/quarantine/observations

Subcommands:
  stage    For every new/modified data/gpu_pricing/<vendor>.json vs --pre:
             * validate the vendor file on its own: JSON object, non-empty records,
               core.gpu.record_problems (schema), and the per-vendor part of the
               check_gpu_changes rule (core.gpu_history.change_problems against the --pre vendor
               files). No rule is relaxed; the unchanged whole-feed check_gpu_changes still runs
               later in the job.
             * passing: copy it to <staging>/<vendor>.json only if its observation time is at
               least as new as the staged copy (original timestamps kept byte for byte).
             * failing: copy it plus the reasons to <quarantine>/<stamp>-<job>-vendor-<name>/
               (publish: false) and restore ONLY that file from --pre. Healthy vendors' fresh
               files stay in the worktree.
           Writes <staging>/ledger.json (deterministic, sorted by vendor).
  hydrate  Before a data job builds its candidate, overlay staged vendor files that are strictly
           newer than the worktree copy. A file the current job just wrote with an equal or newer
           observation is never overwritten. Original timestamps are preserved.
  quarantine-check
           Read-only: print staged vendors and quarantined vendor entries.

Exit codes: 0 ok; 1 tool error; 3 stage found and quarantined at least one failing vendor.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT_DEFAULT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DEFAULT))

PRICING_REL = Path("data/gpu_pricing")
DEFAULT_STAGING = Path("/workspace/lanternworks/staging/vendors")
DEFAULT_QUARANTINE = Path("/workspace/lanternworks/quarantine/observations")
LEDGER = "ledger.json"
LEDGER_SCHEMA = "lantern-vendor-staging-ledger/1"


def parse_ts(v) -> datetime | None:
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def now_utc(value: str | None) -> datetime:
    return parse_ts(value) or datetime.now(timezone.utc) if value else datetime.now(timezone.utc)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def git(root: Path, *args: str, binary: bool = False):
    out = subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE)
    return out if binary else out.decode("utf-8", "replace").strip()


def observation_time(doc: dict) -> tuple[datetime | None, str | None]:
    """(parsed, verbatim) newest observation time in a vendor file: max of record checked_at /
    verified_at, falling back to the file checked_at. The verbatim string is kept for the ledger."""
    best: tuple[datetime, str] | None = None
    cands: list[str] = []
    for r in doc.get("records") or []:
        if isinstance(r, dict):
            for k in ("checked_at", "verified_at"):
                if isinstance(r.get(k), str):
                    cands.append(r[k])
    if not cands and isinstance(doc.get("checked_at"), str):
        cands.append(doc["checked_at"])
    for c in cands:
        t = parse_ts(c)
        if t is not None and (best is None or t > best[0]):
            best = (t, c)
    return best if best else (None, None)


def is_vendor_file(rel: str) -> bool:
    p = Path(rel).parts
    return len(p) == 3 and Path(*p[:2]) == PRICING_REL and rel.endswith(".json")


def changed_vendor_files(root: Path, pre: str) -> list[tuple[str, str]]:
    status: dict[str, str] = {}
    for line in git(root, "diff", "--name-status", "--no-renames", pre, "--", str(PRICING_REL)).splitlines():
        if "\t" in line:
            st, rel = line.split("\t", 1)
            status[rel.strip()] = {"A": "added", "M": "modified", "D": "deleted"}.get(st[:1], st)
    for line in git(root, "ls-files", "--others", "--exclude-standard", "--", str(PRICING_REL)).splitlines():
        if line.strip():
            status[line.strip()] = "untracked"
    return sorted((r, s) for r, s in status.items() if is_vendor_file(r))


def pre_vendor_docs(root: Path, pre: str) -> dict[str, dict]:
    docs: dict[str, dict] = {}
    try:
        names = git(root, "ls-tree", "--name-only", pre, "data/gpu_pricing/").split()
    except subprocess.CalledProcessError:
        return docs
    for n in names:
        if n.endswith(".json"):
            try:
                docs[n] = json.loads(git(root, "show", f"{pre}:{n}", binary=True).decode("utf-8"))
            except (subprocess.CalledProcessError, ValueError, UnicodeDecodeError):
                pass
    return docs


MARKETPLACE_QUOTE_RE = re.compile(r"(\d+) (?:verified|available) .*median \$([\d.]+)/hr, min \$([\d.]+)/hr")


def _model_level_vram_notes(root: Path, exclude_rel: str) -> dict[tuple[str, int], str]:
    """Canonical model-level vram_notes shared verbatim by 2+ other vendor files (same rule as
    tests/test_vendor_quotes_verbatim.py::test_model_level_vram_note_on_every_vendor_row)."""
    by: dict[tuple[str, int], dict[str, set[str]]] = {}
    pdir = root / PRICING_REL
    if not pdir.is_dir():
        return {}
    ex_name = Path(exclude_rel).name
    for f in sorted(pdir.glob("*.json")):
        if f.name == ex_name:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        for r in (d.get("records") if isinstance(d, dict) else None) or []:
            if not isinstance(r, dict):
                continue
            gpu, vram, note = r.get("gpu"), r.get("vram_gb"), r.get("vram_note")
            if gpu and isinstance(vram, int) and isinstance(note, str) and note:
                by.setdefault((gpu, vram), {}).setdefault(note, set()).add(f.name)
    out: dict[tuple[str, int], str] = {}
    for k, notes in by.items():
        for note, files in notes.items():
            if len(files) >= 2:
                out[k] = note
                break
    return out


def _extra_record_problems(root: Path, rel: str, doc: dict) -> list[str]:
    problems: list[str] = []
    canonical_notes = _model_level_vram_notes(root, rel)
    for r in doc.get("records") or []:
        if not isinstance(r, dict):
            continue
        if r.get("price_status") == "marketplace" and not r.get("stale"):
            q = r.get("quote") or (r.get("evidence") or {}).get("quote") or ""
            m = MARKETPLACE_QUOTE_RE.search(q)
            if not m:
                problems.append(f"marketplace quote format invalid for {r.get('gpu')} ({r.get('tier')}): {q!r}")
            else:
                cnt, med, lo = int(m.group(1)), float(m.group(2)), float(m.group(3))
                exp_price = r.get("hourly_usd") if isinstance(r.get("hourly_usd"), (int, float)) else r.get("price_usd")
                if r.get("offer_count") != cnt or not isinstance(exp_price, (int, float)) or abs(med - float(exp_price)) >= 1e-4 or not isinstance(r.get("lowest_offer_usd"), (int, float)) or abs(lo - float(r["lowest_offer_usd"])) >= 1e-4:
                    problems.append(f"marketplace quote fields mismatch for {r.get('gpu')} ({r.get('tier')}): {q!r}")
        key = (r.get("gpu"), r.get("vram_gb"))
        if key in canonical_notes and r.get("vram_note") != canonical_notes[key]:
            problems.append(f"vram_note mismatch for {key} ({r.get('tier')}): missing canonical model-level note")
    return problems


def validate_vendor(root: Path, rel: str, data: bytes, pre_docs: dict[str, dict], check_changes: bool) -> tuple[dict | None, list[str]]:
    problems: list[str] = []
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        return None, [f"invalid JSON: {e}"]
    if not isinstance(doc, dict):
        return None, ["vendor file is not a JSON object"]
    recs = doc.get("records")
    if not isinstance(recs, list) or not recs:
        problems.append("records missing or empty")
    elif not all(isinstance(r, dict) for r in recs):
        problems.append("records must be objects")
    if problems:
        return doc, problems
    try:
        from core.gpu import record_problems  # schema check used by the feed gates
        problems += [f"schema: {p}" for p in record_problems(doc)]
    except Exception as e:  # noqa: BLE001
        problems.append(f"schema check unavailable: {type(e).__name__}: {e}")
    if check_changes:
        try:
            from core import gpu_history as h
            base_docs = list(pre_docs.values())
            if base_docs:
                problems += [f"price change: {p}" for p in h.change_problems(h.base_from_docs(base_docs), [doc], f"commit pre")]
        except Exception as e:  # noqa: BLE001
            problems.append(f"price-change check unavailable: {type(e).__name__}: {e}")
    problems += _extra_record_problems(root, rel, doc)
    return doc, problems


def load_ledger(staging: Path) -> dict:
    p = staging / LEDGER
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("vendors"), dict):
                return d
        except (ValueError, OSError):
            pass
    return {"schema": LEDGER_SCHEMA, "vendors": {}}


def save_ledger(staging: Path, ledger: dict) -> None:
    ledger["schema"] = LEDGER_SCHEMA
    ledger["vendors"] = {k: ledger["vendors"][k] for k in sorted(ledger["vendors"])}
    tmp = staging / (LEDGER + ".tmp")
    tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, staging / LEDGER)


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in s) or "x"


def quarantine_vendor(quarantine: Path, rel: str, data: bytes, reasons: list[str], *, job: str, pre: str,
                      now: datetime, restored_from: str) -> Path:
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    name = Path(rel).stem
    base = quarantine / f"{stamp}-{_safe(job)}-vendor-{_safe(name)}"
    d, n = base, 1
    while d.exists():
        n += 1
        d = quarantine / f"{stamp}-{_safe(job)}-vendor-{_safe(name)}-{n}"
    (d / rel).parent.mkdir(parents=True, exist_ok=True)
    (d / rel).write_bytes(data)
    manifest = {
        "schema": "lantern-vendor-quarantine/1",
        "quarantined_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "job": job,
        "vendor_file": rel,
        "publish": False,
        "pre_commit": pre,
        "reasons": reasons,
        "sha256": sha256_bytes(data),
        "bytes": len(data),
        "restored": restored_from,
    }
    (d / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return d


def stage(root: Path, staging: Path, quarantine: Path, *, pre: str, job: str, check_changes: bool = True,
           now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    staging.mkdir(parents=True, exist_ok=True)
    ledger = load_ledger(staging)
    pre_docs = pre_vendor_docs(root, pre)
    try:
        pre_full = git(root, "rev-parse", pre)
    except subprocess.CalledProcessError:
        pre_full = pre
    result = {"staged": [], "kept_staged": [], "quarantined": [], "deleted_skipped": []}
    for rel, st in changed_vendor_files(root, pre):
        src = root / rel
        vendor_key = Path(rel).stem
        if st == "deleted" or not src.is_file():
            result["deleted_skipped"].append(rel)
            continue
        data = src.read_bytes()
        doc, problems = validate_vendor(root, rel, data, pre_docs, check_changes)
        if problems:
            if st in ("added", "untracked") or rel not in pre_docs:
                src.unlink()
                restored = "removed (file did not exist at pre-run commit)"
            else:
                subprocess.check_call(["git", "checkout", pre, "--", rel], cwd=root)
                restored = f"git checkout {pre_full} -- {rel}"
            qdir = quarantine_vendor(quarantine, rel, data, problems, job=job, pre=pre_full, now=now, restored_from=restored)
            entry = ledger["vendors"].get(vendor_key, {})
            entry.update({"last_attempt_status": "quarantined", "last_attempt_job": job,
                          "last_attempt_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "last_quarantine": str(qdir), "last_failure_reasons": problems[:20]})
            ledger["vendors"][vendor_key] = entry
            result["quarantined"].append({"vendor_file": rel, "reasons": problems, "quarantine": str(qdir)})
            print(f"VENDOR_QUARANTINED {rel} -> {qdir}: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""))
            continue
        assert doc is not None
        new_t, new_s = observation_time(doc)
        staged_path = staging / Path(rel).name
        prev_t = None
        if staged_path.is_file():
            try:
                prev_t, _ = observation_time(json.loads(staged_path.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                prev_t = None
        # a failed or older attempt never moves the staged observation backwards
        if staged_path.is_file() and prev_t is not None and (new_t is None or new_t < prev_t):
            result["kept_staged"].append(rel)
            print(f"STAGED_KEPT {rel}: staged observation {prev_t.isoformat()} is newer than {new_s}")
            continue
        tmp = staged_path.with_suffix(".json.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, staged_path)
        entry = ledger["vendors"].get(vendor_key, {})
        entry.update({"vendor_file": rel, "sha256": sha256_bytes(data), "observation_time": new_s,
                      "job": job, "staged_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "pre_commit": pre_full,
                      "status": "staged", "last_attempt_status": "staged"})
        ledger["vendors"][vendor_key] = entry
        result["staged"].append(rel)
        print(f"STAGED {rel} sha256={sha256_bytes(data)} observation_time={new_s}")
    ledger["updated_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    save_ledger(staging, ledger)
    return result


def hydrate(root: Path, staging: Path, *, job: str = "") -> dict:
    result = {"hydrated": [], "kept_worktree": []}
    if not staging.is_dir():
        print("hydrate: no staging dir, nothing to overlay")
        return result
    ledger = load_ledger(staging)
    for staged_path in sorted(staging.glob("*.json")):
        if staged_path.name == LEDGER:
            continue
        rel = (PRICING_REL / staged_path.name).as_posix()
        try:
            sdata = staged_path.read_bytes()
            sdoc = json.loads(sdata.decode("utf-8"))
        except (ValueError, OSError, UnicodeDecodeError):
            print(f"hydrate: staged {staged_path.name} unreadable, skipped")
            continue
        led = ledger["vendors"].get(staged_path.stem) or {}
        if led.get("sha256") and led["sha256"] != sha256_bytes(sdata):
            print(f"hydrate: staged {staged_path.name} sha256 differs from ledger, skipped")
            continue
        _, problems = validate_vendor(root, rel, sdata, {}, check_changes=False)
        if problems:
            result.setdefault("skipped_invalid", []).append(rel)
            print(f"hydrate: staged {staged_path.name} failed validation ({problems[0]}), skipped")
            continue
        st, _ = observation_time(sdoc) if isinstance(sdoc, dict) else (None, None)
        target = root / rel
        if target.is_file():
            cur = target.read_bytes()
            if cur == sdata:
                continue
            try:
                ct, _ = observation_time(json.loads(cur.decode("utf-8")))
            except (ValueError, UnicodeDecodeError):
                ct = None
            if st is None or (ct is not None and ct >= st):
                result["kept_worktree"].append(rel)
                continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(sdata)
        result["hydrated"].append(rel)
        print(f"HYDRATED {rel} from staging (observation_time={led.get('observation_time')}, staged by {led.get('job')})")
    return result


def quarantine_check(staging: Path, quarantine: Path) -> dict:
    ledger = load_ledger(staging)
    q = []
    if quarantine.is_dir():
        for d in sorted(quarantine.iterdir()):
            m = d / "manifest.json"
            if m.is_file():
                try:
                    doc = json.loads(m.read_text(encoding="utf-8"))
                except (ValueError, OSError):
                    continue
                if doc.get("schema") == "lantern-vendor-quarantine/1":
                    q.append({"dir": str(d), "vendor_file": doc.get("vendor_file"), "job": doc.get("job"),
                              "reasons": doc.get("reasons")})
    out = {"staged": ledger.get("vendors", {}), "quarantined_vendors": q}
    print(json.dumps(out, indent=2, sort_keys=True))
    return out


def _dir(arg: Path | None, env: str, default: Path) -> Path:
    if arg:
        return arg.resolve()
    v = os.environ.get(env, "").strip()
    return Path(v).resolve() if v else default


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["stage", "hydrate", "quarantine-check"])
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--pre", default=None, help="pre-run commit (required for stage)")
    ap.add_argument("--job", default="unknown")
    ap.add_argument("--staging", type=Path, default=None)
    ap.add_argument("--quarantine", type=Path, default=None)
    ap.add_argument("--no-change-check", action="store_true", help="skip the per-vendor price-change evidence check")
    ap.add_argument("--now", default=None)
    a = ap.parse_args(argv)
    root = (a.root or ROOT_DEFAULT).resolve()
    staging = _dir(a.staging, "LW_VENDOR_STAGING_DIR", DEFAULT_STAGING)
    quarantine = _dir(a.quarantine, "LW_OBSERVATION_QUARANTINE", DEFAULT_QUARANTINE)
    try:
        for d in (staging, quarantine):
            if d == root or root in d.parents:
                raise RuntimeError(f"{d} is inside the worktree {root}")
        if a.command == "stage":
            if not a.pre:
                ap.error("stage requires --pre")
            res = stage(root, staging, quarantine, pre=a.pre, job=a.job,
                        check_changes=not a.no_change_check, now=now_utc(a.now))
            return 3 if res["quarantined"] else 0
        if a.command == "hydrate":
            hydrate(root, staging, job=a.job)
            return 0
        quarantine_check(staging, quarantine)
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"WARN: stage_vendor_observations {a.command} failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
