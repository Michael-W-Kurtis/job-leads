#!/usr/bin/env python3
"""Post the day's new leads from latest.json to the Telegram channel.
Usage: tg_jobs.py [--top N] [--page URL] [--header TEXT]
Default posts only leads with new=true. --top N posts the top N regardless (for tests).
Token: TELEGRAM_JOBLEADS_BOT_TOKEN, or TELEGRAM_BOT_TOKEN when that is unset.
Chat: .channel_id when that file has an id, otherwise TELEGRAM_CHAT_ID."""
import os, sys, json, html, urllib.request, urllib.parse, argparse
import tg_run
here = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--top", type=int); ap.add_argument("--page", default="")
ap.add_argument("--header", default="")
a = ap.parse_args()

def creds():
    """Same fallback as tg_run.telegram_creds. Kept here so this file runs on its own."""
    tok = (os.environ.get("TELEGRAM_JOBLEADS_BOT_TOKEN") or "").strip() or (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = ""
    try:
        chat = open(os.path.join(here, ".channel_id")).read().strip()
    except OSError:
        chat = ""
    if not chat:
        chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    missing = []
    if not tok:
        missing.append("TELEGRAM_BOT_TOKEN or TELEGRAM_JOBLEADS_BOT_TOKEN")
    if not chat:
        missing.append("TELEGRAM_CHAT_ID or .channel_id")
    return tok, chat, missing

d = json.load(open(os.path.join(here, "latest.json")))
leads = sorted(d["leads"], key=lambda l: -l.get("score", 0))
sel = leads[:a.top] if a.top else [l for l in leads if l.get("new")]
e = html.escape
def adzuna_line(stats):
    """One short warning line when Adzuna was partial or failed, else ''. Only partial/failed count."""
    info = ((stats or {}).get("sources") or {}).get("Adzuna") or {}
    st = info.get("status")
    if st not in ("partial", "failed"): return ""
    msg = " ".join(str(info.get("message") or f"Adzuna {st}: {info.get('error') or 'unknown error'}").split())[:160]
    return "\u26a0\ufe0f " + e(msg)
def send(text):
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    for _ in range(3):
        try:
            r = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20))
            if r.get("ok"): return True
        except Exception as ex: err = ex
    print("FAILED:", type(err).__name__ if 'err' in dir() else "send"); return False
if not sel:
    print("no new leads; nothing sent"); sys.exit(0)
tok, chat, missing = creds()
if missing:
    print("Telegram leads not sent: " + " and ".join(missing) + " unset")
    sys.exit(1)
head = a.header or f"<b>{len(sel)} new job lead{'s' if len(sel)!=1 else ''} today</b>"
if a.page: head += f'\nFull list: <a href="{e(a.page)}">NYC Job Leads</a>'
warn = adzuna_line(d.get("stats"))
if warn: head += "\n" + warn
items = []
for l in sel:
    bits = [f'<a href="{e(l["url"])}">{e(l["title"].strip())}</a>', f'<b>{e(l["company"])}</b>']
    loc = "Remote" if l.get("loc_class") == "Remote" else "NYC"
    meta = " · ".join(x for x in [loc, l.get("salary") or "", l.get("category") or "", tg_run.via_label(l)] if x)
    items.append("\u2022 " + " at ".join(bits) + f"\n  {e(meta)}")
msgs, cur = [], head
for it in items:
    if len(cur) + len(it) + 2 > 3800: msgs.append(cur); cur = it
    else: cur += "\n\n" + it
msgs.append(cur)
ok = all(send(m) for m in msgs)
print("ok" if ok else "FAILED")
if not ok:
    sys.exit(1)
