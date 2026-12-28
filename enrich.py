"""Parse duration, start timing, summer fit, degree, language and US work
authorization out of a posting's title + description (English and Italian
first, plus the French / German / Spanish terms those ads use).

The user is a Bachelor's student (graduating May 2028), speaks English and
Italian, and is available mid-May to early September. Rule for every parser
here: when the text is unclear, say so ("unknown") instead of guessing —
eligibility.py turns unknown into "check", never "no".
"""

import html
import re

import filters
from scrapers.base import Posting

# Bump when any parser here changes: open rows parsed by an older version are
# parsed again (see main.needs_enrichment).
ENRICH_VERSION = 1

_TAG_RE = re.compile(r"<[^>]+>")

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "un": 1, "uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
    "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_MONTH_UNITS = r"(?:months?|mesi|mese|monate?n?|mois|meses?)"
_WEEK_UNITS = r"(?:weeks?|settimane|settimana|wochen|woche|semaines?|semanas?)"
# "3 months", "3-6 months", "6-month", "sei mesi", "durata: 6 mesi"
_DURATION_RE = re.compile(
    rf"\b{_NUM}(?:\s*(?:-|–|to|a|bis)\s*{_NUM})?\s*-?\s*({_MONTH_UNITS}|{_WEEK_UNITS})\b",
    re.IGNORECASE,
)
# Durations that describe required experience, not the internship itself.
_EXPERIENCE_AFTER_RE = re.compile(
    r"^\W{0,3}(?:of\s+)?(?:relevant\s+|professional\s+|work\s+)?(?:experience|esperienza|erfahrung)|"
    r"^\s+(?:of\s+)?(?:\w+\s+){0,4}leave\b|^\s+for\s+(?:primary|secondary|supporting)\b",
    re.IGNORECASE,
)
# "within 6 months", "in the last 6 months"
_OTHER_SPAN_BEFORE_RE = re.compile(
    r"\b(?:within|last|past|every|entro|ultimi|ogni|innerhalb(?: von)?|letzten|derniers|sous)\s+(?:\d+\s*/\s*)?$", re.IGNORECASE
)

_MONTHS = {
    "january": 1, "jan": 1, "gennaio": 1, "januar": 1, "janvier": 1, "enero": 1,
    "february": 2, "feb": 2, "febbraio": 2, "februar": 2, "février": 2, "febrero": 2,
    "march": 3, "mar": 3, "marzo": 3, "märz": 3, "mars": 3,
    "april": 4, "apr": 4, "aprile": 4, "avril": 4, "abril": 4,
    "may": 5, "maggio": 5, "mai": 5, "mayo": 5,
    "june": 6, "jun": 6, "giugno": 6, "juni": 6, "juin": 6, "junio": 6,
    "july": 7, "jul": 7, "luglio": 7, "juli": 7, "juillet": 7, "julio": 7,
    "august": 8, "aug": 8, "agosto": 8, "août": 8,
    "september": 9, "sep": 9, "sept": 9, "settembre": 9, "septembre": 9, "septiembre": 9,
    "october": 10, "oct": 10, "ottobre": 10, "oktober": 10, "octobre": 10, "octubre": 10,
    "november": 11, "nov": 11, "novembre": 11, "noviembre": 11,
    "december": 12, "dec": 12, "dicembre": 12, "dezember": 12, "décembre": 12, "diciembre": 12,
}
_MONTH_ABBREV = {
    1: "jan", 2: "feb", 3: "mar", 4: "apr", 5: "may", 6: "jun",
    7: "jul", 8: "aug", 9: "sep", 10: "oct", 11: "nov", 12: "dec",
}
_MONTH_NAMES = r"(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")"
_START_RE = re.compile(
    r"\b(?:start(?:ing)?(?:\s+date)?|begin(?:ning|s)?|inizio|data di inizio|"
    r"a partire da|beginn|ab|début|à partir de|from|dal|da|comienzo|"
    r"fecha de (?:ingreso|inicio|incorporación)|incorporación)\b"
    rf"\W{{0,3}}(?:in\s+|di\s+|im\s+|en\s+|early\s+|mid[-\s]|late\s+|inizio\s+|metà\s+)?{_MONTH_NAMES}\b"
    # "start date may vary" is the modal verb, not the month
    r"(?!\s+(?:be|vary|change|differ|also|depend|require|include))",
    re.IGNORECASE,
)
_SUMMER_RE = re.compile(
    r"\bsummer\s+(?:intern|internship|internships|program|programme|analyst|student|20\d\d)\b|"
    r"\bstage\s+estivo\b|\btirocinio\s+estivo\b|\bsommerpraktikum\b|"
    r"\bstage\s+d['’]été\b|\bprácticas\s+de\s+verano\b|\bestate\s+20\d\d\b",
    re.IGNORECASE,
)
_ASAP_RE = re.compile(
    r"\b(?:asap|as soon as possible|immediately|immediate start|il prima possibile|"
    r"da subito|inizio immediato|ab sofort|dès que possible)\b",
    re.IGNORECASE,
)

# ---------- degree ----------

_LAUREA = r"laure(?:a|e|at[oaie]|and[oaie])"
_LEVEL_RES = {
    "bachelor": re.compile(
        r"\bbachelor\w*(?:['’]s?)?|\bundergrad(?:uate)?s?\b|\bB\.?Sc\b\.?|\bB\.S\.|\bBEng\b|"
        r"\bBS\b(?=\s*(?:/|,|or\b|and\b|degree|in\b))|\brising (?:junior|senior)s?\b|"
        rf"\b{_LAUREA}\s+(?:di\s+)?(?:triennal[ei]|primo livello)\b|\btriennal[ei]\b(?=\W{{1,3}}(?:o\W+|e\W+)?(?:\w+\W+)?(?:magistral|specialistic))|"
        r"\bbac\s*\+\s*3\b|\blicence\s*3\b|\blicence\b(?=\s*(?:/|ou\b|,)\s*master)|\ben licence\b|"
        r"\bgrado\b(?=\s*(?:/|o)\s*m[aá]ster)",
        re.IGNORECASE,
    ),
    "masters": re.compile(
        r"(?<!scrum )\bmaster['’]s\b|(?<!scrum )\bmasters\b(?=\s*(?:degree|student|program|or\b|/|in\b|level))|"
        r"\bmaster\s+(?:degree|student|program|programme|level|of (?:science|arts|engineering))s?\b|"
        r"\bmaster(?:studi|and(?:in|en)?\b|student|abschluss|niveau)\w*|"
        r"(?<=\bpursuing a )master\b|(?<=\bpursuing your )master\b|(?<=\benrolled in a )master\b|"
        r"\bmaster\s*[12]\b|(?<=\ben )master\b|(?<=\bou )master\b|(?<=\bon )master\b|(?<=\boder )master\b|"
        r"(?<=/)\s?master\b|\(master\)|\bm[aá]ster\b(?=\s+in\s+[a-z])|"
        r"\bM\.?Sc\b\.?|\bM\.S\.|\bMEng\b|\bMBA\b|"
        r"\bMS\b(?=\s*(?:/|,|or\b|and\b)\s*(?:a\s+)?ph\.?\s?d)|(?<=BS/)MS\b|(?<=BS or )MS\b|"
        r"\bMS\b(?=\s+(?:degree|student|program))|(?<=pursuing an )MS\b|"
        rf"\b{_LAUREA}\s+(?:\w+\s+)?(?:magistral[ei]|specialistic(?:a|he)|(?:di\s+)?secondo livello)\b|"
        r"\bmagistral[ei]\b|"
        r"\bbac\s*\+\s*(?:4\s*(?:/|à|ou|et|-)\s*(?:bac\s*)?\+?\s*)?5\b|\bstage\s+(?:de\s+)?fin d['’]\s?[ée]tudes?\b|"
        r"\bPFE\b|🎓",
        re.IGNORECASE,
    ),
    "phd": re.compile(
        r"\bph\.?\s?d\b\.?|\bdoctora(?:l|te)\b|\bdottorat[oi]\b|\bdottorand[oaie]\b|\bdoktorand\w*|\bdoctorante?s?\b",
        re.IGNORECASE,
    ),
}
_BAC_RANGE_RE = re.compile(r"\bbac\s*\+\s*3\s*(?:/|à|ou|et|-)\s*(?:bac\s*)?\+?\s*5\b", re.IGNORECASE)
# "between Bachelor and Master": a gap-year note, not a level.
_GAP_RE = re.compile(
    r"(?:between|zwischen|entre|tra)\s+(?:your\s+|dem\s+|deinem\s+)?bachelor\w*(?:['’]s)?\s+(?:and|und|et|e)\s+(?:your\s+|dem\s+)?master\w*(?:['’]s)?",
    re.IGNORECASE,
)
# "alongside our PhD researchers": colleagues, not a requirement.
_COLLEAGUES_RE = re.compile(
    r"\b(?:alongside|our|led by|supervised by|mentored by|team of|work(?:ing)? (?:closely )?with|"
    r"collaborat\w+ with|together with)\s+(?:[\w,]+\s+){0,3}$",
    re.IGNORECASE,
)
# "not open to MBA students", "transcripts (high school, bachelor, master)"
_NOT_A_REQUIREMENT_RE = re.compile(
    r"\bnot (?:open to|for|available to|intended for)\s+(?:\w+\s+){0,3}$|\b(?:transcripts?|cijferlijst(?:en)?)\b[^.;\n]{0,50}$",
    re.IGNORECASE,
)
_PLUS = (
    r"preferred|a plus|(?:big|strong|huge) plus|a bonus|an? advantage|an asset|desirable|beneficial|nice[- ]to[- ]have|"
    r"von vorteil|vorteilhaft|wünschenswert|un plus|un atout|appréciée?|souhaitée?|"
    r"preferibil\w*|preferenzial\w*|un vantaggio|gradit[oaie]|valued|valorable|deseable"
)
_PLUS_AFTER_RE = re.compile(rf"^[^.;\n]{{0,40}}?\b(?:{_PLUS})\b", re.IGNORECASE)
_PLUS_BEFORE_RE = re.compile(
    rf"\b(?:{_PLUS}|preferably|ideally|idealerweise|idéalement|idealmente)\b[^.;\n]{{0,25}}$", re.IGNORECASE
)
# "Bachelor's or Master's": levels joined by a separator, nothing else going on.
_JOINER_RE = re.compile(r"/|,|&|-|\b(?:or|and|o|e|od|ou|et|à|oder|und|bzw|bis|to|through)\b", re.IGNORECASE)
_NOT_JOINED_RE = re.compile(
    r"[.;:!?\n]|\b(?:required|requires?|completed|pursuing|enrolled|current(?:ly)?|now|only|laufend\w*|"
    r"immatrikuliert|erforderlich|abgeschlossen\w*|iscritt\w+|requis|obligatoire|must)\b",
    re.IGNORECASE,
)
_ONLY_AFTER_RE = re.compile(r"^\W{0,2}(?:(?:degree|students?|candidates?|program(?:me)?s?)\W{1,2}){0,2}only\b", re.IGNORECASE)
_ONLY_BEFORE_RE = re.compile(
    r"\b(?:only|solo|soltanto|esclusivamente|nur|ausschließlich|uniquement|exclusivement)\s+(?:\w+\s+){0,3}$", re.IGNORECASE
)
_STUDYING_RE = re.compile(
    r"\b(?:pursuing|enrolled|studying|working towards?|candidates? for|current(?:ly)?|laufend\w*|im|iscritt\w+|"
    r"immatrikuliert|inscrite?s?|student\w*|étudiante?s?|studentess[ae]|studenti)\b[^.;\n]{0,45}$",
    re.IGNORECASE,
)
_STUDENTS_AFTER_RE = re.compile(r"^\W{0,2}(?:degree\W+)?(?:students?|studierende|studenten)\b", re.IGNORECASE)
_COMPLETED_BEFORE_RE = re.compile(
    r"\b(?:completed|completion of|finished|obtained|earned|hold(?:ing|s)?|abgeschlossene[snr]?|absolvierte[snr]?|conseguit[ao])\s+"
    r"(?:(?:a|an|your|the|my|dein|ein)\s+)?(?:\w+\s+)?$",
    re.IGNORECASE,
)
_COMPLETED_AFTER_RE = re.compile(
    r"^\W{0,2}(?:degree\s+)?(?:is\s+)?(?:already\s+)?(?:completed|required|abgeschlossen|erforderlich|conseguita)\b", re.IGNORECASE
)

# ---------- language ----------

# Common words that are distinctive for each language ("Stage", "Praktikum"
# and words shared between languages are deliberately absent).
_COMMON_WORDS = {
    "en": "the and with you your our will for are have this that from their who we is of to be as on",
    "it": "il che della dei delle nel nella con sono gli alla dello degli nostro nostra anche presso e di una lo al",
    "fr": "les des vous nous dans avec pour une est votre notre sur aux et du ou au vos ce cette sont",
    "de": "und der die das mit wir für du dich ein eine einen bei von zu ist den im unser unsere dein deine sie auf",
    "es": "el los las con para una del que y en tu nuestro nuestra es se por como más",
    "nl": "het een van en met voor je jij wij ons onze zijn bij aan op dat naar",
    "pt": "os das dos uma com para você nossa nosso não são em e ao na",
    "sv": "och att som är för med du vi på av ett din vår till",
    "da": "og at som er for med du vi på af et din vores til",
    "no": "og at som er for med du vi på av et din vår til å hos deg oss",
    "fi": "ja on että sinulla kanssa tai sekä meillä olet ovat myös",
}
_WORD_LANGUAGES: dict[str, list[str]] = {}
for _language, _words in _COMMON_WORDS.items():
    for _word in _words.split():
        _WORD_LANGUAGES.setdefault(_word, []).append(_language)

_LANGUAGE_NAMES = {
    "German": r"german|deutsch\w*|tedesc[oa]|allemande?|alemán",
    "French": r"french|französisch\w*|francese|français\w*|francés",
    "Spanish": r"spanish|spanisch\w*|spagnol[oa]|espagnole?|español",
    "Dutch": r"dutch|nederlands\w*|niederländisch\w*|olandese|néerlandaise?|holandés",
    "Portuguese": r"portuguese|portugiesisch\w*|portoghese|portugaise?|portugu[eê]s",
    "Swedish": r"swedish|schwedisch\w*|svedese|suédoise?|svenska",
    "Danish": r"danish|dänisch\w*|danese|danoise?|dansk",
    "Norwegian": r"norwegian|norwegisch\w*|norvegese|norvégien\w*|norsk",
    "Finnish": r"finnish|finnisch\w*|finlandese|finnois|suomi",
    "Polish": r"polish(?!ed|ing)|polnisch\w*|polacco|polonaise?",
    "Chinese": r"mandarin|chinese|chinesisch\w*|cinese|chinoise?",
    "Japanese": r"japanese|japanisch\w*|giapponese|japonaise?",
    "Russian": r"russian|russisch\w*|russo|russe",
    "Arabic": r"arabic|arabisch\w*|arabo|arabe",
}
_LANGUAGE_NAME_RE = re.compile(
    "|".join(rf"(?P<{name}>(?<![\w-])(?:{pattern})\b)" for name, pattern in _LANGUAGE_NAMES.items()), re.IGNORECASE
)
_ENGLISH_OR_ITALIAN = r"(?:english|italian|englisch\w*|italienisch\w*|inglese|italiano|anglaise?|italienn?e?|inglés)"
# Words that only make sense for a language someone must speak.
_LANGUAGE_CUE_RE = re.compile(
    r"\b(?:fluent(?:ly)?|fluency|proficien\w+|native(?: speaker)?|mother tongue|bilingual|[bc][12]\+?|speak(?:s|ing|er)?|spoken|"
    r"written|language|languages|language skills|required|mandatory|must|"
    r"fließende?\w*|verhandlungssicher\w*|muttersprach\w*|sprachkenntnisse|sprache|kenntnisse|in wort und schrift|erforderlich|"
    r"couramment|courante?|maîtrise\w*|bilingue|langue|parlez|exigée?|obligatoire|indispensable|"
    r"fluente|padronanza|madrelingua|lingua|parlato|conoscenza|obbligatori[oa]|richiest[oa]|"
    r"fluido|dominio|imprescindible|vloeiend\w*)\b",
    re.IGNORECASE,
)
# Too general on their own ("a strong German company"), but clear when the
# same clause also names English or Italian.
_WEAK_LANGUAGE_CUE_RE = re.compile(
    r"\b(?:skills?|command|knowledge|good|excellent|strong|gute[snr]?|bonne|bon|buona|ottima)\b", re.IGNORECASE
)
_LANGUAGE_NOT_REQUIRED_RE = re.compile(
    rf"\b(?:{_PLUS}|ideally|preferably|idealerweise|idéalement|not (?:required|necessary|mandatory|needed)|no \w+ required|"
    r"nicht (?:erforderlich|notwendig)|keine|non (?:richiest\w|obbligatori\w|necessari\w)|pas (?:obligatoire|nécessaire)|"
    r"another|ulteriore|(?:one|any) other|additional|further|second language|(?:one|any) of|such as|weitere|altra lingua|autre langue)\b",
    re.IGNORECASE,
)
_OR = r"\s*(?:\([^)]*\)\s*)?(?:and/or|und/oder|or|oder|ou|o)\s+"
_OR_ENGLISH_AFTER_RE = re.compile(rf"^{_OR}(?:\w+\s+)?{_ENGLISH_OR_ITALIAN}\b", re.IGNORECASE)
_OR_ENGLISH_BEFORE_RE = re.compile(rf"\b{_ENGLISH_OR_ITALIAN}{_OR}(?:\w+\s+)?$", re.IGNORECASE)

# ---------- US work authorization ----------

_US = r"(?:u\.?\s?s\.?a?|united states|american)"
_CITIZENS_ONLY_RE = re.compile(
    rf"🇺🇸|\bmust (?:be|have|hold)\b[^.;\n]{{0,30}}\b{_US}\b\.?\s*(?:citizen|person|national)|"
    rf"\b{_US}\s*citizen(?:ship|s)?\b[^.;\n]{{0,30}}\b(?:required|only|mandatory|is a requirement)\b|"
    rf"\b(?:requires?|limited to|open only to|restricted to|only open to)\b[^.;\n]{{0,25}}\b{_US}\s*(?:citizen|person)|"
    r"\b(?:must|required?|requires)\b[^.;\n]{0,40}\b(?:permanent residen\w+|green card)\b|"
    r"\b(?:active|current|obtain|maintain|hold|requires?|eligible for)\b[^.;\n]{0,40}\bclearance\b|\bclearance (?:is )?required\b",
    re.IGNORECASE,
)
_NO_SPONSORSHIP_RE = re.compile(
    r"🛂|\b(?:no|not|unable to|cannot|can't|won't|don't|doesn't|without)\b[^.;\n]{0,45}\bsponsor(?:ship|ed|ing)?\b|"
    r"\bsponsorship (?:is |will )?(?:not|un)\s?(?:be )?(?:available|offered|provided)\b",
    re.IGNORECASE,
)
_SPONSORSHIP_RE = re.compile(
    r"\bsponsorship (?:is |may be )?(?:available|offered|provided)\b|\b(?:offers?|provides?|will) (?:visa )?sponsor(?:ship)?\b|"
    r"\b(?:CPT|OPT|F-?1)\b[^.;\n]{0,40}\b(?:welcome|accepted|eligible|considered)\b",
    re.IGNORECASE,
)

_BLOCK_TAG_RE = re.compile(r"</?(?:li|p|br|div|h[1-6]|ul|ol|tr)\b[^>]*>", re.IGNORECASE)


def strip_html(text: str) -> str:
    """Plain text, with line breaks kept between paragraphs and list items so
    that unrelated requirements don't read as one sentence."""
    # Personio wraps descriptions in CDATA; drop the markers first or the
    # tag regex would swallow the whole section as one "tag". Greenhouse
    # HTML arrives entity-escaped, hence the double unescape.
    text = (text or "").replace("<![CDATA[", " ").replace("]]>", " ")
    text = _BLOCK_TAG_RE.sub("\n", html.unescape(html.unescape(text)))
    text = re.sub(r"[^\S\n]+", " ", _TAG_RE.sub(" ", text))
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def parse_duration(text: str) -> float | None:
    """Months of internship duration, or None if not stated. For a range
    ("3-6 months") the lower bound is used — a flexible range may still fit
    the summer."""
    for match in _DURATION_RE.finditer(text):
        if (_EXPERIENCE_AFTER_RE.match(text[match.end():match.end() + 40])
                or _OTHER_SPAN_BEFORE_RE.search(text[max(0, match.start() - 25):match.start()])):
            continue
        low = _to_number(match.group(1))
        unit = match.group(3).lower()
        if low is None:
            continue
        if re.match(_WEEK_UNITS, unit, re.IGNORECASE):
            return round(low / 4.33, 1)
        return float(low)
    return None


def _to_number(token: str | None) -> int | None:
    if token is None:
        return None
    token = token.lower()
    return int(token) if token.isdigit() else _NUMBER_WORDS.get(token)


def parse_start_hint(text: str) -> str:
    """"summer" for an explicit summer program, a month abbreviation
    ("sep") for a stated start month, "asap" for an immediate start, or ""
    if nothing is stated."""
    if _SUMMER_RE.search(text):
        return "summer"
    match = _START_RE.search(text)
    if match:
        return _MONTH_ABBREV[_MONTHS[match.group(1).lower()]]
    return "asap" if _ASAP_RE.search(text) else ""


def summer_fit(duration_months: float | None, start_hint: str) -> str:
    """yes: explicit summer program, or <= 4 months starting May-June.
    no: clearly >= 5 months, or starts September-March.
    unknown: everything else, including "asap": ads often say it by
    default, so it doesn't rule the summer out."""
    start_month = next((n for n, name in _MONTH_ABBREV.items() if name == start_hint), None)
    if duration_months is not None and duration_months >= 5:
        return "no"
    if start_hint == "summer":
        return "yes"
    if start_month is not None and (start_month >= 9 or start_month <= 3):
        return "no"
    if duration_months is not None and duration_months <= 4 and start_month in (5, 6):
        return "yes"
    return "unknown"


def degree_req(text: str) -> str:
    return parse_degree(text)[0]


def parse_degree(text: str) -> tuple[str, str]:
    """(degree, the short phrase it's based on).

    any: a Bachelor's is accepted. masters: a Master's (or Master's/PhD) is
    needed. phd: only a PhD is mentioned. unknown: nothing clear is stated —
    including a plain "laurea" and a Bachelor's that must already be
    completed. Levels that are only preferred, or that describe colleagues,
    don't count.
    """
    bac_range = _BAC_RANGE_RE.search(text)
    if bac_range:
        return "any", _evidence(text, *bac_range.span())
    text = _GAP_RE.sub(" ", text)
    mentions = _degree_mentions(text)
    bachelors = [m for m in mentions if m[0] == "bachelor"]
    higher = [m for m in mentions if m[0] != "bachelor"]

    # "Bachelor's or Master's", "BS/MS/PhD"
    for (level, start, end), (next_level, next_start, next_end) in zip(mentions, mentions[1:]):
        if "bachelor" in (level, next_level) and level != next_level:
            between = text[end:next_start]
            if len(between) <= 45 and _JOINER_RE.search(between) and not _NOT_JOINED_RE.search(between):
                return "any", _evidence(text, start, next_end)

    for level, start, end in higher:
        if level == "masters" and (_ONLY_AFTER_RE.match(text[end:]) or _ONLY_BEFORE_RE.search(text[max(0, start - 60):start])):
            return "masters", _evidence(text, start, end)

    completed = [m for m in bachelors if _is_completed(text, m)]
    accepted = [m for m in bachelors if m not in completed]
    if higher and bachelors:
        studying = next((m for m in accepted if _is_studying(text, m)), None)
        if studying:
            return "any", _evidence(text, *studying[1:])
        if accepted or not any(_is_studying(text, m) for m in higher):
            return "unknown", ""  # both levels mentioned, relation unclear
    elif accepted:
        return "any", _evidence(text, *accepted[0][1:])
    elif completed:
        return "unknown", ""

    if not higher:
        return "unknown", ""
    masters = next((m for m in higher if m[0] == "masters"), None)
    level, start, end = masters or higher[0]
    return level, _evidence(text, start, end)


def _degree_mentions(text: str) -> list[tuple[str, int, int]]:
    """(level, start, end) in text order, without preferred-only mentions of
    a Master's/PhD, colleagues, and Italian "laurea o master" (where the
    laurea may be a Bachelor's)."""
    found = []
    for level, pattern in _LEVEL_RES.items():
        for match in pattern.finditer(text):
            start, end = match.span()
            before, after = text[max(0, start - 60):start], text[end:end + 60]
            if _NOT_A_REQUIREMENT_RE.search(before):
                continue
            if level != "bachelor":
                if _PLUS_AFTER_RE.match(after) or _PLUS_BEFORE_RE.search(before) or _COLLEAGUES_RE.search(before):
                    continue
                if re.search(rf"\b{_LAUREA}\s*(?:o|e/o|/)\s*$", before, re.IGNORECASE):
                    continue
            found.append((level, start, end))
    return sorted(found, key=lambda m: m[1])


def _is_completed(text: str, mention: tuple[str, int, int]) -> bool:
    _, start, end = mention
    return bool(_COMPLETED_BEFORE_RE.search(text[max(0, start - 60):start]) or _COMPLETED_AFTER_RE.match(text[end:]))


def _is_studying(text: str, mention: tuple[str, int, int]) -> bool:
    _, start, end = mention
    return bool(
        _STUDYING_RE.search(text[max(0, start - 60):start])
        or _STUDENTS_AFTER_RE.match(text[end:])
        or re.search("studi|student|laureand", text[start:end], re.IGNORECASE)
    )


def _evidence(text: str, start: int, end: int, margin: int = 30, limit: int = 120) -> str:
    """The matched phrase plus a few words around it, on its own line."""
    left = max(text.rfind("\n", 0, start) + 1, start - margin)
    if left and not text[left - 1].isspace():
        left = text.find(" ", left, start) + 1 or start
    line_end = text.find("\n", end)
    right = min(len(text) if line_end == -1 else line_end, end + margin)
    if right < len(text) and not text[right].isspace():
        cut = text.rfind(" ", end, right)
        right = cut if cut != -1 else end
    return re.sub(r"\s+", " ", text[left:right]).strip()[:limit]


def reconcile_degrees(postings: list[Posting]) -> None:
    """Ads for the same company and role share what they say about the degree:
    a known value fills an unknown one, and if some accept a Bachelor's while
    others don't, none of them can be trusted (unknown). Recomputed from
    degree_parsed every run, so it can be repeated safely. Values from the
    parser before ENRICH_VERSION 1 stay on their own row but aren't shared."""
    groups: dict[tuple[str, str], list[Posting]] = {}
    for p in postings:
        if p.enrich_version >= 1 and p.company.lower() != "unknown":
            groups.setdefault((filters.normalize_company(p.company), filters.normalize_role(p.role)), []).append(p)
    for group in groups.values():
        known = {}
        for p in group:
            if p.degree_parsed != "unknown":
                known.setdefault(p.degree_parsed, p)
        conflict = "any" in known and len(known) > 1
        # Undo earlier sharing before applying it again.
        for p in group:
            if p.degree_req != p.degree_parsed or p.degree_evidence.startswith(_SHARED):
                p.degree_req = p.degree_parsed
                if p.degree_evidence.startswith(_SHARED):
                    p.degree_evidence = ""
        if conflict:
            for p in group:
                p.degree_req = "unknown"
        elif known:
            source = known.get("masters") or next(iter(known.values()))
            for p in group:
                if p.degree_parsed == "unknown":
                    p.degree_req = source.degree_parsed
                    p.degree_evidence = f"{_SHARED}{source.degree_evidence}"


_SHARED = "same role, other ad: "


def posting_language(title: str, description: str) -> str:
    """en / it / other / unknown, by counting common words. A title alone
    rarely has enough of them, so "Stage" or "Praktikum" never decides."""
    counts = dict.fromkeys(_COMMON_WORDS, 0.0)
    for word in re.findall(r"[^\W\d_]+", f"{title}\n{description}".lower()):
        languages = _WORD_LANGUAGES.get(word, ())
        for language in languages:
            counts[language] += 1 / len(languages)
    # Which "other" language it is doesn't matter (Danish and Norwegian share
    # most words), so only en / it / the strongest other compete.
    scores = {"en": counts.pop("en"), "it": counts.pop("it"), "other": max(counts.values())}
    (best, top), (_, second) = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:2]
    if top < 3 or second > top * 0.6:
        return "unknown"
    return best


def language_required(text: str) -> list[str]:
    """Languages other than English and Italian the ad requires. A language
    counts only when words around it say so ("fluent", "C1", "Kenntnisse",
    "required"), and not when it's a plus or an alternative to English."""
    required = set()
    for sentence in re.split(r"(?<!\b[A-Z])[.!?](?:\s|$)|[\n;•·]", text):
        for match in _LANGUAGE_NAME_RE.finditer(sentence):
            if match.lastgroup not in required and _is_required(sentence, match):
                required.add(match.lastgroup)
    return sorted(required)


def _is_required(sentence: str, match: re.Match) -> bool:
    start, end = match.span()
    if _OR_ENGLISH_AFTER_RE.match(sentence[end:]) or _OR_ENGLISH_BEFORE_RE.search(sentence[:start]):
        return False
    # The comma-separated part naming the language decides; only if it has
    # no signal ("fluent in English, German") does the wider sentence count.
    clause_start = sentence.rfind(",", 0, start) + 1
    clause_end = sentence.find(",", end)
    clause = sentence[max(clause_start, start - 80):len(sentence) if clause_end == -1 else clause_end][:200]
    nearby = sentence[max(0, start - 100):end + 100]
    if _LANGUAGE_NOT_REQUIRED_RE.search(clause):
        return False
    if "kenntnisse" in match.group().lower() or _LANGUAGE_CUE_RE.search(clause):
        return True
    if _WEAK_LANGUAGE_CUE_RE.search(clause) and re.search(rf"\b{_ENGLISH_OR_ITALIAN}\b", clause, re.IGNORECASE):
        return True
    return bool(_LANGUAGE_CUE_RE.search(nearby)) and not _LANGUAGE_NOT_REQUIRED_RE.search(nearby)


def sponsorship(text: str) -> str:
    """US work authorization: citizens_only (citizenship, permanent residency
    or a clearance), not_offered, offered, or unknown."""
    if _CITIZENS_ONLY_RE.search(text):
        return "citizens_only"
    if _NO_SPONSORSHIP_RE.search(text):
        return "not_offered"
    return "offered" if _SPONSORSHIP_RE.search(text) else "unknown"


def enrich(posting: Posting) -> None:
    description = strip_html(posting.description)
    text = f"{posting.role}\n{description}"
    duration = parse_duration(text)
    posting.duration_months = _format_months(duration)
    posting.start_hint = parse_start_hint(text)
    posting.summer_fit = summer_fit(duration, posting.start_hint)
    posting.degree_parsed, posting.degree_evidence = parse_degree(text)
    posting.degree_req = posting.degree_parsed
    posting.posting_language = posting_language(posting.role, description)
    posting.language_required = language_required(text)
    posting.sponsorship = sponsorship(text)
    if filters.is_pure_data_entry(posting.role, description):
        posting.role_match = False
    posting.enrich_version = ENRICH_VERSION


def _format_months(months: float | None) -> str:
    if months is None:
        return ""
    return str(int(months)) if months == int(months) else str(months)
