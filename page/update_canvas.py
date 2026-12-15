#!/usr/bin/env python3
"""Rebuild the NYC Job Leads canvas from latest.json, keeping layout and past runs.

Leads are stored once in JOBS and each run references them by index plus a
per-run isNew flag. This module also accepts an older canvas that still
embeds a full lead row in every run, and rewrites it to the deduped form.

Default paths are relative to this file (page/ in the repo). The daily
routine uses this copy.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parent
CANVAS_ID = "3cde3341-4865-491b-9039-0fea20af69a8"
KEEP_RUNS = 3
SHARED_N = 9
CATS_LIST = [
    "All", "DevOps/Cloud", "Sysadmin/Linux", "Support/IT", "Security",
    "QA/Testing", "Integration/PM", "Hardware", "Networking",
]
CATS_JS = "const CATS = [" + ", ".join(f'"{c}"' for c in CATS_LIST) + "];"

DATA_PREAMBLE = """// [title, company, locClass, where, url, posted, pay, notes, category]
type J = (string | number)[];
// [jobIndex, isNew]
type R = [number, number];
type L = (string | number)[];
// Past runs keep KEEP_RUNS snapshots. Unique lead rows live in JOBS; each run
// stores [index, isNew] so the same posting is not copied into every run.
const JOBS: J[] = """

AS_LEAD = "const asLead = (r: R): L => [...JOBS[r[0]], r[1]];"


def extract_js_array(text: str, start_idx: int) -> tuple[str, int]:
    i = start_idx
    depth = 0
    in_str = False
    esc = False
    quote = ""
    end = None
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == quote:
                in_str = False
            i += 1
            continue
        if c in ("'", '"'):
            in_str = True
            quote = c
            i += 1
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
        i += 1
    if end is None:
        raise SystemExit("unclosed JS array")
    return text[start_idx:end], end


def extract_js_object(text: str, start_idx: int) -> tuple[str, int]:
    i = start_idx
    depth = 0
    in_str = False
    esc = False
    quote = ""
    end = None
    while i < len(text):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == quote:
                in_str = False
            i += 1
            continue
        if c in ("'", '"'):
            in_str = True
            quote = c
            i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
        i += 1
    if end is None:
        raise SystemExit("unclosed JS object")
    return text[start_idx:end], end


def fmt_notes(n: str) -> str:
    n = n.replace("entry-level / new grad", "entry-level")
    n = n.replace("no years req. found", "no yrs listed")
    n = n.replace("top of range ≥$150K", "top ≥$150K")
    return n


def shorten_loc(loc: str, loc_class: str) -> str:
    s = (loc or "").strip()
    s = re.sub(r"\s*\((Hybrid|Remote|remote)\)\s*$", "", s).strip()
    if re.search(r"Massachusetts\s*-\s*Boston", s, re.I):
        return "Remote (Boston-based)"
    if s == "San Francisco HQ; Remote United States; Seattle Office":
        return "SF HQ; Remote United States; Seattle"
    if s == "Seattle, San Francisco, or New York":
        return "Seattle, SF, or New York"
    if s == "New York, New York, United States":
        return "New York, NY"
    if loc_class == "NYC":
        if s == "Seattle, SF, or New York":
            return s
        if re.fullmatch(r"(NYC(-[A-Za-z]+)?|NYC \(SoHo\)|New York(, NY)?( City)?)", s):
            return s
        return "NYC + other cities"
    return s


def js_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def js_value(v) -> str:
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    return js_str(v)


def js_job(row9: list) -> str:
    return "[" + ",".join(js_value(x) for x in row9) + "]"


def js_ref(idx: int, is_new: int) -> str:
    return f"[{int(idx)},{int(is_new)}]"


def lead_from_json(j: dict) -> list:
    posted = j.get("posted") or ""
    mmdd = posted[5:] if re.match(r"\d{4}-\d{2}-\d{2}$", posted) else posted
    return [
        (j.get("title") or "").strip(),
        (j.get("company") or "").strip(),
        j.get("loc_class") or "",
        shorten_loc(j.get("location") or "", j.get("loc_class") or ""),
        j.get("url") or "",
        mmdd,
        j.get("salary") or "",
        fmt_notes(j.get("notes") or ""),
        j.get("category") or "",
        1 if j.get("new") else 0,
    ]


def fmt_run_label(run_at: str) -> str:
    dt = datetime.strptime(run_at, "%Y-%m-%dT%H:%M")
    hour = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return f"{dt.strftime('%b')} {dt.day}, {dt.year}, {hour}:{dt.strftime('%M')} {ampm} ET"


def fmt_num(n: int) -> str:
    return f"{n:,}"


def strip_canvas_header(text: str) -> str:
    if text.startswith("Canvas "):
        i = text.find("import ")
        if i < 0:
            raise SystemExit("canvas header found but no import")
        return text[i:]
    if "import " in text[:500]:
        return text[text.find("import ") :]
    return text


def intern_jobs(run_leads: list[list[list]]) -> tuple[list[list], list[list[tuple[int, int]]]]:
    """Intern 9-field lead snapshots; each run becomes a list of (index, isNew).

    Two rows share an index only when the nine shared fields match exactly,
    so a later change to notes or pay is kept as its own snapshot. isNew is
    stored on the reference, not on the job.
    """
    jobs: list[list] = []
    index: dict[tuple, int] = {}
    refs_per_run: list[list[tuple[int, int]]] = []
    for leads in run_leads:
        refs: list[tuple[int, int]] = []
        for row in leads:
            if len(row) < SHARED_N:
                raise SystemExit(f"lead row too short: {row!r}")
            key = tuple(row[:SHARED_N])
            if key not in index:
                index[key] = len(jobs)
                jobs.append(list(row[:SHARED_N]))
            is_new = int(row[9]) if len(row) > 9 else 0
            refs.append((index[key], is_new))
        refs_per_run.append(refs)
    return jobs, refs_per_run


def resolve_run(jobs: list[list], refs: list[tuple[int, int]]) -> list[list]:
    out = []
    for idx, is_new in refs:
        out.append(list(jobs[idx]) + [int(is_new)])
    return out


def emit_jobs_array(jobs: list[list]) -> str:
    return "[" + ",".join(js_job(j) for j in jobs) + "]"


def emit_runs_array(labels: list[str], refs_per_run: list[list[tuple[int, int]]]) -> str:
    parts = []
    for label, refs in zip(labels, refs_per_run):
        body = ",".join(js_ref(i, n) for i, n in refs)
        parts.append('{ run: "' + label + '", leads: [' + body + "] }")
    return "[" + ",".join(parts) + "]"


def _parse_run_objects(src: str) -> tuple[int, int, list[str], list[str]]:
    runs_eq = src.find("const RUNS:")
    if runs_eq < 0:
        raise SystemExit("const RUNS not found")
    lb = src.find("[", src.find("= ", runs_eq))
    arr_txt, arr_end = extract_js_array(src, lb)
    labels = re.findall(r'run: "([^"]+)"', arr_txt)
    blocks: list[str] = []
    i = 1
    while i < len(arr_txt):
        while i < len(arr_txt) and arr_txt[i] in " \t\r\n,":
            i += 1
        if i >= len(arr_txt) or arr_txt[i] == "]":
            break
        if arr_txt[i] != "{":
            raise SystemExit(f"expected run object, got {arr_txt[i:i+40]!r}")
        block, end = extract_js_object(arr_txt, i)
        blocks.append(block)
        i = end
    if len(blocks) != len(labels):
        raise SystemExit(f"run parse mismatch: {len(blocks)} blocks vs {len(labels)} labels")
    return lb, arr_end, labels, blocks


def parse_canvas_leads(src: str) -> tuple[list[str], list[list[list]]]:
    """Return (labels, list of 10-field lead rows per run) for old or new canvases."""
    _, _, labels, blocks = _parse_run_objects(src)
    jobs = None
    jobs_eq = src.find("const JOBS:")
    if jobs_eq >= 0:
        jb = src.find("[", src.find("= ", jobs_eq))
        jobs_txt, _ = extract_js_array(src, jb)
        jobs = ast.literal_eval(jobs_txt)
    run_leads: list[list[list]] = []
    for block in blocks:
        li = block.find("leads:")
        if li < 0:
            raise SystemExit("run block missing leads")
        lb = block.find("[", li)
        arr_txt, _ = extract_js_array(block, lb)
        rows = ast.literal_eval(arr_txt)
        if jobs is not None and rows and rows[0] and len(rows[0]) == 2:
            run_leads.append(resolve_run(jobs, [(int(a), int(b)) for a, b in rows]))
        else:
            run_leads.append([list(r) for r in rows])
    return labels, run_leads


def source_table(stats: dict, displayed: list[dict]) -> str:
    counts = Counter(j.get("source") or "" for j in displayed)
    order = ["Greenhouse", "Lever", "Ashby", "Adzuna"]
    # Shown on the NY Metro page when that run recorded them. Regional and
    # national runs do not fetch these, so a missing stats entry stays hidden.
    optional = ["USAJOBS", "Jobs NYC", "Himalayas"]
    sources = stats.get("sources") or {}
    rows = []
    names = order + [n for n in optional if n in sources or counts.get(n)]
    for name in names:
        info = sources.get(name) or {}
        boards = info.get("boards_ok", 0)
        postings = info.get("postings", 0)
        leads = counts.get(name, 0)
        if name == "Adzuna" and name not in sources and leads == 0:
            rows.append(f'["Adzuna", "0", "0", "0"]')
            continue
        rows.append(f'["{name}", "{boards}", "{fmt_num(postings)}", "{leads}"]')
    seen = set(names)
    for name, n in counts.items():
        if name and name not in seen:
            info = sources.get(name) or {}
            rows.append(
                f'["{name}", "{info.get("boards_ok", 0)}", "{fmt_num(info.get("postings", 0))}", "{n}"]'
            )
    return "rows={[" + ", ".join(rows) + "]}"


ADZUNA_NOTE_START = "{/* adzuna-note:start */}"
ADZUNA_NOTE_END = "{/* adzuna-note:end */}"
ADZUNA_NOTE_RE = re.compile(
    r"[ \t]*" + re.escape(ADZUNA_NOTE_START) + r".*?" + re.escape(ADZUNA_NOTE_END) + r"[ \t]*\n?",
    re.S,
)


def adzuna_note_text(stats: dict) -> str:
    """One-line Adzuna problem note for the top of the page, or "" when the run was clean.

    Only partial and failed runs produce a note. A run with no Adzuna keys
    (skipped) or an older latest.json with no status shows nothing.
    """
    info = (stats.get("sources") or {}).get("Adzuna") or {}
    status = info.get("status")
    if status not in ("partial", "failed"):
        return ""
    msg = str(info.get("message") or "").strip()
    if not msg:
        err = info.get("error") or "unknown error"
        msg = f"Adzuna {status}: {err}"
    return " ".join(msg.split())[:200]


def apply_adzuna_note(src: str, stats: dict) -> str:
    """Insert, replace, or remove the Adzuna note directly under the opening <Page> tag.

    The note sits above every Section (not in the Sources table). A clean run
    removes any note left by an earlier run, so the page never shows a stale one.
    """
    src = ADZUNA_NOTE_RE.sub("", src)
    text = adzuna_note_text(stats)
    if not text:
        return src
    m = re.search(r"<Page\b[^\n]*>[ \t]*\n", src)
    if not m:
        raise SystemExit("<Page> opening tag not found for Adzuna note")
    # JSON string literal is a valid JS/JSX expression and needs no HTML escaping.
    note = (
        f"      {ADZUNA_NOTE_START}\n"
        f'      <div style={{{{ border: "1px solid currentColor", borderRadius: 8, padding: "10px 14px", fontWeight: 600 }}}}>'
        f"{{{json.dumps('⚠ ' + text, ensure_ascii=False)}}}</div>\n"
        f"      {ADZUNA_NOTE_END}\n"
    )
    return src[: m.end()] + note + src[m.end() :]


def dropped_text(rej: dict) -> str:
    return (
        f"Dropped this run: {rej.get('senior title', 0):,} senior titles, "
        f"{rej.get('coding role', 0):,} coding roles, {rej.get('location', 0):,} wrong location, "
        f"{rej.get('experience', 0):,} asking 3+ years, {rej.get('pay', 0):,} pay at $150K+, "
        f"{rej.get('excluded company', 0):,} excluded company (Jane Street), "
        f"{rej.get('older than 6 months', 0):,} older than 6 months. "
        f"Many ads list no years, so read each ad."
    )


def update_year_map(src: str, leads: list[dict]) -> str:
    needed: dict[str, str] = {}
    m = re.search(r"const YEAR: Record<string, string> = (\{.*?\});", src)
    if m:
        existing = ast.literal_eval(m.group(1))
        needed.update(existing)
    for j in leads[:100]:
        p = j.get("posted") or ""
        if re.match(r"\d{4}-\d{2}-\d{2}$", p) and p[:4] != "2026":
            needed[j["url"]] = p[:4]
    body = "{ " + ", ".join(f"{js_str(k)}: {js_str(v)}" for k, v in needed.items()) + " }"
    new = f"const YEAR: Record<string, string> = {body};"
    if m:
        return src[: m.start()] + new + src[m.end() :]
    return src


def _replace_types_and_data(src: str, jobs_js: str, runs_js: str) -> str:
    """Replace the lead-type + JOBS/RUNS (or legacy RUNS) block with the deduped form."""
    # Cut from the first type comment or `type J`/`type L`/`const JOBS`/`const RUNS`
    # through the end of the RUNS array, then insert the new preamble + data + asLead.
    start_candidates = []
    for token in (
        "// [title, company, locClass, where, url, posted, pay, notes, category, isNew]",
        "// [title, company, locClass, where, url, posted, pay, notes, category]",
        "type J =",
        "type L =",
        "const JOBS:",
        "const RUNS:",
    ):
        i = src.find(token)
        if i >= 0:
            start_candidates.append(i)
    if not start_candidates:
        raise SystemExit("could not find lead data preamble")
    start = min(start_candidates)
    _, arr_end, _, _ = _parse_run_objects(src)
    # Drop a leftover asLead on the old source so we don't double-define it.
    rest = src[arr_end:]
    if rest.startswith(";"):
        rest = rest[1:]
    rest = re.sub(r"\n?const asLead = \(r: R\): L => \[\.\.\.JOBS\[r\[0\]\], r\[1\]\];\n?", "\n", rest, count=1)
    if not rest.startswith("\n"):
        rest = "\n" + rest
    new_block = DATA_PREAMBLE + jobs_js + ";\nconst RUNS: { run: string; leads: R[] }[] = " + runs_js + ";\n" + AS_LEAD
    return src[:start] + new_block + rest


def _ensure_as_lead_usage(src: str) -> str:
    old = "const LEADS = RUNS[Number(runIdx)].leads.slice(0, 100);"
    new = "const LEADS = RUNS[Number(runIdx)].leads.slice(0, 100).map(asLead);"
    if new in src:
        return src
    if old not in src:
        if ".map(asLead)" in src:
            return src
        raise SystemExit("LEADS assignment not found")
    return src.replace(old, new, 1)


def _ensure_cats(src: str) -> str:
    m = re.search(r"const CATS = \[[^\]]*\];", src)
    if not m:
        raise SystemExit("const CATS not found")
    return src[: m.start()] + CATS_JS + src[m.end() :]


def build_updated_source(src: str, displayed: list[dict], run_label: str, run_date: str, stats: dict) -> str:
    """Return updated canvas source: prepend/replace today's run, dedupe, KEEP_RUNS."""
    src = strip_canvas_header(src)
    labels, run_leads = parse_canvas_leads(src)
    new_rows = [lead_from_json(j) for j in displayed]
    if labels and labels[0] == run_label:
        kept_labels = labels[1:KEEP_RUNS]
        kept_leads = run_leads[1:KEEP_RUNS]
    else:
        kept_labels = labels[: KEEP_RUNS - 1]
        kept_leads = run_leads[: KEEP_RUNS - 1]
    all_labels = [run_label] + list(kept_labels)
    all_leads = [new_rows] + list(kept_leads)
    jobs, refs_per_run = intern_jobs(all_leads)
    jobs_js = emit_jobs_array(jobs)
    runs_js = emit_runs_array(all_labels, refs_per_run)
    src2 = _replace_types_and_data(src, jobs_js, runs_js)
    src2 = _ensure_as_lead_usage(src2)
    src2 = _ensure_cats(src2)

    m_old = re.search(r'Date\.parse\("(\d{4}-\d{2}-\d{2})"\)', src2)
    if not m_old:
        raise SystemExit("isOld date not found")
    src2 = src2[: m_old.start(1)] + run_date + src2[m_old.end(1) :]
    src2 = update_year_map(src2, displayed)

    m_tbl = re.search(
        r'rows=\{\[\["Greenhouse", "[^"]+", "[^"]+", "[^"]+"\], \["Lever", "[^"]+", "[^"]+", "[^"]+"\], \["Ashby", "[^"]+", "[^"]+", "[^"]+"\](?:, \["Adzuna", "[^"]+", "[^"]+", "[^"]+"\])?\]\}',
        src2,
    )
    if not m_tbl:
        raise SystemExit("source table not found")
    src2 = src2[: m_tbl.start()] + source_table(stats, displayed) + src2[m_tbl.end() :]

    src2 = apply_adzuna_note(src2, stats)

    m_drop = re.search(r"Dropped this run: [^<]+", src2)
    if not m_drop:
        raise SystemExit("dropped text not found")
    src2 = src2[: m_drop.start()] + dropped_text(stats.get("rejected") or {}) + src2[m_drop.end() :]

    new_labels = re.findall(r'run: "([^"]+)"', src2[src2.find("const RUNS:") : src2.find("const CATS")])
    if not new_labels or new_labels[0] != run_label:
        raise SystemExit(f"first run label wrong: {new_labels[:3]}")
    if len(new_labels) > KEEP_RUNS:
        raise SystemExit(f"too many runs: {new_labels}")
    if f'Date.parse("{run_date}")' not in src2:
        raise SystemExit("isOld date not updated")
    if "Networking" not in (re.search(r"const CATS = (\[[^\]]*\])", src2).group(1) if re.search(r"const CATS = (\[[^\]]*\])", src2) else ""):
        raise SystemExit("CATS missing Networking")
    for token in [
        'Toggle label="New only"',
        "narrow ? <div>{rows.map",
        "Role (tap to apply)",
        "Past runs",
        'columns={["Source", "Boards", "Postings", "Leads"]}',
        "map(asLead)",
        "const JOBS:",
    ]:
        if token not in src2:
            raise SystemExit(f"layout token missing: {token}")

    resolved = resolve_run(jobs, refs_per_run[0])
    if resolved != new_rows:
        raise SystemExit(f"parsed leads mismatch: {len(resolved)} vs {len(new_rows)}")
    if len(resolved) != len(displayed):
        raise SystemExit("displayed count mismatch")
    return src2


def convert_canvas(src: str, keep_runs: int | None = None) -> str:
    """Rewrite a canvas to JOBS + refs without adding a new run. Used for size tests."""
    src = strip_canvas_header(src)
    labels, run_leads = parse_canvas_leads(src)
    if keep_runs is not None:
        labels = labels[:keep_runs]
        run_leads = run_leads[:keep_runs]
    jobs, refs_per_run = intern_jobs(run_leads)
    src2 = _replace_types_and_data(src, emit_jobs_array(jobs), emit_runs_array(labels, refs_per_run))
    src2 = _ensure_as_lead_usage(src2)
    src2 = _ensure_cats(src2)
    return src2


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--output")
    ap.add_argument("--latest", help="run output to read (default latest.json; "
                                     "latest-regional.json / latest-national.json for runs 2 and 3)")
    args = ap.parse_args()
    today = json.loads((Path(args.latest) if args.latest else ROOT / "latest.json").read_text())
    leads = today["leads"]
    if leads and not all(leads[i]["score"] >= leads[i + 1]["score"] for i in range(len(leads) - 1)):
        leads = sorted(leads, key=lambda j: -j.get("score", 0))
    displayed = leads[:100]
    stats = today["stats"]
    run_at = stats["run_at"]
    run_label = fmt_run_label(run_at)
    run_date = run_at.split("T")[0]

    live_candidates = []
    if args.input:
        live_candidates.append(Path(args.input))
    live_candidates.extend([
        PAGE / "live-current.canvas.tsx",
        PAGE / "updated.canvas.tsx",
        PAGE / "current.canvas.tsx",
        PAGE / "template.canvas.tsx",
    ])
    live_path = next((p for p in live_candidates if p.exists()), None)
    if live_path is None:
        raise SystemExit("no current canvas snapshot found")
    src = strip_canvas_header(live_path.read_text())
    src2 = build_updated_source(src, displayed, run_label, run_date, stats)

    PAGE.mkdir(parents=True, exist_ok=True)
    current = PAGE / "current.canvas.tsx"
    current.write_text(src)
    updated = Path(args.output) if args.output else PAGE / "updated.canvas.tsx"
    if updated.exists():
        bak = PAGE / f"updated-before-{run_date}.canvas.tsx"
        if not bak.exists():
            shutil.copyfile(updated, bak)
    updated.write_text(src2)

    labels, run_leads = parse_canvas_leads(src2)
    new_count = sum(r[-1] for r in run_leads[0])
    jane = [r for r in run_leads[0] if "jane street" in str(r[1]).lower()]
    print("ok")
    print(f"run_label={run_label}")
    print(f"leads={len(run_leads[0])}")
    print(f"new={new_count}")
    print(f"runs={labels}")
    print(f"sources={source_table(stats, displayed)}")
    print(f"jane_street={len(jane)}")
    print(f"wrote={updated} bytes={updated.stat().st_size} chars={len(src2)}")


if __name__ == "__main__":
    main()
