"""JSON GET that never logs the URL, headers, or body (those can carry keys)."""
import json
import urllib.error
import urllib.request


def get_json(url, headers=None, timeout=30):
    hdrs = {"User-Agent": "job-leads/1.0", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def error_code(exc):
    """Short label safe to log: 'HTTP 401' or the exception type. No URL, no body."""
    code = getattr(exc, "code", None)
    return f"HTTP {code}" if code else type(exc).__name__
