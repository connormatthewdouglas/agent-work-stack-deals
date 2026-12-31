"""Shared allowlist of staged scheduler hashes in this repository."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def staged_scheduler_hashes() -> set[str]:
    docs = ROOT / "docs"
    if docs.is_symlink():
        return set()
    return {
        hashlib.sha256(path.read_bytes()).hexdigest()
        for path in ROOT.glob("docs/*/scheduler.py.patched")
        if path.is_file() and not path.is_symlink() and not path.parent.is_symlink()
    }
