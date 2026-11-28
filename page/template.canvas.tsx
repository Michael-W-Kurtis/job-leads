import { Page, Section, Table, Segmented, Select, Toggle, Text, BulletList, Grid, useState, useMemo, useEffect, useGrokTheme } from "grok/canvas";

// [title, company, locClass, where, url, posted, pay, notes, category]
type J = (string | number)[];
// [jobIndex, isNew]
type R = [number, number];
type L = (string | number)[];
// Past runs keep KEEP_RUNS snapshots. Unique lead rows live in JOBS; each run
// stores [index, isNew] so the same posting is not copied into every run.
const JOBS: J[] = [];
const RUNS: { run: string; leads: R[] }[] = [{ run: "Template", leads: [] }];
const asLead = (r: R): L => [...JOBS[r[0]], r[1]];

const CATS = ["All", "DevOps/Cloud", "Sysadmin/Linux", "Support/IT", "Security", "QA/Testing", "Integration/PM", "Hardware", "Networking"];
const wrap = (s: string, ch: string) => <div style={{ maxWidth: ch, minWidth: "8ch", whiteSpace: "normal", overflowWrap: "anywhere" }}>{s}</div>;
const roleLink = (s: string, u: string, ch: string) => <div style={{ maxWidth: ch, minWidth: "12ch", whiteSpace: "normal", overflowWrap: "anywhere" }}><a href={u} target="_blank" rel="noreferrer">{s} ↗</a></div>;
// Full posted dates: rows store MM-DD; year is 2026 except these older evergreen postings.
const YEAR: Record<string, string> = { };
const posted = (l: L) => String(l[5]).length > 5 ? String(l[5]) : `${YEAR[String(l[4])] || "2026"}-${l[5]}`;
const isOld = (l: L) => (Date.parse("2026-11-27") - Date.parse(posted(l))) / 86400000 > 120;
const fit = (l: L) => String(l[7]) + (isOld(l) && !String(l[7]).includes("old post") ? ", old post" : "");
const link = (u: string) => <a href={u} target="_blank" rel="noreferrer">Apply</a>;

export default function App() {
  const [runIdx, setRunIdx] = useState<string>("0");
  const [cat, setCat] = useState<string>("All");
  const [loc, setLoc] = useState<string>("All");
  const [newOnly, setNewOnly] = useState<boolean>(false);
  const theme = useGrokTheme();
  const [vw, setVw] = useState<number>(typeof window !== "undefined" ? window.innerWidth : 1280);
  useEffect(() => { const f = () => setVw(window.innerWidth); window.addEventListener("resize", f); f(); return () => window.removeEventListener("resize", f); }, []);
  const narrow = vw < 700;
  const card = { borderTop: `1px solid ${theme.border.default}`, padding: "10px 0", display: "flex", flexDirection: "column" as const, gap: 2 };
  const sub = { color: theme.text.secondary, fontSize: theme.font.subtext.fontSize, lineHeight: theme.font.subtext.lineHeight };
  const LEADS = RUNS[Number(runIdx)].leads.slice(0, 100).map(asLead);
  const rows = useMemo(() => LEADS.filter((l: L) => (cat === "All" || l[8] === cat) && (loc === "All" || l[2] === loc) && (!newOnly || l[9] === 1)), [cat, loc, newOnly, runIdx]);
  const n = (i: number, v: string) => LEADS.filter((l: L) => l[i] === v).length;
  return (
    <Page title="NYC Job Leads" width="full" summary={`${LEADS.length} entry-friendly, non-coding tech leads (NYC or US-remote, at most 2 years asked, under $150K start) from the ${RUNS[Number(runIdx)].run} run. Every run lists all open matches; “New only” shows ones not seen on an earlier run.`}>
      <Section heading="Leads, best fit first">
        {RUNS.length >= 2 && <Select label="Past runs" value={runIdx} onChange={setRunIdx} options={RUNS.map((r, i) => ({ value: String(i), label: i === 0 ? `${r.run} (latest)` : r.run }))} />}
        <Segmented options={CATS.filter((c: string) => c === "All" || n(8, c) > 0).map((c: string) => ({ value: c, label: c, count: c === "All" ? LEADS.length : n(8, c) }))} value={cat} onChange={setCat} />
        <Segmented options={[{ value: "All", label: "All locations", count: LEADS.length }, { value: "NYC", label: "NYC", count: n(2, "NYC") }, { value: "Remote", label: "Remote", count: n(2, "Remote") }]} value={loc} onChange={setLoc} />
        <Toggle label="New only" value={newOnly} onChange={setNewOnly} />
        {narrow ? <div>{rows.map((l: L) => <div key={String(l[4])} style={card}><a href={String(l[4])} target="_blank" rel="noreferrer" style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{String(l[0])} ↗</a><div style={sub}>{String(l[1])} · {String(l[3])}</div><div style={sub}>Posted {posted(l)}{String(l[6]) ? ` · ${l[6]}` : ""}{l[9] === 1 ? " · New" : ""}</div><div style={sub}>{fit(l)}</div></div>)}</div>
          : <Table columns={["Role (tap to apply)", "Company", "Where", "Posted", "Pay", "Fit notes"]} rows={rows.map((l: L) => [roleLink(String(l[0]), String(l[4]), "40ch"), wrap(String(l[1]), "14ch"), wrap(String(l[3]), "16ch"), posted(l), String(l[6]) || "–", wrap(fit(l), "20ch")])} />}
      </Section>
      <Section heading="How this works">
        <Grid columns={2}>
          <Table columns={["Source", "Boards", "Postings", "Leads"]} rows={[["Greenhouse", "0", "0", "0"], ["Lever", "0", "0", "0"], ["Ashby", "0", "0", "0"], ["Adzuna", "0", "0", "0"]]} />
          <BulletList items={["Reads each full job ad. Keeps 0–2 years required (2+ or 2–4 is fine) and drops 3+ (preferred years are ignored).", "Keeps support, IT, Linux, cloud/DevOps, SRE, systems and infrastructure engineer, data-center engineer, security and cybersecurity, networking, databases, integration, hardware, QA/testing, performance engineer and performance/load testing, release engineer, and production support. Junior solutions architect titles are kept only with an explicit junior marker (associate, junior, jr, new grad, early career, entry-level, apprentice, or level I).", "Drops software-developer and software-engineer roles, including SDET, software engineer in test, and forward deployed software engineer. Drops a bare Forward Deployed Engineer. Drops software or frontend/backend/web roles that only mention performance.", "Drops senior, staff, principal, lead, manager, director, VP, head, architect, chief, II/III/IV, and interns. A plain Solutions Architect stays out even when the ad does not state years.", "Drops posted pay starting at $150K or more. Unknown pay stays. Jane Street is excluded entirely.", "NYC (Manhattan, Brooklyn, Queens) or US/unrestricted remote. Shows up to 100 leads. A Past runs picker appears once there are 2 or more runs. “New only” uses seen IDs. The full list is still every open match."]} />
        </Grid>
        <Text>Dropped this run: 0 senior titles, 0 coding roles, 0 wrong location, 0 asking 3+ years, 0 pay at $150K+, 0 excluded company (Jane Street), 0 older than 6 months. Many ads list no years, so read each ad.</Text>
      </Section>
    </Page>
  );
}
