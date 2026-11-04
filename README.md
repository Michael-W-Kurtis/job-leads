# NYC Job Leads (MVP)
Daily entry-level DevOps / Cloud / Linux / Sysadmin / IT-support leads in the NYC metro.

Run: `python3 fetch_jobs.py` (stdlib only, ~25 s). Output: `latest.json` (leads + stats).
State: `.seen.json` (gitignored) holds seen job IDs so later runs flag "new".

Sources (no keys): public Greenhouse, Lever and Ashby job boards for a hand-picked company
list (edit the lists at the top of the script; failing slugs are skipped), plus the latest
Hacker News "Who is hiring" thread via the Algolia API.

Filters: relevant title keywords; drops senior/staff/lead/manager/II/III etc., non-tech titles,
and postings asking 3+ years (unless the title says junior/entry). Location must mention NYC
metro (pure-remote counted but skipped). Score = entry-level signal + keyword fit + recency.

Excluded companies (`EXCLUDE_COMPANIES` in fetch_jobs.py): Jane Street — pays new grads well over $150K but posts no salary.
