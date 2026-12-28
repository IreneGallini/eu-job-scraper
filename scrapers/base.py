from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def retrying_session() -> requests.Session:
    """Session that retries connection resets, read timeouts and 429/5xx
    with exponential backoff (2s, 4s, 8s...). For paginated sources where a
    single flaky request would otherwise drop the whole company for a run."""
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(
        total=4,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=None,  # retry POST too: Workday's jobs search is read-only
    )))
    return session


@dataclass
class Posting:
    company: str
    role: str
    location: str
    link: str
    date_added: str
    source: str
    country: str = ""
    city: str = ""
    category: str = "unknown"
    priority: str = "normal"
    ats: str = ""
    first_seen: str = ""
    posted_date: str = ""
    last_seen: str = ""
    role_match: bool = True
    summer_program: bool = False
    duration_months: str = ""
    start_hint: str = ""
    summer_fit: str = "unknown"
    degree_req: str = "unknown"  # phd / masters / any / unknown
    # What this ad's own text says; degree_req may also use other ads for the
    # same company and role (enrich.reconcile_degrees).
    degree_parsed: str = "unknown"
    degree_evidence: str = ""  # the short phrase behind degree_req
    posting_language: str = "unknown"  # en / it / other / unknown
    language_required: list[str] = field(default_factory=list)  # besides English and Italian
    sponsorship: str = "unknown"  # US only: offered / not_offered / citizens_only / unknown
    region: str = "EU"  # EU / US
    eligible: str = "check"  # yes / check / no (eligibility.py)
    ineligible_reasons: list[str] = field(default_factory=list)
    enrich_version: int = 0  # enrich.ENRICH_VERSION that parsed this row
    # True once the description was fetched (or the source has none to
    # fetch); failed fetches are retried on later runs.
    described: bool = False
    # In-memory only (never written to the CSV): used by enrich.py to parse
    # duration/start/degree/language, then discarded.
    description: str = ""


class Scraper(ABC):
    @abstractmethod
    def get_postings(self) -> list[Posting]:
        ...

    def fetch_description(self, posting: Posting) -> str:
        """Fetch a posting's description text when the list endpoint didn't
        include it. Only called for new postings that already passed
        filtering, so it's a handful of requests per run at most."""
        return posting.description
