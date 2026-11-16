# NYC Job Leads (MVP)
Daily entry-level DevOps / Cloud / Linux / Sysadmin / IT-support leads in the NYC metro.

Run: `python3 fetch_jobs.py` (stdlib only, ~25 s). Output: `latest.json` (leads + stats).
State: `.seen.json` (gitignored) holds seen job IDs so later runs flag "new".
Postings older than 6 months (182 days) are dropped; 121–182 days old are kept but noted "old post".

Sources (no keys): public Greenhouse, Lever and Ashby job boards for a hand-picked company
list (edit the lists at the top of the script; failing slugs are skipped), plus the latest
Hacker News "Who is hiring" thread via the Algolia API.

Filters: relevant title keywords; drops senior/staff/lead/manager/II/III etc., non-tech titles,
and postings whose full ad requires more than 2 years (2+, 2-4 OK; 3+, 3-5, 'at least three' dropped; 'preferred' ignored). Location must mention NYC
metro (pure-remote counted but skipped). Score = entry-level signal + keyword fit + recency.

Jane Street rule: Jane Street roles are kept only if the ad is explicitly for new/recent grads
("new grad", "recent graduate", "graduating with", "entry level", "early career", "2026/2027 grad")
or explicitly requires at most 2 years. Jane Street ads that state NO years requirement are also kept (flagged `JS: no yrs stated`); this exception is Jane Street only. Jane Street internships and quant/trader/research/ML/compiler/recruiting roles are dropped. For kept Jane Street roles the $150K pay cap is skipped. All other filters
(no coding/senior titles, no interns, NYC/remote, relevant categories) still apply.
Pay cap: drop roles whose posted minimum is >= $150K (unknown pay kept).

Page: shows up to 100 top-ranked leads (all of them if fewer).
History: each run also saves `history/YYYY-MM-DD.json` (gitignored; last 30 kept). The Page can embed up to
the last 7 runs behind a "Past runs" selector (shown once there are 2+ runs).
New flag: `.seen.json` records every job ID ever shown; a lead is "new" if its ID wasn't seen before.
Every run still lists ALL currently-open matching jobs, not just new ones.

Link hygiene: Cursor and PostHog disable their public Ashby pages, so those leads are rewritten
to cursor.com/careers/<slug> and posthog.com/careers/<slug> (or the careers index if a title
does not uniquely match a listed slug). Before writing `latest.json`, every lead URL is
HEAD/GET-checked; 404/410 links try a known company careers page, otherwise the lead is kept
and noted "link may be dead". 403s, timeouts, and other errors are left unflagged. Job IDs
are unchanged so `.seen.json` tracking still works.

Tests: `python3 -m unittest discover -s tests`.
