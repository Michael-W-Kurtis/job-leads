"""JSON GET that never logs the URL, headers, or body (those can carry keys)."""
import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request

_SECRET_ENV = (
    "USAJOBS_API_KEY",
    "USAJOBS_EMAIL",
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
    "TELEGRAM_BOT_TOKEN",
    "SOCRATA_APP_TOKEN",
)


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


def runtime_secrets(extra=()):
    """Secret values currently available, for redacting logs. Never includes empties."""
    found = []
    for name in _SECRET_ENV:
        value = (os.environ.get(name) or "").strip()
        if len(value) >= 6:
            found.append(value)
    for value in extra:
        value = (value or "").strip() if isinstance(value, str) else ""
        if len(value) >= 6 and value not in found:
            found.append(value)
    try:
        from sources.usajobs import read_api_key
        key = read_api_key()
    except Exception:
        key = ""
    if key and len(key) >= 6 and key not in found:
        found.append(key)
    return found


def redact_secrets(text, secrets=()):
    """Remove API keys and bot tokens from text. Also masks /bot<token>/ URLs."""
    text = "" if text is None else str(text)
    for secret in list(secrets or ()) + runtime_secrets():
        secret = (secret or "").strip() if isinstance(secret, str) else ""
        if len(secret) < 6:
            continue
        text = text.replace(secret, "***")
        quoted = urllib.parse.quote(secret, safe="")
        if quoted and quoted != secret:
            text = text.replace(quoted, "***")
    text = re.sub(r"/bot[^/\s\"']+", "/bot***", text)
    text = re.sub(r"bot\d+:[A-Za-z0-9_-]+", "bot***", text)
    return text


def exception_brief(exc, secrets=()):
    """One line: HTTP status, or 'TypeName: message'. Secrets are removed."""
    name = type(exc).__name__
    detail = redact_secrets(" ".join(str(exc).split()), secrets)
    code = getattr(exc, "code", None)
    if code:
        reason = getattr(exc, "reason", None)
        reason = redact_secrets(" ".join(str(reason).split()), secrets) if reason else ""
        if reason and reason not in f"HTTP {code}":
            return f"HTTP {code}: {reason}"[:300]
        return f"HTTP {code}"
    if not detail or detail == name:
        return name
    if detail.startswith(name):
        return detail[:300]
    return f"{name}: {detail}"[:300]


def log_exception(prefix, exc, secrets=(), file=None):
    """Write a one-line summary and a redacted traceback to stderr. Returns the brief."""
    brief = exception_brief(exc, secrets)
    tb = redact_secrets("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)), secrets)
    out = sys.stderr if file is None else file
    print(f"{prefix}: {brief}", file=out)
    if tb:
        print(tb, file=out, end="" if tb.endswith("\n") else "\n")
    return brief
