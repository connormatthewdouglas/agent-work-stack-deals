"""P104 (Brain #1918/#1924, gavinagent): commitment length of reserved rows, read only from an explicit label.

term_months is parsed only from strict label patterns ("6-month commitment", "3 Month (reserved, ...)"). Anything else is
null with term_null_reason. No term end date is derived: no contract start is known, so none is invented.
"""
from __future__ import annotations

import re

# "6-month commitment" / "6 month commitment" (Civo, and CloudRift's older held labels)
_COMMIT = re.compile(r"^\s*(\d{1,2})[- ]month commitment\s*$", re.I)
# "3 Month (reserved, \"3 mo\")" (CloudRift)
_MONTH_RESERVED = re.compile(r"^\s*(\d{1,2}) Month \(reserved\b.*\)\s*$")


def term_fields(tier: str | None) -> dict:
    """-> {term_months, term_basis, term_null_reason} for a reserved row's tier label."""
    t = tier or ""
    for rx, basis in ((_COMMIT, "tier_label_month_commitment"), (_MONTH_RESERVED, "tier_label_month_reserved")):
        m = rx.match(t)
        if m and int(m.group(1)) > 0:
            return {"term_months": int(m.group(1)), "term_basis": basis, "term_null_reason": None}
    reason = "term_not_stated" if not re.search(r"\d+\s*[- ]?\s*(month|mo\b|year)", t, re.I) else "term_not_parsed"
    return {"term_months": None, "term_basis": None, "term_null_reason": reason}
