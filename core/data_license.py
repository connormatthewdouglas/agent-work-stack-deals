"""Data license for the published price and deal feeds (code is MIT, see LICENSE; data is CC BY 4.0, see LICENSE-DATA)."""

from . import repo_links as _rl  # REPO_LINKS flag: self-hosted or GitHub links

DATA_LICENSE = {
    "data": "CC-BY-4.0",
    "data_license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": "Lantern Works (https://thelanternworks.com)",
    "code": "MIT",
    "details": "https://thelanternworks.com/methodology/#license",
}


def report_issue() -> dict:
    """Where to report a wrong price. Rebuilt on each call so it follows the current REPO_LINKS mode."""
    out = {
        "url": "https://thelanternworks.com/report-price/",
        "docs": _rl.file_url("docs/REPORT-WRONG-PRICE.md"),
    }
    if not _rl.is_self():
        out["issue_form"] = _rl.issue_url("template=wrong-price.yml")
    return out


def report_issue_note() -> str:
    return ("Report a wrong price: https://thelanternworks.com/report-price/ ("
            + ("or the GitHub issue form in report_issue.issue_form; " if not _rl.is_self() else "")
            + "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")


def __getattr__(name: str):
    # REPORT_ISSUE / REPORT_ISSUE_NOTE stay importable by name but are computed at lookup time.
    if name == "REPORT_ISSUE":
        return report_issue()
    if name == "REPORT_ISSUE_NOTE":
        return report_issue_note()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
