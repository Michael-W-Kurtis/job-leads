"""Himalayas remote-jobs search (https://himalayas.app/jobs/api/search).

No key. Two passes, both newest-first: country=US (a US resident can apply,
including roles that also list other countries) and worldwide=true (no
country restriction). Roles limited to other countries are dropped.

Search pages are 20 jobs and broad keywords match thousands of loose hits,
so each keyword keeps at most HIMALAYAS_MAX_PAGES pages (60 jobs) per pass.
That cap is the whole remote feed this run will see.
"""
import urllib.parse
from datetime import datetime, timezone

from sources.http_json import get_json, log_exception

API = "https://himalayas.app/jobs/api/search"
PAGE_SIZE = 20
MAX_PAGES = 3
QUERIES = (
    "devops",
    "gitops",
    "site reliability",
    "sre",
    "system administrator",
    "sysadmin",
    "linux administrator",
    "cybersecurity",
    "IT support",
    "technical support",
    "help desk",
    "SOC analyst",
    "NOC",
    "network engineer",
)
_SENIOR_ONLY = {"senior", "manager", "director", "executive"}
_SKIP_EMPLOYMENT = {"intern", "volunteer"}
_US_NAMES = {
    "united states", "united states of america", "usa", "us", "u.s.", "u.s.a.",
}


def search_url(query, page, worldwide=False):
    params = {
        "q": query,
        "sort": "recent",
        "ai_training": "hide",
        "page": str(page),
    }
    if worldwide:
        params["worldwide"] = "true"
    else:
        params["country"] = "US"
    return API + "?" + urllib.parse.urlencode(params)


def _plain(text):
    import fetch_jobs
    return fetch_jobs.strip(text or "")


def _title_ok(title):
    import fetch_jobs
    return bool(fetch_jobs.TITLE_RE.search(title or ""))


def us_resident_ok(restrictions):
    """True when a US resident can take the role: worldwide, or the US is listed."""
    if not restrictions:
        return True
    for name in restrictions:
        n = " ".join(str(name).strip().lower().replace(".", "").split())
        if n in _US_NAMES or "united states" in n:
            return True
    return False


def senior_only(seniority):
    vals = []
    for item in seniority or []:
        text = str(item).strip().lower()
        if text:
            vals.append(text)
    return bool(vals) and all(v in _SENIOR_ONLY for v in vals)


def _salary(job):
    period = (job.get("salaryPeriod") or "annual").strip().lower()
    if period not in {"annual", "yearly", "year"}:
        return ""
    currency = (job.get("currency") or "USD").strip().upper()
    if currency not in {"USD", ""}:
        return ""
    try:
        a = job.get("minSalary")
        b = job.get("maxSalary")
        if a is None and b is None:
            return ""
        a = float(a if a is not None else b)
        b = float(b if b is not None else a)
    except (TypeError, ValueError):
        return ""
    lo, hi = (a, b) if a <= b else (b, a)
    if lo <= 0:
        return ""
    return f"${lo:,.0f}–${hi:,.0f}"


def _posted(ts):
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _location(restrictions):
    if not restrictions:
        return "Remote"
    return "Remote, United States"


def himalayas_job(raw, title_ok=None):
    """Map one search hit, or None when it is senior-only, non-US, intern, or off-title."""
    if not isinstance(raw, dict):
        return None
    title = (raw.get("title") or "").strip()
    guid = (raw.get("guid") or "").strip()
    if not title or not guid:
        return None
    employment = (raw.get("employmentType") or "").strip().lower()
    if employment in _SKIP_EMPLOYMENT:
        return None
    if senior_only(raw.get("seniority")):
        return None
    restrictions = raw.get("locationRestrictions") or []
    if not us_resident_ok(restrictions):
        return None
    ok = title_ok or _title_ok
    if not ok(title):
        return None
    slug = guid.rstrip("/").split("/")[-1] or "job"
    company_slug = (raw.get("companySlug") or "company").strip() or "company"
    url = (raw.get("applicationLink") or guid).strip()
    desc = _plain(raw.get("description") or "")
    excerpt = (raw.get("excerpt") or "").strip()
    if excerpt and excerpt not in desc:
        desc = (desc + "\n" + excerpt).strip()
    return dict(
        id=f"him:{company_slug}:{slug}",
        title=title,
        company=(raw.get("companyName") or company_slug).strip(),
        location=_location(restrictions),
        url=url,
        posted=_posted(raw.get("pubDate")),
        desc=desc,
        salary=_salary(raw),
        source="Himalayas",
    )


def _retry_after(exc):
    hdrs = getattr(exc, "headers", None)
    raw = hdrs.get("Retry-After") if hdrs is not None and hasattr(hdrs, "get") else None
    try:
        wait = float(str(raw).strip()) if raw else 1.0
    except (TypeError, ValueError):
        wait = 1.0
    return min(max(wait, 0.0), 30.0)


def fetch_himalayas(get_fn=None, log=None, sleep_fn=None, queries=None, max_pages=None, title_ok=None):
    """Search Himalayas. Never raises. A failed query keeps whatever was already fetched."""
    log = (lambda *_: None) if log is None else log
    queries = QUERIES if queries is None else queries
    max_pages = MAX_PAGES if max_pages is None else max_pages
    getter = get_fn or (lambda url, headers=None: get_json(url, timeout=30))

    def pause(seconds):
        if sleep_fn is not None:
            sleep_fn(seconds)
        elif get_fn is None and seconds:
            import time
            time.sleep(seconds)

    jobs, seen = [], set()
    errors, calls, fetched, capped = [], 0, 0, 0
    first = True
    stop = False
    for worldwide in (False, True):
        if stop:
            break
        for query in queries:
            if stop:
                break
            for page in range(1, max_pages + 1):
                if not first:
                    pause(0.25)
                first = False
                calls += 1
                url = search_url(query, page, worldwide=worldwide)
                try:
                    data = getter(url, None) or {}
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    if code == 429:
                        log("Himalayas rate-limited (HTTP 429); retrying once")
                        pause(_retry_after(exc))
                        calls += 1
                        try:
                            data = getter(url, None) or {}
                        except Exception as again:
                            brief = log_exception("Himalayas request failed", again)
                            errors.append(brief)
                            log(f"Himalayas request failed: {brief}")
                            stop = True
                            break
                    else:
                        brief = log_exception("Himalayas request failed", exc)
                        errors.append(brief)
                        log(f"Himalayas request failed: {brief}")
                        stop = True
                        break
                if not isinstance(data, dict):
                    errors.append("bad payload")
                    log("Himalayas request failed: bad payload")
                    stop = True
                    break
                rows = data.get("jobs") or []
                fetched += len(rows)
                for raw in rows:
                    job = himalayas_job(raw, title_ok=title_ok)
                    if not job or job["id"] in seen:
                        continue
                    seen.add(job["id"])
                    jobs.append(job)
                if len(rows) < PAGE_SIZE:
                    break
                if page == max_pages:
                    capped += 1
    out = {"jobs": jobs, "api_calls": calls, "fetched": fetched, "queries_capped": capped}
    if not errors:
        out["status"] = "ok"
        return out
    out["error"] = errors[0]
    extra = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
    if jobs or fetched:
        out["status"] = "partial"
        out["message"] = f"Himalayas partial: {errors[0]}{extra}"
    else:
        out["status"] = "failed"
        out["message"] = f"Himalayas failed: {errors[0]}{extra}"
    log(out["message"])
    return out
