"""Can the user apply? Combines the fields enrich.py parsed.

no: something the ad clearly states rules the user out (every reason is
listed). check: degree, language or US work authorization is unclear. The
posting is always kept either way.
"""

from scrapers.base import Posting


def unclear(p: Posting) -> list[str]:
    """What the ad leaves open, for the user or the agent to check."""
    checks = []
    if p.degree_req == "unknown":
        checks.append("degree")
    if p.posting_language == "unknown":
        checks.append("language")
    if p.start_hint == "asap":
        checks.append("start date")
    if p.region == "US" and p.sponsorship == "unknown":
        checks.append("US sponsorship")
    return checks


def assess(p: Posting) -> None:
    reasons = []
    if p.degree_req in ("masters", "phd"):
        reasons.append(f"degree: {p.degree_req}")
    if p.posting_language == "other":
        reasons.append("posting not in English or Italian")
    reasons += [f"requires {language}" for language in p.language_required]
    if p.summer_fit == "no":
        reasons.append("dates don't fit the summer")
    if p.region == "US":
        if p.sponsorship == "citizens_only":
            reasons.append("US citizens, residents or clearance only")
        elif p.sponsorship == "not_offered":
            reasons.append("no US visa sponsorship")

    p.ineligible_reasons = reasons
    p.eligible = "no" if reasons else "check" if unclear(p) else "yes"
