"""Stable identities shared by the CSV, the site and the EU queue Sheet."""

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Same list and same cleaning as internship-agent's scripts/filter.py, so one
# link gets one ID in both projects.
_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "ref"}
_ADZUNA_AD = re.compile(r"^(https?://[^/]*\badzuna\.[a-z.]+)/(?:land/ad|details)/(\d+)/?$")


def posting_key(link: str) -> str:
    """What makes two rows the same ad. Adzuna serves one ad as both
    /land/ad/ID and /details/ID; every other link is its own key.
    docs/queue.js has the same rule (postingKey)."""
    match = _ADZUNA_AD.match(link)
    return f"{match[1]}/details/{match[2]}" if match else link


def clean_url(url: str) -> str:
    s = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True)
             if k not in _TRACKING_PARAMS]
    return urlunsplit((s.scheme, s.netloc, s.path, urlencode(query), s.fragment))


def queue_id(link: str) -> str:
    """Row ID in the EU queue. Never recomputed there, so it survives the
    agent replacing apply_url with the employer's application link."""
    return hashlib.sha1(clean_url(posting_key(link)).encode()).hexdigest()[:16]
