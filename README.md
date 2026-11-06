# NYC Job Leads (MVP)

Daily entry-level NYC-metro leads for DevOps, cloud, Linux, sysadmin, IT support, SRE, security, and QA. Software development roles are left out.

Run: `python3 fetch_jobs.py` (stdlib only, ~25 s). Output: `latest.json` (leads + stats).
State: `.seen.json` (gitignored) holds seen job IDs so later runs flag "new".
Postings older than 6 months (182 days) are dropped; 121–182 days old are kept but noted "old post".

Sources (no keys): public Greenhouse, Lever, and Ashby job boards for a hand-picked company
list (edit the lists at the top of the script; failing slugs are skipped). The Hacker News
"Who is hiring" fetcher is still in the script and is not called.

Title match is case-insensitive.

Kept title families:

- Support and IT, including production support engineer and production support specialist.
- Linux, Unix, sysadmin, and systems administration.
- Cloud, DevOps, and platform engineering that is not a software-engineering title.
- SRE, and site reliability in the spaced, hyphenated, and glued forms (`Site Reliability Engineer`, `site-reliability`, `SiteReliability`). The letters `reliability` already covered the site-reliability forms; `\bsre\b` already covered SRE.
- Security. The letters `security` already covered `cybersecurity`, `cyber security`, and `cyber-security`.
- The standalone word cyber (`Cyber Engineer`, `Cyber Analyst`). The old substring `cyber` also matched those, and it matched unrelated words such as cybernetics. Unrelated cyber-prefix words are now left out.
- Networking, databases, integration and implementation, hardware and data center.
- QA and testing: QA, SQA, quality assurance, test engineer, testing engineer, test analyst, manual tester, software tester, software test engineer, application tester, and application testing.
- Performance: performance engineer, performance testing, performance test engineer, load testing, and application or systems performance engineer, analyst, or testing roles.
- Release engineer.

Dropped titles:

- Software developer, software engineer, SWE, frontend, backend, mobile, web, ML, data engineering, and the other coding-title words already in the script.
- SDET, software development engineer in test, software engineer in test, developer in test, and engineer in test.
- A software-engineer title that also says SRE, QA, or performance. `Software Tester` and `Software Test Engineer` stay in. `Software Release Engineer` and `Software QA Engineer` stay out, because the title says software and is not a tester title.
- Frontend, backend, web, mobile, iOS, Android, and game titles that mention performance. Bare `Performance Analyst`, `Performance Engineering`, `Release Engineering`, and bare `Tester` stay out.
- Senior, staff, principal, lead, leader, manager, director, head, architect, VP, chief, and level II, III, or IV, including on SRE, security, QA, test, performance, and release titles. Level I, junior, jr, associate, and new-grad wording stay eligible.
- Internships and non-tech titles (sales, marketing, finance, legal, recruiting, and the other words already in the script).

Other caps, unchanged:

- Experience: keep 0–2 years required (`2+` and `2–4` stay). Drop 3+ including "at least three". Years that are only preferred are ignored.
- Location: NYC metro (New York, NYC, Manhattan, Brooklyn, Queens), or remote that is US / Americas or that does not name another country.
- Pay: drop a posted minimum of $150K or more. Unknown pay stays. No employer skips this cap.
- Age: drop postings older than 182 days.
- Jane Street: every Jane Street posting is dropped, including new-grad, security, SRE, and ads that do not state years. The old new-grad / no-years exception and the Jane Street pay-cap skip are gone.
- Ranking is still entry-level signal, then keyword fit, then recency. SRE, security, cyber, QA, testing, performance, and release engineer take the same keyword-fit bump as DevOps and support.
- Categories: SRE stays `DevOps/Cloud`. Cyber and cybersecurity stay `Security`. Release engineer stays `DevOps/Cloud`. Production support stays `Support/IT`. QA, test, performance, and load-test titles use the new `QA/Testing` label. A security test title stays `Security`.
- Seen IDs, the full open-role list, history snapshots, and the 100-lead page cap are unchanged. `tg_jobs.py` still posts only `new=true` leads unless `--top` is passed.

Page: up to 100 top-ranked leads (all of them if fewer). Merging this repo does not rebuild the public page. The daily bot has to run `fetch_jobs.py` and regenerate the canvas.

History: each run also saves `history/YYYY-MM-DD.json` (gitignored; last 30 kept). The page can embed up to the last 7 runs behind a "Past runs" selector once there are 2 or more runs.

New flag: `.seen.json` records every job ID ever shown. A lead is "new" when its ID was not seen before. Every run still lists all currently open matching jobs, not only new ones.

## Scope blurb for the page

Use this in place of the older "How this works" bullets. Those bullets still describe a Jane Street exception.

- Reads each full job ad. Keeps 0–2 years required (2+ or 2–4 is fine) and drops 3+ (preferred years are ignored).
- Keeps support, IT, Linux, cloud/DevOps, SRE/site reliability, security and cybersecurity (also "cyber security", "cyber-security", and the word cyber), networking, databases, integration, hardware, QA/testing (QA, quality assurance, test and testing engineer, software tester, application tester/testing, manual QA), performance engineer and performance/load testing, release engineer, and production support engineer.
- Drops software-developer and software-engineer roles, including SDET and software engineer in test, and drops software or frontend/backend/web roles that only mention performance.
- Drops senior, staff, principal, lead, manager, director, VP, head, architect, chief, II/III/IV, and interns.
- Drops posted pay starting at $150K or more. Unknown pay stays. Jane Street is excluded entirely.
- NYC (Manhattan, Brooklyn, Queens) or US/unrestricted remote. Shows up to 100 leads. A Past runs picker appears once there are 2 or more runs. "New only" uses seen IDs. The full list is still every open match.
