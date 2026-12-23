# NYC Job Leads

Daily entry-level NYC-metro leads for DevOps, cloud, Linux, sysadmin, IT support, SRE, security, and QA. Software development roles are left out.

Run: `python3 fetch_jobs.py` (same as `--run nyc`) (stdlib only, ~25 s plus a few Adzuna calls when keys are set). Output: `latest.json` (leads + stats).

## Three daily runs

Run in this order, about 15 minutes apart. Each run writes its own JSON, its own seen-state, and its own Telegram message.

| Run | Command | Output | Seen-state | Who is in it |
| --- | --- | --- | --- | --- |
| 1 | `fetch_jobs.py --run nyc` | `latest.json` | `.seen.json` | NY Metro (the five boroughs, see Location) or US/worldwide remote, with a minimum of 2 years or less, or no years listed. No degree rule. |
| 2 | `fetch_jobs.py --run regional` | `latest-regional.json` | `.seen-regional.json` | Not remote, within 50 miles of Midtown, not in run 1. Minimum of 1 year or less ("1 year", "0-2", "1-3", "no experience required", "up to 2") or no years listed. A minimum of 2 or more is out. Nearby NJ (Jersey City, Hoboken, Newark), Westchester, Rockland and Long Island land here by distance. |
| 3 | `fetch_jobs.py --run national` | `latest-national.json` | `.seen-national.json` | Any other US on-site/hybrid job not in runs 1 or 2: not NYC Metro, not US remote, and not within 50 miles of Midtown. No years listed, or genuine entry-level wording, whatever years the posting states. A trailing level I or 1 in the title is not entry-level wording on its own. A line that only sends new grads to internship, university or campus pages ("Recent graduate? Explore our internship openings") is not entry-level wording. Must also ask for a bachelor's or master's degree that is required, not just preferred. Technical-degree asks sort first. Capped at 75. |

Post each run with `tg_run.py --run nyc|regional|national --page URL` (`--dry-run` prints without sending). Each lead line names its board (`via Adzuna`, or `via Adzuna, also Greenhouse` when dedupe found it on more than one). `--top N` posts the top N by score, including ones already seen. `tg_jobs.py` is unchanged for the current routine. `page/update_canvas.py --latest latest-regional.json --input <canvas> --output <file>` builds a page from any run's JSON. Pages 2 and 3 still need their own canvases.

**Cross-run exclusion.** Every lead is evaluated once by `evaluate_wide()` and given `min_years`, `entry_level`, `degree` and `miles`. `assign_run()` gives it to the first run whose rules take it. NYC Metro, US remote, and within-50-mile jobs never fall through to a later run, even when years would have excluded them from run 1 or 2. Each run adds its included *and rejected* ids and company + title keys to `.runs/YYYY-MM-DD.json` (atomic write, kept 14 days). Later runs skip anything recorded there by an earlier run, by id or by the same company + title (another office of the same posting), including jobs an earlier run evaluated and dropped. If an earlier run failed and left no record, its rules still apply, and `stats.cross_run.earlier_runs_missing` and the Telegram header say so. Same company + title rows inside runs 2 and 3 collapse to one row with "also ..." offices, like the NYC page.

**50-mile check.** Midtown is fixed at W 42nd St & 6th Ave (40.7540, -73.9840). Distance uses the posting's own latitude/longitude when Adzuna gives one, otherwise `geo/nyc_area_places.tsv`, a US Census 2024 Gazetteer extract of NY, NJ, CT and PA places, towns/townships and counties within 80 miles (rebuild with `geo/build_places.py`). Look-ups use "Place, ST", Adzuna's location area list, or Adzuna's "Place, X County" label. A county-only location uses the county's center point. An unknown place gets no distance, so it can't be in run 2, but it can still be in run 3. The boundary is inclusive (50.0 miles is in).

**Adzuna per run.** nyc: unchanged (50 km local, 2 pages + nationwide remote, 1 page, 24 calls). regional: New York + 80 km (about 50 miles; our own check is exact), 2 pages, `what_exclude` with seniority words (16 calls). national: nationwide, not remote, 2 pages, same `what_exclude` (16 calls). That's 56 calls a day, 392 a week, and about 1,700 in a 31-day month, all under the free tier's 250/day, 1,000/week and 2,500/month. Calls are paced `ADZUNA_PAUSE` seconds apart (default 2.5) to stay under 25 a minute. Full-text page fetches (not API calls) go to every hit this run could show; there is no cap. Adzuna apply links use the stable `https://www.adzuna.com/details/{id}` page rather than signed `/land/ad/…?se=…&v=…` redirects, which expire.

State: `.seen.json` (gitignored) holds seen job IDs so later runs flag "new".
Postings older than 6 months (182 days) are dropped; 121–182 days old are kept but noted "old post".

Sources: public Greenhouse, Lever, and Ashby job boards for a hand-picked company
list (edit the lists at the top of the script; failing slugs are skipped). No keys needed
for those boards. An optional [Adzuna](https://developer.adzuna.com/) source is also
queried when `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` are set in the environment (see
`.env.example`). If either is unset, Adzuna is skipped with a log line and the ATS
sources still run. Adzuna results use the same filters and the same
company+title+location de-duplication as the other sources; seen-job IDs are prefixed
`az:`. After loc_class is assigned, NYC-page leads that share a company, title, and
loc_class (for example the same Deloitte requisition listed in Manhattan and Hudson
County) are collapsed to one row. The keeper is the highest score, then the most
exact NYC office; other offices are noted on the row. If any twin id was already
seen, the merged row is not new, and every twin id is recorded in `.seen.json`.
Regional and upstate listings are not merged with the NYC page; they go to runs 2 and 3 (see Three daily runs). `latest.json` no longer has `regional_leads` / `upstate_leads`. Each run makes at most 28 Adzuna search requests. The 8 keyword queries (including a dedicated networking/NOC query) still run against New York NY within 50 km, up to 2 pages of 50, last 30 days, `category=it-jobs` (typically 16 local calls). A nationwide remote pass then repeats those 8 queries on the same US endpoint with no `where` or `distance`, `what_and=remote`, and 1 page each (8 more calls). Typical total is 24 search calls, capped at 28. Remote-pass hits are kept only when they classify as US-only remote (location, title, and description; worldwide/global and non-US remote are dropped) and are deduped against the local results. Search hits only include a short description snippet and often no real salary (predicted and estimated salaries are ignored). After cheap filters, every surviving Adzuna ad is fetched from the public details page, cached by job ID under `.adzuna-cache/` (gitignored, including the publisher `source_id`), with a short pause between requests. If the full text cannot be fetched, the lead is kept only if title and snippet still pass, noted "description truncated", and scored a point lower. Careerpilot-feed ads (Adzuna source IDs 518836 and 518837) that state no years, are not explicitly entry-level, and have a salary floor of $120K or more are dropped, because that feed often strips the experience requirement.

**Adzuna run status.** Every run records `stats.sources.Adzuna.status` in `latest.json` as one of `ok`, `partial`, `failed`, or `skipped` (credentials unset), with `calls_attempted`, `calls_ok`, `calls_planned` (the most a full run can make, 24 today), `retries`, and, on a problem, `error` / `error_code` (`HTTP 429`, `HTTP 401`, or an exception type) and a one-line `message`.
- `ok`: every call succeeded. `partial`: at least one call succeeded, then a call failed; the jobs gathered so far are kept and the run stops at the first failure (e.g. `Adzuna partial: rate-limited after 12 of 24 calls`). `failed`: the first call failed, no Adzuna jobs (e.g. `Adzuna failed: HTTP 401 on first call`). A failure does not stop the other sources or skip writing the output file. On the NY Metro run the process then exits 2 (see Failure alerts). Regional and national still exit 0.
- One retry, on HTTP 429 only: wait `ADZUNA_RETRY_WAIT` seconds (env, default 5), or the `Retry-After` header when it is 30 s or less (a longer one means no retry). The Adzuna API calls no longer go through the shared `get()` that retried every HTTP error three times.
- Page: for `partial` / `failed`, `page/update_canvas.py` inserts a bordered note at the very top of the Page, above every section (not in the Sources table). A clean run removes it, so a stale note never lingers. `skipped` and older `latest.json` files without a status show nothing.
- Telegram: `tg_jobs.py` adds one `⚠️` line under the header when status is `partial` or `failed`.
- Daily routine (`page/daily_routine_cell.ts`): `partial` / `failed` takes the same path as missing credentials, so Mike gets the one-time notice and the delivery record ends as `skipped-notified`. It no longer treats "Adzuna is in sources" as success.
The Hacker News "Who is hiring" fetcher is still in the script and is not called.

## USAJOBS, Jobs NYC, and Himalayas

These three run only as part of the NY Metro run (`python3 fetch_jobs.py` or `python3 fetch_jobs.py --run nyc`). `--run regional` and `--run national` are unchanged and do not call them. One source timing out, returning a bad key, or being down is logged and skipped. The other sources are still written to `latest.json`. The NY Metro run then exits 2 and sends one Telegram alert (see Failure alerts).

A lead that shows up on more than one board is one row. The apply URL is compared with `utm_*`, `gh_src`, `PostingChannelID`, and other click ids removed, `http` folded into `https`, and a trailing slash removed. If the URL is missing or still differs, company + title + location (lowercase, whitespace collapsed) is the fallback. The kept row is the higher score. Its `sources` list names every board that had it, and the notes say "also listed on …".

**USAJOBS** ([Search API](https://developer.usajobs.gov/api-reference/get-api-search)). Headers are `Host: data.usajobs.gov`, `User-Agent` (your registered email), and `Authorization-Key`. Set `USAJOBS_EMAIL` in the environment. The key is `USAJOBS_API_KEY`, or the first 4KB of a file: `USAJOBS_KEY_PATH` if set, otherwise `~/.ssh/api-keys/USAJOBS.key`. The file is the key itself, not a `KEY=` line. On lobster (user `mwk`) that default path is where the key already lives, so the only value to set there is `USAJOBS_EMAIL`. A check that skipped USAJOBS was run on the agent VM, which does not have that key file. If the email or the key is missing, USAJOBS is skipped, the other sources are still written, and the NY Metro run exits 2 and sends the Telegram alert. The key and the email are never written to the log or to `latest.json`.

Queries are open-to-the-public (`HiringPath=public`), newest first, 50 results, at most 2 pages each. Two passes:

- Around `New York, New York` with a 20-mile radius, so the five boroughs are inside the search. Series `2210` (IT Management) and `0391` (Telecommunications), plus keyword queries for devops, gitops, cybersecurity, site reliability, sysadmin, IT support, technical support, SOC, and NOC.
- The same series, and a shorter keyword list, with `RemoteIndicator=true` and no city (US remote).

The existing NY Metro rules still decide the file. A hit in Jersey City, Newark, Westchester, or Long Island is tagged Regional and is not written to `latest.json`. This command does not add it to the regional run either. Remote federal jobs a US resident can take stay in this run.

**Jobs NYC** ([Socrata dataset kpav-sd4t](https://data.cityofnewyork.us/resource/kpav-sd4t.json)). No key. `SOCRATA_APP_TOKEN`, when set, is sent only as the `X-App-Token` header. Only `posting_type=External` is kept, and rows are deduped on `job_id` (the same posting is often Internal as well). Titles use the same relevance list as the other boards; the civil-service title is used when the business title is not. The apply link is `https://cityjobs.nyc.gov/job/<job_id>`. A street with no city is labeled `New York, NY`. An address the classifier already understands, such as a borough or Kingston, is left as written, so an upstate watershed site is not pulled into this run.

**Himalayas** ([remote jobs search](https://himalayas.app/docs/remote-jobs-api)). No key. This run treats it as the remote half of NY Metro, which already keeps US remote. Each target-role keyword is searched twice, newest first: `country=US` (a US resident can apply, including a role that also lists other countries) and `worldwide=true` (no country restriction). Roles limited to other countries are dropped. Senior-only, intern, and volunteer hits are dropped before the usual title and years rules. The search pages 20 jobs at a time and broad keywords match thousands of loose hits, so each keyword keeps at most 3 pages (60 jobs) per pass. That is the whole Himalayas slice this run will see. `ai_training=hide` is set. Apply links keep Himalayas' `utm_source=api`; dedup ignores that parameter.

## Failure alerts

After `latest.json` is written, the NY Metro run looks at source status. If any source is `failed` or `partial`, or `skipped` because credentials are missing (Adzuna app id/key, USAJOBS key or `USAJOBS_EMAIL`), it sends **one** Telegram message and exits 2. A clean run sends nothing and exits 0. Regional and national do not send this alert and still exit 0. The message names the run, each problem source, its status and error, and how many leads were still written. A source failure includes the exception text, not only the exception type, and a traceback goes to stderr. API keys and the Telegram token are redacted from both.

`TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` come from the environment. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and put the token in `TELEGRAM_BOT_TOKEN`. Message that bot, then open `https://api.telegram.org/bot<token>/getUpdates` and copy `message.chat.id` into `TELEGRAM_CHAT_ID`. The token is never printed; exception text is redacted because the token sits in the request URL. If either variable is unset, one warning is logged and the run still finishes (exit 2 when a source is in trouble). A send failure is logged and does not undo `latest.json`.

Check the bot without fetching jobs:

```
python3 fetch_jobs.py --test-alert
```

`page/daily_routine_cell.ts` is a historical snapshot, not the live cron. It still treats a non-zero fetch exit as a failure and still reads `latest.json` when that file has today's run, which is what exit 2 leaves behind.

## Scheduling the NY Metro run

Run it once a day on lobster. The other two runs are not scheduled here. Nothing in this repo installs a timer; user `mwk`, clone under `~/git`, adds one of the following. `fetch_jobs.py` does not load `.env`. Export the variables (including `USAJOBS_EMAIL`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_CHAT_ID`), or let cron and systemd load them as shown. The cron line creates `logs/` (`logs/` is gitignored). A source problem exits 2, so cron can treat that run as failed; the JSON is still in the log and in `latest.json`.

Cron (`crontab -e` as `mwk`). This is the 10:30 line already on lobster, with the poster added. `tg_run.py` runs even when the fetch exits 2 (a source-failure alert). If the fetch failed, cron still exits with that status after the leads are posted; otherwise it exits with the poster's status. `CRON_TZ` applies when cron supports it.

```
CRON_TZ=America/New_York
30 10 * * * cd "$HOME/git/job-leads" && mkdir -p logs && (set -a; [ -f .env ] && . ./.env; set +a; /usr/bin/python3 fetch_jobs.py --run nyc; fetch_status=$?; /usr/bin/python3 tg_run.py --run nyc; post_status=$?; if [ "$fetch_status" -ne 0 ]; then exit "$fetch_status"; fi; exit "$post_status") >> "$HOME/git/job-leads/logs/nyc.log" 2>&1
```

Post today's leads once, without fetching again:

```
cd "$HOME/git/job-leads" && set -a && [ -f .env ] && . ./.env && set +a && python3 tg_run.py --run nyc
```

No new leads prints `no new leads; nothing sent` and exits 0. Missing `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHAT_ID` prints which one is unset and exits 1. The token is not printed.

systemd user timer. `EnvironmentFile=-` skips a missing `.env`. The USAJOBS key file is read from `~/.ssh/api-keys/USAJOBS.key` even when it is not in `.env`.

`~/.config/systemd/user/job-leads-nyc.service`

```
[Unit]
Description=NY Metro job leads

[Service]
Type=oneshot
WorkingDirectory=%h/git/job-leads
EnvironmentFile=-%h/git/job-leads/.env
ExecStart=/bin/sh -c '/usr/bin/python3 fetch_jobs.py --run nyc; fetch_status=$$?; /usr/bin/python3 tg_run.py --run nyc; post_status=$$?; if [ "$$fetch_status" -ne 0 ]; then exit "$$fetch_status"; fi; exit "$$post_status"'
```

`~/.config/systemd/user/job-leads-nyc.timer`

```
[Unit]
Description=Daily NY Metro job leads

[Timer]
OnCalendar=*-*-* 07:15:00 America/New_York
Persistent=true
Unit=job-leads-nyc.service

[Install]
WantedBy=timers.target
```

```
systemctl --user daemon-reload
systemctl --user enable --now job-leads-nyc.timer
```

A user timer does not fire while `mwk` is logged out unless lingering is on (`sudo loginctl enable-linger mwk`). That is optional and is not done by this repo.

Title match is case-insensitive.

Kept title families:

- Support and IT, including production support engineer and production support specialist.
- Linux, Unix, sysadmin, and systems administration. Systems Engineer and System Engineer already matched (`system`/`systems` plus engineer) and still match, including junior forms. Senior, staff, lead, and level III+ or numeric level 3+ forms stay out; levels I, II, 1, and 2 stay eligible. `IT Systems Engineer` is labeled Support/IT because the title says IT.
- Cloud, DevOps, GitOps, and platform engineering that is not a software-engineering title. GitOps (also "Git Ops" / "Git-Ops") stays under DevOps/Cloud.
- SRE, and site reliability in the spaced, hyphenated, and glued forms (`Site Reliability Engineer`, `site-reliability`, `SiteReliability`). The letters `reliability` already covered the site-reliability forms; `\bsre\b` already covered SRE.
- Security. The letters `security` already covered `cybersecurity`, `cyber security`, and `cyber-security`.
- The standalone word cyber (`Cyber Engineer`, `Cyber Analyst`). The old substring `cyber` also matched those, and it matched unrelated words such as cybernetics. Unrelated cyber-prefix words are now left out.
- Infrastructure Engineer already matched the word `infrastructure` (so did "Strategy & Operations, Infrastructure"). `Infra Engineer` is the added abbreviation. A plain Infrastructure Architect stays out.
- Data Center Engineer, Datacenter Engineer, and Data Centre Engineer already matched `data center` / `datacenter` / `data centre`. `Data-Center` and `Data-Centre` are the added hyphenated spellings. These stay under Hardware unless the title also says forward deployed.
- Networking and NOC (network engineer, administrator, technician, analyst, or specialist; NOC technician, engineer, or analyst; network operations and network operations center). These are labeled `Networking`. Semiconductor Network-on-Chip / "Networking / NoC" hardware-design titles stay out. Databases, integration and implementation, hardware and data center stay as they were. The public page's category chips are a hardcoded list in the canvas (`page/template.canvas.tsx` and `page/update_canvas.py` in this repo). `Networking` is included there; the live box-local canvas is updated to match after this change is merged and the daily pipeline is pointed at `page/`. SRE stays `DevOps/Cloud` (not its own chip), which is why SRE roles can be easy to miss in that bucket.
- Solutions Architect stays a seniority exclusion. The exception is an explicit junior marker on that title: Associate, Junior, Jr, New Grad, Early Career, Entry-Level, Apprentice, or level I or II, including Cloud / Infrastructure / Technical Solutions Architect with one of those markers. A new-grad sentence in the ad, or an ad that never states years, does not make a plain Solutions Architect eligible. Associate Cloud Architect, Cloud Architect, Enterprise Architect, and other architect titles stay out. Years, pay, location, and software-title rules still apply.
- QA and testing: QA, SQA, quality assurance, test engineer, testing engineer, test analyst, manual tester, software tester, software test engineer, application tester, and application testing.
- Left out (all runs, including the NYC page): physical security titles (security officer, guard, patrol, supervisor, agent, or screener, unless it says information/cyber/IT security; armed/unarmed guard; loss prevention; alarm; security systems) and teaching titles (faculty, professor, adjunct, instructor, lecturer). These checks look at the title only, so a cybersecurity ad that mentions access control or CCTV in the body stays in.
- Dropped when the title or description requires bilingual/multilingual ability or fluency in a non-English language. Optional wording ("bilingual is a plus", "preferred", "nice to have", "welcomed") stays. Bare English requirements and "programming language" stay.
- Dropped when the description requires a previous, prior, former, current, or active internship, or being a former intern. Optional internship wording and HR benefits lines ("Intern, and Temporary employees") stay.
- Dropped RFP / workshare / consultant-bid listings.
- Performance: performance engineer, performance testing, performance test engineer, load testing, and application or systems performance engineer, analyst, or testing roles.
- Release engineer.
- Forward Deployed Engineer is not its own family. The title is often a software-development job, and phrases like customer deployment or infrastructure in the ad also show up on those software postings, so the ad text is not used as a back door. Forward Deployed Infrastructure Engineer, Forward Deployed Systems Engineer, Forward Deployed Data Center Engineer, Deployment Engineer, and Field Engineer stay in through those existing words. Forward Deployed Software Engineer stays out.

Dropped titles:

- Software developer, software engineer, SWE, frontend, backend, mobile, web, ML, data engineering, and the other coding-title words already in the script.
- SDET, software development engineer in test, software engineer in test, developer in test, and engineer in test.
- A software-engineer title that also says SRE, QA, or performance. `Software Tester` and `Software Test Engineer` stay in. `Software Release Engineer` and `Software QA Engineer` stay out, because the title says software and is not a tester title.
- Frontend, backend, web, mobile, iOS, Android, and game titles that mention performance. Bare `Performance Analyst`, `Performance Engineering`, `Release Engineering`, and bare `Tester` stay out.
- Senior, staff, principal, lead, leader, manager, director, head, architect, VP, chief, and level 3+ (3, 4, 5, III, IV, and higher), including on SRE, security, QA, test, performance, release, systems, infrastructure, and data-center titles. Levels I, II, 1, and 2, plus junior, jr, associate, and new-grad wording, stay eligible. A trailing I or 1 is a grade, not an entry-level declaration that can override a years cap. The one architect exception is the junior solutions-architect case above.
- Internships and non-tech titles (sales, marketing, finance, legal, recruiting, and the other words already in the script).
- Clinical or medical-department titles (for example Cardiology or Oncology project coordinators). Bare project/program coordinator titles unless the title also has a tech qualifier (IT, technical, systems, infrastructure, and similar). Social support / community-support customer-experience titles. AI-training contractor gigs.

Other caps, unchanged:

- Experience: keep a posting when the *minimum* years required is 2 or less (`2+`, `at least 2`, `2–4`, `2–5`, `1–3`, a plain "2 years", "0–2", or "up to 2" stay). Drop when the minimum is above 2, including `3+`, `3–5`, `6–9 years Exp` in the title, "minimum of 3", and "at least three". In `evaluate()` this cap applies to NY Metro, Upstate, and Remote leads. For the three-run split (`evaluate_wide`), a minimum above 2 is dropped in every location class unless the posting has genuine entry-level wording (run 3 keeps those whatever years they state; runs 1 and 2 still apply their own caps). Run 2 allows a minimum of 1 year or less and run 3 needs no years or entry-level wording (see Three daily runs). "Preferred" or "ideally" only hides a years ask in the same list item or clause, so "3+ years industry experience, 5+ preferred" is a 3-year ask, and "ideally with 5+ years building services" is ignored. "N+ years" at the start of a bullet, or followed by in / across / building / supporting / under your belt, counts as a requirement even without the word "experience". "N years of experience in lieu of / instead of a degree" is not a years ask (the degree is the requirement). Tenure and benefits wording ("paid month off after 4 years & every 2 years thereafter") is not an ask. The old Regional skip only remains inside `evaluate()`, whose non-metro results no run uses. Years that are only preferred are ignored, and only when "preferred" applies to that years mention — a later "Preferred Qualifications" heading does not hide a required ask in Minimum Qualifications. Years are read from the title as well as the job text. An ad that states no years is kept and noted "no years req. found". That note is not a 0–2 year finding, and it does not waive a seniority or title rule.
- Location: the classifier tags NYC metro, Regional, Upstate, or Remote. NY Metro (class `NYC`) is the five boroughs (including Long Island City) or a bare `New York` / `New York, NY` / `NYC` label. Nearby NJ (Jersey City, Hoboken, Newark and other Hudson/Bergen/Essex towns), Westchester, Rockland, and Long Island (Nassau and Suffolk) are Regional, not metro, so run 2 picks them up by distance. A bare "Suffolk County" after a non-Long Island place (Adzuna's "Boston, Suffolk County") is not Long Island. Upstate NY (Albany, Buffalo, Rochester, Syracuse, and other non-metro `City, NY` locations, plus explicit “Upstate”) is Upstate, not metro. Other NJ is Regional. A posting that lists NYC and another region is tagged NYC. Remote that is US / Americas, worldwide/global, or that does not name another country, is Remote. The NYC page and Telegram only include metro and Remote. Everything else (any US place) is now tagged `Other` by `evaluate_wide` and may go to run 2 (within 50 miles) or run 3 (national). These location classes still decide run 1 only. Run 2 uses the 50-mile distance check, not the classes. Full descriptions are cross-checked for explicit workplace lines (`Location: City, State`, `based out of …`, `fully onsite position in …`). A board tag of NYC or Remote is overridden when the body names a different onsite place; a multi-city body that includes NYC stays NYC.
- Pay: drop a posted minimum of $150K or more, including a single posted figure (not only a range) and figures written without commas or with cents. Ignore Adzuna/board estimated or predicted pay. Drop unpaid and per-task postings. Keep equity-only / no-base-salary postings and label them `Equity only` in the salary field (the page Pay column and the Telegram lead line both display that field). Salary plus equity is unchanged. Unknown paid salary stays. No employer skips this cap.
- Age: drop postings older than 182 days.
- Jane Street: every Jane Street posting is dropped, including new-grad, security, SRE, and ads that do not state years. The old new-grad / no-years exception and the Jane Street pay-cap skip are gone.
- Security clearance (all runs): a posting that needs a clearance you already hold is dropped (reason `clearance`): active, current, existing or interim Secret, Top Secret, TS/SCI, Public Trust or polygraph; "must possess/hold/have" one; "required to start"; or "(Cleared)", "Top Secret" or "TS/SCI" in the title. This wins over any obtain wording elsewhere in the posting. "Ability/able to obtain", "eligible for/to obtain", "willing to obtain/undergo" and "will sponsor" are a plus: +3 score and the note "clearance sponsored". A preferred / a plus / may be required clearance (including "strongly preferred") is kept with the note "clearance preferred"; any other clearance mention is kept with "clearance mentioned". Public Trust is treated the same as Secret.
- Co-op titles are dropped like internships.
- Degree sentences are not split at the periods in Ph.D., M.S., B.S., e.g. or i.e., so the field after "M.S. or a Ph.D. in ..." is read. "BS or MS" is a bachelor's ask. There is no degree-field filter: any technical degree is fine.
- Adzuna full text starts at a real "Job Description" heading only; a mid-sentence "job description" no longer cuts off the top of the posting, and cached text that was cut that way is fetched again.
- Ranking is still entry-level signal, then keyword fit, then recency. SRE, security, cyber, QA, testing, performance, and release engineer take the same keyword-fit bump as DevOps and support.
- Categories: SRE stays `DevOps/Cloud`. Network engineer, network technician, network administrator, and NOC titles stay `Networking`. Systems Engineer stays `Sysadmin/Linux`. Infrastructure Engineer and Infra Engineer stay `DevOps/Cloud`. Data-center engineer titles stay `Hardware`. Junior solutions architect stays `Integration/PM`. Cyber and cybersecurity stay `Security`. Release engineer stays `DevOps/Cloud`. Production support stays `Support/IT`. QA, test, performance, and load-test titles use `QA/Testing`. A security test title stays `Security`. A forward-deployed title that already matched another family is labeled `Integration/PM`.
- Seen IDs, the full open-role list, history snapshots, and the 100-lead page cap are unchanged. `tg_jobs.py` still posts only `new=true` leads unless `--top` is passed.

Page: up to 100 top-ranked leads (all of them if fewer). Merging this repo does not rebuild the public page. The daily bot has to run `fetch_jobs.py` and regenerate the canvas.

History: each run also saves `history/YYYY-MM-DD.json` (gitignored; last 30 kept). The page can embed up to the last 7 runs behind a "Past runs" selector once there are 2 or more runs.

New flag: `.seen.json` records every job ID ever shown. A lead is "new" when its ID was not seen before. Every run still lists all currently open matching jobs, not only new ones.

Link hygiene: Cursor and PostHog disable their public Ashby pages, so those leads are rewritten
to cursor.com/careers/<slug> and posthog.com/careers/<slug> (or the careers index if a title
does not uniquely match a listed slug). Before writing `latest.json`, every lead URL is
HEAD/GET-checked, following redirects. 404/410 links, and HTTP 200 pages whose body says the
job is closed or expired ("no longer available", "no longer accepting applications", "job is
closed", "position is closed", "has expired"), try a known company careers page, otherwise
the lead is kept and noted "link may be dead". 403s, timeouts, and other errors are left
unflagged. Job IDs are unchanged so `.seen.json` tracking still works.

Tests: `python3 -m unittest discover -s tests`.

## Scope blurb for the page

Use this in place of the older "How this works" bullets. Those bullets still describe a Jane Street exception.

- Reads each full job ad (and, for Adzuna, the details page when the search snippet is too short). Keeps a posting when the minimum years required is 2 or less (2+, 2–4, 2–5, 1–3, a plain 2 years, 1–2, or up to 2). Drops when the minimum is above 2, including 3+, 3–5, and title phrases like "6–9 years Exp" (preferred years are ignored).
- Keeps support, IT, Linux, cloud/DevOps/GitOps, SRE/site reliability (labeled DevOps/Cloud), networking and NOC (labeled Networking), systems engineer, infrastructure engineer (and infra engineer), data center / datacenter / data-center engineer, security and cybersecurity (also "cyber security", "cyber-security", and the word cyber), networking, databases, integration, hardware, QA/testing (QA, quality assurance, test and testing engineer, software tester, application tester/testing, manual QA), performance engineer and performance/load testing, release engineer, and production support engineer. Junior solutions architect titles are kept only with an explicit junior marker (associate, junior, jr, new grad, early career, entry-level, apprentice, or level I).
- Drops software-developer and software-engineer roles, including SDET, software engineer in test, and forward deployed software engineer. Drops a bare Forward Deployed Engineer. Drops software or frontend/backend/web roles that only mention performance.
- Drops senior, staff, principal, lead, manager, director, VP, head, architect, chief, level 3+ (including III/IV), and interns. Levels I, II, 1, and 2 stay eligible. A plain Solutions Architect stays out even when the ad does not state years.
- Drops posted pay starting at $150K or more (ranges and single figures; estimated/predicted pay is ignored). Drops unpaid and per-task postings. Keeps equity-only / no-base-salary postings and labels them Equity only. Salary plus equity is unchanged. Unknown paid salary stays. Jane Street is excluded entirely. Drops clinical-department titles, bare project/program coordinators, and social-support CX titles.
- NY Metro (the five boroughs including Long Island City, a bare New York/NYC label, or a posting that lists NYC among several cities) or US/unrestricted remote. Nearby NJ, Westchester/Rockland, Long Island and upstate NY are not shown here; within 50 miles they go to run 2. Shows up to 100 leads. A Past runs picker appears once there are 2 or more runs. "New only" uses seen IDs. The full list is still every open match.

## Page

The canvas generator and template live in `page/`. Unique leads are stored once (`JOBS`) and each run references them by index plus a per-run new flag. `KEEP_RUNS` is 3. The daily routine uses `page/update_canvas.py` from this repo.
