#!/usr/bin/env python3
"""Post one run's new leads to the Telegram Jobs channel.

Usage: tg_run.py --run {nyc,regional,national} [--page URL] [--top N] [--header TEXT] [--dry-run]
Reads latest.json (nyc), latest-regional.json, or latest-national.json.
Default posts only leads with new=true. --dry-run prints the messages and sends nothing.
Token: TELEGRAM_JOBLEADS_BOT_TOKEN, or TELEGRAM_BOT_TOKEN when that is unset.
Chat: .channel_id (gitignored) when that file has an id, otherwise TELEGRAM_CHAT_ID.
tg_jobs.py uses the same fallback. tg_run.py --run nyc builds the same lead lines.
"""
import argparse, html, json, os, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = {"nyc": "latest.json", "regional": "latest-regional.json", "national": "latest-national.json"}
TITLES = {"nyc": "NYC Job Leads", "regional": "Job Leads within 50 miles", "national": "National Job Leads"}
NOUNS = {"nyc": "job lead", "regional": "job lead within 50 miles", "national": "national job lead"}
e = html.escape


def adzuna_line(stats):
    """One short warning line when Adzuna was partial or failed, else ''."""
    info = ((stats or {}).get("sources") or {}).get("Adzuna") or {}
    st = info.get("status")
    if st not in ("partial", "failed"):
        return ""
    msg = " ".join(str(info.get("message") or f"Adzuna {st}: {info.get('error') or 'unknown error'}").split())[:160]
    return "\u26a0\ufe0f " + e(msg)


def where(run, lead):
    if run == "nyc":
        return "Remote" if lead.get("loc_class") == "Remote" else "NYC"
    loc = (lead.get("location") or "").strip()
    if run == "regional" and lead.get("miles") is not None:
        return f"{loc} ({lead['miles']:.0f} mi)" if loc else f"{lead['miles']:.0f} mi"
    return loc


def via_label(lead):
    """'via Adzuna' or 'via Adzuna, also Greenhouse'. Empty when no source is recorded."""
    lead = lead or {}
    primary = str(lead.get("source") or "").strip()
    raw = lead.get("sources") or []
    if isinstance(raw, str):
        raw = [raw]
    names = []
    for item in raw:
        name = str(item or "").strip()
        if name and name not in names:
            names.append(name)
    if primary:
        if primary in names:
            names.remove(primary)
        names.insert(0, primary)
    if not names:
        return ""
    if len(names) == 1:
        return "via " + names[0]
    return "via " + names[0] + ", also " + ", ".join(names[1:])


def build_messages(payload, run, page="", top=None, header=""):
    leads = sorted(payload.get("leads") or [], key=lambda l: -l.get("score", 0))
    sel = leads[:top] if top else [l for l in leads if l.get("new")]
    if not sel:
        return []
    noun = NOUNS[run] if len(sel) == 1 else NOUNS[run].replace("job lead", "job leads")
    head = header or f"<b>{len(sel)} new {noun} today</b>"
    if page:
        head += f'\nFull list: <a href="{e(page)}">{e(TITLES[run])}</a>'
    stats = payload.get("stats") or {}
    warn = adzuna_line(stats)
    if warn:
        head += "\n" + warn
    missing = (stats.get("cross_run") or {}).get("earlier_runs_missing") or []
    if missing:
        head += "\n" + e("Note: no record from the earlier " + " and ".join(missing) + " run today; its rules were still applied.")
    items = []
    for l in sel:
        bits = [f'<a href="{e(l["url"])}">{e(l["title"].strip())}</a>', f'<b>{e(l["company"])}</b>']
        meta = " · ".join(x for x in [where(run, l), l.get("salary") or "", l.get("category") or "", via_label(l)] if x)
        items.append("\u2022 " + " at ".join(bits) + f"\n  {e(meta)}")
    msgs, cur = [], head
    for it in items:
        if len(cur) + len(it) + 2 > 3800:
            msgs.append(cur)
            cur = it
        else:
            cur += "\n\n" + it
    msgs.append(cur)
    return msgs


def telegram_creds(env=None, here=None):
    """Bot token and chat id. Old names win; TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are the fallback.

    Returns (token, chat, missing). missing is a list of human labels when a value
    is absent. The token itself is never included.
    """
    env = os.environ if env is None else env
    here = HERE if here is None else here
    token = (env.get("TELEGRAM_JOBLEADS_BOT_TOKEN") or "").strip() or (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = ""
    try:
        with open(os.path.join(here, ".channel_id")) as f:
            chat = f.read().strip()
    except OSError:
        chat = ""
    if not chat:
        chat = (env.get("TELEGRAM_CHAT_ID") or "").strip()
    missing = []
    if not token:
        missing.append("TELEGRAM_BOT_TOKEN or TELEGRAM_JOBLEADS_BOT_TOKEN")
    if not chat:
        missing.append("TELEGRAM_CHAT_ID or .channel_id")
    return token, chat, missing


def creds_message(missing):
    return "Telegram leads not sent: " + " and ".join(missing) + " unset"


def send(text, tok, chat, opener=None):
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    opener = opener or urllib.request.urlopen
    err = None
    for _ in range(3):
        try:
            r = json.load(opener(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20))
            if r.get("ok"):
                return True
        except Exception as ex:
            err = ex
    # Type name only. The exception text contains the request URL, which holds the token.
    print("FAILED:", type(err).__name__ if err else "send")
    return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", choices=list(FILES), required=True)
    ap.add_argument("--top", type=int)
    ap.add_argument("--page", default="")
    ap.add_argument("--header", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    with open(os.path.join(HERE, FILES[a.run])) as f:
        payload = json.load(f)
    msgs = build_messages(payload, a.run, page=a.page, top=a.top, header=a.header)
    if not msgs:
        print("no new leads; nothing sent")
        return 0
    if a.dry_run:
        print("\n----\n".join(msgs))
        return 0
    tok, chat, missing = telegram_creds()
    if missing:
        print(creds_message(missing))
        return 1
    ok = all(send(m, tok, chat) for m in msgs)
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
