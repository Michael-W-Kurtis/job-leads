# Page generator

This folder is the reviewable source for the NYC Job Leads Page (canvas), including `update_canvas.py`, the TSX template, the historical Nov 24 generator, and a copy of the daily routine cell.

The live daily routine still runs the **box-local** copies under `/workspace/job-leads-page` and should be left that way until this work is merged and the routine is pointed here.

- `update_canvas.py` reads `latest.json` from the repo root, keeps `KEEP_RUNS` (3) snapshots, stores unique lead rows in `JOBS`, and has each run reference `[jobIndex, isNew]`. It also accepts an older canvas that still embeds a full lead in every run and rewrites it. The category chip list includes `Networking`.
- When `stats.sources.Adzuna.status` is `partial` or `failed`, `update_canvas.py` inserts a one-line note between `{/* adzuna-note:start */}` and `{/* adzuna-note:end */}` directly under the opening `<Page>` tag (above all sections). A clean run removes it. See the root README for the status fields.
- `template.canvas.tsx` is the page UI in that format, with empty data.
- `generate_canvas.py` is the original Nov 24 one-off generator; it is not used daily.
- `daily_routine_cell.ts` is a snapshot of the routine for review. It reads `adzuna_status` from `latest.json` and treats `partial` / `failed` like missing credentials (one notice to Mike). It still points at the box-local paths.

Do not republish the live Page from this folder until the PR is merged and that is requested.
