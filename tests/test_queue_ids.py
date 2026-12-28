import hashlib

import main
import queue_ids
from scrapers.base import Posting
from storage import site_data

LAND = "https://www.adzuna.it/land/ad/123"
DETAILS = "https://www.adzuna.it/details/123"


def _row(link, first_seen, last_seen):
    return Posting("Acme", "Stage Data", "Milan, Italy", link, "", "Adzuna",
                   first_seen=first_seen, last_seen=last_seen)


def test_both_adzuna_links_are_one_ad():
    assert queue_ids.posting_key(LAND) == queue_ids.posting_key(DETAILS) == DETAILS
    assert queue_ids.queue_id(LAND) == queue_ids.queue_id(DETAILS)
    other_country = "https://www.adzuna.de/details/123"
    assert queue_ids.queue_id(other_country) != queue_ids.queue_id(DETAILS)


def test_queue_id_follows_internship_agent():
    clean = "https://jobs.lever.co/acme/1?gh_jid=7"
    assert queue_ids.queue_id(clean + "&utm_source=x&ref=y") == hashlib.sha1(clean.encode()).hexdigest()[:16]


def test_stored_duplicates_merge():
    merged = main.merge_stored([
        _row(LAND, "2026-10-01", "2026-10-05"), _row(DETAILS, "2026-11-01", "2026-12-01")])
    [p] = merged.values()
    assert (p.link, p.first_seen, p.last_seen) == (DETAILS, "2026-10-01", "2026-12-01")


def test_site_json_carries_eligibility_and_queue_fields():
    p = _row(LAND, "2026-10-01", "2026-10-05")
    data = site_data._posting_json(p, True)
    assert data["queue_id"] == queue_ids.queue_id(DETAILS)
    assert data["apply_url"] == LAND
    assert data["eligible"] == "check"
    assert data["check"] == ["degree", "language"]
