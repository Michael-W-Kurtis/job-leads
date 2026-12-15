// Historical snapshot of an earlier daily routine cell, for review in this repo.
// This copy is not what the live routines execute. PAGE_DIR records the old
// box-local page scripts; live runs use page/ in this repo.
// Alert chat comes from TELEGRAM_CHAT_ID env.

import { shell, read, writeFile } from "bot/box";
import { readCanvas, writeCanvas } from "bot/pages";
import { state } from "bot/routine";

const ROOT = "/workspace/job-leads";
const PAGE_DIR = "/workspace/job-leads-page";
const CANVAS_ID = "3cde3341-4865-491b-9039-0fea20af69a8";
const PUBLIC_PAGE = "https://nyc-job-leads-gipd.pages.grok.bot/";
const FETCH = "/home/box/scripts/job-leads-fetch.sh";
const LIVE_SNAP = PAGE_DIR + "/live-current.canvas.tsx";
const UPDATED = PAGE_DIR + "/updated.canvas.tsx";

function nyToday(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

function redact(s: string): string {
  return (s || "")
    .replace(/bot\d+:[A-Za-z0-9_-]+/g, "bot***")
    .replace(/TELEGRAM[A-Z_]*TOKEN[=:][^\s]+/gi, "TELEGRAM_***")
    .replace(/TELEGRAM_CHAT_ID[=:][^\s]+/gi, "TELEGRAM_CHAT_ID=***")
    .replace(/ADZUNA_[A-Z_]*=[^\s]+/gi, "ADZUNA_***=***");
}

type ShellOut = { status: string; exitCode: number | null; stdout: string; stderr: string };

async function run(command: string, description: string, extra?: { cwd?: string; ms?: number }): Promise<ShellOut> {
  const r = await shell({
    command,
    description,
    working_directory: extra?.cwd,
    block_until_ms: extra?.ms,
  });
  return {
    status: r.status,
    exitCode: "exitCode" in r ? (r.exitCode as number | null) : null,
    stdout: r.stdout || "",
    stderr: r.stderr || "",
  };
}

async function readJson(path: string): Promise<any | null> {
  const r = await run(
    "python3 - <<'PY'\n" +
      "import json,sys,os\n" +
      "p = " + JSON.stringify(path) + "\n" +
      "if not os.path.exists(p):\n" +
      "    raise SystemExit(0)\n" +
      "json.dump(json.load(open(p)), sys.stdout)\n" +
      "PY",
    "read json file",
  );
  const t = r.stdout.trim();
  if (!t) return null;
  try {
    return JSON.parse(t);
  } catch {
    return null;
  }
}

async function writeJson(path: string, obj: Record<string, unknown>): Promise<void> {
  const payload = JSON.stringify(obj);
  const r = await run(
    "python3 - <<'PY'\n" +
      "import json,os\n" +
      "from pathlib import Path\n" +
      "p = Path(" + JSON.stringify(path) + ")\n" +
      "p.parent.mkdir(parents=True, exist_ok=True)\n" +
      "p.write_text(json.dumps(json.loads(" + JSON.stringify(payload) + "), indent=2) + chr(10))\n" +
      "PY",
    "write json file",
  );
  if (r.status !== "exited" || r.exitCode !== 0) {
    throw new Error("failed writing " + path + ": " + redact(r.stderr || r.stdout));
  }
}

function telegramDone(v: unknown): boolean {
  return v === "ok" || v === "no new leads; nothing sent";
}

function isComplete(d: any): boolean {
  if (!d) return false;
  const adzunaSettled = d.adzuna === "ok" || d.notified === true || d.adzuna === "skipped-notified";
  return d.page === "ok" && telegramDone(d.telegram) && adzunaSettled;
}

function forToday(d: any, today: string): boolean {
  if (!d) return false;
  if (d.lastSuccessfulRun === today) return true;
  if (typeof d.runAt === "string" && d.runAt.startsWith(today)) return true;
  return false;
}

async function notifyMike(reason: string): Promise<string> {
  const r = await run(
    "python3 - <<'PY'\n" +
      "import os, json, urllib.parse, urllib.request, sys\n" +
      "tok = os.environ.get('TELEGRAM_BOT_TOKEN')\n" +
      "chat = os.environ.get('TELEGRAM_CHAT_ID')\n" +
      "if not tok:\n" +
      "    print('no TELEGRAM_BOT_TOKEN')\n" +
      "    raise SystemExit(1)\n" +
      "if not chat:\n" +
      "    print('no TELEGRAM_CHAT_ID')\n" +
      "    raise SystemExit(1)\n" +
      "text = " + JSON.stringify(reason) + "\n" +
      "data = urllib.parse.urlencode({'chat_id': chat, 'text': text}).encode()\n" +
      "try:\n" +
      "    resp = json.load(urllib.request.urlopen('https://api.telegram.org/bot' + tok + '/sendMessage', data, timeout=20))\n" +
      "    print('ok' if resp.get('ok') else 'FAILED')\n" +
      "except Exception as e:\n" +
      "    print(type(e).__name__)\n" +
      "    raise SystemExit(1)\n" +
      "PY",
    "notify Mike via Telegram",
  );
  const out = (r.stdout || "").trim();
  if (r.status === "exited" && r.exitCode === 0 && out === "ok") return "ok";
  return "FAILED " + redact(out + " " + (r.stderr || "")).trim();
}

const today = nyToday();
const deliveryPath = ROOT + "/history/.delivery-" + today + ".json";
const prevState = await state.get();
let delivery = await readJson(deliveryPath);
if (!forToday(delivery, today) && forToday(prevState, today)) {
  delivery = prevState;
}

if (isComplete(delivery) && forToday(delivery, today)) {
  await state.set({
    lastSuccessfulRun: today,
    runAt: delivery.runAt ?? null,
    leads: delivery.leads ?? 0,
    newLeads: delivery.newLeads ?? 0,
    telegram: delivery.telegram ?? null,
    page: delivery.page ?? null,
    adzuna: delivery.adzuna === "ok" ? "ok" : (delivery.adzuna ?? null),
  });
} else {
  const failures: string[] = [];
  const rec: Record<string, unknown> = { ...(delivery && forToday(delivery, today) ? delivery : {}), lastSuccessfulRun: today };

  const latestSummary = await (async () => {
    const r = await run(
      "python3 - <<'PY'\n" +
        "import json,os,sys\n" +
        "p = '" + ROOT + "/latest.json'\n" +
        "if not os.path.exists(p):\n" +
        "    raise SystemExit(0)\n" +
        "d = json.load(open(p))\n" +
        "s = d.get('stats') or {}\n" +
        "leads = d.get('leads') or []\n" +
        "json.dump({'run_at': s.get('run_at'), 'leads': len(leads), 'new': sum(1 for x in leads if x.get('new')), 'adzuna': 'Adzuna' in (s.get('sources') or {}), 'adzuna_status': ((s.get('sources') or {}).get('Adzuna') or {}).get('status'), 'adzuna_message': ((s.get('sources') or {}).get('Adzuna') or {}).get('message')}, sys.stdout)\n" +
        "PY",
      "summarize latest.json",
    );
    const t = r.stdout.trim();
    if (!t) return null;
    try {
      return JSON.parse(t) as { run_at?: string; leads?: number; new?: number; adzuna?: boolean; adzuna_status?: string | null; adzuna_message?: string | null };
    } catch {
      return null;
    }
  })();

  let fetchedThisRun = false;
  let adzunaSkipped = false;
  // Set when the fetch ran but Adzuna came back "partial" or "failed" (status in latest.json).
  let adzunaDegraded = "";
  const alreadyFetched = !!(latestSummary && typeof latestSummary.run_at === "string" && latestSummary.run_at.startsWith(today));

  if (!alreadyFetched) {
    const fetch = await run(FETCH, "Fetch NYC job leads from ATS and Adzuna", { cwd: ROOT, ms: 240000 });
    fetchedThisRun = true;
    const out = redact(fetch.stdout + "\n" + fetch.stderr);
    if (out.includes("Adzuna skipped")) adzunaSkipped = true;
    // NY Metro fetch exits 2 after writing latest.json when a source is failed,
    // partial, or skipped for missing credentials. Non-zero is still a failure
    // here; today's file is still read below when run_at is present.
    if (fetch.status !== "exited" || fetch.exitCode !== 0) {
      failures.push("the job fetch failed" + (fetch.exitCode != null ? " (exit " + fetch.exitCode + ")" : " (" + fetch.status + ")"));
    }
  }

  const summaryR = await run(
    "python3 - <<'PY'\n" +
      "import json,os,sys\n" +
      "p = '" + ROOT + "/latest.json'\n" +
      "if not os.path.exists(p):\n" +
      "    print('{}')\n" +
      "    raise SystemExit(0)\n" +
      "d = json.load(open(p))\n" +
      "s = d.get('stats') or {}\n" +
      "leads = d.get('leads') or []\n" +
      "json.dump({'run_at': s.get('run_at'), 'leads': len(leads), 'new': sum(1 for x in leads if x.get('new')), 'adzuna': 'Adzuna' in (s.get('sources') or {}), 'adzuna_status': ((s.get('sources') or {}).get('Adzuna') or {}).get('status'), 'adzuna_message': ((s.get('sources') or {}).get('Adzuna') or {}).get('message')}, sys.stdout)\n" +
      "PY",
    "re-read latest.json summary",
  );
  let summary: { run_at?: string; leads?: number; new?: number; adzuna?: boolean; adzuna_status?: string | null; adzuna_message?: string | null } = {};
  try {
    summary = JSON.parse(summaryR.stdout.trim() || "{}");
  } catch {
    summary = {};
  }

  if (!summary.run_at || !String(summary.run_at).startsWith(today)) {
    if (!failures.some((f) => f.includes("fetch"))) {
      failures.push("the job fetch did not produce today's latest.json");
    }
  } else {
    rec.runAt = summary.run_at;
    rec.leads = summary.leads ?? 0;
    rec.newLeads = summary.new ?? 0;
    if (summary.adzuna_status === "partial" || summary.adzuna_status === "failed") {
      // Same path as missing credentials: not "ok", Mike gets one notice.
      adzunaSkipped = true;
      adzunaDegraded = summary.adzuna_message || "Adzuna " + summary.adzuna_status;
      rec.adzuna = "skipped";
      rec.adzunaStatus = summary.adzuna_status;
    } else if (adzunaSkipped || (fetchedThisRun && summary.adzuna === false) || (!fetchedThisRun && alreadyFetched && summary.adzuna === false)) {
      adzunaSkipped = true;
      rec.adzuna = "skipped";
    } else if (summary.adzuna) {
      rec.adzuna = "ok";
    } else {
      adzunaSkipped = true;
      rec.adzuna = "skipped";
    }
  }

  const canUpdatePage = typeof rec.runAt === "string" && String(rec.runAt).startsWith(today);
  if (canUpdatePage && rec.page !== "ok") {
    try {
      const live = await readCanvas({ canvas_id: CANVAS_ID });
      const source = live.includes("import ") ? live.slice(live.indexOf("import ")) : live;
      if (!source.startsWith("import ")) throw new Error("live canvas missing import");
      await writeFile(LIVE_SNAP, source);
      const gen = await run(
        "python3 " + PAGE_DIR + "/update_canvas.py --input " + JSON.stringify(LIVE_SNAP) + " --output " + JSON.stringify(UPDATED),
        "Generate updated NYC Job Leads canvas",
      );
      if (gen.status !== "exited" || gen.exitCode !== 0) {
        throw new Error(redact((gen.stderr || gen.stdout || "generate failed").slice(0, 500)));
      }
      const file = await read({ path: UPDATED });
      const contents = file.content;
      if (!contents.startsWith("import ")) throw new Error("generated canvas missing import");
      await writeCanvas({ canvas_id: CANVAS_ID, contents, title: "NYC Job Leads" });
      const verify = await readCanvas({ canvas_id: CANVAS_ID });
      const labelParts = String(rec.runAt).split("T");
      const labelDate = labelParts[0];
      if (!verify.includes('Date.parse("' + labelDate + '")')) {
        throw new Error("published canvas missing today's isOld date");
      }
      rec.page = "ok";
    } catch (e) {
      rec.page = "failed";
      failures.push("the Job Leads page could not be updated" + (e instanceof Error ? " (" + e.message + ")" : ""));
    }
  }

  if (canUpdatePage && !telegramDone(rec.telegram)) {
    const tg = await run(
      "python3 tg_jobs.py --page " + JSON.stringify(PUBLIC_PAGE),
      "Post new job leads to Telegram Jobs channel",
      { cwd: ROOT, ms: 120000 },
    );
    const line = redact((tg.stdout || "").trim().split("\n").pop() || "");
    if (tg.status === "exited" && tg.exitCode === 0 && (line === "ok" || line === "no new leads; nothing sent")) {
      rec.telegram = line;
    } else {
      rec.telegram = "FAILED";
      failures.push("the Telegram Jobs channel post failed" + (line ? " (" + line + ")" : ""));
    }
  }

  if (adzunaDegraded) {
    failures.push(redact(adzunaDegraded));
  } else if (adzunaSkipped) {
    failures.push("Adzuna was skipped (keys file missing or Adzuna did not run)");
  }

  if (failures.length) {
    const reason =
      "NYC Job Leads daily failed: " + failures.join("; ") + ".";
    let note = reason;
    if (rec.notified !== true) {
      const sent = await notifyMike(reason);
      rec.notified = sent === "ok";
      if (sent !== "ok") note += " Personal Telegram notice also failed (" + sent + ").";
      else rec.adzuna = rec.adzuna === "skipped" ? "skipped-notified" : rec.adzuna;
    }
    await writeJson(deliveryPath, rec);
    await state.set({
      lastSuccessfulRun: rec.page === "ok" && telegramDone(rec.telegram) ? today : (prevState as any)?.lastSuccessfulRun ?? null,
      runAt: rec.runAt ?? null,
      leads: rec.leads ?? 0,
      newLeads: rec.newLeads ?? 0,
      telegram: rec.telegram ?? null,
      page: rec.page ?? null,
      adzuna: rec.adzuna ?? null,
      notified: rec.notified ?? false,
    });
    console.log("FAILURE: " + note);
    console.log("Notify Mike in this Grok Bot chat with that reason. Personal Telegram @" + "mjkgrokbot already " + (rec.notified === true ? "sent." : "was not sent."));
  } else {
    rec.page = rec.page ?? "ok";
    rec.telegram = rec.telegram ?? "ok";
    rec.adzuna = rec.adzuna ?? "ok";
    rec.lastSuccessfulRun = today;
    await writeJson(deliveryPath, rec);
    await state.set({
      lastSuccessfulRun: today,
      runAt: rec.runAt ?? null,
      leads: rec.leads ?? 0,
      newLeads: rec.newLeads ?? 0,
      telegram: rec.telegram ?? null,
      page: rec.page ?? "ok",
      adzuna: rec.adzuna ?? "ok",
    });
  }
}
