#!/usr/bin/env python3
"""Hard-gate whole-feed integrity: parseable gpu-prices.json, required keys, no row-count collapse.

Does not assert any vendor's live price. validate_feed.py remains the deals.json publish gate.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.vendor_isolation import (  # noqa: E402
    DEFAULT_MIN_RATES,
    DEFAULT_MIN_RATIO,
    check_feed_integrity,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pre", required=True, help="PRE git commit or a directory of last-good files")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--min-ratio", type=float, default=DEFAULT_MIN_RATIO)
    ap.add_argument("--min-rates", type=int, default=DEFAULT_MIN_RATES)
    ap.add_argument("--feed", default="api/v1/gpu-prices.json")
    args = ap.parse_args(argv)
    problems = check_feed_integrity(
        Path(args.root), args.pre, min_ratio=args.min_ratio, min_rates=args.min_rates, feed_rel=args.feed,
    )
    if problems:
        print("FEED INTEGRITY FAIL")
        for p in problems:
            print(f"- {p}")
        return 3
    print("FEED INTEGRITY OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
