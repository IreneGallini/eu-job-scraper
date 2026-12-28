"""Degree, language, role and eligibility rules, in English, Italian, French and German."""

import pytest

import eligibility
import enrich
import filters
import main
from scrapers.base import Posting
from storage.csv_store import load_all_postings, save_all_postings


def _posting(**overrides) -> Posting:
    base = dict(
        company="X", role="Software Engineering Intern", location="Madrid, Spain",
        link="https://example.com/1", date_added="", source="test", country="Spain",
    )
    base.update(overrides)
    return Posting(**base)


# ---------- degree ----------

@pytest.mark.parametrize("text", [
    # English
    "You are pursuing a Master in Computer Science",
    "Currently enrolled in an MS or PhD program",
    "MS or PhD in Statistics",
    "Master's students only",
    "Bachelor's required, Master's students only",
    "You have completed your Bachelor's degree and are enrolled in a Master's programme",
    "MSc student in Bioinformatics",
    # Italian
    "Cerchiamo laureati magistrali in Informatica",
    "Laureandi magistrali in ingegneria",
    "Laureandi o neolaureati magistrali",
    "Laurea specialistica in Statistica",
    "Laurea magistrale in Data Science",
    # French
    "Formation Bac+5 en informatique",
    "De formation Bac +4/5, école d'ingénieur",
    "Stage de fin d'études en data science",
    "Stage PFE - Développeur Python",
    "Étudiant en Master 2 informatique",
    # German
    "Du bist im Masterstudium der Informatik",
    "Nur Masterstudierende",
    "Abgeschlossenes Bachelorstudium und laufendes Masterstudium",
    "Internship: Sports Analytics from 3D Video (Master)",
    # SimplifyJobs legend: advanced degree required
    "Software Engineer Intern 🎓",
])
def test_degree_masters(text):
    assert enrich.degree_req(text) == "masters"


@pytest.mark.parametrize("text", [
    # English
    "Bachelor's or Master's degree in Computer Science",
    "Pursuing a BS/MS in Computer Science",
    "Pursuing a Bachelor's, Master's or PhD in a technical field",
    "Currently pursuing a Bachelor's degree. A Master's is a plus.",
    "Undergraduate students in Chemistry",
    "Bachelor's or Master's students only",
    # Italian
    "Laurea triennale o magistrale in Informatica",
    "Laureandi triennali/magistrali",
    "Laurea triennale in Chimica",
    # French
    "Étudiant de niveau Bac+3 à Bac+5",
    "Formation Bac+3 minimum",
    "Étudiant en licence ou master",
    # German
    "Studium (Bachelor/Master) der Informatik",
    "Bachelor- oder Masterstudium der Informatik",
    "Laufendes Bachelorstudium der Chemie",
])
def test_degree_any(text):
    assert enrich.degree_req(text) == "any"


@pytest.mark.parametrize("text", [
    "Laurea in Informatica",
    "Laurea o Master in Informatica",
    "Scrum Master experience",
    "Experience with MS Office and MS SQL",
    "Owner of master data management",
    "You will work with PhD researchers",
    "A Master's degree is preferred",
    "Completed Bachelor's degree",  # the user graduates in 2028: unclear, not a yes
    "École d'ingénieur ou université",
    "Studium der Informatik",
    "Piano triennale di sviluppo",
    "Gap year zwischen Bachelor und Master",
    # Found in real postings
    "This is a team internship. It is not open to MBA students.",
    "Please send your transcripts (high school, bachelor and master) and a motivation letter",
    "",
])
def test_degree_unknown(text):
    assert enrich.degree_req(text) == "unknown"


@pytest.mark.parametrize("text", [
    "PhD candidate in chemistry", "Enrolled in a PhD program",
    "Dottorato in chimica", "Doktorand der Informatik", "Doctorant en chimie",
])
def test_degree_phd(text):
    assert enrich.degree_req(text) == "phd"


def test_degree_evidence_is_the_short_phrase():
    text = "We build things. " * 30 + "You hold a Bachelor's or Master's degree in CS. " + "More text. " * 30
    req, evidence = enrich.parse_degree(text)
    assert req == "any"
    assert "Bachelor's or Master's" in evidence
    assert len(evidence) <= 120
    assert enrich.parse_degree("nothing here") == ("unknown", "")


def _degree(link, parsed, role="Data Intern (m/w/d)", company="Acme GmbH", version=enrich.ENRICH_VERSION):
    return _posting(link=link, role=role, company=company, degree_parsed=parsed, degree_req=parsed,
                    degree_evidence=parsed and f"says {parsed}", enrich_version=version)


def test_known_degree_fills_unknown_for_same_company_and_role():
    a, b = _degree("a", "masters"), _degree("b", "unknown", role="Data Intern", company="ACME")
    other = _degree("c", "unknown", role="Chemistry Intern")
    enrich.reconcile_degrees([a, b, other])
    assert (b.degree_req, b.degree_parsed) == ("masters", "unknown")
    assert "says masters" in b.degree_evidence
    assert other.degree_req == "unknown"


def test_conflicting_degrees_become_unknown_and_stay_so_on_rerun():
    rows = [_degree("a", "masters"), _degree("b", "any"), _degree("c", "unknown")]
    for _ in range(2):
        enrich.reconcile_degrees(rows)
        assert [p.degree_req for p in rows] == ["unknown"] * 3
    # Once the conflicting ad is gone, the remaining one counts again.
    enrich.reconcile_degrees([rows[0], rows[2]])
    assert [rows[0].degree_req, rows[2].degree_req] == ["masters", "masters"]


def test_degrees_from_the_old_parser_are_kept_but_not_shared():
    old, new = _degree("a", "masters", version=0), _degree("b", "unknown")
    enrich.reconcile_degrees([old, new])
    assert (old.degree_req, new.degree_req) == ("masters", "unknown")


# ---------- language ----------

EN = "You will work with our team on the data platform and you will learn how we build software for the customers."
IT = "Il candidato lavorerà con il nostro team della piattaforma dati e si occuperà dello sviluppo di software per i clienti."
NO = "Du er student og ønsker å jobbe med teknologi hos oss, og du får muligheten til å lære av et team som er til for deg."
FR = "Vous travaillez avec notre équipe sur la plateforme de données et vous développez des logiciels pour nos clients."
DE = "Du arbeitest mit unserem Team an der Datenplattform und entwickelst Software für unsere Kunden, die wir nicht kennen."


@pytest.mark.parametrize("title, description, expected", [
    ("Software Engineering Intern", EN, "en"),
    ("Stage Software Engineer", EN, "en"),       # "Stage" doesn't make it Italian/French
    ("Praktikum Data Science", EN, "en"),        # "Praktikum" doesn't make it German
    ("Internship Data Science", IT, "it"),
    ("Data Science Intern", FR, "other"),
    ("Data Science Intern", DE, "other"),
    ("Summer Internship", NO, "other"),
    ("Stage Data Analyst", "", "unknown"),
    ("Praktikum", "", "unknown"),
    ("Intern", f"{EN} {DE}", "unknown"),         # bilingual ad
])
def test_posting_language(title, description, expected):
    assert enrich.posting_language(title, description) == expected


@pytest.mark.parametrize("text, expected", [
    ("Fluent in German and English", ["German"]),
    ("German is required", ["German"]),
    ("German (C1) and French (B2)", ["French", "German"]),
    ("Sehr gute Deutschkenntnisse in Wort und Schrift", ["German"]),
    ("Fließend Deutsch und Englisch", ["German"]),
    ("Vous parlez couramment français et anglais", ["French"]),
    ("Français courant exigé", ["French"]),
    ("Ottima conoscenza della lingua tedesca", ["German"]),
    ("Buona conoscenza del francese parlato e scritto", ["French"]),
    ("Good communication skills in Portuguese and English", ["Portuguese"]),
    ("Good command of Portuguese and English", ["Portuguese"]),
    ("Familiarity with Portuguese labor laws", []),
    ("Buona conoscenza del francese e/o di un'ulteriore lingua straniera", []),
    ("Fluent English required, German is a plus", []),
    ("German is a plus", []),
    ("Spanish proficiency (B2+) valued", []),
    ("Nice to have: French", []),
    ("Deutschkenntnisse sind von Vorteil", []),
    ("Le français est un plus", []),
    ("Gradita la conoscenza del tedesco", []),
    ("Fluent in German or English", []),
    ("Fließend Deutsch oder Englisch", []),
    ("German is not required", []),
    ("Fluent in English and Italian", []),
    ("Ottima conoscenza dell'inglese", []),
    ("We are a strong German engineering company", []),
    ("Our French office is in Paris", []),
    ("Fluent in English and one other European language such as French", []),
])
def test_language_required(text, expected):
    assert enrich.language_required(text) == expected


def test_list_items_are_not_run_together():
    html = "<ul><li>Fluent in English</li><li>Interest in the German market</li></ul>"
    assert enrich.language_required(enrich.strip_html(html)) == []


# ---------- summer dates ----------

@pytest.mark.parametrize("text", ["start as soon as possible", "inizio immediato", "ab sofort", "dès que possible"])
def test_immediate_start_is_not_a_no(text):
    assert enrich.parse_start_hint(text) == "asap"
    assert enrich.summer_fit(None, "asap") == "unknown"


@pytest.mark.parametrize("text, months", [
    ("24 weeks of fully paid parental leave", None),
    ("16 weeks of paid leave for primary carers and 12 weeks for supporting carers", None),
    ("conseguire entro 6 mesi una Laurea", None),
    ("In the last 6 months we doubled our team", None),
    ("24 weeks of paid leave. Duration: 3 months", 3),
])
def test_other_time_spans_are_not_the_internship_duration(text, months):
    assert enrich.parse_duration(text) == months


# ---------- role ----------

@pytest.mark.parametrize("title, text, shown", [
    ("Data Entry / Data Analyst Intern", "Type invoices into the system", False),
    ("Stage inserimento dati e analisi dati", "Archiviazione documenti", False),
    ("Stage Back Office - Data Analyst", "Supporto amministrativo", False),
    ("Data Entry / Data Analyst Intern", "Build SQL reports", True),
    ("Stage Back Office - Data Analyst", "Uso di Power BI", True),
    ("Data Analyst Intern", "Dashboards", True),
])
def test_pure_data_entry_is_hidden(title, text, shown):
    p = _posting(role=title, description=text)
    enrich.enrich(p)
    assert p.role_match is shown


# ---------- US work authorization ----------

@pytest.mark.parametrize("text, expected", [
    ("Must be a U.S. citizen", "citizens_only"),
    ("US citizenship is required", "citizens_only"),
    ("Must be a US citizen or permanent resident", "citizens_only"),
    ("Active Secret clearance required", "citizens_only"),
    ("Ability to obtain a security clearance", "citizens_only"),
    ("Software Intern 🇺🇸", "citizens_only"),
    ("We do not offer visa sponsorship", "not_offered"),
    ("Must be authorized to work in the US without sponsorship now or in the future", "not_offered"),
    ("Software Intern 🛂", "not_offered"),
    ("Visa sponsorship is available", "offered"),
    ("CPT/OPT candidates welcome", "offered"),
    ("Must be authorized to work in the United States", "unknown"),
    ("All applicants considered without regard to citizenship or national origin", "unknown"),
    ("", "unknown"),
])
def test_sponsorship(text, expected):
    assert enrich.sponsorship(text) == expected


# ---------- eligibility ----------

def _assessed(**fields):
    base = dict(degree_req="any", posting_language="en", summer_fit="unknown")
    p = _posting(**{**base, **fields})
    eligibility.assess(p)
    return p.eligible, p.ineligible_reasons


def test_eligible_yes():
    assert _assessed() == ("yes", [])
    assert _assessed(posting_language="it", summer_fit="yes") == ("yes", [])


@pytest.mark.parametrize("fields, reason", [
    ({"degree_req": "masters"}, "degree: masters"),
    ({"degree_req": "phd"}, "degree: phd"),
    ({"posting_language": "other"}, "posting not in English or Italian"),
    ({"language_required": ["German"]}, "requires German"),
    ({"summer_fit": "no"}, "dates don't fit the summer"),
    ({"region": "US", "sponsorship": "citizens_only"}, "US citizens, residents or clearance only"),
    ({"region": "US", "sponsorship": "not_offered"}, "no US visa sponsorship"),
])
def test_eligible_no(fields, reason):
    assert _assessed(**fields) == ("no", [reason])


def test_every_reason_is_listed():
    _, reasons = _assessed(degree_req="phd", language_required=["French", "German"], summer_fit="no")
    assert reasons == ["degree: phd", "requires French", "requires German", "dates don't fit the summer"]


@pytest.mark.parametrize("fields", [
    {"degree_req": "unknown"},
    {"posting_language": "unknown"},
    {"region": "US"},
    {"start_hint": "asap"},
])
def test_unclear_is_check_never_no(fields):
    assert _assessed(**fields) == ("check", [])


def test_us_rules_do_not_apply_in_europe():
    assert _assessed(sponsorship="not_offered") == ("yes", [])


# ---------- storage and re-parsing ----------

def test_csv_round_trip_keeps_classification(tmp_path):
    path = str(tmp_path / "p.csv")
    p = _posting(description=f"{EN} Fluent German and French required. Master's students only.")
    enrich.enrich(p)
    eligibility.assess(p)
    save_all_postings(path, [p])
    [back] = load_all_postings(path)
    for field in ("degree_req", "degree_parsed", "degree_evidence", "posting_language", "language_required",
                  "sponsorship", "eligible", "ineligible_reasons", "enrich_version"):
        assert getattr(back, field) == getattr(p, field), field
    assert back.language_required == ["French", "German"]


def test_old_csv_rows_keep_their_degree(tmp_path):
    path = tmp_path / "old.csv"
    path.write_text("company,role,location,link,date_found,source,degree_req,described\n"
                    "X,Intern,Rome,l1,2026-09-01,test,masters,true\n")
    [p] = load_all_postings(str(path))
    assert (p.degree_req, p.degree_parsed, p.enrich_version) == ("masters", "masters", 0)


class _Source:
    def __init__(self, text=None):
        self.text = text

    def fetch_description(self, posting):
        if self.text is None:
            raise OSError("down")
        return self.text


def test_outdated_rows_are_reparsed_even_past_the_fetch_cap(monkeypatch):
    monkeypatch.setattr(main, "_MAX_DESCRIPTION_FETCHES", 2)
    rows = [_posting(link=str(i), described=True) for i in range(3)]
    source = _Source("Master's students only")
    main.enrich_postings([p for p in rows if main.needs_enrichment(p)], {p.link: source for p in rows})
    left = [p for p in rows if main.needs_enrichment(p)]
    assert len(left) == 1
    main.enrich_postings(left, {p.link: source for p in rows})
    assert not any(main.needs_enrichment(p) for p in rows)
    assert {p.degree_req for p in rows} == {"masters"}


def test_failed_fetch_keeps_earlier_values_and_retries():
    p = _posting(described=True, degree_req="masters", degree_parsed="masters", summer_fit="no")
    main.enrich_postings([p], {p.link: _Source()})
    assert (p.degree_req, p.summer_fit) == ("masters", "no")
    assert main.needs_enrichment(p)


def test_hidden_data_entry_row_stays_hidden_on_refresh():
    stored = _posting(role="Data Entry / Data Analyst Intern", role_match=False)
    fresh = _posting(role="Data Entry / Data Analyst Intern", role_match=True)
    main.refresh(stored, fresh, "2026-12-28")
    assert stored.role_match is False
    assert stored.last_seen == "2026-12-28"
