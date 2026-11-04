# NYC Job Leads (MVP)
Daily entry-level DevOps / Cloud / Linux / Sysadmin / IT-support leads in the NYC metro.

Run: `python3 fetch_jobs.py` (stdlib only, ~25 s). Output: `latest.json` (leads + stats).
State: `.seen.json` (gitignored) holds seen job IDs so later runs flag "new".

Sources (no keys): public Greenhouse, Lever and Ashby job boards for a hand-picked company
list (edit the lists at the top of the script; failing slugs are skipped), plus the latest
Hacker News "Who is hiring" thread via the Algolia API.

Filters: relevant title keywords; drops senior/staff/lead/manager/II/III etc., non-tech titles,
and postings whose full ad requires more than 2 years (2+, 2-4 OK; 3+, 3-5, 'at least three' dropped; 'preferred' ignored). Location must mention NYC
metro (pure-remote counted but skipped). Score = entry-level signal + keyword fit + recency.

Jane Street rule: Jane Street roles are kept only if the ad is explicitly for new/recent grads
("new grad", "recent graduate", "graduating with", "entry level", "early career", "2026/2027 grad")
or explicitly requires at most 2 years. For those the $150K pay cap is skipped. All other filters
(no coding/senior titles, no interns, NYC/remote, relevant categories) still apply.
Pay cap: drop roles whose posted minimum is >= $150K (unknown pay kept).
