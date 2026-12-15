"""Canvas intern/dedupe, old-format migration, KEEP_RUNS=3, and Networking CATS."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "page"))
import update_canvas as uc

TEMPLATE = (ROOT / "page" / "template.canvas.tsx").read_text()


def row(i, notes="no yrs listed", pay="", is_new=0, title=None, url=None):
    return [
        title or f"Linux Admin {i}",
        f"Co {i}",
        "NYC",
        "New York, NY",
        url or f"https://example.com/j{i}",
        "11-27",
        pay,
        notes,
        "Sysadmin/Linux",
        is_new,
    ]


def lead_dict(i, is_new=False, notes="no years req. found", salary="", **kw):
    d = dict(
        title=f"Linux Admin {i}",
        company=f"Co {i}",
        loc_class="NYC",
        location="New York, NY",
        url=f"https://example.com/j{i}",
        posted="2026-11-28",
        salary=salary,
        notes=notes,
        category="Sysadmin/Linux",
        new=is_new,
        source="Greenhouse",
        score=5,
    )
    d.update(kw)
    return d


OLD_CANVAS = '''import { Page, Section, Table, Segmented, Select, Toggle, Text, BulletList, Grid } from "grok/canvas";

// [title, company, locClass, where, url, posted, pay, notes, category, isNew]
type L = (string | number)[];
const RUNS: { run: string; leads: L[] }[] = [
{ run: "Nov 27, 2026, 8:21 PM ET", leads: [["Linux Admin 1","Co 1","NYC","New York, NY","https://example.com/j1","11-27","","no yrs listed","Sysadmin/Linux",1],["Linux Admin 2","Co 2","NYC","New York, NY","https://example.com/j2","11-27","","no yrs listed","Sysadmin/Linux",0]] },
{ run: "Nov 26, 2026, 9:36 AM ET", leads: [["Linux Admin 1","Co 1","NYC","New York, NY","https://example.com/j1","11-27","","no yrs listed","Sysadmin/Linux",0],["Linux Admin 3","Co 3","NYC","New York, NY","https://example.com/j3","11-26","","no yrs listed","Sysadmin/Linux",1]] },
{ run: "Nov 25, 2026, 3:03 PM ET", leads: [["Linux Admin 4","Co 4","NYC","New York, NY","https://example.com/j4","11-25","","no yrs listed","Sysadmin/Linux",1]] },
{ run: "Nov 24, 2026, 9:27 AM ET", leads: [["Linux Admin 5","Co 5","NYC","New York, NY","https://example.com/j5","11-24","","no yrs listed","Sysadmin/Linux",1]] }
];
const CATS = ["All", "DevOps/Cloud", "Sysadmin/Linux", "Support/IT", "Security", "QA/Testing", "Integration/PM", "Hardware"];
const YEAR: Record<string, string> = { };
const posted = (l: L) => String(l[5]).length > 5 ? String(l[5]) : `${YEAR[String(l[4])] || "2026"}-${l[5]}`;
const isOld = (l: L) => (Date.parse("2026-11-27") - Date.parse(posted(l))) / 86400000 > 120;
export default function App() {
  const [runIdx, setRunIdx] = useState("0");
  const LEADS = RUNS[Number(runIdx)].leads.slice(0, 100);
  const rows = LEADS;
  const narrow = false;
  return (
    <Page title="NYC Job Leads">
      <Toggle label="New only" />
      {narrow ? <div>{rows.map((l) => l)}</div> : <div>wide</div>}
      <Select label="Past runs" />
      <Table columns={["Role (tap to apply)"]} rows={[]} />
      <Table columns={["Source", "Boards", "Postings", "Leads"]} rows={[["Greenhouse", "0", "0", "0"], ["Lever", "0", "0", "0"], ["Ashby", "0", "0", "0"], ["Adzuna", "0", "0", "0"]]} />
      <Text>Dropped this run: 0 senior titles, 0 coding roles, 0 wrong location, 0 asking 3+ years, 0 pay at $150K+, 0 excluded company (Jane Street), 0 older than 6 months. Many ads list no years, so read each ad.</Text>
    </Page>
  );
}
'''


class InternJobs(unittest.TestCase):
    def test_same_nine_fields_share_an_index_and_is_new_stays_on_the_ref(self):
        r1 = [row(1, is_new=1), row(2, is_new=0)]
        r2 = [row(1, is_new=0), row(2, is_new=1)]
        jobs, refs = uc.intern_jobs([r1, r2])
        self.assertEqual(len(jobs), 2)
        self.assertEqual(refs[0], [(0, 1), (1, 0)])
        self.assertEqual(refs[1], [(0, 0), (1, 1)])
        self.assertEqual(uc.resolve_run(jobs, refs[0]), r1)
        self.assertEqual(uc.resolve_run(jobs, refs[1]), r2)

    def test_changed_notes_or_pay_get_their_own_snapshot(self):
        r1 = [row(1, notes="no yrs listed", pay="")]
        r2 = [row(1, notes="asks 1–3 yrs", pay="$80,000–$90,000")]
        jobs, refs = uc.intern_jobs([r1, r2])
        self.assertEqual(len(jobs), 2)
        self.assertEqual(refs[0][0][0], 0)
        self.assertEqual(refs[1][0][0], 1)
        self.assertNotEqual(jobs[0][7], jobs[1][7])


class MigrateAndRoundTrip(unittest.TestCase):
    def test_old_embedded_rows_convert_and_round_trip(self):
        labels, leads = uc.parse_canvas_leads(OLD_CANVAS)
        self.assertEqual(len(labels), 4)
        self.assertEqual(labels[0], "Nov 27, 2026, 8:21 PM ET")
        self.assertEqual(leads[0][0][-1], 1)
        converted = uc.convert_canvas(OLD_CANVAS)
        self.assertIn("const JOBS:", converted)
        self.assertIn("map(asLead)", converted)
        self.assertIn("Networking", converted)
        self.assertNotIn(
            'const CATS = ["All", "DevOps/Cloud", "Sysadmin/Linux", "Support/IT", "Security", "QA/Testing", "Integration/PM", "Hardware"];',
            converted,
        )
        labels2, leads2 = uc.parse_canvas_leads(converted)
        self.assertEqual(labels, labels2)
        self.assertEqual(leads, leads2)
        # The first job is reused in run 2 with a different isNew.
        self.assertIn("[0,1]", converted)
        self.assertIn("[0,0]", converted)

    def test_new_format_round_trips(self):
        converted = uc.convert_canvas(OLD_CANVAS, keep_runs=3)
        again = uc.convert_canvas(converted)
        _, a = uc.parse_canvas_leads(converted)
        _, b = uc.parse_canvas_leads(again)
        self.assertEqual(a, b)
        self.assertEqual(uc.parse_canvas_leads(converted)[0], uc.parse_canvas_leads(again)[0])


class KeepRunsAndCats(unittest.TestCase):
    def test_keep_runs_is_three(self):
        self.assertEqual(uc.KEEP_RUNS, 3)

    def test_adding_a_run_drops_the_fourth_and_keeps_filters_tokens(self):
        displayed = [lead_dict(10, is_new=True), lead_dict(11, is_new=False)]
        stats = {
            "sources": {
                "Greenhouse": {"boards_ok": 1, "postings": 2},
                "Lever": {"boards_ok": 0, "postings": 0},
                "Ashby": {"boards_ok": 0, "postings": 0},
            },
            "rejected": {"senior title": 0, "coding role": 0, "location": 0, "experience": 0, "pay": 0, "excluded company": 0, "older than 6 months": 0},
        }
        out = uc.build_updated_source(
            OLD_CANVAS, displayed, "Nov 28, 2026, 9:00 AM ET", "2026-11-28", stats,
        )
        labels, leads = uc.parse_canvas_leads(out)
        self.assertEqual(len(labels), 3)
        self.assertEqual(labels[0], "Nov 28, 2026, 9:00 AM ET")
        self.assertEqual(labels[-1], "Nov 26, 2026, 9:36 AM ET")
        self.assertNotIn("Nov 25, 2026, 3:03 PM ET", labels)
        self.assertNotIn("Nov 24, 2026, 9:27 AM ET", labels)
        self.assertEqual(len(leads[0]), 2)
        self.assertEqual(leads[0][0][-1], 1)
        self.assertIn("Networking", out)
        self.assertIn("map(asLead)", out)
        self.assertIn('Toggle label="New only"', out)
        self.assertIn('Date.parse("2026-11-28")', out)

    def test_template_already_has_networking_and_aslead(self):
        self.assertIn('"Networking"', TEMPLATE)
        self.assertIn("map(asLead)", TEMPLATE)
        self.assertIn("const JOBS:", TEMPLATE)
        labels, leads = uc.parse_canvas_leads(TEMPLATE)
        self.assertEqual(labels, ["Template"])
        self.assertEqual(leads, [[]])


class SourceTable(unittest.TestCase):
    def test_new_sources_show_only_when_this_run_recorded_them(self):
        stats = {
            "sources": {
                "Greenhouse": {"boards_ok": 1, "postings": 1},
                "USAJOBS": {"boards_ok": 1, "postings": 4, "status": "ok"},
            },
            "rejected": {},
        }
        text = uc.source_table(stats, [lead_dict(1, source="USAJOBS")])
        self.assertIn('["USAJOBS", "1", "4", "1"]', text)
        self.assertNotIn("Himalayas", text)
        self.assertNotIn("Jobs NYC", text)


class BuildFromTemplate(unittest.TestCase):
    def test_template_accepts_a_first_real_run(self):
        displayed = [lead_dict(1, is_new=True)]
        stats = {
            "sources": {"Greenhouse": {"boards_ok": 1, "postings": 1}},
            "rejected": {},
        }
        out = uc.build_updated_source(
            TEMPLATE, displayed, "Nov 28, 2026, 10:00 AM ET", "2026-11-28", stats,
        )
        labels, leads = uc.parse_canvas_leads(out)
        self.assertEqual(labels[0], "Nov 28, 2026, 10:00 AM ET")
        self.assertLessEqual(len(labels), 3)
        self.assertEqual(leads[0][0][0], "Linux Admin 1")
        self.assertEqual(leads[0][0][-1], 1)


if __name__ == "__main__":
    unittest.main()
