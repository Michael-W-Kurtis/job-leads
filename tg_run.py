#!/usr/bin/env python3
"""Post one run's new leads to the Telegram Jobs channel.

Usage: tg_run.py --run {nyc,regional,national} [--page URL] [--top N] [--header TEXT] [--dry-run]
Reads latest.json (nyc), latest-regional.json, or latest-national.json.
Default posts only leads with new=true. --dry-run prints the messages and sends nothing.
Token: env TELEGRAM_JOBLEADS_BOT_TOKEN. Channel id: .channel_id (gitignored).
tg_jobs.py is left as is for the current single-run routine; tg_run.py --run nyc
builds the same lead lines.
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
        meta = " · ".join(x for x in [where(run, l), l.get("salary") or "", l.get("category") or ""] if x)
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


def send(text, tok, chat):
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    err = None
    for _ in range(3):
        try:
            r = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20))
            if r.get("ok"):
                return True
        except Exception as ex:
            err = ex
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
    tok = os.environ.get("TELEGRAM_JOBLEADS_BOT_TOKEN")
    with open(os.path.join(HERE, ".channel_id")) as f:
        chat = f.read().strip()
    ok = all(send(m, tok, chat) for m in msgs)
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
