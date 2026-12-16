"""USAJOBS Search API fetcher for the NY Metro run.

Auth headers (Host, User-Agent, Authorization-Key) are required. The key is
read from USAJOBS_API_KEY, then from a file (USAJOBS_KEY_PATH, default
~/.ssh/api-keys/USAJOBS.key). The User-Agent is USAJOBS_EMAIL. Neither value
is logged or returned.

The nyc run's own rules still decide what is kept: five boroughs / a bare
New York label, or US remote. This module only queries. A 20-mile radius
around "New York, New York" is wide enough to include the boroughs; jobs
the classifier tags Regional are left for the existing regional run, which
does not call this fetcher.
"""
import os
import urllib.parse

from sources.http_json import get_json, log_exception

API = "https://data.usajobs.gov/api/search"
DEFAULT_KEY_PATH = "~/.ssh/api-keys/USAJOBS.key"
LOCATION = "New York, New York"
RADIUS_MILES = 20
PAGE_SIZE = 50
MAX_PAGES = 2
SERIES = ("2210", "0391")
# Role words that may not show up as the federal series title.
KEYWORDS = (
    "devops",
    "gitops",
    "cybersecurity",
    "site reliability",
    "sysadmin",
    "IT support",
    "technical support",
    "SOC",
    "NOC",
)
# Nationwide remote is a second pass. Fewer keywords, same series.
REMOTE_KEYWORDS = (
    "devops",
    "cybersecurity",
    "site reliability",
    "sysadmin",
    "SOC",
    "NOC",
)
_ANNUAL = {"PA", "PER YEAR", "YEAR", "ANNUAL"}


def key_path(env=None):
    env = os.environ if env is None else env
    return os.path.expanduser((env.get("USAJOBS_KEY_PATH") or DEFAULT_KEY_PATH).strip() or DEFAULT_KEY_PATH)


def read_api_key(env=None, path=None):
    """Key from the environment, else the key file. Empty string if neither is set.

    The file is the key itself (one line), not a KEY=value assignment.
    """
    env = os.environ if env is None else env
    key = (env.get("USAJOBS_API_KEY") or "").strip()
    if key:
        return key
    file_path = path or key_path(env)
    try:
        with open(file_path, encoding="utf-8") as f:
            return f.read(4096).strip()
    except OSError:
        return ""


def usajobs_queries():
    """(label, params) for one NY Metro fetch. Page is added by the caller."""
    local = {
        "LocationName": LOCATION,
        "Radius": str(RADIUS_MILES),
        "HiringPath": "public",
        "ResultsPerPage": str(PAGE_SIZE),
        "SortField": "opendate",
        "SortDirection": "Desc",
        "Fields": "full",
    }
    remote = {
        "RemoteIndicator": "True",
        "HiringPath": "public",
        "ResultsPerPage": str(PAGE_SIZE),
        "SortField": "opendate",
        "SortDirection": "Desc",
        "Fields": "full",
    }
    for series in SERIES:
        yield f"series {series}", dict(local, JobCategoryCode=series), False
        yield f"remote series {series}", dict(remote, JobCategoryCode=series), True
    for word in KEYWORDS:
        yield f"keyword {word}", dict(local, Keyword=word), False
    for word in REMOTE_KEYWORDS:
        yield f"remote keyword {word}", dict(remote, Keyword=word), True


def search_url(params, page):
    q = dict(params)
    q["Page"] = str(page)
    return API + "?" + urllib.parse.urlencode(q)


def _as_text(value):
    """Flatten a USAJOBS text field. Strings stay strings; lists of strings are joined.

    MajorDuties is a list of strings in the live Search API (Fields=full) and a
    single string in the published example. Joining the list with other strings
    raises TypeError, which used to abort the whole source.
    """
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        if value.get("Content"):
            return _as_text(value.get("Content"))
        return ""
    if isinstance(value, (list, tuple)):
        return "\n".join(part for part in (_as_text(item) for item in value) if part)
    return ""


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _as_date(value):
    text = _as_text(value).strip()
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        return text[:10]
    return ""


def _annual_salary(remuneration):
    for row in _as_list(remuneration):
        if not isinstance(row, dict):
            continue
        interval = (row.get("RateIntervalCode") or "").strip().upper()
        desc = (row.get("Description") or "").lower()
        if interval not in _ANNUAL and "year" not in desc and "annual" not in desc:
            continue
        try:
            a = float(str(row.get("MinimumRange")).replace(",", ""))
            b = float(str(row.get("MaximumRange") or row.get("MinimumRange")).replace(",", ""))
        except (TypeError, ValueError):
            continue
        lo, hi = (a, b) if a <= b else (b, a)
        if lo <= 0:
            continue
        return f"${lo:,.0f}–${hi:,.0f}"
    return ""


def _plain(text):
    import fetch_jobs
    return fetch_jobs.strip(text or "")


def _user_details(desc):
    user_area = desc.get("UserArea")
    if not isinstance(user_area, dict):
        return {}
    details = user_area.get("Details")
    return details if isinstance(details, dict) else {}


def _remote_flag(desc):
    details = _user_details(desc)
    for obj in (desc, details):
        if not isinstance(obj, dict):
            continue
        for key, val in obj.items():
            if "remote" not in str(key).lower():
                continue
            if isinstance(val, bool):
                return val
            if str(val).strip().lower() in {"1", "true", "yes", "y"}:
                return True
    return False


def _mark_remote(location, remote):
    if not remote:
        return location
    import fetch_jobs
    if fetch_jobs.REMOTE_RE.search(location or ""):
        return location or "Remote, United States"
    return f"Remote, {location}" if location else "Remote, United States"


def usajobs_job(item, force_remote=False):
    """Map one SearchResultItem to the common job dict, or None if it has no id/title."""
    if not isinstance(item, dict):
        return None
    desc = item.get("MatchedObjectDescriptor") or {}
    if not isinstance(desc, dict):
        return None
    title = _as_text(desc.get("PositionTitle")).strip()
    control = _as_text(item.get("MatchedObjectId") or desc.get("PositionID")).strip()
    if not title or not control or control.lower() == "none":
        return None
    url = ""
    for candidate in _as_list(desc.get("ApplyURI")) + _as_list(desc.get("PositionURI")):
        text = _as_text(candidate).strip()
        if text:
            url = text
            break
    places, lat, lon = [], None, None
    for loc in _as_list(desc.get("PositionLocation")):
        if isinstance(loc, str) and loc not in places:
            places.append(loc)
            continue
        if not isinstance(loc, dict):
            continue
        name = _as_text(loc.get("LocationName")).strip()
        if name and name not in places:
            places.append(name)
        if lat is None and loc.get("Latitude") not in (None, ""):
            lat, lon = loc.get("Latitude"), loc.get("Longitude")
    location = _as_text(desc.get("PositionLocationDisplay")).strip() or "; ".join(places)
    location = _mark_remote(location, force_remote or _remote_flag(desc))
    details = _user_details(desc)
    parts = [
        _as_text(desc.get("QualificationSummary")),
        _as_text(details.get("JobSummary")),
        _as_text(details.get("MajorDuties")),
        _as_text(details.get("Evaluations")),
        _as_text(details.get("Requirements")),
        _as_text(details.get("KeyRequirements")),
    ]
    posted = _as_date(desc.get("PublicationStartDate")) or _as_date(desc.get("PositionStartDate"))
    company = _as_text(desc.get("OrganizationName") or desc.get("DepartmentName")).strip()
    return dict(
        id=f"usajobs:{control}",
        title=title,
        company=company,
        location=location,
        url=url,
        posted=posted,
        desc=_plain("\n".join(p for p in parts if p)),
        salary=_annual_salary(desc.get("PositionRemuneration")),
        source="USAJOBS",
        lat=lat,
        lon=lon,
    )


def _headers(email, key):
    return {
        "Host": "data.usajobs.gov",
        "User-Agent": email,
        "Authorization-Key": key,
        "Accept": "application/json",
    }


def fetch_usajobs(get_fn=None, log=None, env=None, sleep_fn=None):
    """Fetch and normalize USAJOBS hits. Never raises. Never logs the key or email."""
    log = (lambda *_: None) if log is None else log
    env = os.environ if env is None else env
    email = (env.get("USAJOBS_EMAIL") or "").strip()
    api_key = read_api_key(env)
    missing = []
    if not api_key:
        missing.append("API key is unset")
    if not email:
        missing.append("USAJOBS_EMAIL is unset")
    if missing:
        message = "USAJOBS skipped: " + "; ".join(missing)
        log(message)
        return {"status": "skipped", "jobs": [], "message": message, "api_calls": 0, "fetched": 0}

    getter = get_fn or (lambda url, headers: get_json(url, headers, timeout=45))
    pause = sleep_fn
    if pause is None and get_fn is None:
        import time
        pause = lambda: time.sleep(0.2)
    headers = _headers(email, api_key)
    secrets = (api_key, email)
    jobs, seen = [], set()
    errors, calls, fetched = [], 0, 0
    abort = False
    first = True
    for label, params, force_remote in usajobs_queries():
        if abort:
            break
        for page in range(1, MAX_PAGES + 1):
            if not first and pause:
                pause()
            first = False
            calls += 1
            try:
                data = getter(search_url(params, page), headers) or {}
            except Exception as exc:
                brief = log_exception(f"USAJOBS request failed ({label})", exc, secrets)
                errors.append(brief)
                log(f"USAJOBS request failed: {brief} ({label})")
                if getattr(exc, "code", None) in (401, 403):
                    abort = True
                break
            if not isinstance(data, dict):
                errors.append("bad payload")
                log(f"USAJOBS request failed: bad payload ({label})")
                break
            result = data.get("SearchResult") or {}
            items = result.get("SearchResultItems") or []
            fetched += len(items)
            page_jobs = []
            for raw in items:
                try:
                    job = usajobs_job(raw, force_remote=force_remote)
                except Exception as exc:
                    brief = log_exception("USAJOBS item failed", exc, secrets)
                    errors.append(brief)
                    log(f"USAJOBS item failed: {brief} ({label})")
                    continue
                if not job or job["id"] in seen:
                    continue
                seen.add(job["id"])
                page_jobs.append(job)
            jobs.extend(page_jobs)
            try:
                pages = int(((result.get("UserArea") or {}).get("NumberOfPages") or 1))
            except (TypeError, ValueError):
                pages = 1
            if len(items) < PAGE_SIZE or page >= pages:
                break
    return _finish(jobs, errors, calls, fetched, log)


def _finish(jobs, errors, calls, fetched, log):
    out = {"jobs": jobs, "api_calls": calls, "fetched": fetched}
    if not errors:
        out["status"] = "ok"
        return out
    out["error"] = errors[0]
    extra = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
    if jobs:
        out["status"] = "partial"
        out["message"] = f"USAJOBS partial: {errors[0]}{extra}"
    else:
        out["status"] = "failed"
        out["message"] = f"USAJOBS failed: {errors[0]}{extra}"
    log(out["message"])
    return out
