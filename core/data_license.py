"""Data license for the published price and deal feeds (code is MIT, see LICENSE; data is CC BY 4.0, see LICENSE-DATA)."""

from . import repo_links as _rl  # REPO_LINKS flag: self-hosted or GitHub links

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
REPORT_ISSUE_NOTE = ("Report a wrong price: https://thelanternworks.com/report-price/ (" + ("or the GitHub issue form in report_issue.issue_form; " if not _rl.is_self() else "the form posts to the hosted worker; no GitHub account or email is required; ") +
                     "agents see report_issue.docs). MCP results carry a prefilled report_issue_url per row.")
