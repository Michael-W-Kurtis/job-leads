"""Three daily runs: nyc (metro + remote), regional (50 miles), national.

Covers the run rules, experience / entry-level / degree parsing, the 50-mile
check, cross-run exclusion and its day record, Adzuna call volume per run,
and an end-to-end main() pass for all three runs. No network.
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fetch_jobs as fj  # noqa: E402
import geo_util  # noqa: E402
import tg_run  # noqa: E402

TODAY = datetime.now(timezone.utc).date().isoformat()
ENV = {"ADZUNA_APP_ID": "test-id", "ADZUNA_APP_KEY": "test-key"}


def job(title="IT Support Specialist", location="New York, NY", desc="Join the team.", **kw):
    base = dict(id=kw.pop("id", "t-" + title + location), title=title, company=kw.pop("company", "Example"),
                location=location, url="https://example.com/j", posted=TODAY, desc=desc,
                salary="", source=kw.pop("source", "Greenhouse"))
    base.update(kw)
    return base


def wide(**kw):
    r, why = fj.evaluate_wide(job(**kw))
    return r, why


class Experience(unittest.TestCase):
    def test_ranges_use_the_low_end(self):
        self.assertEqual(fj.min_required_years("x", "1-2 years of experience in IT support."), 1)
        self.assertEqual(fj.min_required_years("x", "0-2 years of experience required."), 0)
        self.assertEqual(fj.min_required_years("x", "1 to 3 years of experience with Linux."), 1)

    def test_no_mention_is_none(self):
        self.assertIsNone(fj.min_required_years("Help Desk Analyst", "Support users and laptops."))

    def test_no_experience_required_is_zero(self):
        self.assertEqual(fj.min_required_years("x", "No experience required; we train you."), 0)
        self.assertEqual(fj.min_required_years("x", "Prior experience is not required."), 0)

    def test_up_to_is_zero_and_over_cap_is_returned(self):
        self.assertEqual(fj.min_required_years("x", "Up to 2 years of experience."), 0)
        self.assertEqual(fj.min_required_years("x", "3+ years of experience required."), 3)

    def test_most_demanding_ask_wins_and_preferred_is_ignored(self):
        txt = "0-1 years of experience with Linux.\n2 years of help desk experience required."
        self.assertEqual(fj.min_required_years("x", txt), 2)
        self.assertIsNone(fj.min_required_years("x", "2 years of experience preferred."))


class EntryLevel(unittest.TestCase):
    def test_titles(self):
        for t in ("Junior Systems Administrator", "Entry Level Help Desk",
                  "NOC Technician Tier 1", "New Grad Cloud Engineer", "Jr. Network Technician",
                  "IT Support Specialist Level 1"):
            self.assertTrue(fj.explicit_entry_level(t), t)
        self.assertFalse(fj.explicit_entry_level("Associate Systems Engineer"))
        self.assertFalse(fj.explicit_entry_level("IT Support Specialist"))
        self.assertFalse(fj.explicit_entry_level("IT Support Specialist I"))
        self.assertFalse(fj.explicit_entry_level("Operations Engineer I"))

    def test_description(self):
        self.assertTrue(fj.explicit_entry_level("Help Desk", "This is an entry-level role."))
        self.assertTrue(fj.explicit_entry_level("Help Desk", "Great fit for recent college graduates."))
        self.assertTrue(fj.explicit_entry_level("Help Desk", "No experience necessary."))
        self.assertFalse(fj.explicit_entry_level("Help Desk", "This is not an entry-level role."))


class Degree(unittest.TestCase):
    def test_required_technical_bachelors(self):
        d = fj.degree_req("Requirements:\n- Bachelor's degree in Computer Science or a related field.")
        self.assertEqual((d["level"], d["required"], d["technical"], d["equivalent"]), ("bachelor", True, True, False))

    def test_bs_ms_spellings(self):
        self.assertEqual(fj.degree_req("B.S. in Information Technology required.")["level"], "bachelor")
        self.assertEqual(fj.degree_req("BS/MS in Electrical Engineering.")["level"], "bachelor")
        self.assertEqual(fj.degree_req("Master's degree in Cybersecurity required.")["level"], "master")
        self.assertEqual(fj.degree_req("Four-year degree required.")["level"], "bachelor")

    def test_preferred_is_not_required(self):
        self.assertFalse(fj.degree_req("A bachelor's degree is a plus.")["required"])
        self.assertFalse(fj.degree_req("Bachelor's degree preferred.")["required"])
        txt = "Requirements:\n- 1 year of help desk work\nPreferred Qualifications:\n- Bachelor's degree in CS"
        self.assertFalse(fj.degree_req(txt)["required"])

    def test_equivalent_experience_counts_but_is_flagged(self):
        d = fj.degree_req("Bachelor's degree in IT or equivalent experience.")
        self.assertTrue(d["required"])
        self.assertTrue(d["equivalent"])

    def test_non_technical_and_absent(self):
        self.assertFalse(fj.degree_req("Bachelor's degree in any discipline required.")["technical"])
        self.assertIsNone(fj.degree_req("You will reset passwords."))
        self.assertIsNone(fj.degree_req("Certified Scrum Master a plus."))

    def test_label(self):
        d = fj.degree_req("Bachelor's degree in Computer Science or equivalent experience.")
        self.assertEqual(fj.degree_label(d), "BS/BA req. (technical, or equiv. exp.)")


class FiftyMiles(unittest.TestCase):
    def mi(self, loc, **kw):
        return geo_util.miles_from_midtown(loc, **kw)

    def test_inside(self):
        for loc in ("Melville, NY", "Hauppauge, NY", "Ronkonkoma, NY", "Stamford, CT", "Norwalk, CT",
                    "Princeton, NJ", "New Brunswick, NJ", "Morristown, NJ", "Carmel, NY", "Brewster, NY",
                    "Hicksville, NY", "Freehold, NJ", "Rockville Center, NY"):
            self.assertTrue(geo_util.within_radius(self.mi(loc)), loc)

    def test_outside(self):
        for loc in ("Riverhead, NY", "Patchogue, NY", "Bridgeport, CT", "Danbury, CT", "New Haven, CT",
                    "Trenton, NJ", "Toms River, NJ", "Philadelphia, PA", "Poughkeepsie, NY", "Newburgh, NY"):
            m = self.mi(loc)
            self.assertIsNotNone(m, loc)
            self.assertFalse(geo_util.within_radius(m), loc)

    def test_posting_coordinates_win(self):
        self.assertAlmostEqual(self.mi("Somewhere", lat=40.7540, lon=-73.9840), 0.0)
        self.assertGreater(self.mi("Melville, NY", lat=39.95, lon=-75.16), 50)

    def test_adzuna_area_and_county_label(self):
        self.assertTrue(geo_util.within_radius(self.mi("Avenel, Middlesex County",
                                                       area=["US", "New Jersey", "Middlesex County", "Avenel"])))
        self.assertTrue(geo_util.within_radius(self.mi("Melville, Suffolk County")))
        self.assertGreater(self.mi("Suffolk County, NY"), 50)  # county centroid is about 69 mi

    def test_unknown_and_multi_location(self):
        self.assertIsNone(self.mi("Springfield"))
        self.assertIsNone(self.mi("Austin, TX"))
        self.assertTrue(geo_util.within_radius(self.mi("Austin, TX; Stamford, CT")))


class UsLocation(unittest.TestCase):
    def test_us_and_not(self):
        for loc in ("Austin, TX", "Chicago", "US-Seattle", "McLean, Virginia", "United States"):
            self.assertTrue(fj.is_us_location(loc), loc)
        for loc in ("London, UK", "Toronto, Canada", "Warsaw", ""):
            self.assertFalse(fj.is_us_location(loc), loc)


class RunRules(unittest.TestCase):
    def test_metro_up_to_two_years_is_nyc(self):
        r, _ = wide(desc="1-2 years of experience required.")
        self.assertEqual(fj.assign_run(r), "nyc")

    def test_over_two_years_is_dropped_everywhere(self):
        for loc in ("New York, NY", "Hauppauge, NY", "Chicago, IL"):
            r, why = wide(location=loc, desc="3+ years of experience. Bachelor's degree in CS required.")
            self.assertIsNone(r, loc)
            self.assertEqual(why, "experience")

    def test_remote_is_nyc_only(self):
        r, _ = wide(location="Remote - US", desc="Bachelor's degree in CS required.")
        self.assertEqual(fj.assign_run(r), "nyc")
        r["min_years"] = 5
        self.assertIsNone(fj.assign_run(r))

    def test_regional_allows_up_to_one_year(self):
        r, _ = wide(location="Hauppauge, NY", desc="Support users.")
        self.assertEqual(fj.assign_run(r), "regional")
        r, _ = wide(location="Hauppauge, NY", desc="No experience required.")
        self.assertEqual(fj.assign_run(r), "regional")
        r, _ = wide(location="Hauppauge, NY", desc="1 year of experience required.")
        self.assertEqual(fj.assign_run(r), "regional")
        r, _ = wide(location="Hauppauge, NY", desc="0-1 years of experience required.")
        self.assertEqual(fj.assign_run(r), "regional")
        r, _ = wide(location="Hauppauge, NY", desc="2 years of experience required.")
        self.assertIsNone(fj.assign_run(r))
        r, _ = wide(location="Hauppauge, NY", desc="1-3 years of experience required.")
        self.assertEqual(fj.assign_run(r), "regional")  # minimum is 1

    def test_regional_includes_ct_and_upstate_inside_50_miles(self):
        for loc in ("Stamford, CT", "Brewster, NY"):
            r, _ = wide(location=loc)
            self.assertIsNotNone(r, loc)
            self.assertEqual(fj.assign_run(r), "regional", loc)

    def test_inside_50_or_nyc_does_not_fall_to_national(self):
        r, _ = wide(title="Junior Systems Administrator", location="Hauppauge, NY",
                    desc="2 years of experience required. Bachelor's degree in IT required.")
        self.assertIsNone(fj.assign_run(r))
        # A trailing "I" is not enough to send an over-cap NYC job to run 3.
        r, why = wide(title="Operations Engineer I", location="New York, NY",
                      desc="3+ years of experience required. Bachelor's degree required.")
        self.assertIsNone(r)
        self.assertEqual(why, "experience")

    def test_national_needs_degree_and_no_years_or_entry(self):
        r, _ = wide(location="Chicago, IL", desc="Bachelor's degree in Computer Science required.")
        self.assertEqual(fj.assign_run(r), "national")
        r, _ = wide(location="Chicago, IL", desc="Help users.")
        self.assertIsNone(fj.assign_run(r))
        r, _ = wide(location="Chicago, IL", desc="Bachelor's degree preferred.")
        self.assertIsNone(fj.assign_run(r))
        r, _ = wide(location="Chicago, IL", desc="1 year of experience required. Bachelor's degree required.")
        self.assertIsNone(fj.assign_run(r))
        r, _ = wide(location="Chicago, IL", desc="Entry-level role. 1 year of experience required. Bachelor's degree required.")
        self.assertEqual(fj.assign_run(r), "national")

    def test_national_entry_level_wins_over_any_stated_years(self):
        r, why = wide(location="Chicago, IL",
                      desc="Entry-level role. 3+ years of experience required. Bachelor's degree required.")
        self.assertIsNotNone(r, why)
        self.assertEqual(fj.assign_run(r), "national")
        # Without entry-level wording a 3+ ask is still dropped everywhere.
        r, why = wide(location="Chicago, IL", desc="3+ years of experience required. Bachelor's degree required.")
        self.assertEqual((r, why), (None, "experience"))
        # Entry-level wording does not let a 3+ ask into runs 1 or 2.
        for loc in ("New York, NY", "Hauppauge, NY"):
            r, why = wide(title="Junior Network Technician", location=loc, desc="3+ years of experience required.")
            self.assertIsNotNone(r, why)
            self.assertIsNone(fj.assign_run(r), loc)

    def test_internship_redirect_is_not_entry_level(self):
        desc = ("The ideal candidate has 2+ years of technical experience. Bachelor's degree required.\n"
                "Recent graduate?: We'd love for you to explore our current internship openings on our careers page.")
        r, _ = wide(title="Solutions Engineer", location="Chicago, IL", desc=desc)
        self.assertFalse(r["entry_level"])
        self.assertIsNone(fj.assign_run(r))
        self.assertNotIn("entry-level / new grad", r["notes"])

    def test_outside_50_miles_and_unknown_distance_are_national_candidates(self):
        r, _ = wide(location="Riverhead, NY", desc="Bachelor's degree in CS required.")
        self.assertEqual(fj.assign_run(r), "national")
        r, _ = wide(location="Riverhead, NY", desc="Support users.")
        self.assertIsNone(fj.assign_run(r))

    def test_non_us_is_dropped(self):
        r, why = wide(location="London, UK", desc="Bachelor's degree required.")
        self.assertIsNone(r)
        self.assertEqual(why, "location")

    def test_evaluate_for_nyc_page_is_unchanged(self):
        r, why = fj.evaluate(job(location="Chicago, IL"))
        self.assertEqual((r, why), (None, "location"))

    def test_physical_security_and_teaching_titles_are_dropped(self):
        for t in ("Security Officer Corporate", "Unarmed Security Guard", "Cyber Security Faculty"):
            r, why = fj.evaluate_wide(job(title=t))
            self.assertEqual((r, why), (None, "irrelevant title"), t)
        r, _ = fj.evaluate_wide(job(title="Information Security Officer"))
        self.assertIsNotNone(r)


def lead(id, run_loc="New York, NY", company="Acme", title="IT Support", **kw):
    r, _ = fj.evaluate_wide(job(id=id, location=run_loc, company=company, title=title, **kw))
    assert r is not None
    return r


class CrossRun(unittest.TestCase):
    def test_rule_exclusion_without_a_record(self):
        pool = [lead("a"), lead("b", "Hauppauge, NY", company="Other")]
        kept, info = fj.select_for_run("regional", pool, {})
        self.assertEqual([l["id"] for l in kept], ["b"])
        self.assertEqual(info["excluded_rule"], 1)
        self.assertEqual(info["earlier_runs_missing"], ["nyc"])

    def test_recorded_id_and_company_title_are_excluded(self):
        pool = [lead("x", "Hauppauge, NY"), lead("y", "Hauppauge, NY", company="Beta", title="NOC Technician"),
                lead("z", "Hauppauge, NY", company="Gamma", title="Help Desk")]
        record = {"nyc": {"ids": ["x"], "keys": [["beta", "noc technician"]]}}
        kept, info = fj.select_for_run("regional", pool, record)
        self.assertEqual([l["id"] for l in kept], ["z"])
        self.assertEqual(info["excluded_recorded"], 2)
        self.assertEqual(info["earlier_runs_missing"], [])

    def test_recorded_rejections_are_excluded_from_later_runs(self):
        r = lead("rej1", "Chicago, IL", company="Oscar", title="Systems Administrator",
                 desc="Bachelor's degree in Computer Science required.")
        record = {"nyc": {"ids": [], "keys": [], "rejected_ids": ["rej1"],
                          "rejected_keys": [["oscar", "systems administrator"]]}}
        kept, info = fj.select_for_run("national", [r], record)
        self.assertEqual(kept, [])
        self.assertEqual(info["excluded_recorded"], 1)

    def test_other_office_of_an_earlier_run_posting_is_excluded(self):
        pool = [lead("nyc1"), lead("stam1", "Stamford, CT")]  # same company + title
        kept, info = fj.select_for_run("regional", pool, {})
        self.assertEqual(kept, [])
        self.assertEqual(info["excluded_twin"], 1)

    def test_national_excludes_both_earlier_runs(self):
        deg = "Bachelor's degree in Computer Science required."
        pool = [lead("n", desc=deg), lead("r", "Hauppauge, NY", company="B", desc=deg),
                lead("c", "Chicago, IL", company="C", desc=deg)]
        kept, info = fj.select_for_run("national", pool, {"nyc": {}, "regional": {}})
        self.assertEqual([l["id"] for l in kept], ["c"])
        self.assertEqual(info["excluded_rule"], 2)

    def test_record_round_trip_and_atomic_file(self):
        tmp = tempfile.mkdtemp()
        rows = [dict(id="a", company="Acme", title="IT Support", twin_ids=["a", "a2"])]
        dropped = [dict(id="r1", company="Oscar", title="Operations Engineer I")]
        fj.save_run_record("2026-12-01", "nyc", rows, "ok", here=tmp, rejected=dropped)
        fj.save_run_record("2026-12-01", "regional", [], "partial", here=tmp)
        rec = fj.load_run_record("2026-12-01", here=tmp)
        self.assertEqual(rec["nyc"]["ids"], ["a", "a2"])
        self.assertEqual(rec["nyc"]["keys"], [["acme", "it support"]])
        self.assertEqual(rec["nyc"]["rejected_ids"], ["r1"])
        self.assertEqual(rec["nyc"]["rejected_keys"], [["oscar", "operations engineer i"]])
        self.assertEqual(rec["regional"]["status"], "partial")
        self.assertEqual(rec["regional"]["rejected_ids"], [])
        self.assertFalse(os.path.exists(fj.run_record_path("2026-12-01", tmp) + ".tmp"))
        self.assertEqual(fj.load_run_record("2026-12-02", here=tmp), {})

    def test_record_keeps_14_days(self):
        tmp = tempfile.mkdtemp()
        for d in range(1, 20):
            fj.save_run_record(f"2026-11-{d:02d}", "nyc", [], "ok", here=tmp)
        self.assertEqual(len(os.listdir(os.path.join(tmp, ".runs"))), 14)


class AdzunaVolume(unittest.TestCase):
    def test_planned_calls_per_run_and_free_tier_limits(self):
        planned = {r: fj.adzuna_planned_calls(r) for r in fj.RUN_ORDER}
        self.assertEqual(planned, {"nyc": 24, "regional": 16, "national": 16})
        day = sum(planned.values())
        self.assertLessEqual(max(planned.values()), 25)  # 25 calls a minute
        self.assertLessEqual(day, 250)
        self.assertLessEqual(day * 7, 1000)
        self.assertLessEqual(day * 31, 2500)
        self.assertGreaterEqual(fj.ADZUNA_PAUSE * (planned["nyc"] - 1), 55)  # about a minute per run

    def _urls(self, run):
        urls = []

        def getter(url):
            urls.append(url)
            return {"count": 1, "results": []}
        with mock.patch.dict(os.environ, ENV):
            out = fj.fetch_adzuna(get_fn=getter, log=lambda *_: None, sleep_fn=lambda: None, run=run)
        return out, urls

    def test_regional_pass_is_80_km_without_remote(self):
        out, urls = self._urls("regional")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["calls_planned"], 16)
        self.assertEqual(len(urls), 8)  # one short page per query
        for u in urls:
            self.assertIn("distance=80", u)
            self.assertIn("where=New+York", u)
            self.assertIn("what_exclude=senior", u)
            self.assertNotIn("what_and=remote", u)

    def test_national_pass_is_nationwide_and_not_remote(self):
        out, urls = self._urls("national")
        for u in urls:
            self.assertNotIn("where=", u)
            self.assertNotIn("distance=", u)
            self.assertNotIn("what_and=remote", u)
            self.assertIn("what_exclude=", u)

    def test_nyc_pass_is_unchanged(self):
        out, urls = self._urls("nyc")
        self.assertEqual(out["calls_planned"], 24)
        self.assertEqual(sum("what_and=remote" in u for u in urls), 8)
        self.assertEqual(sum("distance=50" in u for u in urls), 8)
        self.assertFalse(any("what_exclude" in u for u in urls))

    def test_adzuna_job_keeps_coordinates_and_drops_app_id_from_url(self):
        j = fj.adzuna_job({"id": 5, "title": "NOC Technician", "latitude": 40.86, "longitude": -74.41,
                           "redirect_url": "https://www.adzuna.com/details/5?utm_medium=api&utm_source=abc123",
                           "location": {"display_name": "Parsippany Troy Hills, Morris County",
                                        "area": ["US", "New Jersey", "Morris County", "Parsippany Troy Hills"]}})
        self.assertEqual((j["lat"], j["lon"]), (40.86, -74.41))
        self.assertEqual(j["area"][1], "New Jersey")
        self.assertEqual(j["url"], "https://www.adzuna.com/details/5")
        self.assertNotIn("abc123", j["url"])
        self.assertNotIn("utm_medium=api", j["url"])

    def test_new_jersey_adzuna_label_without_state_is_kept(self):
        j = fj.adzuna_job({"id": 6, "title": "NOC Technician", "created": TODAY + "T00:00:00Z",
                           "location": {"display_name": "Clark, Union County",
                                        "area": ["US", "New Jersey", "Union County", "Clark"]},
                           "description": "Monitor the network."})
        r, why = fj.evaluate_wide(j)
        self.assertIsNotNone(r, why)
        self.assertEqual(fj.assign_run(r), "regional")


DEG = "Bachelor's degree in Computer Science required."


def _empty_extra(**_kw):
    return {"status": "skipped", "jobs": [], "message": "skipped in test"}


ATS_JOBS = [
    job("IT Support Specialist", "New York, NY", "1-2 years of experience required.", id="g1", company="Acme", url="https://example.com/g1"),
    job("Cloud Support Engineer", "Remote - US", "Support customers.", id="g2", company="Beta", url="https://example.com/g2"),
    job("NOC Technician", "Hauppauge, NY", "Monitor alerts.", id="g3", company="Gamma", url="https://example.com/g3"),
    job("Help Desk Analyst", "Hauppauge, NY", "2 years of experience required.", id="g4", company="Delta", url="https://example.com/g4"),
    job("IT Support Specialist", "Stamford, CT", "Help users.", id="g5", company="Acme", url="https://example.com/g5"),  # twin of g1
    job("Systems Administrator", "Chicago, IL", DEG, id="g6", company="Eps", url="https://example.com/g6"),
    job("Systems Administrator", "Denver, CO", DEG, id="g7", company="Eps", url="https://example.com/g7"),  # office twin of g6
    job("Linux Administrator", "Austin, TX", "Keep servers up.", id="g8", company="Zeta", url="https://example.com/g8"),
    job("Network Technician", "Riverhead, NY", DEG, id="g9", company="Eta", url="https://example.com/g9"),
]


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _main(self, run):
        out = os.path.join(self.tmp, "latest.json")
        state = os.path.join(self.tmp, ".seen.json")
        with mock.patch.object(fj, "GREENHOUSE", ["x"]), mock.patch.object(fj, "LEVER", []), \
                mock.patch.object(fj, "ASHBY", []), \
                mock.patch.object(fj, "gh", lambda tok: [dict(j) for j in ATS_JOBS]), \
                mock.patch.object(fj, "fetch_adzuna", lambda run="nyc": {"status": "skipped", "jobs": [], "calls": 0}), \
                mock.patch.object(fj, "fetch_usajobs", _empty_extra), \
                mock.patch.object(fj, "fetch_jobs_nyc", _empty_extra), \
                mock.patch.object(fj, "fetch_himalayas", _empty_extra), \
                mock.patch.object(fj, "OUT", out), mock.patch.object(fj, "STATE", state), \
                mock.patch.object(fj, "HERE", self.tmp), \
                mock.patch.object(fj, "apply_hosted_career_urls", lambda leads: {}), \
                mock.patch.object(fj, "annotate_dead_links", lambda leads, **kw: leads), \
                mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}), \
                mock.patch("builtins.print"):
            fj.main(["--run", run])
        path = fj.run_paths(run, self.tmp)[0] if run != "nyc" else out
        with open(path) as f:
            return json.load(f)

    def ids(self, payload):
        return sorted(l["id"] for l in payload["leads"])

    def test_three_runs_in_order(self):
        nyc = self._main("nyc")
        self.assertEqual(self.ids(nyc), ["g1", "g2"])
        self.assertEqual(nyc["stats"]["run"], "nyc")
        reg = self._main("regional")
        self.assertEqual(self.ids(reg), ["g3"])
        self.assertIn("mi from Midtown", reg["leads"][0]["notes"])
        nat = self._main("national")
        self.assertEqual(len(nat["leads"]), 2)  # Chicago/Denver twins collapse; Riverhead stays
        by_co = {l["company"]: l for l in nat["leads"]}
        self.assertEqual(set(by_co), {"Eps", "Eta"})
        self.assertIn("also", by_co["Eps"]["notes"])
        self.assertIn("BS/BA req.", by_co["Eps"]["notes"])
        rec = fj.load_run_record(datetime.now().strftime("%Y-%m-%d"), here=self.tmp)
        self.assertEqual(set(rec), {"nyc", "regional", "national"})
        self.assertTrue(os.path.exists(os.path.join(self.tmp, ".seen-regional.json")))
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "history", "national")))

    def test_regional_still_excludes_when_nyc_run_failed(self):
        reg = self._main("regional")
        self.assertEqual(self.ids(reg), ["g3"])
        self.assertEqual(reg["stats"]["cross_run"]["earlier_runs_missing"], ["nyc"])

    def test_second_run_same_day_marks_rows_not_new(self):
        self._main("regional")
        again = self._main("regional")
        self.assertEqual([l["new"] for l in again["leads"]], [False])


class Telegram(unittest.TestCase):
    def test_messages_per_run(self):
        payload = {"stats": {"cross_run": {"earlier_runs_missing": ["nyc"]}},
                   "leads": [dict(title="NOC Technician", company="Gamma", url="https://e.x/1", score=5,
                                  new=True, location="Hauppauge, NY", miles=40.7, category="Networking")]}
        msgs = tg_run.build_messages(payload, "regional", page="https://p.example/")
        self.assertEqual(len(msgs), 1)
        self.assertIn("1 new job lead within 50 miles today", msgs[0])
        self.assertIn("Hauppauge, NY (41 mi)", msgs[0])
        self.assertIn("Job Leads within 50 miles", msgs[0])
        self.assertIn("no record from the earlier nyc run", msgs[0])
        self.assertEqual(tg_run.build_messages({"leads": []}, "national"), [])

    def test_nyc_lines_match_tg_jobs_format(self):
        payload = {"leads": [dict(title="Help Desk", company="A", url="u", score=1, new=True,
                                  loc_class="Remote", category="Support/IT")]}
        msg = tg_run.build_messages(payload, "nyc")[0]
        self.assertIn("<b>1 new job lead today</b>", msg)
        self.assertIn("Remote · Support/IT", msg)
        self.assertNotIn("via ", msg)

    def test_source_line_names_the_board_and_the_others(self):
        self.assertEqual(tg_run.via_label({}), "")
        self.assertEqual(tg_run.via_label({"source": "Adzuna"}), "via Adzuna")
        self.assertEqual(
            tg_run.via_label({"source": "Adzuna", "sources": ["Adzuna", "Greenhouse"]}),
            "via Adzuna, also Greenhouse")
        self.assertEqual(
            tg_run.via_label({"sources": ["USAJOBS", "Jobs NYC"]}),
            "via USAJOBS, also Jobs NYC")
        payload = {"leads": [dict(
            title="IT Support", company="Acme", url="https://e.x/1", score=3, new=True,
            loc_class="NYC", category="Support/IT", salary="$60K",
            source="Adzuna", sources=["Adzuna", "Greenhouse"])]}
        msg = tg_run.build_messages(payload, "nyc")[0]
        self.assertIn("NYC · $60K · Support/IT · via Adzuna, also Greenhouse", msg)

    def test_top_posts_every_selected_lead_under_the_length_cap(self):
        leads = [dict(
            title=f"Linux Admin {i}", company="Acme", url=f"https://e.x/{i}", score=i, new=False,
            loc_class="Remote", category="Sysadmin/Linux", source="Himalayas",
            sources=["Himalayas", "Lever"] if i == 1 else ["Himalayas"])
            for i in range(173)]
        msgs = tg_run.build_messages({"leads": leads}, "nyc", top=173)
        self.assertGreater(len(msgs), 1)
        self.assertTrue(all(len(m) <= 3800 for m in msgs))
        blob = "\n".join(msgs)
        self.assertEqual(blob.count("via Himalayas"), 173)
        self.assertIn("via Himalayas, also Lever", blob)
        self.assertIn("<b>173 new job leads today</b>", msgs[0])


if __name__ == "__main__":
    unittest.main()
