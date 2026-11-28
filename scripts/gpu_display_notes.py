"""Page-layer display notes for GPU rate rows.

These notes annotate a published list price with vendor-stated conditions
(for example a grandfathered rate) and cited source URLs. They never change
hourly_equiv_usd, price_usd, or ranking, and they are not Scout collector
data: a later collector refresh will not overwrite them.

A note is applied only when the live row still matches the configured
vendor, GPU, and ranked price. If the collected price moves, the wording
is withheld rather than restated stale numbers.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
NOTES_PATH = ROOT / "data" / "gpu_display_notes.json"

_NOTES_CACHE: list[dict] | None = None


def _vendor(row: dict) -> str:
    return (row.get("advertiser") or row.get("vendor") or "").strip()


def _gpu(row: dict) -> str:
    return (row.get("gpu") or row.get("gpu_model") or "").strip()


def _price(row: dict) -> float | None:
    for key in ("hourly_equiv_usd", "hourly_usd", "price_usd"):
        if row.get(key) is not None:
            return float(row[key])
    return None


def load_notes(path: Path | None = None) -> list[dict]:
    global _NOTES_CACHE
    if path is None and _NOTES_CACHE is not None:
        return _NOTES_CACHE
    data = json.loads((path or NOTES_PATH).read_text(encoding="utf-8"))
    notes = list(data.get("display_notes") or [])
    if path is None:
        _NOTES_CACHE = notes
    return notes


def note_for(row: dict, notes: list[dict] | None = None) -> dict | None:
    """Return the display note for this rate row, or None if it does not apply."""
    vendor, gpu, price = _vendor(row), _gpu(row), _price(row)
    if not vendor or not gpu or price is None:
        return None
    for note in (notes if notes is not None else load_notes()):
        match = note.get("match") or {}
        if match.get("vendor") != vendor or match.get("gpu") != gpu:
            continue
        ranked = note.get("ranked_price_usd")
        if ranked is None or abs(price - float(ranked)) > 1e-9:
            continue
        return note
    return None


def _ranked_token(note: dict) -> str:
    from core.money import usd
    return usd(note["ranked_price_usd"])


def _unit_and_span(text: str, note: dict) -> tuple[str, int, int] | None:
    """Find the ranked $X.XX and an immediately attached /hr or /mo unit, if any."""
    token = _ranked_token(note)
    m = re.search(re.escape(token) + r"(/hr|/mo|/GPU-hr|/GPU-mo)?", text)
    if not m:
        return None
    return (m.group(1) or "", m.start(), m.end())


def _phrase_with_unit(note: dict, unit: str = "") -> str:
    """Keep the unit on the ranked amount ('$2.99/hr new allocations, ...')."""
    token = _ranked_token(note)
    phrase = note["phrase"]
    if not phrase.startswith(token):
        return phrase
    return token + unit + phrase[len(token):]


def annotate_price_text(text: str, row: dict, notes: list[dict] | None = None) -> str:
    """Replace the ranked $X.XX once with the two-tier phrase. Idempotent.

    If the cell already writes a unit next to the amount ('$2.99/hr'), the unit
    stays on the ranked price so existing '$X.XX/hr' parsers still read it.
    """
    note = note_for(row, notes)
    if not note or not text:
        return text
    phrase = note["phrase"]
    if phrase in text or _phrase_with_unit(note, "/hr") in text or _phrase_with_unit(note, "/mo") in text:
        return text
    found = _unit_and_span(text, note)
    if not found:
        return text
    unit, start, end = found
    return text[:start] + _phrase_with_unit(note, unit) + text[end:]


def annotate_price_html(text: str, row: dict, esc, notes: list[dict] | None = None) -> str:
    """Like annotate_price_text, but the phrase's labels link to their sources.

    `text` is a plain-text price cell (already escaped if needed). Source URLs
    and quotes are escaped. Existing suffixes after the ranked money are kept.
    """
    note = note_for(row, notes)
    if not note or not text:
        return text
    for unit in ("/hr", "/mo", "/GPU-hr", "/GPU-mo", ""):
        phrase = _phrase_with_unit(note, unit)
        if phrase in text:
            return text.replace(phrase, _phrase_html(note, esc, unit), 1)
    found = _unit_and_span(text, note)
    if not found:
        return text
    unit, start, end = found
    return text[:start] + _phrase_html(note, esc, unit) + text[end:]


def _phrase_html(note: dict, esc, unit: str = "") -> str:
    token = _ranked_token(note)
    parts = []
    for src in note.get("sources") or []:
        url = esc(src["url"])
        label = src["label"]
        if unit and label.startswith(token):
            label = token + unit + label[len(token):]
        label = esc(label)
        title_bits = []
        if src.get("quote"):
            title_bits.append(src["quote"])
        if src.get("checked_on"):
            title_bits.append(f"checked {src['checked_on']}")
        if src.get("published_on"):
            title_bits.append(f"published {src['published_on']}")
        title = esc(" — ".join(title_bits)) if title_bits else ""
        title_attr = f' title="{title}"' if title else ""
        parts.append(f'<a href="{url}" rel="noopener"{title_attr}>{label}</a>')
    return ", ".join(parts) if parts else esc(_phrase_with_unit(note, unit))


def source_urls(row: dict, notes: list[dict] | None = None) -> list[str]:
    note = note_for(row, notes)
    if not note:
        return []
    return [s["url"] for s in (note.get("sources") or []) if s.get("url")]
