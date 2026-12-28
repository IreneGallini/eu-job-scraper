import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import yaml

import config
import eligibility
import enrich
import filters
from queue_ids import posting_key
from scrapers.simplify_github import SimplifyGitHubScraper
from scrapers.greenhouse import GreenhouseScraper
from scrapers.lever import LeverScraper
from scrapers.ashby import AshbyScraper
from scrapers.workday import WorkdayScraper
from scrapers.smartrecruiters import SmartRecruitersScraper
from scrapers.personio import PersonioScraper
from scrapers.workable import WorkableScraper
from scrapers.teamtailor import TeamtailorScraper
from scrapers.amazon import AmazonScraper
from scrapers.adzuna import AdzunaScraper
from storage.csv_store import load_all_postings, save_all_postings, today
from storage.readme_table import write_postings_table
from storage.site_data import write_site_data

_LAST_COUNTS_PATH = "last_run_counts.json"
_MAX_DESCRIPTION_FETCHES = 500

_ATS_BUILDERS = {
    "greenhouse": lambda c: GreenhouseScraper(c["slug"], c["name"], c["category"], c["priority"]),
    "lever": lambda c: LeverScraper(
        c["slug"], c["name"], c["category"], c["priority"], host=c.get("host", "api.lever.co")
    ),
    "ashby": lambda c: AshbyScraper(c["slug"], c["name"], c["category"], c["priority"]),
    "workday": lambda c: WorkdayScraper(
        c["tenant"], c["wd_host"], c["site"], c.get("search_text", "intern"),
        c["name"], c["category"], c["priority"],
    ),
    "smartrecruiters": lambda c: SmartRecruitersScraper(
        c["company_identifier"], c["name"], c["category"], c["priority"]
    ),
    "personio": lambda c: PersonioScraper(
        c["slug"], c["name"], c["category"], c["priority"],
        host_suffix=c.get("host_suffix", "jobs.personio.de"),
    ),
    "workable": lambda c: WorkableScraper(c["slug"], c["name"], c["category"], c["priority"]),
    "teamtailor": lambda c: TeamtailorScraper(c["slug"], c["name"], c["category"], c["priority"]),
    "amazon": lambda c: AmazonScraper(
        c["name"], c["category"], c["priority"], search_text=c.get("search_text", "intern")
    ),
}


def load_companies() -> list[dict]:
    if not os.path.exists(config.COMPANIES_YAML_PATH):
        return []
    with open(config.COMPANIES_YAML_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f) or []


def adzuna_due() -> bool:
    """Adzuna's free tier (2,500 requests/month) only stretches to one run a
    day: the 00:00 UTC cron run (hour < 6 tolerates a late-starting job), or
    any run with ADZUNA_FORCE=1."""
    if not (config.ADZUNA_APP_ID and config.ADZUNA_APP_KEY):
        return False
    return config.ADZUNA_FORCE or datetime.now(timezone.utc).hour < 6


def build_scrapers(companies: list[dict]) -> list:
    scrapers = [SimplifyGitHubScraper(config.SIMPLIFY_README_URL)]
    if adzuna_due():
        scrapers.append(AdzunaScraper(
            config.ADZUNA_APP_ID, config.ADZUNA_APP_KEY,
            config.ADZUNA_MAX_PAGES_PER_QUERY, config.ADZUNA_MAX_REQUESTS,
        ))

    for company in companies:
        ats = company.get("ats")
        builder = _ATS_BUILDERS.get(ats)
        if builder is None:
            print(f"WARNING: unknown ats '{ats}' for company '{company.get('name')}', skipping.")
            continue
        scraper = builder(company)
        scraper.summer_program = bool(company.get("summer_program", False))
        scrapers.append(scraper)

    return scrapers


def _source_name(scraper) -> str:
    return getattr(scraper, "company_name", None) or type(scraper).__name__


def _scrape(scraper):
    """Run one scraper; None on failure (one failing source doesn't kill the run)."""
    started = time.monotonic()
    try:
        postings = scraper.get_postings()
    except Exception as e:
        print(f"ERROR: {_source_name(scraper)} failed after {time.monotonic() - started:.0f}s: {e}", file=sys.stderr)
        return None
    scraper.elapsed = time.monotonic() - started
    return postings


def _describe(p, scraper) -> bool:
    """Fill p.description via the source's detail endpoint if the list
    response didn't include it. False if the fetch failed."""
    if p.description or scraper is None:
        return True
    try:
        p.description = scraper.fetch_description(p)
        return True
    except Exception as e:
        print(f"WARNING: description fetch failed for {p.link}: {e}", file=sys.stderr)
        return False


def needs_enrichment(p) -> bool:
    """Never described, or parsed by an older version of enrich.py."""
    return not p.described or p.enrich_version != enrich.ENRICH_VERSION


def refresh(existing, p, run_date: str) -> None:
    """Update a stored posting with what the source says now, keeping
    first_seen and the parsed enrichment fields."""
    # role_match comes from the title alone here; for a data-entry title it
    # also depends on the text (enrich.py), so keep the stored answer.
    if existing.role != p.role or not filters.is_data_entry(p.role):
        existing.role_match = p.role_match
    existing.link = p.link
    existing.role = p.role
    existing.location, existing.city, existing.country = p.location, p.city, p.country
    existing.summer_program = p.summer_program
    existing.posted_date = p.posted_date or existing.posted_date
    existing.last_seen = run_date
    existing.description = p.description


def merge_stored(postings: list) -> dict:
    """Stored rows by posting_key. An ad saved under both Adzuna link forms
    becomes one row: the most recently seen one, with the earliest first_seen."""
    merged = {}
    for p in postings:
        key = posting_key(p.link)
        other = merged.get(key)
        if other is not None:
            first_seen = min(p.first_seen, other.first_seen)
            p = max(other, p, key=lambda row: row.last_seen)
            p.first_seen = first_seen
        merged[key] = p
    return merged


def enrich_postings(to_enrich: list, scraper_for_link: dict) -> None:
    """Describe and parse postings. Only ones that need a detail fetch are
    capped (so a flaky source or a new ENRICH_VERSION can't trigger thousands
    of requests in one run); the rest keep needs_enrichment() true and are
    picked up by later runs."""
    have_text = [p for p in to_enrich if p.description]
    need_fetch = [p for p in to_enrich if not p.description]
    batch = have_text + need_fetch[:_MAX_DESCRIPTION_FETCHES]
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = list(pool.map(lambda p: _describe(p, scraper_for_link.get(p.link)), batch))
    for p, ok in zip(batch, fetched):
        if ok:
            p.described = True
            enrich.enrich(p)
        elif not p.described:
            # New posting without its text: parse the title for now, retry
            # next run. (Already described rows keep their earlier values.)
            enrich.enrich(p)
    print(
        f"Enriched {sum(fetched)} posting(s) ({len(batch) - sum(fetched)} description "
        f"fetch(es) failed, {len(to_enrich) - len(batch)} left for later runs)."
    )


def drop_cross_source_duplicates(eligible: list, stored: dict) -> list:
    """Drop Adzuna postings for jobs already listed by another source (this
    run or stored): the ATS copy has the direct link and full description."""
    # (title, city) -> companies listing it. Adzuna's employer names differ
    # from ours ("Palantir Technologies"), hence same_company, and Adzuna
    # often only knows the region, so a city-less posting matches any city.
    seen: dict[tuple[str, str], set[str]] = {}
    for p in list(eligible) + list(stored.values()):
        if p.source != "Adzuna":
            company, title, city = filters.dedup_key(p)
            seen.setdefault((title, city), set()).add(company)
            seen.setdefault((title, ""), set()).add(company)

    def duplicate(p) -> bool:
        company, title, city = filters.dedup_key(p)
        return any(filters.same_company(company, c) for c in seen.get((title, city), ()))

    kept = [p for p in eligible if p.source != "Adzuna" or not duplicate(p)]
    dropped = len(eligible) - len(kept)
    if dropped:
        print(f"Dropped {dropped} Adzuna posting(s) already listed by another source.")
    return kept


def apply_watchlist_metadata(postings: list, companies: list[dict]) -> None:
    """Aggregator postings from a watchlist company get its category,
    priority and summer_program, same as the company's own ATS postings."""
    by_name = {filters.normalize_company(c.get("name", "")): c for c in companies}
    for p in postings:
        if p.source != "Adzuna":
            continue
        name = filters.normalize_company(p.company)
        company = by_name.get(name) or next(
            (c for key, c in by_name.items() if filters.same_company(name, key)), None
        )
        if company:
            p.category = company.get("category", p.category)
            p.priority = company.get("priority", p.priority)
            p.summer_program = bool(company.get("summer_program", False))


def load_last_counts() -> dict:
    if not os.path.exists(_LAST_COUNTS_PATH):
        return {}
    with open(_LAST_COUNTS_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_last_counts(counts: dict) -> None:
    with open(_LAST_COUNTS_PATH, "w", encoding="utf-8") as f:
        json.dump(counts, f, indent=2, sort_keys=True)


def main() -> None:
    companies = load_companies()
    scrapers = build_scrapers(companies)
    last_counts = load_last_counts()

    all_postings = []
    scraper_for_link = {}
    current_counts = {}
    # Sources are independent network calls; fetch them concurrently, then
    # process results in watchlist order so the log stays readable.
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_scrape, scrapers))
    for scraper, postings in zip(scrapers, results):
        source_name = _source_name(scraper)
        if postings is None:
            continue

        for p in postings:
            p.summer_program = getattr(scraper, "summer_program", False)
            scraper_for_link[p.link] = scraper
        print(f"{source_name}: {len(postings)} posting(s) ({scraper.elapsed:.0f}s).")
        current_counts[source_name] = len(postings)
        if len(postings) == 0 and last_counts.get(source_name, 0) > 0:
            print(
                f"WARNING: {source_name} previously returned "
                f"{last_counts[source_name]} posting(s), now returns 0 — "
                "possible scraper breakage.",
                file=sys.stderr,
            )
        all_postings.extend(postings)

    # Adzuna only runs once a day; carry its count forward on other runs so
    # the breakage warning compares like with like.
    if "Adzuna" in last_counts and not any(isinstance(s, AdzunaScraper) for s in scrapers):
        current_counts["Adzuna"] = last_counts["Adzuna"]
    for scraper in scrapers:
        if isinstance(scraper, AdzunaScraper):
            print(f"Adzuna: {scraper.requests_made} API request(s) used.")
    save_last_counts(current_counts)

    if not all_postings:
        print("ERROR: No postings fetched from any source.", file=sys.stderr)
        sys.exit(1)

    print(f"Found {len(all_postings)} total postings across all sources.")

    eligible = list({posting_key(p.link): p for p in filters.filter_and_tag(all_postings)}.values())
    apply_watchlist_metadata(eligible, companies)
    print(
        f"{len(eligible)} internship(s) in eligible locations "
        f"({sum(p.role_match for p in eligible)} in target roles)."
    )

    stored = merge_stored(load_all_postings(config.CSV_PATH))
    eligible = drop_cross_source_duplicates(eligible, stored)
    run_date = today()
    new_count = 0
    to_enrich = []  # new postings first, then retries and outdated rows
    outdated = []
    for p in eligible:
        existing = stored.get(posting_key(p.link))
        if existing is None:
            p.first_seen = p.last_seen = run_date
            stored[posting_key(p.link)] = p
            new_count += 1
            to_enrich.append(p)
            continue
        refresh(existing, p, run_date)
        if needs_enrichment(existing):
            outdated.append(existing)
    print(f"{new_count} new posting(s) since last run.")
    enrich_postings(to_enrich + outdated, scraper_for_link)

    all_stored = list(stored.values())
    enrich.reconcile_degrees(all_stored)
    for p in all_stored:
        eligibility.assess(p)
    print("Target roles: " + ", ".join(
        f"{n} {value}" for value, n in Counter(p.eligible for p in all_stored if p.role_match).items()
    ))
    save_all_postings(config.CSV_PATH, all_stored)
    write_postings_table(config.README_PATH, all_stored)
    write_site_data(config.DOCS_DIR, all_stored, config.OUTREACH_YAML_PATH)
    print(
        f"Saved {len(all_stored)} posting(s) to {config.CSV_PATH}; "
        f"updated {config.README_PATH} and {config.DOCS_DIR}/."
    )


if __name__ == "__main__":
    main()
