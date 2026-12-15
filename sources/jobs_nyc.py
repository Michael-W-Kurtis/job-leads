"""NYC Open Data Jobs NYC Postings (Socrata dataset kpav-sd4t).

No key. An optional SOCRATA_APP_TOKEN is sent as the X-App-Token header and
is never put in the URL or the logs. Only posting_type External is kept
(the same job_id is often posted Internal as well). Rows are deduped on
job_id. Titles are filtered with the same TITLE_RE as the rest of the run.
"""
import os
import urllib.parse

from sources.http_json import get_json, log_exception

API = "https://data.cityofnewyork.us/resource/kpav-sd4t.json"
PAGE_SIZE = 500
MAX_PAGES = 20
SELECT = ",".join((
    "job_id", "agency", "posting_type", "business_title", "civil_service_title",
    "career_level", "salary_range_from", "salary_range_to", "salary_frequency",
    "work_location", "work_location_1", "job_description", "minimum_qual_requirements",
    "preferred_skills", "posting_date", "job_category",
))
_ANNUAL = {"annual", "annually", "yearly", "year"}


def _plain(text):
    import fetch_jobs
    return fetch_jobs.strip(text or "")


def _default_title_ok(title):
    import fetch_jobs
    return bool(fetch_jobs.TITLE_RE.search(title or ""))


def _num(value):
    try:
        return float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def nyc_salary(row):
    freq = (row.get("salary_frequency") or "").strip().lower()
    if freq not in _ANNUAL:
        return ""
    a, b = _num(row.get("salary_range_from")), _num(row.get("salary_range_to"))
    if a is None and b is None:
        return ""
    if a is None:
        a = b
    if b is None:
        b = a
    lo, hi = (a, b) if a <= b else (b, a)
    if lo <= 0:
        return ""
    return f"${lo:,.0f}–${hi:,.0f}"


def nyc_location(row):
    """City postings are in New York unless the address already names a place.

    A bare street ("1 Centre St") is labeled New York, NY. A location the
    classifier already understands is left alone, so a DEP site in Kingston
    stays Upstate instead of being relabeled as the five boroughs.
    """
    loc = (row.get("work_location") or row.get("work_location_1") or "").strip()
    if not loc:
        return "New York, NY"
    import fetch_jobs
    if fetch_jobs.loc_class(loc):
        return loc
    return loc + ", New York, NY"


def nyc_title(row, title_ok):
    """Business title when it is relevant, else the civil-service title."""
    business = (row.get("business_title") or "").strip()
    civil = (row.get("civil_service_title") or "").strip()
    if business and title_ok(business):
        return business
    if civil and title_ok(civil):
        shown = civil.title() if civil.isupper() else civil
        if business and business.lower() not in shown.lower():
            return f"{business} — {shown}"
        return shown
    return ""


def nyc_job(row, title_ok):
    """Map one External posting, or None when it is Internal, duplicate-shaped, or off-title."""
    if not isinstance(row, dict):
        return None
    if (row.get("posting_type") or "").strip().lower() != "external":
        return None
    job_id = str(row.get("job_id") or "").strip()
    title = nyc_title(row, title_ok)
    if not job_id or not title:
        return None
    parts = []
    level = (row.get("career_level") or "").strip()
    if level:
        parts.append("Career level: " + level)
    civil = (row.get("civil_service_title") or "").strip()
    if civil:
        parts.append("Civil service title: " + civil)
    for key in ("job_description", "minimum_qual_requirements", "preferred_skills"):
        if row.get(key):
            parts.append(row.get(key))
    posted = (row.get("posting_date") or "")[:10]
    if len(posted) != 10 or posted[4] != "-":
        posted = ""
    return dict(
        id=f"nyc:{job_id}",
        title=title,
        company=(row.get("agency") or "").strip(),
        location=nyc_location(row),
        url=f"https://cityjobs.nyc.gov/job/{urllib.parse.quote(job_id)}",
        posted=posted,
        desc=_plain("\n".join(parts)),
        salary=nyc_salary(row),
        source="Jobs NYC",
    )


def _page_url(offset):
    params = {
        "$select": SELECT,
        "$where": "posting_type='External'",
        "$order": "posting_date DESC",
        "$limit": str(PAGE_SIZE),
        "$offset": str(offset),
    }
    return API + "?" + urllib.parse.urlencode(params)


def _headers(env):
    headers = {"Accept": "application/json", "User-Agent": "job-leads/1.0"}
    token = (env.get("SOCRATA_APP_TOKEN") or "").strip()
    if token:
        headers["X-App-Token"] = token
    return headers


def fetch_jobs_nyc(get_fn=None, log=None, env=None, title_ok=None):
    """Fetch External NYC postings. Never raises. The app token is not logged."""
    log = (lambda *_: None) if log is None else log
    env = os.environ if env is None else env
    title_ok = title_ok or _default_title_ok
    getter = get_fn or (lambda url, headers: get_json(url, headers, timeout=45))
    headers = _headers(env)
    jobs, seen = [], set()
    scanned = calls = 0
    errors = []
    for page in range(MAX_PAGES):
        calls += 1
        try:
            data = getter(_page_url(page * PAGE_SIZE), headers)
        except Exception as exc:
            brief = log_exception("Jobs NYC request failed", exc)
            errors.append(brief)
            log(f"Jobs NYC request failed: {brief}")
            break
        if not isinstance(data, list):
            errors.append("bad payload")
            log("Jobs NYC request failed: bad payload")
            break
        scanned += len(data)
        for row in data:
            job = nyc_job(row, title_ok)
            if not job or job["id"] in seen:
                continue
            seen.add(job["id"])
            jobs.append(job)
        if len(data) < PAGE_SIZE:
            break
    out = {"jobs": jobs, "fetched": scanned, "scanned": scanned, "api_calls": calls}
    if not errors:
        out["status"] = "ok"
        return out
    out["error"] = errors[0]
    if jobs or scanned:
        out["status"] = "partial"
        out["message"] = f"Jobs NYC partial: {errors[0]}"
    else:
        out["status"] = "failed"
        out["message"] = f"Jobs NYC failed: {errors[0]}"
    log(out["message"])
    return out
