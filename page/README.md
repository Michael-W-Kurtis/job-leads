# Page generator

This folder is the reviewable source for the NYC Job Leads Page (canvas), including `update_canvas.py`, the TSX template, the historical Nov 24 generator, and a copy of the daily routine cell.

The live daily routine uses `update_canvas.py` from this folder.

- `update_canvas.py` reads `latest.json` from the repo root, keeps `KEEP_RUNS` (3) snapshots, stores unique lead rows in `JOBS`, and has each run reference `[jobIndex, isNew]`. It also accepts an older canvas that still embeds a full lead in every run and rewrites it. The category chip list includes `Networking`.
- When `stats.sources.Adzuna.status` is `partial` or `failed`, `update_canvas.py` inserts a one-line note between `{/* adzuna-note:start */}` and `{/* adzuna-note:end */}` directly under the opening `<Page>` tag (above all sections). A clean run removes it. See the root README for the status fields.
- `template.canvas.tsx` is the page UI in that format, with empty data.
- `generate_canvas.py` is the original Nov 24 one-off generator; it is not used daily.
- `daily_routine_cell.ts` is a historical snapshot of an earlier routine cell, for review. It is not what the live routines execute. It reads `adzuna_status` from `latest.json` and treats `partial` / `failed` like missing credentials (one notice). Failure alerts go to `TELEGRAM_CHAT_ID` in the environment; do not hardcode a personal Telegram id here.

Do not republish the live Page from this folder unless that is requested.
