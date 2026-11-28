#!/usr/bin/env python3
"""Fetch NYC-metro entry-level ops, SRE, security, and QA leads from public ATS boards and Adzuna."""
import json, re, time, html, os, sys, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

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
    r"windows engineer|devops|dev ops|" + SRE_TITLE +
    r"|cloud|linux|unix|sys ?admin|" + SYSTEMS_TITLE + r"|" + INFRA_TITLE +
    r"|platform engineer|\bit\b|information technology|help ?desk|service desk|desktop|technical support|tech support|support (engineer|specialist|analyst|technician|associate|representative)|customer support|customer engineer|\bnoc\b|network operations center|network|production engineer|reliability|operations engineer|security|"
    + CYBER_TITLE +
    r"|\bsoc\b|threat|incident response|vulnerability|identity|\biam\b|database|\bdba\b|implementation|integration|solutions engineer|onboarding engineer|deployment engineer|project coordinator|program coordinator|project associate|hardware|"
    + DATACENTER_TITLE +
    r"|field (service|engineer)|ai ops|ai operations|technical operations|tech ops|"
    + QA_TITLE + r"|" + RELEASE_TITLE + r"|" + SOLUTIONS_ARCHITECT_TITLE
)
TITLE_RE = re.compile(RELEVANT, re.I)
SENIOR_RE = re.compile(r"\b(senior|sr\.?|staff|principal|lead|leader|manager|director|head|architect|vp|vice president|chief|ii|iii|iv)\b|managing", re.I)
# Same seniority words except architect, so a junior solutions architect can pass.
OTHER_SENIOR_RE = re.compile(
    r"\b(senior|sr\.?|staff|principal|lead|leader|manager|director|head|vp|vice president|chief|ii|iii|iv)\b|managing",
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
    r"devops|\bsre\b|site[-\s]+reliability|linux|cloud|sys ?admin|support|security|cyber|"
    r"\b(?:sqa|qa)\b|quality assurance|\btest(?:ing)?\s+engineer\b|\btest(?:er|ing)\b|"
    r"performance|load\s+test|release\s+engineer|network|\bnoc\b",
    re.I)
NONTECH_RE = re.compile(r"talent|intern\b|internship|fellow|phd|finance|fp&a|sales|account (executive|director)|marketing|recruit|legal|counsel|attorney|payroll|accountant|policy|communications", re.I)
ENTRY_RE = re.compile(r"\b(entry|junior|jr\.?|new grad|graduate|early career|associate|apprentice|tier ?1|level ?1|i)\b|university|campus|rotational", re.I)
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
LONG_ISLAND_RE = _places_re(
    _LONG_ISLAND_PLACES,
    _NY_CTX,
    extra=(
        r"\blong island\b(?!\s+city)|nassau\s+county|"
        r"\bnassau[\s,]+(?:ny|n\.y\.|new york)\b|"
        r"suffolk\s+county|\bsuffolk[\s,]+(?:ny|n\.y\.|new york)\b"
    ),
)

# Westchester and Rockland are NYC metro, not upstate.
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

# Nearby NJ in the actual metro area (Hudson, Bergen, Essex, plus Elizabeth).
# Other NJ is tagged Regional, not metro. Jersey City and Hoboken may appear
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


def years_req(*texts):
    """Scan title and description for required years.

    Returns (over_cap, keep_label). over_cap is set when the *minimum*
    required years is above 2: 3+, 3-5, 6-9 years Exp, minimum of 3, at
    least three, and a plain "3 years". Asks whose minimum is 2 or less
    stay eligible, including 2+, 2-4, 2-5, 1-3, 0-2, and a plain "2 years".
    Preferred-only years are ignored.
    """
    over, kept = [], []
    for desc in texts:
        if not desc:
            continue
        for m in YEARS_REQ_RE.finditer(desc):
            after = desc[m.end():m.end() + 90].lower()
            before = desc[max(0, m.start() - 80):m.start()].lower()
            matched = m.group(0).lower()
            if not (YEARS_CONTEXT_RE.search(matched) or YEARS_CONTEXT_RE.search(after) or YEARS_CONTEXT_RE.search(before)):
                continue
            if AGE_CONTEXT_RE.search(after[:40]) and "experience" not in after[:40] and not re.search(r"\bexp\b", after[:40]):
                continue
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
            # Only treat this mention as preferred if "preferred" is near it.
            # Greenhouse (and similar) list items often have no periods, so the
            # "sentence" can run from an earlier period through a later
            # "Preferred Qualifications" heading and hide a required 7+ years ask.
            pref_start = max(sent_start, m.start() - 120)
            pref_end = min(sent_end, m.end() + 120)
            if sent_start > 0 and desc[sent_start - 1] == "\n":
                prev_nl = desc.rfind("\n", 0, sent_start - 1)
                prev_line_start = prev_nl + 1 if prev_nl != -1 else 0
                if sent_start - prev_line_start <= 80:
                    pref_start = min(pref_start, prev_line_start)
            if PREF_RE.search(desc[pref_start:pref_end]):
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
    if over:
        return min(over), None
    if not kept:
        return None, None
    kept.sort(key=lambda x: (x[0], 1 if x[2] else 0, x[1] or x[0]))
    low, high, plus, atmost = kept[-1]
    return None, _eligible_years_label(low, high, plus, atmost)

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
    """True for senior/staff/lead/architect titles.

    Architect stays in that set. The exception is a solutions architect title
    with an explicit junior marker (associate, junior, jr, new grad, early
    career, entry-level, apprentice, or level I). Missing years in the ad
    do not create that exception. Another seniority word still excludes it.
    """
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
ADZUNA_FULLTEXT_MAX = 40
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


def adzuna_job(raw):
    """Normalize one Adzuna search hit to the common job dict."""
    company = ((raw.get("company") or {}) if isinstance(raw.get("company"), dict) else {}).get("display_name") or ""
    location = ((raw.get("location") or {}) if isinstance(raw.get("location"), dict) else {}).get("display_name") or ""
    created = raw.get("created") or ""
    return dict(
        id=f"az:{raw.get('id')}",
        title=raw.get("title") or "",
        company=company,
        location=location,
        url=raw.get("redirect_url") or "",
        posted=created[:10],
        desc=strip(raw.get("description") or ""),
        salary=adzuna_salary(raw),
        source="Adzuna",
    )


def adzuna_search_url(page, app_id, app_key, query, remote=False):
    """Build a US-endpoint search URL. Local queries use New York, NY + 50km.

    Remote queries omit where and distance (nationwide on jobs/us) and add
    what_and=remote so every hit must mention remote, in addition to the
    usual what / what_or terms. category=it-jobs is always set.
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
    if not remote:
        params["where"] = ADZUNA_WHERE
        params["distance"] = ADZUNA_DISTANCE_KM
    params.update(query)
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


def adzuna_planned_calls():
    """Most search calls a full run can make: local pages plus the remote pass, under the cap."""
    n = len(ADZUNA_QUERIES)
    return min(ADZUNA_MAX_CALLS, n * ADZUNA_MAX_PAGES + n * ADZUNA_REMOTE_MAX_PAGES)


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


def adzuna_result(status, jobs, calls_attempted, calls_ok, retries=0, error=None):
    planned = adzuna_planned_calls()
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


def fetch_adzuna(get_fn=None, log=None, sleep_fn=None, retry_sleep_fn=None):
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
    pause = sleep_fn if sleep_fn is not None else (lambda: time.sleep(0.15))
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

    def run_queries(queries, max_pages, remote):
        nonlocal calls_ok, calls_attempted, err
        for query in queries:
            exhausted = False
            for page in range(1, max_pages + 1):
                if calls_attempted >= ADZUNA_MAX_CALLS:
                    exhausted = True
                    break
                calls_attempted += 1
                try:
                    data = request(adzuna_search_url(page, app_id, app_key, query, remote=remote)) or {}
                    results = data.get("results") or []
                    page_jobs = []
                    for raw in results:
                        job = adzuna_job(raw)
                        if job["id"] == "az:None" or not job["title"]:
                            continue
                        page_jobs.append(job)
                except Exception as e:
                    err = adzuna_error_code(e)
                    log(f"Adzuna request failed: {err}")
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
    clean = run_queries(ADZUNA_QUERIES, ADZUNA_MAX_PAGES, remote=False)
    if clean and calls_attempted < ADZUNA_MAX_CALLS:
        clean = run_queries(ADZUNA_QUERIES, ADZUNA_REMOTE_MAX_PAGES, remote=True)
    if clean:
        return adzuna_result("ok", jobs, calls_attempted, calls_ok, retries)
    status = "partial" if calls_ok > 0 else "failed"
    return adzuna_result(status, jobs, calls_attempted, calls_ok, retries, error=err)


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

    NYC is the actual metro: the five boroughs (including Long Island City),
    a bare New York/NYC label, nearby NJ (Hudson, Bergen, Essex and similar
    towns), and Westchester/Rockland. Long Island (Nassau and Suffolk) is
    Regional. Named upstate places and any other "City, NY" suffix are
    Upstate, so a bare ", NY" is no longer treated as metro. Other NJ
    (outside the nearby metro towns) is Regional. When NYC and another
    region both appear, NYC wins so the stricter 2-year cap applies.
    Remote (including US-remote with no other region) keeps the 2-year rule.
    """
    loc = loc or ""
    lic = bool(LONG_ISLAND_CITY_RE.search(loc))
    nyc = bool(
        NYC_CORE_RE.search(loc)
        or lic
        or is_bare_nyc_label(loc)
        or WESTCHESTER_RE.search(loc)
        or ROCKLAND_RE.search(loc)
        or NEARBY_NJ_RE.search(loc)
    )
    long_island = bool(LONG_ISLAND_RE.search(loc)) and not lic
    upstate_named = bool(UPSTATE_RE.search(loc))
    other_nj = bool(NJ_RE.search(loc)) and not bool(NEARBY_NJ_RE.search(loc))
    if nyc:
        return "NYC"
    if long_island:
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
        ids = [keeper["id"]]
        offices = []
        for i, lead in items:
            if i == keeper_i:
                continue
            ids.append(lead["id"])
            loc = (lead.get("location") or "").strip()
            if loc and loc != keeper_loc and loc not in offices:
                offices.append(loc)
            skip.add(i)
        merged["twin_ids"] = ids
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

def evaluate(j):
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
        lc = loc_class(j["location"])
        if not lc: return None, "location"
    desc = j.get("desc") or ""
    if coding_excluded(title, desc): return None, "coding role"
    if clinical_title(title) or social_cx_title(title) or coordinator_without_tech(title) or network_on_chip_title(title):
        return None, "irrelevant title"
    if ai_training_gig(title, desc): return None, "irrelevant title"
    over, ylabel = years_req(title, desc)
    # Regional (Long Island and farther NJ) skips the years cap. NYC metro
    # (including nearby NJ and Westchester), Upstate, and Remote still drop
    # when the minimum required years is above 2.
    if over is not None and lc not in SCOPES_SKIP_EXPERIENCE:
        return None, "experience"
    if unpaid(title, desc): return None, "pay"
    if per_task_pay(title, desc): return None, "pay"
    is_equity_only = equity_only(title, desc)
    pmin, pmax = (None, None)
    if not is_equity_only:
        if j["salary"]: pmin, pmax = parse_pay(j["salary"])
        if pmin is None: pmin, pmax = parse_pay(desc)
        if pmin is not None and pmin >= 150000: return None, "pay"
    try: age = (datetime.now(timezone.utc).date() - datetime.strptime(j["posted"], "%Y-%m-%d").date()).days
    except Exception: age = None
    if age is not None and age > 182: return None, "older than 6 months"
    score, notes = 0, []
    if ENTRY_RE.search(title) or re.search(r"new grad|entry[- ]level|early career|recent grad|graduating with", j["desc"], re.I):
        score += 3; notes.append("entry-level / new grad")
    if ylabel:
        score += 1; notes.append(ylabel)
    elif over is not None:
        # Kept only because this scope skips the years cap; still show the ask.
        notes.append(f"asks {over}+ yrs")
    else:
        notes.append("no years req. found")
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
    j.update(score=score, notes=", ".join(notes), category=cat, loc_class=lc, scope=lc)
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

def link_status(url, timeout=8, cache=None, urlopen=_urlopen):
    """Return (kind, code, final_url). kind is 'dead' only for 404/410; 403/timeouts/other errors are 'ok'."""
    if cache is not None and url in cache:
        return cache[url]

    def once(method):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": LINK_UA})
        try:
            with urlopen(req, timeout=timeout) as r:
                code = getattr(r, "status", None) or r.getcode()
                return code, r.geturl() or url
        except urllib.error.HTTPError as e:
            final = e.geturl() if hasattr(e, "geturl") else url
            return e.code, final or url
        except Exception:
            return None, url

    code, final = once("HEAD")
    if code not in (200, 401, 403, 429):
        gcode, gfinal = once("GET")
        if gcode is None:
            # Timeouts and transport errors are not treated as dead.
            code, final = None, url
        else:
            code, final = gcode, gfinal
    kind = "dead" if code in (404, 410) else "ok"
    result = (kind, code, final)
    if cache is not None:
        cache[url] = result
    return result

def annotate_dead_links(leads, slugs_by_board=None, check_fn=None, workers=8):
    """HEAD/GET each lead URL. On 404/410, try a known careers fallback; else note 'link may be dead'."""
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
    start = re.search(r"Job Description", text, re.I)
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


def _cache_get(job_id):
    path = _cache_path(job_id)
    try:
        if os.path.isfile(path):
            return open(path, encoding="utf-8").read()
    except OSError:
        return None
    return None


def _cache_put(job_id, body):
    try:
        os.makedirs(ADZUNA_CACHE, exist_ok=True)
        open(_cache_path(job_id), "w", encoding="utf-8").write(body)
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


def fetch_adzuna_fulltext(job, get_text_fn=None, cache=None, sleep_fn=None, use_disk=True):
    """Return full posting text for an Adzuna job, or None if it cannot be fetched.

    Tries /details/{id} first (no API key, no query string). Never logs URLs.
    cache is an in-process dict (job id -> text or None). Successful fetches
    are also stored under .adzuna-cache/ so a job is retrieved at most once.
    """
    jid = adzuna_numeric_id(job)
    if not jid or jid == "None":
        return None
    if cache is not None and jid in cache:
        return cache[jid]
    if use_disk:
        hit = _cache_get(jid)
        if hit:
            if cache is not None:
                cache[jid] = hit
            return hit
    getter = get_text_fn or adzuna_get_html
    text = None
    try:
        page = getter(ADZUNA_DETAILS.format(id=jid))
        text = extract_adzuna_details_text(page)
        if not text:
            text = None
    except Exception:
        text = None
    if cache is not None:
        cache[jid] = text
    if text and use_disk:
        _cache_put(jid, text)
    if sleep_fn is not None:
        sleep_fn()
    elif get_text_fn is None:
        time.sleep(ADZUNA_FULLTEXT_PAUSE)
    return text


def enrich_adzuna_jobs(jobs, get_text_fn=None, cache=None, sleep_fn=None, use_disk=True, log=None, limit=None):
    """Fetch full text for Adzuna jobs that already passed cheap filters.

    Jobs beyond `limit` (default ADZUNA_FULLTEXT_MAX), in lowest-score order,
    are marked description-truncated without a fetch. Failed fetches are also
    marked truncated and scored later in evaluate().
    """
    log = (lambda *_: None) if log is None else log
    cap = ADZUNA_FULLTEXT_MAX if limit is None else limit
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



def main():
    t0 = time.time()
    tasks = [("Greenhouse", gh, t) for t in dict.fromkeys(GREENHOUSE)] + [("Lever", lv, t) for t in LEVER] + [("Ashby", ash, t) for t in ASHBY]
    def run(task):
        src, fn, tok = task
        try: return src, tok, list(fn(tok))
        except Exception: return src, tok, None
    with ThreadPoolExecutor(16) as ex: results = list(ex.map(run, tasks))
    # HN Who-is-hiring disabled: free-text posts were mostly coding roles and too noisy to filter.
    stats = {"sources": {}, "rejected": {}, "boards_ok": [], "boards_failed": 0, "postings_scanned": 0}
    leads, other = [], []
    for src, tok, jobs in results:
        s = stats["sources"].setdefault(src, {"boards_ok": 0, "postings": 0, "leads": 0})
        if jobs is None: stats["boards_failed"] += 1; continue
        s["boards_ok"] += 1; s["postings"] += len(jobs); stats["boards_ok"].append(f"{src}:{tok}")
        stats["postings_scanned"] += len(jobs)
        for j in jobs:
            if excluded_company(j["company"], tok) or j["company"].strip().lower() in EXCLUDE_COMPANIES or tok in EXCLUDE_COMPANIES:
                stats["rejected"]["excluded company"] = stats["rejected"].get("excluded company", 0) + 1; continue
            r, why = evaluate(j)
            if not r: stats["rejected"][why] = stats["rejected"].get(why, 0) + 1
            elif on_nyc_page(r["loc_class"]):
                leads.append(r); s["leads"] += 1
            else:
                other.append(r)
    try:
        az = fetch_adzuna()
    except Exception as e:  # never let Adzuna take down the ATS results
        code = adzuna_error_code(e)
        print(f"Adzuna request failed: {code}")
        az = adzuna_result("failed", [], 0, 0, error=code)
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
        cheap = []
        for j in az["jobs"]:
            if excluded_company(j["company"]) or j["company"].strip().lower() in EXCLUDE_COMPANIES:
                stats["rejected"]["excluded company"] = stats["rejected"].get("excluded company", 0) + 1
                continue
            r, why = evaluate(j)
            if not r:
                stats["rejected"][why] = stats["rejected"].get(why, 0) + 1
                continue
            # Reserve full-text fetches for NYC-page leads so Long Island /
            # upstate hits from the 50 km search do not use up the cap.
            if on_nyc_page(r["loc_class"]):
                cheap.append(r)
            else:
                other.append(r)
        enrich_adzuna_jobs(cheap, log=lambda m: None)
        s["fulltext_attempts"] = min(len(cheap), ADZUNA_FULLTEXT_MAX)
        s["fulltext_ok"] = sum(1 for j in cheap if j.get("source") == "Adzuna" and not j.get("desc_truncated"))
        s["fulltext_truncated"] = sum(1 for j in cheap if j.get("desc_truncated"))
        for j in cheap:
            # Re-run filters now that title + full text + real salary are available.
            r, why = evaluate(j)
            if not r:
                stats["rejected"][why] = stats["rejected"].get(why, 0) + 1
                continue
            leads.append(r); s["leads"] += 1
    seen_keys, all_kept = set(), []
    for l in sorted(leads + other, key=lambda x: -x["score"]):
        k = (l["company"].lower(), l["title"].lower(), l["location"].lower())
        if k not in seen_keys: seen_keys.add(k); all_kept.append(l)
    uniq, regional, upstate = split_leads_for_pages(all_kept)
    uniq = collapse_nyc_page_twins(uniq)
    slugs_by_board = apply_hosted_career_urls(uniq)
    annotate_dead_links(uniq, slugs_by_board=slugs_by_board)
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    first_run = not seen
    today = datetime.now().strftime("%Y-%m-%d")
    apply_seen_flags(uniq, seen, today)
    for l in uniq:
        l.pop("desc", None)
    # Regional/Upstate are not marked seen, so they can still show as new
    # when Pages 2 and 3 are built.
    for l in regional + upstate:
        l.pop("desc", None)
    def _rank(rows):
        rows.sort(key=lambda x: (-x["score"], x["posted"] or ""), reverse=False)
        rows.sort(key=lambda x: (x["score"], x["posted"] or ""), reverse=True)
    _rank(uniq)
    _rank(regional)
    _rank(upstate)
    json.dump(seen, open(STATE, "w"))
    stats.update(run_at=datetime.now().isoformat(timespec="minutes"), seconds=round(time.time() - t0, 1),
                 leads=len(uniq), new=sum(l["new"] for l in uniq), first_run=first_run,
                 regional_leads=len(regional), upstate_leads=len(upstate))
    payload = {"stats": stats, "leads": uniq, "regional_leads": regional, "upstate_leads": upstate}
    json.dump(payload, open(OUT, "w"), indent=1)
    hist = os.path.join(HERE, "history"); os.makedirs(hist, exist_ok=True)
    json.dump(payload, open(os.path.join(hist, today + ".json"), "w"))
    for f in sorted(os.listdir(hist))[:-30]: os.remove(os.path.join(hist, f))  # keep last 30 runs/days
    print(json.dumps({k: v for k, v in stats.items() if k != "boards_ok"}, indent=1))

if __name__ == "__main__": main()
