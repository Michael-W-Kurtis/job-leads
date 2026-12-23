#!/usr/bin/env python3
"""Fetch NYC-metro entry-level ops, SRE, security, and QA leads from public ATS boards and Adzuna."""
import json, re, time, html, os, sys, argparse, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geo_util  # noqa: E402
from sources.himalayas import fetch_himalayas  # noqa: E402
from sources.jobs_nyc import fetch_jobs_nyc  # noqa: E402
from sources.usajobs import fetch_usajobs  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, ".seen.json")
OUT = os.path.join(HERE, "latest.json")

GREENHOUSE = """datadog mongodb squarespace etsy peloton betterment oscar twosigma janestreet spotify
cockroachlabs grafanalabs vimeo justworks flatironhealth olo nerdwallet compass seatgeek
hudsonrivertrading drw virtu point72 schonfeld digitalocean taboola yext zocdoc lyft stripe
airbnb dropbox cloudflare elastic newrelic twilio okta pagerduty gitlab braze amplitude chainalysis
paxos gemini blockchain ripple clear calm thetradedesk doubleverify adyen affirm brex mercury chime
robinhood sofi toast pinterest reddit discord duolingo figma asana airtable vercel tripadvisor
glossier harrys movableink axios thenewyorktimes voxmedia hearst insider coinbase databricks samsara
fastly anthropic scaleai instacart canonical mozilla sourcegraph chainguard rubrik lattice gusto
abnormalsecurity huntress tanium expel redcanary recordedfuture intercom harness attentive nuna
capitalrx medidata ziprecruiter squarespace wikimedia cohere hellofresh nextdoor bitwarden
kasasolutions crowdstrike sentinelone netskope bugcrowd hackerone jumpcloud fleetio
zscaler appian sprinklr dataiku esri tempus cedar hometap kustomer clubhouse thinkific automattic
smartsheet dialpad 1password grammarly webflow zapier honeycomb launchdarkly netlify algolia
yieldstreet stash greenlight goldmansachs""".split()
LEVER = """palantir kensho spotify ro hinge mlb wealthfront cityblock headway dailypay kargo bounteous
attentive nymag plaid veeva binance kraken toptal gohighlevel""".split()
ASHBY = """ramp hebbia clay modal linear vanta mercury openai sigma retool supabase replit plaid deel
1password rippling notion posthog tailscale elevenlabs perplexity hex cohere harvey writer
zapier cursor runway sardine persona chainguard drata secureframe abacus airtable""".split()

# Case-insensitive title families. Short tokens are bounded so they do not match inside other words.
SRE_TITLE = r"\bsre\b|site[-\s]+reliability"
CYBER_TITLE = r"cyber[\s-]*security|\bcyber\b"
# Testing and performance roles. Bare "tester", "performance", and "performance analyst" are omitted on purpose.
QA_TITLE = (
    r"\b(?:sqa|qa)\b|quality assurance|"
    r"\btest(?:ing)?\s+engineer\b|"
    r"\btest(?:ing)?\s+analyst\b|"
    r"\bmanual\s+test(?:ers?|ing)\b|"
    r"\b(?:application|software)\s+test(?:ers?|ing)?(?:\s+engineer)?\b|"
    r"\bperformance\s+engineer\b|"
    r"\bperformance\s+test(?:ers?|ing)?(?:\s+(?:engineer|analyst))?\b|"
    r"\b(?:application|systems?)\s+performance\s+(?:engineer|analyst|test(?:ers?|ing)?(?:\s+engineer)?)\b|"
    r"\bload\s+test(?:ers?|ing)?(?:\s+engineer)?\b"
)
RELEASE_TITLE = r"\brelease\s+engineer\b"
# Systems / infrastructure / data center. The broader tokens already matched the
# engineer titles; these name the engineer forms and the hyphenated data-center spelling.
SYSTEMS_TITLE = r"systems? (?:administrator|engineers?|analyst|integrat)|\bsystems?\s+engineers?\b"
INFRA_TITLE = r"infrastructure|\binfra\s+engineers?\b"
DATACENTER_TITLE = r"data[-\s]?cent(?:er|re)"
# Any solutions-architect title is senior unless it also has an explicit junior marker.
SOLUTIONS_ARCHITECT_TITLE = r"\bsolutions\s+architects?\b"
JUNIOR_SOLUTIONS_ARCHITECT = (
    r"\b(?:(?:associate|junior|jr\.?|entry(?:[- ]level)?|new grad|early career|apprentice)\s+)+"
    r"(?:(?:cloud|infrastructure|technical)\s+)?solutions\s+architects?\b"
    r"|\bsolutions\s+architects?\s*[,/(\-–—]*\s*(?:associate|junior|jr\.?|entry(?:[- ]level)?|new grad|early career|apprentice)\b"
    r"|\b(?:(?:cloud|infrastructure|technical)\s+)?solutions\s+architects?\s+i\b"
)
RELEVANT = (
    r"windows engineer|devops|dev ops|git[-\s]?ops|" + SRE_TITLE +
    r"|cloud|linux|unix|sys ?admin|" + SYSTEMS_TITLE + r"|" + INFRA_TITLE +
    r"|platform engineer|\bit\b|information technology|help ?desk|service desk|desktop|technical support|tech support|support (engineer|specialist|analyst|technician|associate|representative)|customer support|customer engineer|\bnoc\b|network operations center|network|production engineer|reliability|operations engineer|security|"
    + CYBER_TITLE +
    r"|\bsoc\b|threat|incident response|vulnerability|identity|\biam\b|database|\bdba\b|implementation|integration|solutions engineer|onboarding engineer|deployment engineer|project coordinator|program coordinator|project associate|hardware|"
    + DATACENTER_TITLE +
    r"|field (service|engineer)|ai ops|ai operations|technical operations|tech ops|"
    + QA_TITLE + r"|" + RELEASE_TITLE + r"|" + SOLUTIONS_ARCHITECT_TITLE
)
TITLE_RE = re.compile(RELEVANT, re.I)
SENIOR_RE = re.compile(r"\b(senior|sr\.?|staff|principal|lead|leader|manager|director|head|architect|vp|vice president|chief|iii|iv)\b|managing", re.I)
# Role word + level 3 or higher (Arabic or Roman). Levels 1, 2, I, and II stay eligible.
SENIOR_LEVEL_RE = re.compile(
    r"\b(?:engineers?|specialists?|analysts?|administrators?|admins?|"
    r"technicians?|technologists?|consultants?|scientists?|architects?|"
    r"associates?|officers?|operators?|programmers?|developers?|sre)\s*"
    r"-?\s*(?:[3-9]|1[0-9]|viii|vii|iii|ix|iv|vi|[xv])\b",
    re.I,
)
# Same seniority words except architect, so a junior solutions architect can pass.
OTHER_SENIOR_RE = re.compile(
    r"\b(senior|sr\.?|staff|principal|lead|leader|manager|director|head|vp|vice president|chief|iii|iv)\b|managing",
    re.I)
JUNIOR_SOLUTIONS_ARCHITECT_RE = re.compile(JUNIOR_SOLUTIONS_ARCHITECT, re.I)
CODING_RE = re.compile(r"software|developer|\bswe\b|back[- ]?end|front[- ]?end|full[- ]?stack|mobile|\bios\b|android|machine learning|\bml\b|data scien|research (engineer|scientist)|applied scientist|data engineer|analytics engineer|programmer|compiler|web engineer|game|firmware|kernel|product engineer|member of technical staff", re.I)
# Development-in-test titles stay on the software-engineer side of the line.
DEV_IN_TEST_RE = re.compile(
    r"\bsdet\b|software development engineer in test|development engineer in test|"
    r"software engineer in test|developer in test|\bengineer in test\b",
    re.I)
SOFTWARE_TEST_TITLE_RE = re.compile(
    r"\bsoftware\s+test(?:ing)?\s+engineers?\b|\bsoftware\s+test(?:ers?|ing|s)?\b",
    re.I)
FIT_RE = re.compile(
    r"devops|git[-\s]?ops|\bsre\b|site[-\s]+reliability|linux|cloud|sys ?admin|support|security|cyber|"
    r"\b(?:sqa|qa)\b|quality assurance|\btest(?:ing)?\s+engineer\b|\btest(?:er|ing)\b|"
    r"performance|load\s+test|release\s+engineer|network|\bnoc\b",
    re.I)
NONTECH_RE = re.compile(r"talent|intern\b|internship|\bco-?op\b|fellow|phd|finance|fp&a|sales|account (executive|director)|marketing|recruit|legal|counsel|attorney|payroll|accountant|policy|communications", re.I)
ENTRY_RE = re.compile(r"\b(entry|junior|jr\.?|new grad|graduate|early career|associate|apprentice|tier ?1|level ?1)\b|university|campus|rotational", re.I)
# Tight NYC metro matching. A bare "NY" / "New York" is no longer enough
# to count a job as metro: upstate and Long Island postings often use that.
REMOTE_RE = re.compile(r"remote|anywhere|distributed", re.I)
NONUS_RE = re.compile(r"emea|europe|\buk\b|united kingdom|london|canada|india|latam|apac|brazil|mexico|germany|poland|spain|portugal|ireland|australia|japan|singapore|israel|netherlands|france|argentina|colombia|philippines|hungary|budapest|ontario|toronto|korea|sweden|emirates|dubai|\beea\b|czech|romania|switzerland|zurich|denmark|finland|norway|italy|china|taiwan|vietnam|south africa|nigeria|kenya|new zealand|chile|peru|vancouver|berlin|paris|amsterdam|tokyo|sydney|bangalore", re.I)
US_RE = re.compile(r"\bus\b|u\.s\.|usa|united states|americas|north america|\bus[- ]", re.I)
# Worldwide/global remote is not US-only. Used by the nationwide Adzuna remote pass.
WORLDWIDE_RE = re.compile(r"\b(?:worldwide|world[- ]wide|global|anywhere in the world)\b", re.I)

# Country / workplace words stripped when detecting a bare "New York" / "NYC" label.
_BARE_NYC_FILLER_RE = re.compile(
    r"\b(?:remote|hybrid|on-?site|in-?office|distributed|united states|usa|"
    r"u\.s\.a?|\bus\b|americas|north america)\b",
    re.I,
)
_BARE_NYC_LABELS = frozenset({
    "new york", "ny", "n y", "nyc", "new york ny", "new york new york",
    "ny ny", "new york city", "nyc ny", "new york city ny", "ny new york",
})

# Five boroughs, "New York City" / "NYC", and "New York, NY" / "New York, New York".
# "New York" as a state suffix after another city is not matched here.
NYC_CORE_RE = re.compile(
    r"new york city|\bnyc\b|manhattan|brooklyn|\bqueens\b|\bbronx\b|staten island|"
    r"city of new york|new york county|kings county|queens county|bronx county|"
    r"richmond county|greater new york|new york metro(?:politan)?|"
    r"nyc metro(?:politan)?|\btri-?state\b|"
    r"new york,\s*new york|new york,\s*ny\b",
    re.I,
)
LONG_ISLAND_CITY_RE = re.compile(
    r"long\s+island\s+city|\blic,\s*(?:ny|n\.y\.|queens|new york)\b",
    re.I,
)

_NY_CTX = r"(?:,?\s*(?:NY|N\.Y\.|New York|Long Island)\b)"
_NJ_CTX = r"(?:,?\s*(?:NJ|N\.J\.|New Jersey)\b)"

# "Place, NY" / "Place, New York" — used so an unrecognized NY town is Upstate,
# not metro. "New York, NY" is handled earlier as metro.
NY_SUFFIX_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9.'’\s-]*?,\s*(?:NY|N\.Y\.|New York)\b",
    re.I,
)


def _place_alt(places):
    parts = sorted({p.lower() for p in places}, key=len, reverse=True)
    return "|".join(re.escape(p) for p in parts)


def _places_re(places, ctx, extra=None):
    body = r"(?:\b(?:" + _place_alt(places) + r")\b)" + ctx
    if extra:
        return re.compile(extra + "|" + body, re.I)
    return re.compile(body, re.I)


# Long Island: Nassau and Suffolk counties, not Long Island City (Queens).
_LONG_ISLAND_PLACES = (
    # Suffolk
    "amityville", "babylon", "bay shore", "bellport", "bohemia", "brentwood",
    "bridgehampton", "brookhaven", "centereach", "central islip", "commack",
    "copiague", "coram", "deer park", "dix hills", "east hampton", "east islip",
    "farmingville", "hauppauge", "holbrook", "hampton bays", "huntington",
    "islandia", "islip", "kings park", "lake grove", "lindenhurst", "mastic",
    "medford", "melville", "middle island", "montauk", "north babylon",
    "northport", "oakdale", "patchogue", "port jefferson", "riverhead",
    "rocky point", "ronkonkoma", "sag harbor", "sayville", "selden", "setauket",
    "shelter island", "shirley", "smithtown", "southampton", "southold",
    "stony brook", "wading river", "west babylon", "west islip", "westhampton",
    "wyandanch", "yaphank",
    # Nassau
    "atlantic beach", "baldwin", "bellmore", "bethpage", "carle place",
    "east meadow", "elmont", "farmingdale", "floral park", "franklin square",
    "freeport", "garden city", "glen cove", "great neck", "hempstead",
    "hicksville", "jericho", "lake success", "lawrence", "levittown",
    "long beach", "lynbrook", "manhasset", "massapequa", "merrick", "mineola",
    "new hyde park", "oceanside", "old westbury", "oyster bay", "plainview",
    "port washington", "rockville centre", "rockville center", "roslyn",
    "syosset", "uniondale", "valley stream", "wantagh", "westbury", "woodbury",
)
# A bare "Suffolk County" / "Nassau County" (Adzuna "Place, X County") is Long
# Island only when it stands alone, carries NY context, or follows a Long
# Island place: "Boston, Suffolk County" is Massachusetts.
_LI_COUNTY_CTX = r"(?:,?\s*(?:NY|N\.Y\.|New York|Long Island|(?:Nassau|Suffolk)\s+County)\b)"
LONG_ISLAND_RE = _places_re(
    _LONG_ISLAND_PLACES,
    _LI_COUNTY_CTX,
    extra=(
        r"\blong island\b(?!\s+city)|"
        r"(?:^|[;|•(]\s*)(?:nassau|suffolk)\s+county\b(?!\s*,\s*(?!ny\b|n\.y\.|new york\b)[A-Za-z])|"
        r"\b(?:nassau|suffolk)(?:\s+county)?[\s,]+(?:ny|n\.y\.|new york)\b"
    ),
)

# Westchester and Rockland are near (not upstate) but outside NY Metro, which
# is the five boroughs only; they are Regional and run 2 takes them by distance.
_WESTCHESTER_PLACES = (
    "armonk", "bedford", "briarcliff", "briarcliff manor", "bronxville",
    "chappaqua", "cortlandt", "croton", "croton-on-hudson", "croton on hudson",
    "dobbs ferry", "eastchester", "elmsford", "greenburgh", "harrison",
    "hartsdale", "hastings-on-hudson", "hastings on hudson", "hawthorne",
    "irvington", "larchmont", "mamaroneck", "mount kisco", "mount vernon",
    "new rochelle", "ossining", "peekskill", "pelham", "pleasantville",
    "port chester", "purchase", "rye", "rye brook", "scarsdale",
    "sleepy hollow", "tarrytown", "thornwood", "tuckahoe", "valhalla",
    "white plains", "yonkers", "yorktown", "yorktown heights",
)
WESTCHESTER_RE = _places_re(
    _WESTCHESTER_PLACES,
    _NY_CTX,
    extra=r"westchester(?:\s+county)?",
)
_ROCKLAND_PLACES = (
    "airmont", "haverstraw", "monsey", "nanuet", "new city", "nyack",
    "orangetown", "pearl river", "pomona", "ramapo", "spring valley",
    "stony point", "suffern", "west nyack",
)
ROCKLAND_RE = _places_re(
    _ROCKLAND_PLACES,
    _NY_CTX,
    extra=r"rockland(?:\s+county)?",
)

# Nearby NJ (Hudson, Bergen, Essex, plus Elizabeth). Like all NJ it is
# Regional, not NY Metro; kept separate so Jersey City / Hoboken without an
# NJ suffix are still recognized. Jersey City and Hoboken may appear
# without an NJ suffix; Newark is too ambiguous and needs NJ context.
_NEARBY_NJ_STANDALONE = ("jersey city", "hoboken")
_NEARBY_NJ_PLACES = (
    "bayonne", "belleville", "bloomfield", "carlstadt", "cliffside park",
    "east orange", "east rutherford", "edgewater", "elmwood park",
    "englewood", "englewood cliffs", "essex", "fair lawn", "fort lee",
    "garfield", "glen ridge", "guttenberg", "hackensack", "harrison",
    "hasbrouck heights", "hoboken", "irvington", "jersey city", "kearny",
    "leonia", "livingston", "lodi", "lyndhurst", "maplewood", "millburn",
    "montclair", "newark", "north arlington", "north bergen", "nutley",
    "orange", "palisades park", "paramus", "ridgefield", "ridgefield park",
    "ridgewood", "rutherford", "saddle brook", "secaucus", "short hills",
    "south orange", "teaneck", "union city", "weehawken", "west new york",
    "west orange", "elizabeth",
)
NEARBY_NJ_RE = re.compile(
    r"\b(?:" + _place_alt(_NEARBY_NJ_STANDALONE) + r")\b|"
    r"hudson\s+county|bergen\s+county|essex\s+county|"
    r"(?:\b(?:" + _place_alt(_NEARBY_NJ_PLACES) + r")\b)" + _NJ_CTX,
    re.I,
)
NJ_RE = re.compile(r",\s*NJ\b|\bNew Jersey\b|\bN\.J\.\b|\bNJ\b", re.I)

# Named upstate / mid-Hudson / western / capital-region places. Poughkeepsie
# and Kingston are treated as upstate, not metro, per the metro definition.
_UPSTATE_PLACES = (
    "albany", "amsterdam", "auburn", "binghamton", "buffalo", "canandaigua",
    "colonie", "cooperstown", "corning", "cortland", "elmira", "endicott",
    "geneva", "glens falls", "hudson", "ithaca", "jamestown", "johnson city",
    "kingston", "latham", "lockport", "middletown", "new paltz", "newburgh",
    "niagara", "niagara falls", "ogdensburg", "olean", "oneonta", "oswego",
    "plattsburgh", "poughkeepsie", "queensbury", "rensselaer", "rochester",
    "rome", "saratoga", "saratoga springs", "schenectady", "syracuse",
    "tonawanda", "troy", "utica", "vestal", "watertown", "watervliet",
)
UPSTATE_RE = _places_re(
    _UPSTATE_PLACES,
    _NY_CTX,
    extra=(
        r"\bupstate\b|western new york|\bwny\b|central new york|\bcny\b|"
        r"capital\s+(?:district|region)|finger lakes|southern tier|"
        r"north country|mohawk valley"
    ),
)

# The current NYC page (and Telegram, which reads latest.json "leads") only
# includes metro and Remote. Regional and Upstate are classified and kept
# for later pages, but they are not shown on this page.
NYC_PAGE_SCOPES = frozenset({"NYC", "Remote"})
# Long Island and farther NJ skip the years cap. Nearby NJ is metro, so it
# uses the 2-year rule. Upstate and Remote also use the 2-year rule.
SCOPES_SKIP_EXPERIENCE = frozenset({"Regional"})

CATS = [("Security", r"security|" + CYBER_TITLE + r"|\bsoc\b|threat|incident|vulnerab|identity|\biam\b"),
        ("Networking", r"network|\bnoc\b"),
        ("Databases", r"database|\bdba\b"),
        ("QA/Testing", QA_TITLE),
        # "forward deployed" only labels a title that already matched. Bare Forward
        # Deployed Engineer is not a kept family: that title is often software work,
        # and the job text does not reliably separate it from customer deployment.
        ("Integration/PM", r"implementation|integration|solutions engineer|solutions\s+architect|onboarding|deployment engineer|coordinator|project|program|forward deployed|field engineer"),
        ("Hardware", r"hardware|" + DATACENTER_TITLE + r"|field service"),
        ("Support/IT", r"support|help ?desk|service desk|desktop|\bit\b|information technology|customer engineer|technical operations|tech ops"),
        ("Sysadmin/Linux", r"windows|linux|unix|sys ?admin|systems|\bsystems?\s+engineers?\b"),
        ("DevOps/Cloud", r".")]

NUMW = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10,"twelve":12,"fifteen":15}
NUM = r"(\d{1,2}|" + "|".join(NUMW) + r")"
YEARS_RE = re.compile(NUM + r"\s*(?:\(\d+\)\s*)?(\+|plus|or more|to\s*" + NUM + r"|[-–]\s*" + NUM + r")?\s*\+?\s*(?:years|yrs|year)", re.I)
PREF_RE = re.compile(r"preferred|nice to have|is a plus|a bonus|bonus points", re.I)

NUM_TOKEN = r"(?:\d{1,2}|" + "|".join(NUMW) + r")"
# 2+, at least 2, minimum of 3, 2-4 / 6-9 years Exp, and "2 5 years of experience"
# (Adzuna sometimes drops the hyphen in the details page).
YEARS_REQ_RE = re.compile(
    r"(?:(?P<atmost>up\s+to|at\s+most|no\s+more\s+than|not\s+more\s+than|\bmax(?:imum)?(?:\s+of)?)\s+"
    r"|(?P<atleast>at\s+least|minimum(?:\s+of)?|\bmin(?:imum)?(?:\s+of)?)\s+)?"
    r"(?P<low>" + NUM_TOKEN + r")"
    r"(?:\s*\(\d+\)\s*)?"
    r"(?:\s*(?P<plus>\+|plus|or\s+more)"
    r"|\s*(?:to|[-–—/])\s*(?P<high>" + NUM_TOKEN + r")"
    r"|\s+(?P<high_sp>" + NUM_TOKEN + r")(?=\s+(?:years|yrs|year)\s+(?:of\s+)?(?:experience|\bexp\b)))?"
    r"\s*(?:\+|plus)?\s*(?:years|yrs|year)"
    r"(?:\s+(?:of\s+)?(?:experience|\bexp\b))?",
    re.I,
)
YEARS_CONTEXT_RE = re.compile(
    r"experience|\bexp\b|requir|must have|needed|\bneed\b|seeking|qualif|role needs",
    re.I,
)
# "5+ years in analytics", "5+ years across SRE", "3+ years supporting customers",
# "3+ years building services", "3+ years under your belt".
YEARS_CONTEXT_AFTER_RE = re.compile(
    r"^\s*(?:of\s+)?(?:experience|\bexp\b|across\b|building\b|supporting\b|under\s+your\s+belt)\b"
    r"|^\s*in\b(?!\s+a\s+row\b)",
    re.I,
)
# "ideally with 5+ years" / "ideally 5+ years" is preferred. A later
# "ideally at SaaS" on the same bullet does not hide a required ask.
IDEALLY_BEFORE_RE = re.compile(r"\bideally(?:\s+with)?\s+$", re.I)
# "five years of experience in lieu of the degree" is an education substitute, not a years ask.
LIEU_DEGREE_RE = re.compile(
    r"(?:in\s+lieu\s+of|instead\s+of)\s+(?:a\s+|the\s+|your\s+|an\s+)?(?:\w+[\'’]?\s+){0,3}degree",
    re.I,
)
# Separators between list items / clauses on one line (flattened ATS bullets),
# and a comma that starts another years figure ("3+ years ..., 5+ preferred").
CLAUSE_SEP_RE = re.compile(
    r"\s[+•*]\s|\s[-–]\s|;|,(?=\s*(?:\d|" + "|".join(NUMW) + r")\b)",
    re.I,
)
# Years in a tenure / benefits phrase, not an experience ask.
BENEFIT_YEARS_BEFORE_RE = re.compile(r"\b(?:every|after|each|per|anniversary|tenure of)\s+$", re.I)
BENEFIT_YEARS_AFTER_RE = re.compile(
    r"\s*(?:&\s*every\b|thereafter\b|of\s+(?:continuous\s+)?(?:service|employment|tenure)\b|vesting\b)",
    re.I,
)
AGE_CONTEXT_RE = re.compile(r"company|founded|history|old|ago|in business|track record", re.I)


def _year_num(tok):
    if tok is None:
        return None
    tok = tok.lower()
    return NUMW[tok] if tok in NUMW else (int(tok) if tok.isdigit() else None)


def _eligible_years_label(low, high, plus, atmost):
    if atmost:
        return f"asks up to {high if high is not None else low} yrs"
    if plus and high is None:
        return f"asks {low}+ yrs"
    if high is not None and high != low:
        return f"asks {low}–{high} yrs"
    return f"asks {low} yr" if low == 1 else f"asks {low} yrs"


def _years_bullet_start(desc, start):
    """True when the years mention starts a bullet (e.g. "- 5+ years in analytics")."""
    line_start = desc.rfind("\n", 0, start) + 1
    prefix = desc[line_start:start]
    return bool(re.fullmatch(r"\s*[-*•–·]+\s*", prefix))


def _years_has_context(desc, m):
    after = desc[m.end():m.end() + 90]
    before = desc[max(0, m.start() - 80):m.start()]
    matched = m.group(0)
    if YEARS_CONTEXT_RE.search(matched) or YEARS_CONTEXT_RE.search(after) or YEARS_CONTEXT_RE.search(before):
        return True
    if YEARS_CONTEXT_AFTER_RE.search(after):
        return True
    return _years_bullet_start(desc, m.start())


def _years_scan(texts):
    """Collect required-years mentions: (over, kept).

    over lists minimums above 2; kept lists (low, high, plus, atmost) tuples
    for asks whose minimum is 2 or less. Preferred-only mentions are skipped.
    Years in lieu of a degree, benefits/tenure phrases, and company-age
    lines are skipped.
    """
    over, kept = [], []
    for desc in texts:
        if not desc:
            continue
        for m in YEARS_REQ_RE.finditer(desc):
            after = desc[m.end():m.end() + 90].lower()
            before = desc[max(0, m.start() - 80):m.start()].lower()
            if not _years_has_context(desc, m):
                continue
            if AGE_CONTEXT_RE.search(after[:40]) and "experience" not in after[:40] and not re.search(r"\bexp\b", after[:40]):
                continue
            if BENEFIT_YEARS_BEFORE_RE.search(before[-24:]) or BENEFIT_YEARS_AFTER_RE.match(desc[m.end():m.end() + 40]):
                continue  # tenure / benefits ("every 2 years thereafter"), not an ask
            low = _year_num(m.group("low"))
            high = _year_num(m.group("high") or m.group("high_sp"))
            if low is None or low > 20:
                continue
            if high is not None and high > 20:
                continue
            if high is not None and high < low:
                high = None
            plus = bool(m.group("plus"))
            if re.search(r"\d\s*\+", m.group(0)) and high is None:
                plus = True
            atmost = bool(m.group("atmost"))
            if m.group("atleast"):
                plus = True
            bound = max((desc.rfind(ch, 0, m.start()) for ch in ".!?\n"), default=-1)
            sent_start = bound + 1 if bound >= 0 else max(0, m.start() - 80)
            nxt = [desc.find(ch, m.end()) for ch in ".!?\n"]
            nxt = [i for i in nxt if i != -1]
            sent_end = min(nxt) + 1 if nxt else min(len(desc), m.end() + 80)
            if LIEU_DEGREE_RE.search(desc[sent_start:sent_end]):
                continue  # "N years of experience in lieu of a degree"
            if IDEALLY_BEFORE_RE.search(desc[max(0, m.start() - 24):m.start()]):
                continue
            # Only treat this mention as preferred if "preferred" is near it.
            # Greenhouse (and similar) list items often have no periods, so the
            # "sentence" can run from an earlier period through a later
            # "Preferred Qualifications" heading and hide a required 7+ years ask.
            pref_start = max(sent_start, m.start() - 120)
            pref_end = min(sent_end, m.end() + 120)
            # Narrow to this list item / clause so a neighbouring item's
            # "preferred" ("..., 5+ preferred" or "degree is preferred + Minimum
            # 4 years") does not hide a required ask.
            seps = [x.end() for x in CLAUSE_SEP_RE.finditer(desc, pref_start, m.start())]
            if seps:
                pref_start = max(seps)
            nxt_sep = CLAUSE_SEP_RE.search(desc, m.end(), pref_end)
            if nxt_sep:
                pref_end = nxt_sep.start()
            heading_pref = False
            if sent_start > 0 and desc[sent_start - 1] == "\n":
                prev_nl = desc.rfind("\n", 0, sent_start - 1)
                prev_line_start = prev_nl + 1 if prev_nl != -1 else 0
                if sent_start - prev_line_start <= 80:
                    heading_pref = bool(PREF_RE.search(desc[prev_line_start:sent_start]))
            if heading_pref or PREF_RE.search(desc[pref_start:pref_end]):
                continue
            if atmost:
                # "up to N" is a ceiling, so the implied minimum is 0.
                cap = high if high is not None else low
                kept.append((low, cap, False, True))
                continue
            if plus and high is None:
                if low > 2:
                    over.append(low)
                else:
                    kept.append((low, None, True, False))
                continue
            if high is not None:
                if low > 2:
                    over.append(low)
                else:
                    kept.append((low, high, False, False))
                continue
            if low > 2:
                over.append(low)
            else:
                kept.append((low, low, False, False))
    return over, kept


def years_req(*texts):
    """Scan title and description for required years.

    Returns (over_cap, keep_label). over_cap is set when the *minimum*
    required years is above 2: 3+, 3-5, 6-9 years Exp, minimum of 3, at
    least three, and a plain "3 years". Asks whose minimum is 2 or less
    stay eligible, including 2+, 2-4, 2-5, 1-3, 0-2, and a plain "2 years".
    Preferred-only years are ignored.
    """
    over, kept = _years_scan(texts)
    if over:
        return min(over), None
    if not kept:
        return None, None
    kept.sort(key=lambda x: (x[0], 1 if x[2] else 0, x[1] or x[0]))
    low, high, plus, atmost = kept[-1]
    return None, _eligible_years_label(low, high, plus, atmost)


# "No experience required" and similar count as an explicit 0-year ask.
NO_EXPERIENCE_RE = re.compile(
    r"\bno\s+(?:prior\s+|previous\s+|professional\s+|work\s+|related\s+)?experience\s+"
    r"(?:is\s+)?(?:required|necessary|needed)\b|\bexperience\s+(?:is\s+)?not\s+required\b",
    re.I,
)


def min_required_years(*texts):
    """Smallest number of years the posting requires, or None if it never says.

    Uses the same scan as years_req. Several asks in one ad: the most demanding
    minimum wins ("0-1 years of Linux" plus "2 years of help desk" is 2).
    Ranges count by their low end (1-2 years is 1, 0-2 is 0), "up to N" is 0,
    and "no experience required" is 0. A minimum above 2 is returned as is
    (every run drops those).
    """
    over, kept = _years_scan(texts)
    if over:
        return min(over)
    if kept:
        return max(0 if atmost else low for low, _high, _plus, atmost in kept)
    if any(t and NO_EXPERIENCE_RE.search(t) for t in texts):
        return 0
    return None


# ---- Explicit entry-level wording (run 3 accepts it in place of "no years listed") ----
# Title words that say entry level outright. "Associate" alone is not counted
# (it is also a mid-level grade at many companies).
ENTRY_TITLE_RE = re.compile(
    r"\b(?:entry[- ]?level|entry|junior|jr\.?|new[- ]grad(?:uate)?|early[- ]career|apprentice(?:ship)?|trainee)\b"
    r"|\b(?:level|tier)\s*(?:1|i)\b",
    re.I,
)
ENTRY_DESC_RE = re.compile(
    r"\bentry[- ]level\b|\bnew[- ]grad(?:uate)?s?\b|\brecent\s+(?:college\s+|university\s+)?grad(?:uate)?s?\b"
    r"|\bearly[- ]career\b",
    re.I,
)
ENTRY_SCORE_DESC_RE = re.compile(r"new grad|entry[- ]level|early career|recent grad|graduating with", re.I)
ENTRY_NEGATED_RE = re.compile(r"\bnot\s+(?:an?\s+)?$|\bno\s+$|\bnon[- ]?$", re.I)


# A sentence that sends new grads elsewhere ("Recent graduate? Explore our
# internship openings", "New grads: see our university careers page") is not
# entry-level wording for this role.
ENTRY_REDIRECT_RE = re.compile(
    r"\bintern(?:s|ship|ships)?\b|\bco-?ops?\b|\buniversity\s+(?:recruiting|careers?|programs?|page|site|team|hiring)|"
    r"\bcampus\s+(?:recruiting|careers?|programs?|page|site|hiring)|\bearly[- ]careers?\s+(?:page|site|programs?|team|portal)|"
    r"\bother\s+(?:openings|roles|positions|opportunities)\b|\bcareers?\s+(?:page|site)\b",
    re.I,
)


def _line_around(text, start, end):
    left = text.rfind("\n", 0, start) + 1
    right = text.find("\n", end)
    return text[left:right if right != -1 else len(text)]


def entry_desc_mention(desc, rx=None):
    """True when the text has genuine entry-level / new-grad wording.

    Skips negated mentions ("not an entry-level role") and redirects:
    a "Recent graduate?" call-out, or a line pointing new grads to
    internship, university, campus or careers pages.
    """
    desc = desc or ""
    for m in (rx or ENTRY_DESC_RE).finditer(desc):
        if ENTRY_NEGATED_RE.search(desc[max(0, m.start() - 12):m.start()]):
            continue
        if re.match(r"\s*\?", desc[m.end():m.end() + 3]):
            continue  # "Recent graduate?" / "New grad?" call-out
        if ENTRY_REDIRECT_RE.search(_line_around(desc, m.start(), m.end())):
            continue
        return True
    return False


def explicit_entry_level(title, desc=""):
    """True when the title or text says entry level / new grad / junior outright.

    "No experience required" also counts. "This is not an entry-level role"
    does not, and neither does a line sending new grads to internship or
    university pages. A trailing level I or 1 in the title is not enough
    on its own: it is a grade, not an entry-level declaration, and must
    not override a years cap.
    """
    if ENTRY_TITLE_RE.search(title or ""):
        return True
    desc = desc or ""
    if entry_desc_mention(desc):
        return True
    return bool(NO_EXPERIENCE_RE.search(desc))


# ---- Security clearance (all runs) ----
# Michael is a US citizen with no clearance and would like to obtain one.
#   exclude  the posting needs a clearance you already hold: active / current /
#            existing / interim Secret, Top Secret, TS/SCI, Public Trust or
#            polygraph; "must possess/hold/have" one; "required to start";
#            "(Cleared)", "Top Secret" or "TS/SCI" in the title; also "<level>
#            clearance is required" / "requires a <level> clearance" /
#            "Minimum Clearance Required: <level>" / "US Citizenship with TS/SCI".
#            Wins over obtain wording in other sentences, but not when the same
#            sentence offers to obtain it ("Ability to obtain an Interim Secret
#            clearance", "Active Secret Clearance or ability to obtain one").
#   sponsor  "ability/able to obtain", "eligible for/to obtain", "willing to
#            obtain/undergo", "will sponsor": sorted higher, note "clearance
#            sponsored".
#   flag     a preferred / a plus / may be required clearance (including
#            "strongly preferred"), or any other clearance mention: kept with a note.
# Public Trust is treated the same as Secret everywhere.
_CLR_LEVEL = (
    r"(?:(?:u\.?s\.?|dod|d\.o\.d\.|government|federal|doe|dhs)\s+)?(?:security\s+)?"
    r"(?:top[- ]secret(?:\s*/\s*sci)?|secret|ts\s*/\s*sci|\bts\b|public[- ]trust|polygraph|\bpoly\b|"
    r"q\s+clearance|l\s+clearance|(?:security\s+)?clearance)"
)
CLEARANCE_CTX_RE = re.compile(
    r"clearance|polygraph|public[- ]trust|ts\s*/\s*sci|top[- ]secret|\bsecret\s+(?:level|security|clearance)\b",
    re.I,
)
CLEARANCE_HELD_RE = re.compile(
    r"\b(?:active|current|currently\s+held|existing|interim|in[- ]place)\s+"
    r"(?:(?:and|or)\s+(?:active|current|interim|existing)\s+|or\s+higher\s+)?" + _CLR_LEVEL +
    r"|\bmust\s+(?:currently\s+)?(?:possess|hold|have)\s+(?:and\s+(?:maintain|keep)\s+)?(?:an?\s+|the\s+)?"
    r"(?:active\s+|current\s+|valid\s+)?" + _CLR_LEVEL +
    r"|(?:clearance|polygraph|\bpoly\b|ts\s*/\s*sci|secret|public[- ]trust)\b[^.\n]{0,60}?\brequired\s+to\s+start\b(?!\s*:\s*(?:none|n/?a|no\b|not\s+applicable))"
    r"|\bto\s+start\s*:\s*(?:top[- ]secret|secret|ts|public[- ]trust)",
    re.I,
)
CLEARANCE_TITLE_RE = re.compile(r"\(cleared\)|\bcleared\b|top[- ]secret|\bts\s*/\s*sci\b", re.I)
CLEARANCE_OBTAIN_RE = re.compile(
    r"\b(?:ability|able|can)\s+to\s+(?:obtain|get|acquire|attain|be\s+granted)\b|\bcan\s+obtain\b|"
    r"\beligib(?:le|ility)\s+(?:for|to\s+(?:obtain|receive|be\s+granted))\b|"
    r"\bwilling(?:ness)?\s+to\s+(?:obtain|undergo|apply\s+for|submit\s+to)\b|"
    r"\bwill\s+(?:sponsor|be\s+sponsored)\b|\bsponsor(?:ship)?\s+(?:for|of)\s+(?:an?\s+)?(?:security\s+)?clearance",
    re.I,
)
CLEARANCE_PREF_RE = re.compile(
    r"prefer|a\s+plus|is\s+a\s+plus|nice[- ]to[- ]have|desired|desirable|bonus|\bmay\s+be\s+required|advantage|ideally",
    re.I,
)
CLEARANCE_SPONSOR_BONUS = 3
# Second set of already-held patterns (Dec 9, 2026, General Dynamics Mission
# Systems "TS/SCI security clearance is required at time of hire"):
#   "<level> clearance is required", "<level> clearance required",
#   "<level> clearance and US Citizenship are required",
#   "requires a <level> clearance" (not "will require", not boilerplate
#   "For positions requiring a security clearance"),
#   "Minimum/Clearance Type Required: <level>",
#   "requires candidates to ... possess a <level>", "US Citizen possessing a <level>",
#   "US Citizenship with TS/SCI ... clearance".
# Not counted when the same sentence says you only need to be able to obtain
# the clearance ("Ability to obtain the appropriate ... clearance is required"),
# when "required" is followed by a colon and then something other than a level
# ("Clearance Required: US citizenship is required to attain ..."), or when the
# level is "required to obtain" / "as required by contract".
_CLR_LEVEL_NAME = r"(?:top[- ]secret|secret|ts\b|ts\s*/\s*sci|public[- ]trust|polygraph)"
CLEARANCE_HELD_REQUIRED_RE = re.compile(
    r"(?:" + _CLR_LEVEL + r")\b(?:\s*\((?:top[- ]secret|secret|ts(?:\s*/\s*sci)?)\))?"
    r"(?:\s+(?:with\s+)?(?:an?\s+)?(?:(?:full[- ]scope|ci|counter[- ]intelligence|lifestyle)\s+)?poly(?:graph)?|\s+(?:or\s+higher|level))?"
    r"(?:\s*\([^)]{0,40}\))?(?:\s*(?:\)|\])?\s*(?:and|with|,)\s+(?:u\.?s\.?\s+)?citizenship)?\s*(?:is\s+|are\s+)?required\b"
    r"(?!\s+(?:to\s+(?:obtain|attain|apply|be\s+granted)|by\s+contract))"
    r"(?!\s*:(?!\s*(?:an?\s+)?" + _CLR_LEVEL_NAME + r"))"
    r"|(?<!will\s)(?<!positions\s)\b(?:requires?|requiring)\s+(?:that\s+)?(?:an?\s+|the\s+)?" + _CLR_LEVEL +
    r"|\bclearance\s+(?:type\s+|level\s+)?required\s*:\s*(?:an?\s+)?" + _CLR_LEVEL_NAME +
    r"|\brequires?\s+(?:that\s+)?(?:the\s+)?(?:candidates?|applicants?|you)\s+(?:to\s+)?"
    r"(?:be\s+(?:an?\s+)?(?:u\.?s\.?\s+)?citizens?\s+and\s+)?possess(?:es)?\s+(?:an?\s+)?" + _CLR_LEVEL +
    r"|\b(?:citizen|citizenship)\s+possessing\s+(?:an?\s+)?" + _CLR_LEVEL +
    r"|\bcitizenship\s+with\s+(?:an?\s+)?" + _CLR_LEVEL,
    re.I,
)
# Obtain wording beyond CLEARANCE_OBTAIN_RE; like it, cancels an already-held
# match in the same sentence.
CLEARANCE_OBTAINABLE_RE = re.compile(r"\bobtainable\b|\bobtain\s*/\s*retain\b", re.I)


def _clause_around(text, start, end):
    """Sentence / list item around a match (stops at . ! ? newline, a literal
    "\\n" left in some Adzuna text, and bullets)."""
    left = 0
    for m in re.finditer(r"[.!?\n•]|\\n|\s[-+*]\s", text[:start]):
        if not _is_abbrev_period(text, m.start()):
            left = m.end()
    right = len(text)
    for m in re.finditer(r"[.!?\n•]|\\n|\s[-+*]\s", text[end:]):
        if not _is_abbrev_period(text, end + m.start()):
            right = end + m.start()
            break
    return text[left:right]


def clearance_status(title, desc=""):
    """("exclude" | "sponsor" | "flag" | None, note) for security-clearance wording."""
    title = title or ""
    desc = desc or ""
    if CLEARANCE_TITLE_RE.search(title):
        return "exclude", "clearance already required"
    if not CLEARANCE_CTX_RE.search(title + " " + desc):
        return None, ""
    held, preferred = False, False
    for rx in (CLEARANCE_HELD_RE, CLEARANCE_HELD_REQUIRED_RE):
        for m in rx.finditer(desc):
            clause = _clause_around(desc, m.start(), m.end())
            if CLEARANCE_PREF_RE.search(clause):
                preferred = True  # "Strong preference for active TS/SCI" is kept, flagged
                continue
            if CLEARANCE_OBTAIN_RE.search(clause) or CLEARANCE_OBTAINABLE_RE.search(clause):
                # "Ability to obtain an Interim Secret clearance" / "Active Secret
                # Clearance or ability to obtain one": the candidate may obtain it.
                continue
            held = True
    if held:
        return "exclude", "clearance already required"
    obtain = False
    for m in CLEARANCE_OBTAIN_RE.finditer(desc):
        clause = _clause_around(desc, m.start(), m.end())
        if CLEARANCE_CTX_RE.search(clause) or re.search(r"\bsecret\b", clause, re.I):
            obtain = True
            break
    if obtain:
        return "sponsor", "clearance sponsored"
    for m in CLEARANCE_CTX_RE.finditer(desc):
        if CLEARANCE_PREF_RE.search(_clause_around(desc, m.start(), m.end())):
            preferred = True
            break
    if preferred:
        return "flag", "clearance preferred"
    return "flag", "clearance mentioned"


# ---- Degree requirement (run 3) ----
BACHELOR_RE = re.compile(
    r"\bbachelor(?:'|’)?s?\b|\bb\.\s?s\.|\bb\.\s?a\.|\bb\.?\s?sc\b|\bbs\s*/\s*(?:ms|ba)\b|\bba\s*/\s*bs\b"
    r"|\b(?:bs|ba)\s+(?:degree|in)\b|\bundergraduate\s+degree\b"
    r"|\b(?:bs|ba|b\.\s?s\.?|b\.\s?a\.?)\s*(?:or|and|/)\s*(?:ms|ma|m\.\s?s|m\.\s?a|master)"
    r"|\b(?:4|four)[- ]year\s+(?:college\s+|university\s+)?degree\b",
    re.I,
)
MASTER_RE = re.compile(
    r"\bmaster(?:'|’)?s?\s+(?:degree|of|in)\b|\bm\.\s?s\.|\bm\.?\s?sc\b|\bms\s+(?:degree|in)\b"
    r"|\bms\s*/\s*phd\b|\bgraduate\s+degree\b|\bmba\b",
    re.I,
)
DEGREE_PREF_RE = re.compile(
    r"prefer|nice[- ]to[- ]have|\ba\s+plus\b|is\s+a\s+plus|bonus|desired|desirable|ideally|advantageous|not\s+required",
    re.I,
)
DEGREE_REQ_HEAD_RE = re.compile(
    r"requirements|required|minimum\s+qualifications|basic\s+qualifications|what\s+you(?:'|’)?ll\s+need|"
    r"what\s+you\s+need|must[- ]haves?|who\s+you\s+are|qualifications",
    re.I,
)
DEGREE_PREF_HEAD_RE = re.compile(
    r"preferred\s+(?:qualifications|skills|experience)|nice[- ]to[- ]haves?|bonus\s+points|pluses|"
    r"additional\s+qualifications|ideally\s+you",
    re.I,
)
TECH_FIELD_RE = re.compile(
    r"computer|electrical|electronic|engineering|information\s+(?:technology|systems|security|science)|"
    r"\bit\b|\bmis\b|\bcis\b|cyber|mathemat|\bmath\b|physics|\bstem\b|technical\s+(?:field|discipline|degree)|"
    r"network|data\s+science|statistics",
    re.I,
)
EQUIVALENT_RE = re.compile(r"\bor\s+(?:the\s+)?equivalent\b|equivalent\s+(?:\w+\s+){0,2}experience|in\s+lieu\s+of", re.I)


_ABBREV_TAIL_RE = re.compile(r"(?:\bph|\bd|\bb\.?\s?sc|\bm\.?\s?sc|\betc|\bvs|\bincl|\bu\.s|\bjr|\bsr|\bno)$", re.I)


def _is_abbrev_period(text, i):
    """True when text[i] is a period inside an abbreviation (Ph.D., M.S., B.S., e.g., i.e., U.S.)."""
    if i < 0 or i >= len(text) or text[i] != ".":
        return False
    # Single letter before the period: the B. / S. / M. / A. / e. / g. / i. pieces.
    if i >= 1 and text[i - 1].isalpha() and (i < 2 or not text[i - 2].isalpha()):
        return True
    return bool(_ABBREV_TAIL_RE.search(text[max(0, i - 6):i]))


def _sentence_bounds(text, start, end):
    left = -1
    for ch in ".;!?\n•":
        i = text.rfind(ch, 0, start)
        while ch == "." and i != -1 and _is_abbrev_period(text, i):
            i = text.rfind(ch, 0, i)
        left = max(left, i)
    rights = []
    for ch in ".;!?\n•":
        i = text.find(ch, end)
        # Do not split on the periods inside Ph.D. / M.S. / B.S. / e.g. / i.e.
        while ch == "." and i != -1 and _is_abbrev_period(text, i):
            i = text.find(ch, i + 1)
        if i != -1:
            rights.append(i)
    return left + 1, (min(rights) if rights else len(text))


def degree_req(*texts):
    """Find a bachelor's or master's degree ask.

    Returns None when no degree is mentioned, else a dict:
      level      "bachelor" or "master" (the lowest level the ad asks for)
      required   False when every mention is preferred / nice to have
      technical  a CS / CE / EE / IT / engineering / math / STEM field is named
      equivalent "or equivalent experience" is offered in place of the degree
    A mention under a later "Preferred qualifications" heading, or in a
    sentence that says preferred / a plus, is not required.
    """
    best = None
    for text in texts:
        if not text:
            continue
        for level, rx in (("bachelor", BACHELOR_RE), ("master", MASTER_RE)):
            for m in rx.finditer(text):
                a, b = _sentence_bounds(text, m.start(), m.end())
                sent = text[a:b]
                back = text[max(0, a - 600):a]
                # Latest heading wins; "Preferred Qualifications" beats the
                # "Qualifications" it contains.
                heads = [(h.end(), 0) for h in DEGREE_REQ_HEAD_RE.finditer(back)]
                heads += [(h.end(), 1) for h in DEGREE_PREF_HEAD_RE.finditer(back)]
                under_pref = bool(heads) and max(heads)[1] == 1
                required = not (DEGREE_PREF_RE.search(sent) or under_pref)
                hit = dict(level=level, required=required,
                           technical=bool(TECH_FIELD_RE.search(sent)),
                           equivalent=bool(EQUIVALENT_RE.search(sent)))
                rank = (hit["required"], level == "bachelor", hit["technical"])
                if best is None or rank > best[0]:
                    best = (rank, hit)
    return best[1] if best else None


def degree_label(d):
    if not d:
        return ""
    lvl = "BS/BA" if d["level"] == "bachelor" else "MS"
    bits = [lvl + (" req." if d["required"] else " preferred")]
    if d["technical"]:
        bits.append("technical")
    if d["equivalent"]:
        bits.append("or equiv. exp.")
    return " ".join(bits[:1]) + ("" if len(bits) == 1 else " (" + ", ".join(bits[1:]) + ")")


# ---- US location check (run 3 is US-only) ----
US_STATE_CODES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
    "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
US_STATE_NAMES_RE = re.compile(
    r"\b(?:alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|"
    r"idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    r"mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|"
    r"north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|"
    r"district of columbia)\b",
    re.I,
)
US_CITY_RE = re.compile(
    r"\b(?:san francisco|seattle|austin|chicago|boston|los angeles|denver|atlanta|dallas|houston|miami|"
    r"philadelphia|pittsburgh|portland|phoenix|san diego|san jose|salt lake city|minneapolis|detroit|"
    r"nashville|raleigh|charlotte|baltimore|columbus|cincinnati|cleveland|st\.? louis|kansas city|"
    r"bellevue|redmond|palo alto|mountain view|menlo park|sunnyvale|santa clara|oakland|arlington|"
    r"reston|mclean|herndon|tampa|orlando|jacksonville|indianapolis|milwaukee|sacramento|las vegas|"
    r"washington,?\s*d\.?c\.?)\b",
    re.I,
)
_STATE_CODE_RE = re.compile(r"(?:,|-|\s)\s*([A-Z]{2})\b(?!\.)")


def is_us_location(loc):
    """True when a location names a US state, US city, or the US itself."""
    loc = loc or ""
    if not loc.strip():
        return False
    if any(m.group(1) in US_STATE_CODES for m in _STATE_CODE_RE.finditer(loc)):
        return True
    if re.search(r"\bUS[-\s]", loc):
        return True
    return bool(US_STATE_NAMES_RE.search(loc) or US_CITY_RE.search(loc) or US_RE.search(loc))


PAY_AMOUNT = (
    r"\$\s*"
    r"(\d{1,3}(?:,\d{3})+(?:\.\d{2})?"
    r"|\d{4,7}(?:\.\d{2})?"
    r"|\d{2,3}(?:\.\d{1,2})?\s*[kK])"
)
PAY_RANGE_RE = re.compile(
    PAY_AMOUNT + r"\s*(?:[-–—]|to)\s*(?:USD\s*)?(?:[A-Z]{1,3})?" + PAY_AMOUNT,
    re.I,
)
PAY_SINGLE_RE = re.compile(PAY_AMOUNT, re.I)
PAY_ESTIMATED_RE = re.compile(r"estimat|predict|salary comparison", re.I)

def _pay_val(tok):
    tok = tok.replace(",", "").replace(" ", "")
    return float(tok[:-1]) * 1000 if tok[-1] in "kK" else float(tok)

def _pay_is_estimated(text, start, end):
    """True when this figure is labeled estimated/predicted on its own line.

    Only the current line before the amount, plus a short window after it, is
    checked so a later posted salary is not swallowed by an earlier estimate.
    """
    line_start = text.rfind("\n", 0, start) + 1
    after = text[end:min(len(text), end + 40)]
    return bool(PAY_ESTIMATED_RE.search(text[line_start:start] + after))

def parse_pay(text):
    """Return (min,max) annual USD from the first posted salary, or (None,None).

    Accepts a $ range or a single $ figure, with or without thousands
    separators and optional cents. Ignores Adzuna/board 'estimated' or
    'predicted' figures. Amounts under $20,000 are ignored so hourly, per-task,
    and stipend figures are not treated as annual pay.
    """
    if not text:
        return None, None
    for m in PAY_RANGE_RE.finditer(text):
        if _pay_is_estimated(text, m.start(), m.end()):
            continue
        a, b = _pay_val(m.group(1)), _pay_val(m.group(2))
        lo, hi = (a, b) if a <= b else (b, a)
        if lo >= 20000:
            return lo, hi
    for m in PAY_SINGLE_RE.finditer(text):
        if _pay_is_estimated(text, m.start(), m.end()):
            continue
        a = _pay_val(m.group(1))
        if a >= 20000:
            return a, a
    return None, None


EQUITY_ONLY_RE = re.compile(
    r"equity[-\s]+only|"
    r"only\s+(?:an?\s+)?equity|"
    r"there\s+is\s+no\s+base\s+salary|"
    r"\bno\s+base\s+salary\b|"
    r"compensation is provided in company equity",
    re.I,
)
UNPAID_RE = re.compile(r"\bunpaid\b", re.I)
PER_TASK_PAY_RE = re.compile(r"\$[^.\n]{0,60}\bper\s+task\b|\bper\s+task\b.{0,40}\$", re.I)
AI_TRAINING_GIG_RE = re.compile(
    r"AI training projects?|contribute to AI training|"
    r"AI training (?:data|platform|tasks?)",
    re.I,
)
CODING_POSITION_RE = re.compile(
    r"(?:position|role|title)\s*:\s*software\s+(?:engineer|developer)",
    re.I,
)
# Clinical/medical department words in the title. Bare "clinical", "hospital",
# and "medical" are omitted so hospital IT and medical-device field service stay in.
CLINICAL_TITLE_RE = re.compile(
    r"cardiolog|cardiac|oncolog|\bnursing\b|\bnurse\b|radiolog|neurolog|"
    r"pediatric|obstetric|gynecolog|anesthes|orthopedic|psychiatr|"
    r"pulmonolog|nephrolog|gastroenterolog|hematolog|ophthalmolog|"
    r"\bpharmacy\b|\bpharmacist\b|\bmedical assistant\b|\bpatient care\b",
    re.I,
)
SOCIAL_CX_RE = re.compile(
    r"social support|community (?:support|manager|management|moderator)|"
    r"social media support",
    re.I,
)
# Chip-design "network-on-chip" / "Networking / NoC" is not a NOC ops role.
NETWORK_ON_CHIP_RE = re.compile(
    r"network[-\s]on[-\s]chip|networking\s*/\s*noc|\bRTL\b.{0,40}\bnoc\b|\bnoc\b.{0,40}\bRTL\b",
    re.I,
)
COORDINATOR_TITLE_RE = re.compile(
    r"\b(?:project|program)\s+(?:coordinator|associate)s?\b",
    re.I,
)
COORDINATOR_TECH_RE = re.compile(
    r"\b(?:it|information technology|technical|technology|systems?|"
    r"infrastructure|implementation|integration|software|security|cloud|"
    r"devops|network|sre|qa|linux|hardware)\b",
    re.I,
)


def equity_only(*texts):
    """True when the posting is equity-only, with no base salary.

    Unpaid roles are handled separately and are still dropped. Salary plus
    equity does not match.
    """
    blob = "\n".join(t for t in texts if t)
    return bool(blob and EQUITY_ONLY_RE.search(blob))


def unpaid(*texts):
    """True when the posting is unpaid (not merely equity-only)."""
    blob = "\n".join(t for t in texts if t)
    return bool(blob and UNPAID_RE.search(blob))


def per_task_pay(*texts):
    blob = "\n".join(t for t in texts if t)
    return bool(blob and PER_TASK_PAY_RE.search(blob))


def ai_training_gig(*texts):
    blob = "\n".join(t for t in texts if t)
    return bool(blob and AI_TRAINING_GIG_RE.search(blob))


# Guard / patrol / alarm work and teaching posts that match "security" or "cyber" in the title.
# Title-only: IT and cybersecurity ads may mention access control or CCTV in the body.
PHYSICAL_SECURITY_TITLE_RE = re.compile(
    r"(?<!information )(?<!cyber )(?<!it )\bsecurity\s+(?:officer|guard|patrol|supervisor|agent|screener|systems?)s?\b"
    r"|\b(?:armed|unarmed)\s+(?:security|guard|officer)|\bloss\s+prevention\b"
    r"|\balarm\b|\bpatrol\b|\bsecurity\s+guards?\b",
    re.I,
)
TEACHING_TITLE_RE = re.compile(r"\bfaculty\b|\bprofessor\b|\badjunct\b|\binstructor\b|\blecturer\b", re.I)

# Spoken / written human languages other than English. "programming language" is not in this list.
_NON_ENGLISH_LANG = (
    r"spanish|french|japanese|chinese|mandarin|cantonese|korean|german|portuguese|"
    r"italian|arabic|hindi|russian|vietnamese|tagalog|polish|hebrew|dutch|greek|"
    r"turkish|thai|urdu|bengali|punjabi|farsi|persian|ukrainian|romanian|czech|"
    r"hungarian|swedish|norwegian|danish|finnish|filipino|haitian|creole"
)
NON_ENGLISH_LANG_RE = re.compile(r"\b(?:" + _NON_ENGLISH_LANG + r")\b", re.I)
BILINGUAL_RE = re.compile(r"\b(?:bilingual|multilingual)\b", re.I)
LANG_PAIR_RE = re.compile(
    r"\benglish\s*[/\-]\s*(?:" + _NON_ENGLISH_LANG + r")\b"
    r"|\b(?:" + _NON_ENGLISH_LANG + r")\s*[/\-]\s*english\b",
    re.I,
)
LANG_LEVEL_RE = re.compile(
    r"\b(?:" + _NON_ENGLISH_LANG + r")\s*:\s*(?:basic|proficient|fluent|native|conversational|intermediate|advanced)\b",
    re.I,
)
LANG_FLUENCY_RE = re.compile(
    r"\b(?:professional\s+)?(?:fluen(?:t|cy)|proficien(?:t|cy)|native(?:\s+speaker)?)\s+"
    r"(?:in\s+)?(?:" + _NON_ENGLISH_LANG + r")\b"
    r"|\b(?:" + _NON_ENGLISH_LANG + r")\s+(?:fluen(?:t|cy)|proficien(?:t|cy)|required)\b",
    re.I,
)
LANG_OPTIONAL_RE = re.compile(
    r"\b(?:plus|preferred|prefer(?:red)?|welcome[sd]?|nice to have|a plus|optional|bonus|desired|asset)\b",
    re.I,
)
INTERN_REQUIRED_RE = re.compile(
    r"\b(?:previous|prior|former)\b.{0,48}\bintern(?:ships?)?\b"
    r"|\b(?:previous|prior|former)\s+and/or\s+active\b.{0,48}\bintern"
    r"|\bactive\s+(?:\w+\s+){0,3}internships?\b"
    r"|\bcurrent\s+(?:\w+\s+){0,3}internships?\b.{0,24}\brequired\b"
    r"|\bformer\s+interns?\b"
    r"|\bmust\s+(?:have\s+been|be)\s+(?:an?\s+)?(?:former\s+)?interns?\b"
    r"|\bcompleted\s+(?:an?\s+)?(?:previous\s+|prior\s+)?(?:\w+\s+){0,3}internship\b",
    re.I | re.S,
)
CONTRACT_BID_RE = re.compile(
    r"\bRFP\s*[-#:]?\s*\d|\brequest for proposals?\b|\bworkshare\b|"
    r"\bconsultant applicant\b|\bindividual consultant application\b|"
    r"\bcompetitive procurement\b",
    re.I,
)
CONTRACT_BID_TITLE_RE = re.compile(r"\bRFP\b|\brequest for proposals?\b", re.I)
DESC_LOCATION_LINE_RE = re.compile(
    r"(?im)^\s*(?:work\s+)?location\s*:\s*(.+?)\s*$"
)
BASED_OUT_OF_RE = re.compile(
    r"\bbased out of\s+([A-Za-z][A-Za-z0-9 .'-]{1,40}?,\s*[A-Za-z.]{2,}(?:\s+[A-Za-z.]{2,})?)",
    re.I,
)
ONSITE_IN_RE = re.compile(
    r"\b(?:fully\s+)?on-?site(?:\s+position)?\s+in\s+"
    r"([A-Za-z][A-Za-z0-9 .'-]{1,40}?,\s*[A-Za-z.]{2,}(?:\s+[A-Za-z.]{2,})?)",
    re.I,
)
_REMOTE_LOCATION_FILLER_RE = re.compile(
    r"^(?:remote|united states|usa|u\.s\.a?|us|worldwide|anywhere|global)"
    r"(?:\s*[,/|-]\s*(?:remote|united states|usa|u\.s\.a?|us|worldwide|anywhere|global))*$",
    re.I,
)


def physical_security_or_teaching_title(title):
    return bool(PHYSICAL_SECURITY_TITLE_RE.search(title or "") or TEACHING_TITLE_RE.search(title or ""))


def _optional_language_mention(text, start, end):
    a, b = _sentence_bounds(text, start, end)
    return bool(LANG_OPTIONAL_RE.search(text[a:b]))


def language_requirement(title, desc=""):
    """True when the title or description requires a non-English language.

    Optional / plus / preferred / welcomed mentions stay eligible. Bare English
    requirements and "programming language" do not count.
    """
    title = title or ""
    desc = desc or ""
    if BILINGUAL_RE.search(title) or LANG_PAIR_RE.search(title) or NON_ENGLISH_LANG_RE.search(title):
        return True
    blob = title + "\n" + desc
    for rx in (BILINGUAL_RE, LANG_PAIR_RE, LANG_LEVEL_RE, LANG_FLUENCY_RE, NON_ENGLISH_LANG_RE):
        for m in rx.finditer(blob):
            if rx is NON_ENGLISH_LANG_RE:
                # A bare language name in the body is not enough; require a
                # fluency / pair / level / bilingual cue in the same sentence.
                a, b = _sentence_bounds(blob, m.start(), m.end())
                sent = blob[a:b]
                if not (BILINGUAL_RE.search(sent) or LANG_PAIR_RE.search(sent)
                        or LANG_LEVEL_RE.search(sent) or LANG_FLUENCY_RE.search(sent)
                        or re.search(r"\blanguage\s*:", sent, re.I)):
                    continue
            if _optional_language_mention(blob, m.start(), m.end()):
                continue
            return True
    return False


def prior_internship_required(desc):
    """True when the description requires a previous, current, or active internship."""
    text = desc or ""
    for m in INTERN_REQUIRED_RE.finditer(text):
        a, b = _sentence_bounds(text, m.start(), m.end())
        sent = text[a:b]
        if LANG_OPTIONAL_RE.search(sent) or re.search(r"\b(?:plus|preferred|nice to have)\b", sent, re.I):
            continue
        return True
    return False


def contract_bid_listing(title, desc=""):
    """True for RFP / workshare / consultant-bid listings, not ordinary jobs."""
    if CONTRACT_BID_TITLE_RE.search(title or ""):
        return True
    return bool(CONTRACT_BID_RE.search((title or "") + "\n" + (desc or "")))


def _clean_desc_location(raw):
    loc = re.sub(r"\s+", " ", (raw or "").strip(" .;|-"))
    loc = re.split(r"\s*[;|/]\s*|\s+or\s+", loc, maxsplit=1, flags=re.I)[0].strip()
    loc = re.sub(r"\s*\(.*\)$", "", loc).strip()
    if not loc or _REMOTE_LOCATION_FILLER_RE.match(loc) or REMOTE_RE.search(loc):
        return ""
    return loc


def description_workplace_locations(desc):
    """Explicit workplace places named in a posting body."""
    text = desc or ""
    found = []
    for m in DESC_LOCATION_LINE_RE.finditer(text):
        # Keep every city on a multi-city Location line so NYC can win.
        parts = re.split(r"\s*[;|]\s*|\s+or\s+|\s*/\s*", m.group(1))
        for part in parts:
            loc = _clean_desc_location(part)
            if loc:
                found.append(loc)
    for rx in (BASED_OUT_OF_RE, ONSITE_IN_RE):
        for m in rx.finditer(text):
            loc = _clean_desc_location(m.group(1))
            if loc:
                found.append(loc)
    # Preserve order, drop duplicates.
    out, seen = [], set()
    for loc in found:
        key = loc.lower()
        if key not in seen:
            seen.add(key)
            out.append(loc)
    return out


def classify_location(loc, wide=False):
    lc = loc_class(loc)
    if not lc and wide and loc and not REMOTE_RE.search(loc) and is_us_location(loc):
        return "Other"
    return lc


def refine_location_from_desc(location, desc, wide=False, tagged_lc=None):
    """Override a mis-tagged location when the body names an explicit workplace.

    Multi-city bodies that include NYC stay NYC. Remote-tagged Himalayas ads
    with a "Location: City, State" line are treated as that place.
    """
    tagged = location or ""
    if tagged_lc is None:
        tagged_lc = classify_location(tagged, wide=wide)
    places = description_workplace_locations(desc)
    if not places:
        return tagged, tagged_lc
    classified = [(p, classify_location(p, wide=wide)) for p in places]
    if any(lc == "NYC" for _p, lc in classified):
        nyc_place = next(p for p, lc in classified if lc == "NYC")
        return (tagged if tagged_lc == "NYC" else nyc_place), "NYC"
    # Only override when the board tag is NYC/Remote (the mis-tag cases) or the
    # body is explicit about an onsite / based-out-of / Location line.
    explicit = bool(DESC_LOCATION_LINE_RE.search(desc or "") or BASED_OUT_OF_RE.search(desc or "")
                    or ONSITE_IN_RE.search(desc or ""))
    if not explicit:
        return tagged, tagged_lc
    place, lc = classified[0]
    # evaluate() drops places loc_class cannot name (Chicago, Blackshear).
    # evaluate_wide() keeps a US place as Other.
    if not lc and is_us_location(place):
        lc = "Other" if wide else None
    if tagged_lc not in ("NYC", "Remote", None) and tagged_lc == lc:
        return tagged, tagged_lc
    if tagged_lc in ("NYC", "Remote") or (tagged_lc and lc != tagged_lc) or lc is None:
        return place, lc
    return tagged, tagged_lc


def clinical_title(title):
    return bool(title and CLINICAL_TITLE_RE.search(title))


def social_cx_title(title):
    return bool(title and SOCIAL_CX_RE.search(title))


def network_on_chip_title(title):
    """True for semiconductor Network-on-Chip titles, not NOC operations."""
    return bool(title and NETWORK_ON_CHIP_RE.search(title))


def coordinator_without_tech(title):
    """Bare project/program coordinator titles are not IT roles.

    IT Project Coordinator, Technical Program Coordinator, and similar stay in.
    """
    if not title or not COORDINATOR_TITLE_RE.search(title):
        return False
    return not COORDINATOR_TECH_RE.search(title)

# Jane Street is excluded entirely (no new-grad or unpublished-salary exception).
EXCLUDE_COMPANIES = {"jane street", "janestreet"}

def _compact(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())

def excluded_company(company, token=""):
    """True for Jane Street, including the Greenhouse/Ashby slug and 'Jane Street, LLC'."""
    if re.search(r"\bjane\s*street\b", company or "", re.I):
        return True
    for part in (company, token):
        c = _compact(part)
        if c == "janestreet" or c.startswith("janestreet"):
            return True
    return False

def coding_excluded(title, desc=""):
    """True for software-development titles, including SDET.

    The word engineer is not itself a coding signal. Support titles stay eligible.
    Software Tester / Software Test Engineer stay eligible. A software, web, or
    frontend title that only mentions performance does not. A posting whose
    body names the position as Software Engineer / Developer is also excluded,
    because some boards retitle those ads (e.g. 'Systems Engineer').
    """
    if DEV_IN_TEST_RE.search(title):
        return True
    if re.search(r"\bweb\b", title, re.I) and re.search(r"\bperformance\b", title, re.I):
        return True
    if desc and CODING_POSITION_RE.search(desc):
        return True
    if not CODING_RE.search(title):
        return False
    if re.search(r"support", title, re.I):
        return False
    if SOFTWARE_TEST_TITLE_RE.search(title) and not re.search(
            r"\b(developer|developers|development|programmer|\bswe\b)\b", title, re.I):
        if re.search(r"\bengineers?\b", title, re.I) and not re.search(
                r"\bsoftware\s+test(?:ing|ers?)?\s+engineers?\b", title, re.I):
            return True
        return False
    return True

def senior_excluded(title):
    """True for senior/staff/lead/architect titles and level 3+.

    Architect stays in that set. The exception is a solutions architect title
    with an explicit junior marker (associate, junior, jr, new grad, early
    career, entry-level, apprentice, or level I). Missing years in the ad
    do not create that exception. Another seniority word still excludes it.
    A role word followed by 1, 2, I, or II stays eligible; 3, 4, 5, III,
    IV, and higher are senior.
    """
    if SENIOR_LEVEL_RE.search(title or ""):
        return True
    if not SENIOR_RE.search(title):
        return False
    if JUNIOR_SOLUTIONS_ARCHITECT_RE.search(title) and not OTHER_SENIOR_RE.search(title):
        return False
    return True

def get(url, timeout=30):
    for a in range(3):
        try: return _get(url, timeout)
        except urllib.error.HTTPError as e:
            if e.code == 404: raise
            time.sleep(2)
    return _get(url, timeout)

def _get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "job-leads/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def strip(s):
    """Plain text from ATS HTML. Greenhouse `content` is often &lt;p&gt;-escaped."""
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", s)
    s = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", s)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p>", "\n", s, flags=re.I)
    s = re.sub(r"</h[1-6]>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s+", "\n", s)
    return s.strip()

def gh(tok):
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{tok}/jobs?content=true")
    co = None
    for j in d.get("jobs", []):
        co = co or j.get("company_name") or tok
        yield dict(id=f"gh:{tok}:{j['id']}", title=j["title"], company=j.get("company_name") or tok,
                   location=(j.get("location") or {}).get("name", ""), url=j.get("absolute_url"),
                   posted=(j.get("updated_at") or "")[:10], desc=strip(j.get("content")), salary="", source="Greenhouse")

def lv(tok):
    for j in get(f"https://api.lever.co/v0/postings/{tok}?mode=json"):
        c = j.get("categories") or {}
        locs = [c.get("location") or ""] + (c.get("allLocations") or [])
        sr = j.get("salaryRange") or {}
        sal = f"{sr.get('currency','')} {sr.get('min'):,}–{sr.get('max'):,}" if sr.get("min") else ""
        ts = j.get("createdAt")
        yield dict(id=f"lv:{tok}:{j['id']}", title=j["text"], company=tok.capitalize(),
                   location="; ".join(dict.fromkeys(l for l in locs if l)) + (" (" + j.get("workplaceType","") + ")" if j.get("workplaceType") else ""),
                   url=j.get("hostedUrl"), posted=datetime.fromtimestamp(ts/1000, timezone.utc).strftime("%Y-%m-%d") if ts else "",
                   desc=strip(j.get("descriptionPlain") or j.get("description")) + " " + strip(" ".join(l.get("content","") for l in j.get("lists") or [])),
                   salary=sal, source="Lever")

def ash(tok):
    d = get(f"https://api.ashbyhq.com/posting-api/job-board/{tok}?includeCompensation=true")
    for j in d.get("jobs", []):
        locs = [j.get("location") or ""] + [s.get("location","") for s in j.get("secondaryLocations") or []]
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        yield dict(id=f"ab:{tok}:{j['id']}", title=j["title"], company=tok.replace("-"," ").title(),
                   location="; ".join(dict.fromkeys(l for l in locs if l)) + (" (" + j.get("workplaceType","") + ")" if j.get("workplaceType") else ""),
                   url=j.get("jobUrl"), posted=(j.get("publishedAt") or "")[:10],
                   desc=strip(j.get("descriptionPlain") or j.get("descriptionHtml")), salary=comp, source="Ashby")

def hn():
    d = get("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&query=who%20is%20hiring")
    sid = next(h["objectID"] for h in d["hits"] if "who is hiring" in h["title"].lower())
    item = get(f"https://hn.algolia.com/api/v1/items/{sid}", timeout=40)
    for c in item.get("children", []):
        t = strip(c.get("text"))
        if not t: continue
        first = t.split(" | ")
        yield dict(id=f"hn:{c['id']}", title=" | ".join(first[1:3])[:120] if len(first) > 1 else t[:120],
                   company=first[0][:60], location=t[:300], url=f"https://news.ycombinator.com/item?id={c['id']}",
                   posted=(c.get("created_at") or "")[:10], desc=t, salary="", source="HN Who is hiring")


# Optional Adzuna source. Credentials come from ADZUNA_APP_ID and ADZUNA_APP_KEY.
# Free-tier call volume is limited. Local + nationwide remote search is capped at 28.
ADZUNA_API = "https://api.adzuna.com/v1/api/jobs/us/search/{page}"
ADZUNA_RESULTS_PER_PAGE = 50
ADZUNA_MAX_PAGES = 2
# Local NYC queries use up to 2 pages (8 queries, typically 16 calls). The
# nationwide remote pass uses the same 8 queries for 1 page each (8 calls).
# Cap 28 leaves a little headroom; a typical run is 24 search calls.
ADZUNA_MAX_CALLS = 28
ADZUNA_REMOTE_MAX_PAGES = 1
# One retry on HTTP 429 only: wait ADZUNA_RETRY_WAIT seconds (env override), or the
# Retry-After header when it is at most ADZUNA_RETRY_MAX_WAIT (longer: do not retry).
ADZUNA_RETRY_WAIT = 5.0
ADZUNA_RETRY_MAX_WAIT = 30.0
ADZUNA_FULLTEXT_MAX = None  # no cap: fetch every cheap-filter hit; tests may pass a numeric limit
ADZUNA_FULLTEXT_PAUSE = 0.4
ADZUNA_DETAILS = "https://www.adzuna.com/details/{id}"
ADZUNA_CACHE = os.path.join(HERE, ".adzuna-cache")
ADZUNA_MAX_DAYS_OLD = 30
ADZUNA_WHERE = "New York, NY"
ADZUNA_DISTANCE_KM = 50
# One request per query for page 1; a second page only if that query still has results
# and the call budget remains. what_or terms are OR'd; what is a general keyword search.
# category=it-jobs is applied in adzuna_search_url for every query.
ADZUNA_QUERIES = (
    {"what_or": "devops sre sysadmin linux unix"},
    {"what": "cybersecurity"},
    {"what": "IT support"},
    {"what_or": "cloud reliability helpdesk"},
    {"what_or": "QA hardware integration"},
    {"what": "systems engineer"},
    {"what_or": "IT coordinator technical coordinator"},
    {"what_or": "NOC \"network engineer\" \"network administrator\" \"network technician\" \"network analyst\" \"network specialist\" \"network operations\""},
)


def adzuna_credentials():
    """Return (app_id, app_key), or ("", "") if either is unset."""
    app_id = (os.environ.get("ADZUNA_APP_ID") or "").strip()
    app_key = (os.environ.get("ADZUNA_APP_KEY") or "").strip()
    if not app_id or not app_key:
        return "", ""
    return app_id, app_key


def adzuna_salary(raw):
    """Format a known (not predicted) salary as a $min–$max range parse_pay can read."""
    if str(raw.get("salary_is_predicted") or "0") in ("1", "true", "True"):
        return ""
    try:
        smin = raw.get("salary_min")
        smax = raw.get("salary_max")
        if smin is None and smax is None:
            return ""
        a = int(float(smin if smin is not None else smax))
        b = int(float(smax if smax is not None else smin))
        if a < 20000 and b < 20000:
            return ""
        return f"${a:,}–${b:,}"
    except (TypeError, ValueError):
        return ""


def adzuna_clean_url(url):
    """Drop utm_source from an Adzuna redirect URL.

    Adzuna puts the API app_id in utm_source, and these URLs end up on the
    page and in Telegram. The link works the same without it.
    """
    if "utm_source=" not in url:
        return url
    parts = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "utm_source"]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


def adzuna_apply_url(raw):
    """Stable Adzuna details URL. Signed /land/ad/?se=&v= redirects expire."""
    jid = str((raw or {}).get("id") or "").strip()
    if jid and jid != "None":
        return ADZUNA_DETAILS.format(id=jid)
    return adzuna_clean_url((raw or {}).get("redirect_url") or "")


def adzuna_job(raw):
    """Normalize one Adzuna search hit to the common job dict."""
    company = ((raw.get("company") or {}) if isinstance(raw.get("company"), dict) else {}).get("display_name") or ""
    location = ((raw.get("location") or {}) if isinstance(raw.get("location"), dict) else {}).get("display_name") or ""
    created = raw.get("created") or ""
    loc_obj = raw.get("location") if isinstance(raw.get("location"), dict) else {}
    area = [str(a) for a in (loc_obj.get("area") or []) if a]
    return dict(
        id=f"az:{raw.get('id')}",
        title=raw.get("title") or "",
        company=company,
        location=location,
        url=adzuna_apply_url(raw),
        posted=created[:10],
        desc=strip(raw.get("description") or ""),
        salary=adzuna_salary(raw),
        source="Adzuna",
        lat=raw.get("latitude"),
        lon=raw.get("longitude"),
        area=area,
    )


def adzuna_search_url(page, app_id, app_key, query, remote=False, distance_km=None,
                      nationwide=False, exclude_senior=False):
    """Build a US-endpoint search URL. Local queries use New York, NY + 50km.

    Remote queries omit where and distance (nationwide on jobs/us) and add
    what_and=remote so every hit must mention remote, in addition to the
    usual what / what_or terms. category=it-jobs is always set.
    distance_km overrides the local radius (the regional run uses 80 km,
    about 50 miles). nationwide drops where/distance without adding remote
    (the national run). exclude_senior adds what_exclude with seniority
    words so the few pages a run can afford are not spent on senior ads.
    """
    params = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": ADZUNA_RESULTS_PER_PAGE,
        "max_days_old": ADZUNA_MAX_DAYS_OLD,
        "sort_by": "date",
        "category": "it-jobs",
        "content-type": "application/json",
    }
    if not remote and not nationwide:
        params["where"] = ADZUNA_WHERE
        params["distance"] = distance_km or ADZUNA_DISTANCE_KM
    if exclude_senior:
        params["what_exclude"] = ADZUNA_SENIOR_EXCLUDE
    params.update(query)
    if nationwide:
        params.pop("where", None)
        params.pop("distance", None)
    if remote:
        params.pop("where", None)
        params.pop("distance", None)
        and_terms = (params.get("what_and") or "").strip()
        if and_terms:
            if not re.search(r"\bremote\b", and_terms, re.I):
                params["what_and"] = and_terms + " remote"
        else:
            params["what_and"] = "remote"
    return ADZUNA_API.format(page=page) + "?" + urllib.parse.urlencode(params)


# Adzuna passes per daily run. Free-tier limits are 25 calls/minute, 250/day,
# 1,000/week and 2,500/month. nyc 24 + regional 16 + national 16 = 56 calls a
# day (392/week, about 1,700 in a 31-day month); calls are paced to stay
# under 25/minute (ADZUNA_PAUSE).
ADZUNA_REGIONAL_DISTANCE_KM = 80  # 50 miles; our own 50-mile check is exact
ADZUNA_SENIOR_EXCLUDE = "senior sr lead principal staff manager director architect"
ADZUNA_RUN_PASSES = {
    "nyc": (
        dict(name="local", pages=ADZUNA_MAX_PAGES),
        dict(name="remote", pages=ADZUNA_REMOTE_MAX_PAGES, remote=True),
    ),
    "regional": (
        dict(name="radius-50mi", pages=ADZUNA_MAX_PAGES, distance_km=ADZUNA_REGIONAL_DISTANCE_KM,
             exclude_senior=True),
    ),
    "national": (
        dict(name="national", pages=ADZUNA_MAX_PAGES, nationwide=True, exclude_senior=True),
    ),
}
ADZUNA_PAUSE = 2.5  # seconds between search calls (env ADZUNA_PAUSE); 24 calls take about a minute


def adzuna_planned_calls(run="nyc"):
    """Most search calls a full run can make for this run's passes, under the cap."""
    n = len(ADZUNA_QUERIES)
    return min(ADZUNA_MAX_CALLS, sum(n * p["pages"] for p in ADZUNA_RUN_PASSES[run]))


def adzuna_get(url, timeout=30):
    """One Adzuna API request with no built-in retries.

    The shared get() retries every HTTP error (including 401 and 429) three
    times, which hides failures and burns rate-limited quota. fetch_adzuna
    does its own single retry on HTTP 429 only.
    """
    return _get(url, timeout)


def adzuna_retry_wait(err):
    """Seconds to wait before the one 429 retry, or None to skip the retry.

    Default wait is ADZUNA_RETRY_WAIT (env, seconds, default 5). A small
    Retry-After header (up to ADZUNA_RETRY_MAX_WAIT) is honored instead; a
    larger one means the limit will not clear soon, so no retry is made.
    """
    try:
        default = max(0.0, float(os.environ.get("ADZUNA_RETRY_WAIT", ADZUNA_RETRY_WAIT)))
    except ValueError:
        default = ADZUNA_RETRY_WAIT
    hdrs = getattr(err, "headers", None)
    raw = hdrs.get("Retry-After") if hdrs is not None and hasattr(hdrs, "get") else None
    if raw:
        try:
            ra = float(str(raw).strip())
        except ValueError:
            return default
        if ra > ADZUNA_RETRY_MAX_WAIT:
            return None
        return max(ra, 0.0)
    return default


def adzuna_error_code(exc):
    """Short, secret-free label for a failed request: 'HTTP 429' or the exception type."""
    code = getattr(exc, "code", None)
    return f"HTTP {code}" if code else type(exc).__name__


def adzuna_message(status, error, calls_ok, planned):
    """One-line human note for the page and Telegram. Empty when status is ok or skipped."""
    if status == "failed":
        what = "rate-limited (HTTP 429)" if error == "HTTP 429" else (error or "unknown error")
        return f"Adzuna failed: {what} on first call"
    if status == "partial":
        what = "rate-limited" if error == "HTTP 429" else (error or "unknown error")
        return f"Adzuna partial: {what} after {calls_ok} of {planned} calls"
    return ""


def adzuna_result(status, jobs, calls_attempted, calls_ok, retries=0, error=None, run="nyc"):
    planned = adzuna_planned_calls(run)
    out = {
        "status": status,
        "jobs": jobs,
        "calls": calls_ok,
        "calls_attempted": calls_attempted,
        "calls_ok": calls_ok,
        "calls_planned": planned,
        "retries": retries,
    }
    if error:
        out["error"] = error
        out["message"] = adzuna_message(status, error, calls_ok, planned)
    return out


def _adzuna_pause():
    try:
        sec = max(0.0, float(os.environ.get("ADZUNA_PAUSE", ADZUNA_PAUSE)))
    except ValueError:
        sec = ADZUNA_PAUSE
    time.sleep(sec)


def fetch_adzuna(get_fn=None, log=None, sleep_fn=None, retry_sleep_fn=None, run="nyc"):
    """Fetch and normalize Adzuna listings and report how the run went.

    status is one of:
      skipped  credentials unset (no calls made)
      ok       every call that was attempted succeeded
      partial  at least one call succeeded, then a call failed; jobs so far are kept
      failed   the first call failed; no jobs
    On any failure the run stops (no more calls) and "error" holds a short code
    such as "HTTP 429" or an exception type, "calls_ok" / "calls_attempted" count
    search calls, and "message" is the one-line note shown on the page. A single
    HTTP 429 is retried once after a short wait. Never raises on HTTP trouble and
    never logs credentials or request URLs.
    """
    log = print if log is None else log
    app_id, app_key = adzuna_credentials()
    if not app_id or not app_key:
        log("Adzuna skipped: ADZUNA_APP_ID or ADZUNA_APP_KEY is unset")
        return {"status": "skipped", "jobs": [], "calls": 0}
    getter = get_fn or adzuna_get
    pause = sleep_fn if sleep_fn is not None else _adzuna_pause
    wait = retry_sleep_fn if retry_sleep_fn is not None else time.sleep
    jobs, seen = [], set()
    calls_ok = calls_attempted = retries = 0
    err = None

    def request(url):
        nonlocal retries
        try:
            return getter(url)
        except Exception as e:
            if getattr(e, "code", None) != 429:
                raise
            delay = adzuna_retry_wait(e)
            if delay is None:
                raise
            log(f"Adzuna rate-limited (HTTP 429); retrying once after {delay:g}s")
            retries += 1
            wait(delay)
            return getter(url)

    def run_queries(queries, max_pages, remote, url_kw=None):
        nonlocal calls_ok, calls_attempted, err
        for query in queries:
            exhausted = False
            for page in range(1, max_pages + 1):
                if calls_attempted >= ADZUNA_MAX_CALLS:
                    exhausted = True
                    break
                calls_attempted += 1
                try:
                    data = request(adzuna_search_url(page, app_id, app_key, query, remote=remote, **(url_kw or {}))) or {}
                    results = data.get("results") or []
                    page_jobs = []
                    for raw in results:
                        job = adzuna_job(raw)
                        if job["id"] == "az:None" or not job["title"]:
                            continue
                        page_jobs.append(job)
                except Exception as e:
                    from sources.http_json import exception_brief, log_exception
                    err = adzuna_error_code(e)
                    detail = exception_brief(e)
                    if not str(err).startswith("HTTP"):
                        err = detail
                    log(f"Adzuna request failed: {detail}")
                    log_exception("Adzuna request failed", e)
                    return False
                calls_ok += 1
                for job in page_jobs:
                    if job["id"] in seen:
                        continue
                    if remote and not is_us_remote(job.get("location") or "", job.get("title") or "", job.get("desc") or ""):
                        continue
                    seen.add(job["id"])
                    jobs.append(job)
                total = data.get("count")
                if len(results) < ADZUNA_RESULTS_PER_PAGE:
                    break
                if total is not None and page * ADZUNA_RESULTS_PER_PAGE >= int(total):
                    break
                pause()
            if calls_attempted >= ADZUNA_MAX_CALLS:
                break
            if not exhausted:
                pause()
        return True

    # Local NYC-area queries first, then a nationwide remote pass. Remote
    # hits are kept only when they classify as US remote, and are deduped
    # against the local results by job id. The first failed call in either
    # pass ends the run.
    # The regional and national runs each make a single pass (see ADZUNA_RUN_PASSES).
    clean = True
    for p in ADZUNA_RUN_PASSES[run]:
        if not clean or calls_attempted >= ADZUNA_MAX_CALLS:
            break
        kw = {k: p[k] for k in ("distance_km", "nationwide", "exclude_senior") if p.get(k)}
        clean = run_queries(ADZUNA_QUERIES, p["pages"], remote=bool(p.get("remote")), url_kw=kw)
    if clean:
        return adzuna_result("ok", jobs, calls_attempted, calls_ok, retries, run=run)
    status = "partial" if calls_ok > 0 else "failed"
    return adzuna_result(status, jobs, calls_attempted, calls_ok, retries, error=err, run=run)


def is_bare_nyc_label(loc):
    """True when the location is just a New York / NYC label, with no other place.

    Adzuna and HN often use "New York", "New York, NY", or "New York, United
    States" for the city. Remote/US filler words are ignored. A different
    city plus a NY state suffix ("Albany, New York") is not bare.
    """
    loc = loc or ""
    if not re.search(r"\b(?:new york|nyc|ny|n\.y\.)\b", loc, re.I):
        return False
    cleaned = _BARE_NYC_FILLER_RE.sub(" ", loc)
    cleaned = re.sub(r"[^A-Za-z]+", " ", cleaned).strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned in _BARE_NYC_LABELS


def classify_scope(loc):
    """Return a region scope from location text, or None if it should be dropped.

    Values: NYC, Regional, Upstate, Remote. No new fetch is implied; this
    only classifies a location string already on a posting.

    NYC (NY Metro) is the five boroughs only (including Long Island City)
    or a bare New York/NYC label. Nearby NJ (Jersey City, Hoboken, Newark
    and other Hudson/Bergen/Essex towns), Westchester, Rockland, Long Island
    (Nassau and Suffolk) and all other NJ are Regional; run 2 picks them up
    by distance. Named upstate places and any other "City, NY" suffix are
    Upstate. When NYC and another region both appear (a posting that lists
    NYC among several cities), NYC wins.
    Remote (including US-remote with no other region) keeps the 2-year rule.
    """
    loc = loc or ""
    lic = bool(LONG_ISLAND_CITY_RE.search(loc))
    nyc = bool(NYC_CORE_RE.search(loc) or lic or is_bare_nyc_label(loc))
    long_island = bool(LONG_ISLAND_RE.search(loc)) and not lic
    near = bool(WESTCHESTER_RE.search(loc) or ROCKLAND_RE.search(loc) or NEARBY_NJ_RE.search(loc))
    upstate_named = bool(UPSTATE_RE.search(loc))
    other_nj = bool(NJ_RE.search(loc))
    if nyc:
        return "NYC"
    if long_island or near:
        return "Regional"
    if upstate_named or NY_SUFFIX_RE.search(loc):
        return "Upstate"
    if other_nj:
        return "Regional"
    # Remaining "New York" / "NYC" / "NY" is the city (e.g. "Seattle or New York").
    if re.search(r"(?:new york city|\bnyc\b|new york|\bn\.y\.|\bny\b)", loc, re.I):
        return "NYC"
    if REMOTE_RE.search(loc):
        if US_RE.search(loc) or not NONUS_RE.search(loc):
            return "Remote"
    return None


def loc_class(loc):
    """Page/location bucket: NYC, Regional, Upstate, or Remote; else None."""
    return classify_scope(loc)


def on_nyc_page(lc):
    """True if this loc_class belongs on the current NYC page."""
    return lc in NYC_PAGE_SCOPES


def split_leads_for_pages(leads):
    """Split evaluated leads into NYC-page, regional, and upstate lists.

    The current NYC page and Telegram only use the NYC-page list (metro +
    Remote). Regional and Upstate are kept for later pages and are not
    marked seen.
    """
    nyc_page, regional, upstate = [], [], []
    for lead in leads:
        lc = lead.get("loc_class")
        if lc in NYC_PAGE_SCOPES:
            nyc_page.append(lead)
        elif lc == "Regional":
            regional.append(lead)
        elif lc == "Upstate":
            upstate.append(lead)
    return nyc_page, regional, upstate


def nyc_office_rank(loc):
    """Lower is better: a bare NYC label, then a borough, then other metro."""
    loc = loc or ""
    if is_bare_nyc_label(loc):
        return 0
    if LONG_ISLAND_CITY_RE.search(loc) or NYC_CORE_RE.search(loc):
        return 1
    return 2


def _twin_key(lead):
    return (
        (lead.get("company") or "").strip().lower(),
        (lead.get("title") or "").strip().lower(),
        lead.get("loc_class") or "",
    )


def _pick_twin_keeper(items):
    """Pick (index, lead) with the highest score, then the most exact NYC office."""
    def key(item):
        i, lead = item
        score = lead.get("score")
        if score is None:
            score = 0
        return (-score, nyc_office_rank(lead.get("location") or ""), i)
    return min(items, key=key)


def collapse_nyc_page_twins(leads):
    """Merge NYC-page leads that share company, title, and loc_class.

    Adzuna often lists the same requisition once per office, each with its
    own id and location string. After loc_class is assigned, those metro
    (or same-scope remote) twins become one row. The keeper is the highest
    score, then the most exact NYC office (bare New York / a borough over
    nearby NJ or Westchester). Other offices are appended to notes as
    "also …". Regional and upstate lists should not be passed in, and
    leads with different loc_class values (NYC vs Remote vs Regional) are
    not merged.
    """
    groups = {}
    for i, lead in enumerate(leads):
        groups.setdefault(_twin_key(lead), []).append((i, lead))
    skip = set()
    replacements = {}
    for items in groups.values():
        if len(items) < 2:
            continue
        keeper_i, keeper = _pick_twin_keeper(items)
        merged = dict(keeper)
        keeper_loc = (keeper.get("location") or "").strip()
        ids, sources_found, offices = [], [], []

        def _take_ids(lead):
            for tid in lead.get("twin_ids") or [lead.get("id")]:
                if tid and tid not in ids:
                    ids.append(tid)

        def _take_sources(lead):
            named = lead.get("sources") or ([lead["source"]] if lead.get("source") else [])
            for name in named:
                if name and name not in sources_found:
                    sources_found.append(name)

        _take_ids(keeper)
        _take_sources(keeper)
        for i, lead in items:
            if i == keeper_i:
                continue
            _take_ids(lead)
            _take_sources(lead)
            loc = (lead.get("location") or "").strip()
            if loc and loc != keeper_loc and loc not in offices:
                offices.append(loc)
            skip.add(i)
        merged["twin_ids"] = ids
        primary = merged.get("source")
        if primary and primary in sources_found:
            sources_found.remove(primary)
            sources_found.insert(0, primary)
        if sources_found:
            merged["sources"] = sources_found
        if offices:
            extra = "also " + "; ".join(offices)
            notes = (merged.get("notes") or "").strip()
            merged["notes"] = f"{notes}, {extra}" if notes else extra
        replacements[keeper_i] = merged
    return [replacements.get(i, lead) for i, lead in enumerate(leads) if i not in skip]


def apply_seen_flags(leads, seen, today):
    """Set each lead's new flag and record ids in seen.

    Collapsed twins share a flag: if any twin id was already seen, the
    merged row is not new. Every twin id is recorded so a later run still
    treats the group as seen.
    """
    for lead in leads:
        ids = lead.get("twin_ids") or [lead["id"]]
        lead["new"] = not any(i in seen for i in ids)
        for i in ids:
            seen.setdefault(i, today)
    return leads


def is_us_remote(*texts):
    """True if the texts describe a US-only remote role, not worldwide.

    Checks location, title, and description. A non-US country without a US
    marker, or worldwide/global language, is rejected.
    """
    blob = " ".join(t for t in texts if t)
    if not blob or not REMOTE_RE.search(blob):
        return False
    if WORLDWIDE_RE.search(blob):
        return False
    if NONUS_RE.search(blob) and not US_RE.search(blob):
        return False
    return True

# Careerpilot-feed Adzuna ads (source IDs 518836 / 518837) often strip the
# years requirement and leave only a rewritten summary. Drop them when the
# ad is not explicitly entry-level and the salary floor is at least $120K.
CAREERPILOT_SOURCE_IDS = frozenset({"518836", "518837"})
CAREERPILOT_SALARY_FLOOR = 120000


def careerpilot_hidden_experience(j, title, desc="", pmin=None):
    """True when a high-pay careerpilot-feed ad hid its years requirement."""
    if (j.get("source") or "") != "Adzuna":
        return False
    if str(j.get("adzuna_source_id") or "") not in CAREERPILOT_SOURCE_IDS:
        return False
    if explicit_entry_level(title, desc):
        return False
    if pmin is None:
        pmin, _pmax = parse_pay(j.get("salary") or "")
        if pmin is None:
            pmin, _pmax = parse_pay(desc or "")
    return pmin is not None and pmin >= CAREERPILOT_SALARY_FLOOR


def evaluate(j):
    """NYC-page evaluation (run 1). Non-NY/NJ, non-remote locations are dropped."""
    return _evaluate(j, wide=False)


def evaluate_wide(j):
    """Evaluation for the three-run split: any US location is kept.

    Same title, pay, age and seniority filters as evaluate(). Differences:
    a US location outside the NY/NJ classes gets loc_class "Other" instead
    of being dropped; non-US remote and non-US places are still dropped; and
    a minimum above 2 years is dropped in every location class (no run
    accepts it, so Regional no longer skips the cap here). Each kept lead
    also gets miles (from Midtown, None if unknown), min_years, entry_level
    (explicit wording) and degree (see degree_req). assign_run() decides
    which run, if any, the lead belongs to.
    """
    return _evaluate(j, wide=True)


def _evaluate(j, wide=False):
    title = j["title"].strip()
    if excluded_company(j.get("company") or ""): return None, "excluded company"
    if j["source"].startswith("HN"):
        head = j["desc"][:250]
        if not TITLE_RE.search(head) or CODING_RE.search(head): return None, "coding/irrelevant"
        if senior_excluded(head): return None, "senior title"
        lc = classify_scope(head)
        if not lc: return None, "location"
    else:
        if NONTECH_RE.search(title) or not TITLE_RE.search(title):
            if DEV_IN_TEST_RE.search(title): return None, "coding role"
            return None, "irrelevant title"
        if coding_excluded(title, j.get("desc") or ""): return None, "coding role"
        if senior_excluded(title): return None, "senior title"
        if clinical_title(title) or social_cx_title(title) or coordinator_without_tech(title) or network_on_chip_title(title):
            return None, "irrelevant title"
        if physical_security_or_teaching_title(title):
            return None, "irrelevant title"
        if language_requirement(title, ""):
            return None, "language"
        if contract_bid_listing(title, ""):
            return None, "contract bid"
        lc = loc_class(j["location"])
        if not lc and wide and not REMOTE_RE.search(j["location"] or "") and (
                j["source"] == "Adzuna" or is_us_location(j["location"])):
            lc = "Other"
        if not lc: return None, "location"
    desc = j.get("desc") or ""
    if coding_excluded(title, desc): return None, "coding role"
    if clinical_title(title) or social_cx_title(title) or coordinator_without_tech(title) or network_on_chip_title(title):
        return None, "irrelevant title"
    if ai_training_gig(title, desc): return None, "irrelevant title"
    if language_requirement(title, desc): return None, "language"
    if prior_internship_required(desc): return None, "internship"
    if contract_bid_listing(title, desc): return None, "contract bid"
    if not j["source"].startswith("HN"):
        new_loc, new_lc = refine_location_from_desc(
            j.get("location") or "", desc, wide=wide, tagged_lc=lc)
        if new_loc and new_loc != (j.get("location") or ""):
            j["location"] = new_loc
        lc = new_lc
        if not lc:
            return None, "location"
    over, ylabel = years_req(title, desc)
    # evaluate(): Regional (Long Island, Westchester/Rockland, NJ) skips the
    # years cap; NYC, Upstate, and Remote drop a minimum above 2.
    # evaluate_wide(): a minimum above 2 is dropped everywhere unless the
    # posting has genuine entry-level wording (run 3 keeps those whatever
    # years they state; runs 1 and 2 still apply their own caps).
    if over is not None:
        if wide and not explicit_entry_level(title, desc):
            return None, "experience"
        if not wide and lc not in SCOPES_SKIP_EXPERIENCE:
            return None, "experience"
    clr, clr_note = clearance_status(title, desc)
    if clr == "exclude":
        return None, "clearance"
    if unpaid(title, desc): return None, "pay"
    if per_task_pay(title, desc): return None, "pay"
    is_equity_only = equity_only(title, desc)
    pmin, pmax = (None, None)
    if not is_equity_only:
        if j["salary"]: pmin, pmax = parse_pay(j["salary"])
        if pmin is None: pmin, pmax = parse_pay(desc)
        if pmin is not None and pmin >= 150000: return None, "pay"
    if over is None and ylabel is None and careerpilot_hidden_experience(j, title, desc, pmin):
        return None, "experience"
    try: age = (datetime.now(timezone.utc).date() - datetime.strptime(j["posted"], "%Y-%m-%d").date()).days
    except Exception: age = None
    if age is not None and age > 182: return None, "older than 6 months"
    score, notes = 0, []
    if ENTRY_RE.search(title) or entry_desc_mention(j.get("desc") or "", ENTRY_SCORE_DESC_RE):
        score += 3; notes.append("entry-level / new grad")
    if ylabel:
        score += 1; notes.append(ylabel)
    elif over is not None:
        # Kept only because this scope skips the years cap; still show the ask.
        notes.append(f"asks {over}+ yrs")
    else:
        notes.append("no years req. found")
    if clr == "sponsor":
        score += CLEARANCE_SPONSOR_BONUS
    if clr_note:
        notes.append(clr_note)
    if j.get("desc_truncated"):
        score = max(0, score - 1)
        notes.append("description truncated")
    if FIT_RE.search(title): score += 2
    else: score += 1
    if age is not None:
        score += 2 if age <= 7 else 1 if age <= 30 else 0
        if age > 120: notes.append("old post")
    if is_equity_only:
        # The page Pay column and Telegram lead line both display salary as-is.
        j["salary"] = "Equity only"
    elif pmin is not None:
        j["salary"] = f"${pmin/1000:.0f}K–${pmax/1000:.0f}K"
        if pmax >= 150000: notes.append("top of range ≥$150K")
    cat = next(c for c, rx in CATS if re.search(rx, title if not j["source"].startswith("HN") else j["desc"][:250], re.I))
    j.update(score=score, notes=", ".join(notes), category=cat, loc_class=lc, scope=lc, clearance=clr)
    j.update(
        min_years=min_required_years(title, desc),
        entry_level=explicit_entry_level(title, desc),
        degree=degree_req(desc),
        miles=geo_util.miles_from_midtown(j.get("location") or "", j.get("lat"), j.get("lon"), j.get("area")),
    )
    return j, "kept"


LINK_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
DEAD_NOTE = "link may be dead"
# Companies that disabled their public ATS pages and host listings themselves.
CAREERS_INDEX = {
    "cursor": "https://cursor.com/careers",
    "posthog": "https://posthog.com/careers",
}
CAREERS_SLUG_SOURCES = {
    "cursor": ("https://cursor.com/careers",),
    "posthog": ("https://posthog.com/sitemap/sitemap-0.xml", "https://posthog.com/careers"),
}
_SLUG_RE = re.compile(
    r"""(?:href\s*=\s*["'](?:https?://[^"']+)?/careers/|https?://[^/\s<"']+/careers/)([A-Za-z0-9][A-Za-z0-9()._-]*)""",
    re.I,
)

def board_key(job):
    i = job.get("id") or ""
    if i.startswith("ab:") or i.startswith("gh:") or i.startswith("lv:"):
        parts = i.split(":")
        if len(parts) >= 2 and parts[1]:
            return parts[1].lower()
    return (job.get("company") or "").strip().lower().replace(" ", "")

def slugify_cursor(title):
    """Cursor career slugs: lowercase, drop punctuation (including &, /, parens), hyphenate."""
    s = (title or "").strip().lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    s = re.sub(r"\s+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")

def slugify_posthog(title):
    """PostHog career slugs: lowercase, '&' -> 'and', drop commas, keep parentheses, hyphenate."""
    s = (title or "").strip().lower()
    s = s.replace("&", "and").replace(",", "")
    s = re.sub(r"[^a-z0-9\s()-]", "", s)
    s = re.sub(r"\s+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")

def slugify_job_title(title, board):
    if board == "posthog":
        return slugify_posthog(title)
    return slugify_cursor(title)

def extract_career_slugs(text):
    return set(_SLUG_RE.findall(text or ""))

def get_text(url, timeout=30):
    for _ in range(3):
        try:
            return _get_text(url, timeout)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            time.sleep(2)
    return _get_text(url, timeout)

def _get_text(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": LINK_UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def load_career_slugs(board, get_text_fn=None):
    getter = get_text_fn or get_text
    slugs = set()
    for url in CAREERS_SLUG_SOURCES.get(board) or ((CAREERS_INDEX.get(board),) if CAREERS_INDEX.get(board) else ()):
        if not url:
            continue
        try:
            slugs.update(extract_career_slugs(getter(url)))
        except Exception:
            continue
    return slugs

def hosted_job_url(board, title, slugs):
    index = CAREERS_INDEX.get(board)
    if not index:
        return None
    slug = slugify_job_title(title, board)
    if slug and slug in (slugs or set()):
        return index.rstrip("/") + "/" + slug
    return index

def apply_hosted_career_urls(leads, slugs_by_board=None, get_text_fn=None):
    """Rewrite known hosted-board URLs to company career pages. IDs are left unchanged."""
    slugs_by_board = {} if slugs_by_board is None else slugs_by_board
    for lead in leads:
        board = board_key(lead)
        if board not in CAREERS_INDEX:
            continue
        if board not in slugs_by_board:
            slugs_by_board[board] = load_career_slugs(board, get_text_fn)
        lead["url"] = hosted_job_url(board, lead.get("title", ""), slugs_by_board[board])
    return slugs_by_board

def _urlopen(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout)

EXPIRED_BODY_RE = re.compile(
    r"no longer available|"
    r"no longer accepting applications|"
    r"\b(?:job|position|posting|listing|role)\s+is\s+closed\b|"
    r"\b(?:this\s+)?(?:job|position|posting|listing|role)\s+has\s+expired\b|"
    r"sorry,?\s+this job is no longer available",
    re.I,
)
_LINK_BODY_LIMIT = 120000


def expired_posting_body(text):
    """True when a 200 page is a closed/expired posting (soft-404)."""
    return bool(text and EXPIRED_BODY_RE.search(text))


def _read_link_body(resp):
    try:
        raw = resp.read(_LINK_BODY_LIMIT)
    except Exception:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return str(raw or "")


def link_status(url, timeout=8, cache=None, urlopen=_urlopen):
    """Return (kind, code, final_url).

    kind is 'dead' for 404/410 and for HTTP 200 pages whose body says the job
    is closed or expired. Follows redirects. 403/timeouts/other errors are 'ok'.
    """
    if cache is not None and url in cache:
        return cache[url]

    def once(method):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": LINK_UA})
        try:
            with urlopen(req, timeout=timeout) as r:
                code = getattr(r, "status", None) or r.getcode()
                body = _read_link_body(r) if method == "GET" else ""
                return code, r.geturl() or url, body
        except urllib.error.HTTPError as e:
            final = e.geturl() if hasattr(e, "geturl") else url
            body = ""
            if method == "GET":
                try:
                    body = _read_link_body(e)
                except Exception:
                    body = ""
            return e.code, final or url, body
        except Exception:
            return None, url, ""

    code, final, body = once("HEAD")
    # HEAD 200 still needs a GET: expired Dice/PwC pages return 200 with closed text.
    if code not in (401, 403, 429):
        gcode, gfinal, gbody = once("GET")
        if gcode is None:
            # Timeouts and transport errors are not treated as dead.
            if code is None:
                code, final, body = None, url, ""
        else:
            code, final, body = gcode, gfinal, gbody
    kind = "dead" if code in (404, 410) or (code == 200 and expired_posting_body(body)) else "ok"
    result = (kind, code, final)
    if cache is not None:
        cache[url] = result
    return result

def annotate_dead_links(leads, slugs_by_board=None, check_fn=None, workers=8):
    """HEAD/GET each lead URL. On 404/410 or a closed-job 200 page, try a known careers fallback; else note 'link may be dead'."""
    slugs_by_board = slugs_by_board or {}
    cache = {}

    def _check(url):
        if check_fn:
            return check_fn(url)
        return link_status(url, cache=cache)

    unique_urls = list(dict.fromkeys(l.get("url") or "" for l in leads if l.get("url")))
    statuses = {}
    if check_fn is None and len(unique_urls) > 1:
        with ThreadPoolExecutor(workers) as ex:
            for url, result in zip(unique_urls, ex.map(_check, unique_urls)):
                statuses[url] = result
    else:
        for url in unique_urls:
            statuses[url] = _check(url)

    for lead in leads:
        url = lead.get("url") or ""
        kind, code, _final = statuses.get(url, ("ok", None, url))
        if kind != "dead":
            continue
        board = board_key(lead)
        fallback = None
        if board in CAREERS_INDEX:
            fallback = hosted_job_url(board, lead.get("title", ""), slugs_by_board.get(board) or set())
            if fallback == url:
                fallback = CAREERS_INDEX[board] if url != CAREERS_INDEX[board] else None
        if fallback:
            if fallback not in statuses:
                statuses[fallback] = _check(fallback)
            if statuses[fallback][0] != "dead":
                lead["url"] = fallback
                continue
        notes = lead.get("notes") or ""
        if DEAD_NOTE not in notes:
            lead["notes"] = (notes + ", " + DEAD_NOTE).lstrip(", ")
    return leads


ADZUNA_FULLTEXT_STOP = (
    "\nStats for this job", "\nSimilar jobs", "\nSalary comparison",
    "\nReceive similar jobs", "\nPopular searches", "\nCreate alert",
)


# The "Job Description" heading: title case, at the start of a line (or right
# after a repeated heading), not followed by punctuation. A mid-sentence
# "... in this job description, we encourage ..." is not a heading; cutting
# there dropped the top of the posting.
ADZUNA_DESC_HEADING_RE = re.compile(r"(?:^|(?<=\n)|(?<=Job Description))[ \t*#]*Job Description\b(?![ \t]*[,.;])")
# Cached text cut at a mid-sentence "job description" by the old extractor.
ADZUNA_BAD_CACHE_RE = re.compile(r"job description\b")


def adzuna_numeric_id(job):
    i = str(job.get("id") or "")
    return i[3:] if i.startswith("az:") else i


def html_to_text(s):
    s = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", s or "")
    s = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", s)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s+", "\n", s)
    return s.strip()


def _div_inner(html_src, class_name):
    m = re.search(r'<div[^>]*class="[^"]*' + re.escape(class_name) + r'[^"]*"[^>]*>', html_src, re.I)
    if not m:
        return None
    i, depth, j = m.end(), 1, m.end()
    while j < len(html_src) and depth:
        nxt_open = re.search(r"<div\b", html_src[j:j + 80000], re.I)
        nxt_close = re.search(r"</div>", html_src[j:j + 80000], re.I)
        if not nxt_close:
            break
        if nxt_open and nxt_open.start() < nxt_close.start():
            depth += 1
            j += nxt_open.end()
        else:
            depth -= 1
            j += nxt_close.end()
            if depth == 0:
                return html_src[i:j - len("</div>")]
    return None


def extract_adzuna_details_text(page_html):
    """Plain text of the Adzuna details posting, excluding similar-job sidebars and estimated pay widgets."""
    inner = _div_inner(page_html or "", "ui-adp-content")
    if not inner:
        return ""
    text = html_to_text(inner)
    start = ADZUNA_DESC_HEADING_RE.search(text)
    if start:
        text = text[start.start():]
    cut = len(text)
    for marker in ADZUNA_FULLTEXT_STOP:
        i = text.find(marker)
        if i != -1:
            cut = min(cut, i)
    return text[:cut].strip()


def _cache_path(job_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(job_id))
    return os.path.join(ADZUNA_CACHE, safe + ".txt")


ADZUNA_CACHE_META_RE = re.compile(r"^#adzuna-meta:source_id=(?P<source_id>\d+)\n")


def extract_adzuna_source_id(page_html):
    """Publisher source_id from an Adzuna details page, or None."""
    m = re.search(r'"source_id"\s*:\s*"(\d+)"', page_html or "")
    return m.group(1) if m else None


def _cache_get(job_id):
    """Return (text, meta) from disk, or None. meta may include source_id."""
    path = _cache_path(job_id)
    try:
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                body = f.read()
            meta = {}
            m = ADZUNA_CACHE_META_RE.match(body)
            if m:
                body = body[m.end():]
                meta["source_id"] = m.group("source_id")
            if ADZUNA_BAD_CACHE_RE.match(body):
                return None  # cut mid-sentence by the old extractor; fetch again
            return body, meta
    except OSError:
        return None
    return None


def _cache_put(job_id, body, source_id=None):
    try:
        os.makedirs(ADZUNA_CACHE, exist_ok=True)
        prefix = f"#adzuna-meta:source_id={source_id}\n" if source_id else ""
        with open(_cache_path(job_id), "w", encoding="utf-8") as f:
            f.write(prefix + body)
    except OSError:
        pass


ADZUNA_HTML_HEADERS = {
    "User-Agent": LINK_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def adzuna_get_html(url, timeout=30):
    """Fetch an Adzuna HTML page. A bare User-Agent is answered 403; Accept-Language is required."""
    req = urllib.request.Request(url, headers=ADZUNA_HTML_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _apply_source_id(job, source_id):
    if source_id:
        job["adzuna_source_id"] = source_id


def _unpack_fulltext_cache(entry):
    if entry is None:
        return None, None
    if isinstance(entry, dict):
        return entry.get("text"), entry.get("source_id")
    return entry, None  # older in-process cache stored a bare string


def fetch_adzuna_fulltext(job, get_text_fn=None, cache=None, sleep_fn=None, use_disk=True):
    """Return full posting text for an Adzuna job, or None if it cannot be fetched.

    Tries /details/{id} first (no API key, no query string). Never logs URLs.
    cache is an in-process dict (job id -> {text, source_id}). Successful
    fetches are also stored under .adzuna-cache/ so a job is retrieved at
    most once. Never logs URLs or credentials.
    """
    jid = adzuna_numeric_id(job)
    if not jid or jid == "None":
        return None
    if cache is not None and jid in cache:
        text, sid = _unpack_fulltext_cache(cache[jid])
        _apply_source_id(job, sid)
        return text
    if use_disk:
        hit = _cache_get(jid)
        if hit:
            text, meta = hit
            sid = meta.get("source_id")
            if not sid:
                # Upgrade a pre-meta cache entry so careerpilot source IDs
                # are available; keep the stored text if the fetch fails.
                getter = get_text_fn or adzuna_get_html
                try:
                    page = getter(ADZUNA_DETAILS.format(id=jid))
                    sid = extract_adzuna_source_id(page)
                    upgraded = extract_adzuna_details_text(page)
                    if upgraded:
                        text = upgraded
                    if sid:
                        _cache_put(jid, text, sid)
                except Exception:
                    sid = None
                if sleep_fn is not None:
                    sleep_fn()
                elif get_text_fn is None:
                    time.sleep(ADZUNA_FULLTEXT_PAUSE)
            _apply_source_id(job, sid)
            if cache is not None:
                cache[jid] = {"text": text, "source_id": sid}
            return text
    getter = get_text_fn or adzuna_get_html
    text = None
    sid = None
    try:
        page = getter(ADZUNA_DETAILS.format(id=jid))
        text = extract_adzuna_details_text(page)
        sid = extract_adzuna_source_id(page)
        if not text:
            text = None
    except Exception:
        text = None
        sid = None
    _apply_source_id(job, sid)
    if cache is not None:
        cache[jid] = {"text": text, "source_id": sid} if text else None
    if text and use_disk:
        _cache_put(jid, text, sid)
    if sleep_fn is not None:
        sleep_fn()
    elif get_text_fn is None:
        time.sleep(ADZUNA_FULLTEXT_PAUSE)
    return text


def enrich_adzuna_jobs(jobs, get_text_fn=None, cache=None, sleep_fn=None, use_disk=True, log=None, limit=None):
    """Fetch full text for Adzuna jobs that already passed cheap filters.

    If `limit` is None, every job is fetched. A numeric limit marks
    lowest-score overflow as description-truncated without a fetch.
    Failed fetches are also marked truncated and scored later in evaluate().
    """
    log = (lambda *_: None) if log is None else log
    cap = len(jobs) if limit is None else limit
    cache = {} if cache is None else cache
    ranked = sorted(jobs, key=lambda j: -j.get("score", 0))
    to_fetch, skipped = ranked[:cap], ranked[cap:]
    for j in skipped:
        j["desc_truncated"] = True
    fetched = 0
    for j in to_fetch:
        if (j.get("source") or "") != "Adzuna":
            continue
        body = fetch_adzuna_fulltext(
            j, get_text_fn=get_text_fn, cache=cache, sleep_fn=sleep_fn, use_disk=use_disk)
        if body:
            fetched += 1
            desc = (j.get("desc") or "").strip()
            j["desc"] = (desc + "\n" + body).strip() if desc else body
            j["desc_truncated"] = False
            if not j.get("salary"):
                pmin, pmax = parse_pay(body)
                if pmin is not None:
                    j["salary"] = f"${pmin:,}–${pmax:,}"
        else:
            j["desc_truncated"] = True
    log(f"Adzuna full text: {fetched} fetched, {sum(1 for j in jobs if j.get('desc_truncated'))} truncated")
    return jobs



# ---- Three daily runs ----
# nyc       NY metro class + US remote; minimum required years 2 or less (or none listed).
# regional  not remote, within 50 miles of Midtown, not in nyc; minimum of 1 year or
#           less, or none listed.
# national  any other US on-site/hybrid job not in nyc or regional; no years listed, or
#           explicit entry-level wording (whatever years it states); and a
#           required bachelor's or master's degree.
# Runs are meant to go in this order about 15 minutes apart. A later run
# never shows a job an earlier run already evaluated: it skips anything an
# earlier run's rules would take, anything an earlier run recorded today as
# included or rejected (by id or company + title), and NYC Metro or
# within-50-mile jobs that belong to run 1 or 2 even when their years ask
# would have excluded them from those runs. If an earlier run failed and
# left no record, the rule check still applies.
RUN_ORDER = ("nyc", "regional", "national")
RUN_LABELS = {"nyc": "NYC Metro + Remote", "regional": "Within 50 Miles", "national": "National"}
NATIONAL_MAX_LEADS = 75
# Full-text page fetches (adzuna.com details pages, cached; not API calls).
# Every cheap-filter hit is fetched; there is no per-run cap.
RUN_FULLTEXT_MAX = {"nyc": None, "regional": None, "national": None}
RUNS_DIR_NAME = ".runs"
RUN_RECORD_KEEP_DAYS = 14


def run_nyc_ok(lead, ignore_degree=False):
    if lead.get("loc_class") not in NYC_PAGE_SCOPES:
        return False
    my = lead.get("min_years")
    return my is None or my <= 2


def run_regional_ok(lead, ignore_degree=False):
    if lead.get("loc_class") == "Remote":
        return False
    if not geo_util.within_radius(lead.get("miles")):
        return False
    my = lead.get("min_years")
    return my is None or my <= 1


def run_national_ok(lead, ignore_degree=False):
    # NYC metro and US remote belong to run 1; within 50 miles belongs to
    # run 2. Those jobs do not fall through to national even when years or
    # a trailing "I" would have excluded them from the earlier run.
    if lead.get("loc_class") in NYC_PAGE_SCOPES:
        return False
    if geo_util.within_radius(lead.get("miles")):
        return False
    loc = lead.get("location") or ""
    if lead.get("loc_class") == "Other" and lead.get("source") != "Adzuna" and not is_us_location(loc):
        return False
    # Genuine entry-level wording wins over any stated years (national only).
    if not (lead.get("min_years") is None or lead.get("entry_level")):
        return False
    if ignore_degree:
        return True
    d = lead.get("degree")
    return bool(d and d.get("required"))


RUN_RULES = {"nyc": run_nyc_ok, "regional": run_regional_ok, "national": run_national_ok}


def assign_run(lead, ignore_degree=False):
    """First run (in RUN_ORDER) whose rules take this lead, or None."""
    for run in RUN_ORDER:
        if RUN_RULES[run](lead, ignore_degree=ignore_degree):
            return run
    return None


def _ct_key(lead):
    return (re.sub(r"\s+", " ", (lead.get("company") or "").strip().lower()),
            re.sub(r"\s+", " ", (lead.get("title") or "").strip().lower()))


# Query params that are click-tracking, not part of the apply link.
_TRACKING_QUERY_KEYS = frozenset({
    "gh_src", "fbclid", "gclid", "mc_cid", "mc_eid", "msclkid", "igshid", "yclid",
    "postingchannelid",
})


def canonical_job_url(url):
    """Apply URL with tracking params and a trailing slash removed.

    utm_* and gh_src (plus a short list of click ids) are dropped. Scheme and
    host are lowercased. http and https compare equal. An empty or relative
    URL returns "".
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    parts = urllib.parse.urlsplit(raw)
    if not parts.scheme or not parts.netloc:
        return ""
    scheme = parts.scheme.lower()
    if scheme == "http":
        scheme = "https"
    kept = []
    for key, val in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if low.startswith("utm_") or low in _TRACKING_QUERY_KEYS:
            continue
        kept.append((key, val))
    kept.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit((
        scheme, parts.netloc.lower(), path, urllib.parse.urlencode(kept), "",
    ))


def _norm_part(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _fallback_key(lead):
    """company + title + location, or None when any piece is blank."""
    parts = tuple(_norm_part(lead.get(field)) for field in ("company", "title", "location"))
    if any(not part for part in parts):
        return None
    return parts


def _ordered_sources(lead, *more):
    names = []
    primary = lead.get("source")
    pool = [primary] if primary else []
    for item in (lead,) + more:
        pool.extend(item.get("sources") or [])
        if item.get("source"):
            pool.append(item["source"])
    for name in pool:
        if name and name not in names:
            names.append(name)
    return names


def _merge_lead(keeper, other):
    """Record other's source and ids on keeper. Keeper keeps its own url and score."""
    keeper["sources"] = _ordered_sources(keeper, other)
    ids = []
    for item in (keeper, other):
        for tid in item.get("twin_ids") or [item.get("id")]:
            if tid and tid not in ids:
                ids.append(tid)
    if len(ids) > 1:
        keeper["twin_ids"] = ids


def cross_source_note(lead):
    """Note naming every source other than the one kept on the row."""
    extra = [s for s in (lead.get("sources") or []) if s and s != lead.get("source")]
    if not extra:
        return ""
    return "also listed on " + ", ".join(extra)


def dedupe_leads(leads):
    """Collapse the same posting found on more than one board.

    The preferred key is the canonical apply URL. When that is missing or
    differs, company + title + location is the fallback. The highest score
    is kept. The row's sources list names every board that had it, and
    twin_ids includes every merged id so seen-state still covers them.
    """
    ordered = sorted(leads, key=lambda x: -(x.get("score") or 0))
    by_url, by_fb, kept = {}, {}, []

    def _is(row, rows):
        return any(row is other for other in rows)

    def _index(row):
        for i, cur in enumerate(kept):
            if cur is row:
                return i
        return len(kept)

    def _drop(row):
        for i, cur in enumerate(kept):
            if cur is row:
                del kept[i]
                return

    def _repoint(old, new):
        for key, row in list(by_url.items()):
            if row is old:
                by_url[key] = new
        for key, row in list(by_fb.items()):
            if row is old:
                by_fb[key] = new

    for raw in ordered:
        url_key = canonical_job_url(raw.get("url") or "")
        fb = _fallback_key(raw)
        matches = []
        if url_key and url_key in by_url:
            matches.append(by_url[url_key])
        if fb and fb in by_fb and not _is(by_fb[fb], matches):
            matches.append(by_fb[fb])
        if not matches:
            lead = dict(raw)
            lead["sources"] = _ordered_sources(lead)
            kept.append(lead)
            keeper = lead
        else:
            keeper = min(matches, key=_index)
            for other in matches:
                if other is keeper:
                    continue
                _merge_lead(keeper, other)
                _drop(other)
                _repoint(other, keeper)
            _merge_lead(keeper, raw)
        if url_key:
            by_url[url_key] = keeper
        if fb:
            by_fb[fb] = keeper
    return kept


def run_record_path(day, here=None):
    return os.path.join(here or HERE, RUNS_DIR_NAME, f"{day}.json")


def load_run_record(day, here=None):
    try:
        with open(run_record_path(day, here)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _record_ids_and_keys(leads):
    ids, keys = [], []
    for l in leads or []:
        ids.extend(l.get("twin_ids") or [l["id"]])
        keys.append(list(_ct_key(l)))
    return ids, keys


def save_run_record(day, run, leads, status, here=None, rejected=None):
    """Add this run's included and rejected ids/keys to today's record (atomic write)."""
    path = run_record_path(day, here)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rec = load_run_record(day, here)
    ids, keys = _record_ids_and_keys(leads)
    rids, rkeys = _record_ids_and_keys(rejected)
    rec[run] = {
        "at": datetime.now().isoformat(timespec="minutes"),
        "status": status,
        "count": len(leads),
        "ids": ids,
        "keys": keys,
        "rejected_ids": rids,
        "rejected_keys": rkeys,
    }
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f)
    os.replace(tmp, path)
    d = os.path.dirname(path)
    for old in sorted(x for x in os.listdir(d) if x.endswith(".json"))[:-RUN_RECORD_KEEP_DAYS]:
        os.remove(os.path.join(d, old))
    return rec


def select_for_run(run, pool, record):
    """Split an evaluated, deduped pool into this run's leads and exclusion counts.

    Returns (kept, info). info has excluded_rule (an earlier run's rules take
    the lead), excluded_recorded (an earlier run recorded it today as
    included or rejected, by id or company+title), excluded_twin (same
    company+title as a lead an earlier run takes from this pool),
    later_or_none, and earlier_runs_missing (earlier runs with no record
    today; their rules were still applied).
    """
    earlier = RUN_ORDER[:RUN_ORDER.index(run)]
    rec_ids, rec_keys = set(), set()
    for r in earlier:
        e = record.get(r) or {}
        rec_ids.update(e.get("ids") or [])
        rec_ids.update(e.get("rejected_ids") or [])
        rec_keys.update(tuple(k) for k in (e.get("keys") or []))
        rec_keys.update(tuple(k) for k in (e.get("rejected_keys") or []))
    assigned = [(l, assign_run(l)) for l in pool]
    earlier_keys = {_ct_key(l) for l, a in assigned if a in earlier}
    info = {"excluded_rule": 0, "excluded_recorded": 0, "excluded_twin": 0, "later_or_none": 0,
            "earlier_runs_missing": [r for r in earlier if r not in record]}
    kept = []
    for l, a in assigned:
        if a in earlier:
            info["excluded_rule"] += 1
            continue
        if a != run:
            info["later_or_none"] += 1
            continue
        ids = l.get("twin_ids") or [l["id"]]
        if any(i in rec_ids for i in ids) or _ct_key(l) in rec_keys:
            info["excluded_recorded"] += 1
            continue
        if _ct_key(l) in earlier_keys:
            info["excluded_twin"] += 1
            continue
        kept.append(l)
    return kept, info


def run_paths(run, here=None):
    """(latest json, seen-state json, history dir) for a run. nyc keeps the old names."""
    here = here or HERE
    if run == "nyc":
        return OUT, STATE, os.path.join(here, "history")
    return (os.path.join(here, f"latest-{run}.json"), os.path.join(here, f".seen-{run}.json"),
            os.path.join(here, "history", run))


def rank_leads(rows, run):
    """Sort in place: score, then newest. National puts technical-degree asks first."""
    rows.sort(key=lambda x: (x.get("score", 0), x.get("posted") or ""), reverse=True)
    if run == "national":
        rows.sort(key=lambda x: 0 if (x.get("degree") or {}).get("technical") else 1)
    return rows


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Fetch job leads for one of the three daily runs.")
    ap.add_argument("--run", choices=RUN_ORDER, default="nyc",
                    help="nyc (default, writes latest.json), regional (latest-regional.json), "
                         "or national (latest-national.json)")
    ap.add_argument("--test-alert", action="store_true",
                    help="Send one Telegram test message and exit. Does not fetch jobs.")
    return ap.parse_args(argv)


# Exit 2 after the output files are written when a source failed, was partial,
# or was skipped for missing credentials. Regional and national can call
# notify_source_problems later; only the NY Metro run does today.
ALERT_EXIT = 2
_CREDENTIAL_HINTS = ("credential", "api key", "usajobs_email", "app_id", "app_key")


def redact_token(text, token=""):
    """Drop a bot token from text. Exception strings include it because it is in the URL."""
    from sources.http_json import redact_secrets
    return redact_secrets(text, [token] if token else ())


def credential_skip(info):
    """True when a skipped source is missing a key or email, not some other skip."""
    blob = " ".join(str((info or {}).get(k) or "") for k in ("skipped", "message", "error")).lower()
    return any(hint in blob for hint in _CREDENTIAL_HINTS)


def source_problems(stats):
    """Sources that should alert: failed, partial, or skipped for missing credentials."""
    problems = []
    for name, info in ((stats or {}).get("sources") or {}).items():
        if not isinstance(info, dict):
            continue
        status = info.get("status")
        if status in ("failed", "partial"):
            pass
        elif status == "skipped" and credential_skip(info):
            pass
        else:
            continue
        detail = info.get("message") or info.get("error") or info.get("skipped") or ""
        problems.append({
            "source": name,
            "status": status,
            "detail": " ".join(str(detail).split())[:300],
        })
    return problems


def alert_text(stats, problems):
    """One plain-text message: run, each problem source, and how many leads were written."""
    stats = stats or {}
    run = stats.get("run") or "nyc"
    label = stats.get("label") or RUN_LABELS.get(run, run)
    n = len(problems)
    lines = [f"{label} ({run}): {n} source problem" + ("s" if n != 1 else "")]
    for p in problems:
        line = f"{p['source']}: {p['status']}"
        if p.get("detail"):
            line += " — " + p["detail"]
        lines.append(line)
    leads = stats.get("leads")
    if leads is not None:
        tail = f"Leads still written: {leads}"
        if stats.get("new") is not None:
            tail += f" ({stats['new']} new)"
        lines.append(tail)
    return "\n".join(lines)[:4000]


def _telegram_creds(env):
    env = os.environ if env is None else env
    return (env.get("TELEGRAM_BOT_TOKEN") or "").strip(), (env.get("TELEGRAM_CHAT_ID") or "").strip()


def _missing_telegram(token, chat):
    missing = []
    if not token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not chat:
        missing.append("TELEGRAM_CHAT_ID")
    if not missing:
        return ""
    return "Telegram alert not sent: " + " and ".join(missing) + " unset"


def post_telegram(token, chat, text, post_fn=None, timeout=15):
    """POST Bot API sendMessage. Returns True when Telegram reports ok. May raise.

    The token is only placed in the request URL. Callers must not log that URL.
    """
    url = "https://api.telegram.org/bot" + token + "/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    if post_fn is None:
        req = urllib.request.Request(url, data=data)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    else:
        raw = post_fn(url, data, timeout)
    if isinstance(raw, str):
        raw = raw.encode()
    body = json.loads(raw.decode("utf-8", "replace"))
    return bool(isinstance(body, dict) and body.get("ok"))


def _logger(log):
    """Resolve print at call time so a patched builtin is what the run uses."""
    return print if log is None else log


def _send_text(text, log, env, post_fn):
    """Send one message. Never raises. Returns True only when Telegram accepts it."""
    log = _logger(log)
    token, chat = _telegram_creds(env)
    missing = _missing_telegram(token, chat)
    if missing:
        log(missing)
        return False
    try:
        ok = post_telegram(token, chat, text, post_fn=post_fn)
    except Exception as exc:
        log("Telegram alert failed: " + redact_token(f"{type(exc).__name__}: {exc}", token)[:300])
        return False
    if not ok:
        log("Telegram alert failed")
        return False
    return True


def notify_source_problems(stats, log=None, env=None, post_fn=None):
    """Alert when stats has source problems. Returns 2 if so, else 0. Never raises.

    A missing Telegram config or a failed send is logged and does not change the
    exit code: the source problem is still a non-zero exit, a clean run is 0.
    """
    log = _logger(log)
    problems = source_problems(stats)
    if not problems:
        return 0
    if _send_text(alert_text(stats, problems), log, env, post_fn):
        log("Telegram alert sent")
    return ALERT_EXIT


def send_test_alert(log=None, env=None, post_fn=None):
    """Send one setup-check message. 0 when Telegram accepts it, else 2."""
    log = _logger(log)
    if _send_text("Job leads test alert: Telegram is configured.", log, env, post_fn):
        log("Telegram test alert sent")
        return 0
    return ALERT_EXIT


def _read_json(path):
    with open(path) as f:
        return json.load(f)


def _write_json(path, obj, indent=None):
    with open(path, "w") as f:
        json.dump(obj, f, indent=indent)


def _bump(d, k):
    d[k] = d.get(k, 0) + 1


def main(argv=None):
    args = parse_args([] if argv is None else argv)
    if args.test_alert:
        return send_test_alert()
    run = args.run
    out_path, state_path, hist = run_paths(run)
    t0 = time.time()
    tasks = [("Greenhouse", gh, t) for t in dict.fromkeys(GREENHOUSE)] + [("Lever", lv, t) for t in LEVER] + [("Ashby", ash, t) for t in ASHBY]
    def run_task(task):
        src, fn, tok = task
        try: return src, tok, list(fn(tok))
        except Exception: return src, tok, None
    with ThreadPoolExecutor(16) as ex: results = list(ex.map(run_task, tasks))
    # HN Who-is-hiring disabled: free-text posts were mostly coding roles and too noisy to filter.
    stats = {"run": run, "sources": {}, "rejected": {}, "boards_ok": [], "boards_failed": 0, "postings_scanned": 0}
    pool = []
    evaluated_out = []
    def _note_eval_reject(j, why):
        if why in {"experience", "pay", "clearance"} and j.get("id"):
            evaluated_out.append(j)
    for src, tok, jobs in results:
        s = stats["sources"].setdefault(src, {"boards_ok": 0, "postings": 0, "leads": 0})
        if jobs is None: stats["boards_failed"] += 1; continue
        s["boards_ok"] += 1; s["postings"] += len(jobs); stats["boards_ok"].append(f"{src}:{tok}")
        stats["postings_scanned"] += len(jobs)
        for j in jobs:
            if excluded_company(j["company"], tok) or j["company"].strip().lower() in EXCLUDE_COMPANIES or tok in EXCLUDE_COMPANIES:
                _bump(stats["rejected"], "excluded company"); continue
            r, why = evaluate_wide(j)
            if not r:
                _bump(stats["rejected"], why)
                _note_eval_reject(j, why)
            else: pool.append(r)
    try:
        az = fetch_adzuna(run=run)
    except Exception as e:  # never let Adzuna take down the ATS results
        from sources.http_json import log_exception
        code = log_exception("Adzuna request failed", e)
        az = adzuna_result("failed", [], 0, 0, error=code, run=run)
    s = stats["sources"]["Adzuna"] = {"boards_ok": 0, "postings": 0, "leads": 0, "api_calls": az.get("calls", 0), "status": az["status"]}
    if az["status"] == "skipped":
        s["skipped"] = "credentials unset"
    else:
        s.update(calls_attempted=az["calls_attempted"], calls_ok=az["calls_ok"], calls_planned=az["calls_planned"], retries=az["retries"])
        if az.get("error"):
            s["error"] = az["error"]
            s["error_code"] = az["error"]
            s["message"] = az["message"]
    if az["status"] == "failed":
        stats["boards_failed"] += 1
    elif az["status"] in ("ok", "partial"):
        s["boards_ok"] = 1
        s["postings"] = len(az["jobs"])
        s["api_calls"] = az["calls"]
        stats["boards_ok"].append("Adzuna")
        stats["postings_scanned"] += len(az["jobs"])
        cheap, rest = [], []
        for j in az["jobs"]:
            if excluded_company(j["company"]) or j["company"].strip().lower() in EXCLUDE_COMPANIES:
                _bump(stats["rejected"], "excluded company")
                continue
            r, why = evaluate_wide(j)
            if not r:
                _bump(stats["rejected"], why)
                _note_eval_reject(j, why)
                continue
            # Spend full-text fetches only on hits this run could show (degree
            # ignored, since search snippets rarely include it).
            (cheap if assign_run(r, ignore_degree=True) == run else rest).append(r)
        cheap.sort(key=lambda x: -x["score"])
        enrich_adzuna_jobs(cheap, log=lambda m: None)
        s["fulltext_attempts"] = len(cheap)
        s["fulltext_ok"] = sum(1 for j in cheap if j.get("source") == "Adzuna" and not j.get("desc_truncated"))
        s["fulltext_truncated"] = sum(1 for j in cheap if j.get("desc_truncated"))
        for j in cheap:
            # Re-run filters now that title + full text + real salary are available.
            r, why = evaluate_wide(j)
            if not r:
                _bump(stats["rejected"], why)
                _note_eval_reject(j, why)
                continue
            pool.append(r)
        pool.extend(rest)
    if run == "nyc":
        # USAJOBS, Jobs NYC, and Himalayas belong to the NY Metro run only.
        # A failure in one is logged and skipped; the ATS boards and Adzuna stay.
        def ingest(name, result):
            result = result or {}
            status = result.get("status") or "failed"
            jobs = result.get("jobs") or []
            s = stats["sources"][name] = {"boards_ok": 0, "postings": 0, "leads": 0, "status": status}
            if status == "skipped":
                s["skipped"] = result.get("message") or "skipped"
            if result.get("error"):
                s["error"] = result["error"]
                s["error_code"] = result["error"]
            if result.get("message"):
                s["message"] = result["message"]
            for key in ("api_calls", "fetched", "scanned", "queries_capped"):
                if key in result:
                    s[key] = result[key]
            if status == "failed":
                stats["boards_failed"] += 1
                return
            if status == "skipped":
                return
            s["boards_ok"] = 1
            s["postings"] = len(jobs)
            stats["boards_ok"].append(name)
            stats["postings_scanned"] += len(jobs)
            for j in jobs:
                company = j.get("company") or ""
                if excluded_company(company) or company.strip().lower() in EXCLUDE_COMPANIES:
                    _bump(stats["rejected"], "excluded company")
                    continue
                r, why = evaluate_wide(j)
                if not r:
                    _bump(stats["rejected"], why)
                    _note_eval_reject(j, why)
                    continue
                pool.append(r)
        for name, fn in (("USAJOBS", fetch_usajobs), ("Jobs NYC", fetch_jobs_nyc), ("Himalayas", fetch_himalayas)):
            try:
                ingest(name, fn())
            except Exception as exc:
                from sources.http_json import exception_brief, log_exception
                brief = log_exception(f"{name} failed", exc)
                ingest(name, {"status": "failed", "jobs": [], "error": brief, "message": f"{name} failed: {brief}"})
    all_kept = dedupe_leads(pool)
    if run == "nyc":
        # Same-requisition office twins inside the NYC page collapse to one row first.
        nyc_rows = collapse_nyc_page_twins([l for l in all_kept if assign_run(l) == "nyc"])
        all_kept = nyc_rows + [l for l in all_kept if assign_run(l) != "nyc"]
    today = datetime.now().strftime("%Y-%m-%d")
    record = load_run_record(today)
    uniq, excl = select_for_run(run, all_kept, record)
    kept_ids = {l["id"] for l in uniq}
    for l in all_kept:
        if l["id"] not in kept_ids and assign_run(l) is None:
            evaluated_out.append(l)
    if run != "nyc":
        # Same company + title in several offices (e.g. one requisition in 14
        # Virginia towns) becomes one row with "also ..." in the notes.
        uniq = collapse_nyc_page_twins(uniq)
    if excl["later_or_none"]:
        # nyc: outside the metro and not remote (the old "location" drop).
        key = "location" if run == "nyc" else "not this run"
        stats["rejected"][key] = stats["rejected"].get(key, 0) + excl["later_or_none"]
    stats["cross_run"] = excl
    for l in uniq:
        if l.get("source") == "Adzuna":
            stats["sources"]["Adzuna"]["leads"] += 1
        elif l.get("source") in stats["sources"]:
            stats["sources"][l["source"]]["leads"] += 1
        also = cross_source_note(l)
        if also:
            l["notes"] = f"{l['notes']}, {also}" if l.get("notes") else also
        if run == "national" and l.get("degree"):
            dl = degree_label(l["degree"])
            l["notes"] = f"{l['notes']}, {dl}" if l.get("notes") else dl
        if run == "regional" and l.get("miles") is not None:
            ml = f"{l['miles']:.0f} mi from Midtown"
            l["notes"] = f"{l['notes']}, {ml}" if l.get("notes") else ml
    rank_leads(uniq, run)
    if run == "national" and len(uniq) > NATIONAL_MAX_LEADS:
        stats["capped"] = len(uniq) - NATIONAL_MAX_LEADS
        uniq = uniq[:NATIONAL_MAX_LEADS]
    slugs_by_board = apply_hosted_career_urls(uniq)
    annotate_dead_links(uniq, slugs_by_board=slugs_by_board)
    seen = _read_json(state_path) if os.path.exists(state_path) else {}
    first_run = not seen
    apply_seen_flags(uniq, seen, today)
    for l in uniq:
        for k in ("desc", "lat", "lon", "area"):
            l.pop(k, None)
    _write_json(state_path, seen)
    save_run_record(today, run, uniq, az["status"], rejected=evaluated_out)
    stats.update(run_at=datetime.now().isoformat(timespec="minutes"), seconds=round(time.time() - t0, 1),
                 leads=len(uniq), new=sum(l["new"] for l in uniq), first_run=first_run,
                 label=RUN_LABELS[run])
    payload = {"stats": stats, "leads": uniq}
    _write_json(out_path, payload, indent=1)
    os.makedirs(hist, exist_ok=True)
    _write_json(os.path.join(hist, today + ".json"), payload)
    for f in sorted(x for x in os.listdir(hist) if x.endswith(".json"))[:-30]:
        os.remove(os.path.join(hist, f))  # keep last 30 runs/days
    print(json.dumps({k: v for k, v in stats.items() if k != "boards_ok"}, indent=1))
    # Files are already written. Only the NY Metro run alerts and exits 2.
    if run == "nyc":
        return notify_source_problems(stats)
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
