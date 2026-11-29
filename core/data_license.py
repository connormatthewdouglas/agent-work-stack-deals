"""Data license for the published price and deal feeds (code is MIT, see LICENSE; data is CC BY 4.0, see LICENSE-DATA)."""

from . import repo_links as _rl  # REPO_LINKS flag: self-hosted or GitHub links
from .report_issue import form_live as _form_live

DATA_LICENSE = {
    "data": "CC-BY-4.0",
    "data_license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": "Lantern Works (https://thelanternworks.com)",
    "code": "MIT",
    "details": "https://thelanternworks.com/methodology/#license",
}

# T40: where to report a wrong price (public form + GitHub issue form; humans stay in the loop).
REPORT_ISSUE = {
    "url": "https://thelanternworks.com/report-price/",
    "issue_form": _rl.issue_url("template=wrong-price.yml"),
    "docs": _rl.file_url("docs/REPORT-WRONG-PRICE.md"),
}
if _rl.is_self():  # no GitHub issue form while the repo is hidden; the on-site page is "url"
    del REPORT_ISSUE["issue_form"]


def report_issue_note() -> str:
    """Public report_issue methodology line. Flag-off text is identical to main."""
    if not _rl.is_self():
        mid = "or the GitHub issue form in report_issue.issue_form; "
    elif _form_live():
        mid = "the form posts to the hosted worker; no GitHub account or email is required; "
    else:
        mid = ""
    return ("Report a wrong price: https://thelanternworks.com/report-price/ (" + mid +
            "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")


def __getattr__(name: str):
    # REPORT_ISSUE_NOTE is computed on attribute access, not at import, so a mid-process
    # LW_REPORT_FORM_LIVE flip is not frozen. REPORT_ISSUE itself is still a dict built
    # at import from the current repo-link mode.
    if name == "REPORT_ISSUE_NOTE":
        return report_issue_note()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
