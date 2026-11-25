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
    r"|platform engineer|\bit\b|information technology|help ?desk|service desk|desktop|technical support|tech support|support (engineer|specialist|analyst|technician|associate|representative)|customer support|customer engineer|\bnoc\b|network|production engineer|reliability|operations engineer|security|"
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
    r"performance|load\s+test|release\s+engineer|network",
    re.I)
NONTECH_RE = re.compile(r"talent|intern\b|internship|fellow|phd|finance|fp&a|sales|account (executive|director)|marketing|recruit|legal|counsel|attorney|payroll|accountant|policy|communications", re.I)
ENTRY_RE = re.compile(r"\b(entry|junior|jr\.?|new grad|graduate|early career|associate|apprentice|tier ?1|level ?1|i)\b|university|campus|rotational", re.I)
NYC_RE = re.compile(r"new york|nyc|\bny\b|manhattan|brooklyn|queens", re.I)
REMOTE_RE = re.compile(r"remote|anywhere|distributed", re.I)
NONUS_RE = re.compile(r"emea|europe|\buk\b|united kingdom|london|canada|india|latam|apac|brazil|mexico|germany|poland|spain|portugal|ireland|australia|japan|singapore|israel|netherlands|france|argentina|colombia|philippines|hungary|budapest|ontario|toronto|korea|sweden|emirates|dubai|\beea\b|czech|romania|switzerland|zurich|denmark|finland|norway|italy|china|taiwan|vietnam|south africa|nigeria|kenya|new zealand|chile|peru|vancouver|berlin|paris|amsterdam|tokyo|sydney|bangalore", re.I)
US_RE = re.compile(r"\bus\b|u\.s\.|usa|united states|americas|north america|\bus[- ]", re.I)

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

def years_req(desc):
    """Return (min required years or None, earliest-mention note)."""
    req, low = [], []
    for m in YEARS_RE.finditer(desc):
        after = desc[m.end():m.end()+90].lower()
        before = desc[max(0, m.start()-60):m.start()].lower()
        if "experience" not in after and "experience" not in before: continue
        if re.search(r"(company|founded|history|old|ago|in business|track record)", after[:40]): continue
        n = m.group(1).lower(); n = NUMW.get(n, None) if not n.isdigit() else int(n)
        if n is None or n > 20: continue
        sent = desc[max(0, m.start()-120):m.end()+120]
        if n <= 2: low.append(n)
        elif not PREF_RE.search(sent): req.append(n)
    return (min(req) if req else None), (min(low) if low else None)

def parse_pay(text):
    """Return (min,max) annual USD from first $ range in text, or (None,None)."""
    m = re.search(r"\$\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d)?\s?[kK])\s*(?:[-–—]|to)\s*(?:USD\s*)?(?:[A-Z]{1,3})?\$?\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d)?\s?[kK])", text)
    if not m: return None, None
    def v(x):
        x = x.replace(",", "").replace(" ", "")
        return float(x[:-1]) * 1000 if x[-1] in "kK" else float(x)
    a, b = v(m.group(1)), v(m.group(2))
    return (a, b) if a >= 20000 else (None, None)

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

def coding_excluded(title):
    """True for software-development titles, including SDET.

    The word engineer is not itself a coding signal. Support titles stay eligible.
    Software Tester / Software Test Engineer stay eligible. A software, web, or
    frontend title that only mentions performance does not.
    """
    if DEV_IN_TEST_RE.search(title):
        return True
    if re.search(r"\bweb\b", title, re.I) and re.search(r"\bperformance\b", title, re.I):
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
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(s or "")))).strip()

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
# Free-tier call volume is small, so a run is capped well under 25 requests.
ADZUNA_API = "https://api.adzuna.com/v1/api/jobs/us/search/{page}"
ADZUNA_RESULTS_PER_PAGE = 50
ADZUNA_MAX_PAGES = 2
ADZUNA_MAX_CALLS = 18
ADZUNA_MAX_DAYS_OLD = 30
ADZUNA_WHERE = "New York, NY"
ADZUNA_DISTANCE_KM = 50
# One request per query for page 1; a second page only if that query still has results
# and the call budget remains. what_or terms are OR'd; what is a general keyword search.
ADZUNA_QUERIES = (
    {"what_or": "devops sre sysadmin linux unix"},
    {"what": "cybersecurity"},
    {"what": "IT support"},
    {"what_or": "cloud reliability helpdesk"},
    {"what_or": "QA network hardware integration"},
    {"what": "systems engineer"},
    {"what": "project coordinator"},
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


def adzuna_search_url(page, app_id, app_key, query):
    params = {
        "app_id": app_id,
        "app_key": app_key,
        "results_per_page": ADZUNA_RESULTS_PER_PAGE,
        "where": ADZUNA_WHERE,
        "distance": ADZUNA_DISTANCE_KM,
        "max_days_old": ADZUNA_MAX_DAYS_OLD,
        "sort_by": "date",
        "content-type": "application/json",
    }
    params.update(query)
    return ADZUNA_API.format(page=page) + "?" + urllib.parse.urlencode(params)


def fetch_adzuna(get_fn=None, log=None, sleep_fn=None):
    """Fetch and normalize Adzuna listings.

    If ADZUNA_APP_ID or ADZUNA_APP_KEY is unset, log a line and return
    {"status": "skipped", "jobs": [], "calls": 0}. Never logs credentials or request URLs.
    """
    log = print if log is None else log
    app_id, app_key = adzuna_credentials()
    if not app_id or not app_key:
        log("Adzuna skipped: ADZUNA_APP_ID or ADZUNA_APP_KEY is unset")
        return {"status": "skipped", "jobs": [], "calls": 0}
    getter = get_fn or get
    pause = sleep_fn if sleep_fn is not None else (lambda: time.sleep(0.15))
    jobs, seen, calls, err = [], set(), 0, None
    for query in ADZUNA_QUERIES:
        exhausted = False
        for page in range(1, ADZUNA_MAX_PAGES + 1):
            if calls >= ADZUNA_MAX_CALLS:
                exhausted = True
                break
            try:
                data = getter(adzuna_search_url(page, app_id, app_key, query)) or {}
            except Exception as e:
                code = getattr(e, "code", None)
                err = f"HTTP {code}" if code else type(e).__name__
                log(f"Adzuna request failed: {err}")
                if jobs:
                    return {"status": "ok", "jobs": jobs, "calls": calls, "error": err}
                return {"status": "failed", "jobs": [], "calls": calls, "error": err}
            calls += 1
            results = data.get("results") or []
            for raw in results:
                job = adzuna_job(raw)
                if job["id"] == "az:None" or not job["title"]:
                    continue
                if job["id"] in seen:
                    continue
                seen.add(job["id"])
                jobs.append(job)
            total = data.get("count")
            if len(results) < ADZUNA_RESULTS_PER_PAGE:
                break
            if total is not None and page * ADZUNA_RESULTS_PER_PAGE >= int(total):
                break
            pause()
        if calls >= ADZUNA_MAX_CALLS:
            break
        if not exhausted:
            pause()
    return {"status": "ok", "jobs": jobs, "calls": calls}


def loc_class(loc):
    if NYC_RE.search(loc): return "NYC"
    if REMOTE_RE.search(loc):
        if US_RE.search(loc) or not NONUS_RE.search(loc): return "Remote"
    return None

def evaluate(j):
    title = j["title"].strip()
    if excluded_company(j.get("company") or ""): return None, "excluded company"
    if j["source"].startswith("HN"):
        head = j["desc"][:250]
        if not TITLE_RE.search(head) or CODING_RE.search(head): return None, "coding/irrelevant"
        if senior_excluded(head): return None, "senior title"
        lc = "NYC" if NYC_RE.search(head) else ("Remote" if REMOTE_RE.search(head) and not NONUS_RE.search(head) else None)
        if not lc: return None, "location"
    else:
        if NONTECH_RE.search(title) or not TITLE_RE.search(title):
            if DEV_IN_TEST_RE.search(title): return None, "coding role"
            return None, "irrelevant title"
        if coding_excluded(title): return None, "coding role"
        if senior_excluded(title): return None, "senior title"
        lc = loc_class(j["location"])
        if not lc: return None, "location"
    yr, low = years_req(j["desc"])
    if yr is not None and yr > 2: return None, "experience"
    pmin, pmax = (None, None)
    if j["salary"]: pmin, pmax = parse_pay(j["salary"])
    if pmin is None: pmin, pmax = parse_pay(j["desc"])
    if pmin is not None and pmin >= 150000: return None, "pay"
    try: age = (datetime.now(timezone.utc).date() - datetime.strptime(j["posted"], "%Y-%m-%d").date()).days
    except Exception: age = None
    if age is not None and age > 182: return None, "older than 6 months"
    score, notes = 0, []
    if ENTRY_RE.search(title) or re.search(r"new grad|entry[- ]level|early career|recent grad|graduating with", j["desc"], re.I):
        score += 3; notes.append("entry-level / new grad")
    if low is not None: score += 1; notes.append(f"asks {low}+ yrs")
    elif yr is None: notes.append("no years req. found")
    if FIT_RE.search(title): score += 2
    else: score += 1
    if age is not None:
        score += 2 if age <= 7 else 1 if age <= 30 else 0
        if age > 120: notes.append("old post")
    if pmin is not None:
        j["salary"] = f"${pmin/1000:.0f}K–${pmax/1000:.0f}K"
        if pmax >= 150000: notes.append("top of range ≥$150K")
    cat = next(c for c, rx in CATS if re.search(rx, title if not j["source"].startswith("HN") else j["desc"][:250], re.I))
    j.update(score=score, notes=", ".join(notes), category=cat, loc_class=lc)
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
    leads = []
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
            if r: leads.append(r); s["leads"] += 1
    az = fetch_adzuna()
    s = stats["sources"].setdefault("Adzuna", {"boards_ok": 0, "postings": 0, "leads": 0, "api_calls": az.get("calls", 0)})
    if az["status"] == "skipped":
        s["skipped"] = "credentials unset"
    elif az["status"] == "failed":
        stats["boards_failed"] += 1
        if az.get("error"):
            s["error"] = az["error"]
    else:
        s["boards_ok"] = 1
        s["postings"] = len(az["jobs"])
        s["api_calls"] = az["calls"]
        stats["boards_ok"].append("Adzuna")
        stats["postings_scanned"] += len(az["jobs"])
        for j in az["jobs"]:
            if excluded_company(j["company"]) or j["company"].strip().lower() in EXCLUDE_COMPANIES:
                stats["rejected"]["excluded company"] = stats["rejected"].get("excluded company", 0) + 1
                continue
            r, why = evaluate(j)
            if not r: stats["rejected"][why] = stats["rejected"].get(why, 0) + 1
            if r: leads.append(r); s["leads"] += 1
    seen_keys, uniq = set(), []
    for l in sorted(leads, key=lambda x: -x["score"]):
        k = (l["company"].lower(), l["title"].lower(), l["location"].lower())
        if k not in seen_keys: seen_keys.add(k); uniq.append(l)
    slugs_by_board = apply_hosted_career_urls(uniq)
    annotate_dead_links(uniq, slugs_by_board=slugs_by_board)
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    first_run = not seen
    today = datetime.now().strftime("%Y-%m-%d")
    for l in uniq:
        l["new"] = l["id"] not in seen
        seen.setdefault(l["id"], today)
        l.pop("desc", None)
    uniq.sort(key=lambda x: (-x["score"], x["posted"] or ""), reverse=False)
    uniq.sort(key=lambda x: (x["score"], x["posted"] or ""), reverse=True)
    json.dump(seen, open(STATE, "w"))
    stats.update(run_at=datetime.now().isoformat(timespec="minutes"), seconds=round(time.time() - t0, 1),
                 leads=len(uniq), new=sum(l["new"] for l in uniq), first_run=first_run)
    json.dump({"stats": stats, "leads": uniq}, open(OUT, "w"), indent=1)
    hist = os.path.join(HERE, "history"); os.makedirs(hist, exist_ok=True)
    json.dump({"stats": stats, "leads": uniq}, open(os.path.join(hist, today + ".json"), "w"))
    for f in sorted(os.listdir(hist))[:-30]: os.remove(os.path.join(hist, f))  # keep last 30 runs/days
    print(json.dumps({k: v for k, v in stats.items() if k != "boards_ok"}, indent=1))

if __name__ == "__main__": main()
