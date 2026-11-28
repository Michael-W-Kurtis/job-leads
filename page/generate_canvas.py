#!/usr/bin/env python3
"""Historical one-off (Nov 24, 2026) canvas generator. Not used by the daily update.

Daily page updates use page/update_canvas.py. This file is kept so the original
generation script is reviewable in the repo. Paths still point at the box-local
/workspace/job-leads-page snapshots it was written against.
"""
import json, re, ast
from pathlib import Path
from collections import Counter

def extract_js_array(text, start_idx):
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
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def js_lead(row) -> str:
    title, company, loc_class, where, url, posted, pay, notes, category, is_new = row
    parts = [
        js_str(title), js_str(company), js_str(loc_class), js_str(where),
        js_str(url), js_str(posted), js_str(pay), js_str(notes),
        js_str(category), str(int(is_new)),
    ]
    return "[" + ",".join(parts) + "]"


def lead_from_json(j: dict):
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


# --- verify location/notes formatter against Nov 23 ---
live = Path("/workspace/job-leads-page/live-2026-11-24.canvas.tsx").read_text()
src = live[live.find("import "):] if live.startswith("Canvas ") else live

hist = json.load(open("/workspace/job-leads/history/2026-11-23.json"))
# parse first run from canvas
m = re.search(r'run: "Nov 23, 2026, 9:30 AM ET", leads: \[', src)
arr_txt, _ = extract_js_array(src, m.end() - 1)
page_leads = ast.literal_eval(arr_txt)
page_by_url = {l[4]: l for l in page_leads}
mism = 0
for jl in hist["leads"]:
    got = lead_from_json(jl)
    # compare against page, but use yesterday's new flag from hist (already in got)
    exp = page_by_url[jl["url"]]
    # where / notes / title / company / loc / pay / posted / cat
    for i, name in enumerate(["title","company","locClass","where","url","posted","pay","notes","category","new"]):
        if got[i] != exp[i]:
            print("MISMATCH", name, jl["title"])
            print("  got", repr(got[i]))
            print("  exp", repr(exp[i]))
            mism += 1
print("Nov 23 formatter mismatches:", mism)
if mism:
    raise SystemExit(1)

# --- build today's leads ---
today = json.load(open("/workspace/job-leads/latest.json"))
leads = today["leads"]
assert all(leads[i]["score"] >= leads[i+1]["score"] for i in range(len(leads)-1))
rows = [lead_from_json(j) for j in leads[:100]]
print("today rows", len(rows), "new", sum(r[-1] for r in rows))
# non-2026 years
year_map_needed = {}
for j in leads[:100]:
    p = j.get("posted") or ""
    if re.match(r"\d{4}-\d{2}-\d{2}$", p) and p[:4] != "2026":
        year_map_needed[j["url"]] = p[:4]
print("non-2026 today:", year_map_needed)

src_counts = Counter(j["source"] for j in leads[:100])
print("source lead counts", dict(src_counts))
stats = today["stats"]
print("stats sources", json.dumps(stats["sources"], indent=2))
print("rejected", stats["rejected"])

run_at = stats["run_at"]  # 2026-11-24T09:27
dt = __import__("datetime").datetime.strptime(run_at, "%Y-%m-%dT%H:%M")
hour = dt.hour % 12 or 12
ampm = "AM" if dt.hour < 12 else "PM"
run_label = f"{dt.strftime('%b')} {dt.day}, {dt.year}, {hour}:{dt.strftime('%M')} {ampm} ET"
print("run_label", run_label)

new_run_js = '{ run: "' + run_label + '", leads: [' + ",".join(js_lead(r) for r in rows) + '] }'

# Insert after '= [' of RUNS, and drop the last run (Nov 12)
runs_eq = src.find("const RUNS:")
lb = src.find("[", src.find("= ", runs_eq))
# The RUNS array starts at lb. Prepend new run + comma after '['
# Find last run block '{ run: "Nov 12, 2026, 9:23 AM ET", leads: [...] }'
last_label = 'run: "Nov 12, 2026, 9:23 AM ET"'
li = src.find(last_label)
if li < 0:
    raise SystemExit("could not find Nov 12 run to drop")
# include the '{ ' before 'run:'
block_start = src.rfind("{", 0, li)
# leading comma + optional whitespace
comma = src.rfind(",", lb, block_start)
# array close after last run
_, arr_end_rel = extract_js_array(src, src.find("[", li))
# arr_end_rel is end of leads array; next should be ' }' then ']'
# from comma to just after the closing '}' of the run object should be removed
# find '}' after leads array
k = arr_end_rel
while k < len(src) and src[k] in " \t\r\n":
    k += 1
if src[k] != "}":
    raise SystemExit(f"expected }} after last leads, got {src[k-10:k+10]!r}")
block_end = k + 1
print("dropping last run chars", block_end-comma, "preview", repr(src[comma:comma+80]), "...", repr(src[block_end-20:block_end+20]))

# Build new source
# 1) drop last run (comma through block_end)
# 2) insert new run after opening '['
# Do drop first so indices for opening '[' stay valid
src2 = src[:comma] + src[block_end:]
src2 = src2[:lb+1] + new_run_js + "," + src2[lb+1:]

# isOld date
old_date = 'Date.parse("2026-11-23")'
new_date = 'Date.parse("2026-11-24")'
if old_date not in src2:
    raise SystemExit("isOld date not found")
src2 = src2.replace(old_date, new_date, 1)

# source table
old_tbl = 'rows={[["Greenhouse", "103", "13,978", "32"], ["Lever", "10", "1,485", "5"], ["Ashby", "27", "2,781", "21"]]}'
gh = stats["sources"]["Greenhouse"]
lv = stats["sources"]["Lever"]
ash = stats["sources"]["Ashby"]
def fmt_num(n):
    return f"{n:,}"
# Leads column: actual leads in the list so the numbers add up
new_tbl = (
    'rows={[["Greenhouse", "' + str(gh["boards_ok"]) + '", "' + fmt_num(gh["postings"]) + '", "' + str(src_counts["Greenhouse"]) + '"], '
    '["Lever", "' + str(lv["boards_ok"]) + '", "' + fmt_num(lv["postings"]) + '", "' + str(src_counts["Lever"]) + '"], '
    '["Ashby", "' + str(ash["boards_ok"]) + '", "' + fmt_num(ash["postings"]) + '", "' + str(src_counts["Ashby"]) + '"]]}'
)
if old_tbl not in src2:
    raise SystemExit("source table not found: " + src2[src2.find("Greenhouse")-80:src2.find("Greenhouse")+200])
src2 = src2.replace(old_tbl, new_tbl, 1)

# dropped text
rej = stats["rejected"]
old_drop = "Dropped this run: 1,417 senior titles, 684 coding roles, 555 wrong location, 129 asking 3+ years, 49 pay at $150K+, 216 excluded company (Jane Street), 8 older than 6 months."
new_drop = (
    f"Dropped this run: {rej['senior title']:,} senior titles, "
    f"{rej['coding role']:,} coding roles, {rej['location']:,} wrong location, "
    f"{rej['experience']:,} asking 3+ years, {rej['pay']:,} pay at $150K+, "
    f"{rej['excluded company']:,} excluded company (Jane Street), "
    f"{rej['older than 6 months']:,} older than 6 months."
)
if old_drop not in src2:
    raise SystemExit("dropped text not found")
src2 = src2.replace(old_drop, new_drop, 1)

# sanity: still 8 runs, first is today, no Nov 12, has Nov 13
labels = re.findall(r'run: "([^"]+)"', src2)
print("new labels:", labels)
assert len(labels) == 8, labels
assert labels[0] == run_label
assert "Nov 12, 2026, 9:23 AM ET" not in labels
assert "Nov 13, 2026, 9:30 AM ET" in labels
assert 'Date.parse("2026-11-24")' in src2
assert new_tbl in src2
assert new_drop in src2
# layout still present
for token in [
    'Toggle label="New only"',
    "narrow ? <div>{rows.map",
    "Role (tap to apply)",
    "Jane Street is excluded entirely.",
    "Past runs",
]:
    assert token in src2, token

out = Path("/workspace/job-leads-page/updated.canvas.tsx")
# keep previous updated as backup
prev = Path("/workspace/job-leads-page/updated.canvas.tsx")
if prev.exists():
    Path("/workspace/job-leads-page/updated-2026-11-23.canvas.tsx").write_text(prev.read_text())
# also snapshot current live as current.canvas.tsx (without readCanvas header)
Path("/workspace/job-leads-page/current.canvas.tsx").write_text(src)
out.write_text(src2)
print("wrote", out, "bytes", out.stat().st_size)

# verify today's first run parses and new lead is present
m = re.search(r'run: "' + re.escape(run_label) + r'", leads: \[', src2)
arr_txt, _ = extract_js_array(src2, m.end() - 1)
parsed = ast.literal_eval(arr_txt)
assert len(parsed) == 58, len(parsed)
assert parsed == rows
new_ones = [r for r in parsed if r[9] == 1]
print("parsed new leads:")
for r in new_ones:
    print(" ", r)
assert len(new_ones) == 1
assert new_ones[0][1] == "GitLab"
assert "8950027002" in new_ones[0][4]
print("OK")
