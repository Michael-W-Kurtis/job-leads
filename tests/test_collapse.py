"""Collapse same-title NYC-page office twins into one lead."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


def lead(**kw):
    row = dict(
        id="az:1",
        title="Cyber Advanced Threat Response & Forensics Consultant",
        company="Deloitte",
        location="Grand Central, Manhattan",
        loc_class="NYC",
        url="https://www.adzuna.com/details/1",
        posted="2026-11-28",
        salary="",
        source="Adzuna",
        score=5,
        notes="asks 1–3 yrs",
        category="Security",
    )
    row.update(kw)
    return row


class CollapseNycPageTwins(unittest.TestCase):
    def test_deloitte_manhattan_and_hudson_collapse_to_one_row(self):
        manhattan = lead(
            id="az:5981821816",
            location="Grand Central, Manhattan",
            url="https://www.adzuna.com/details/5981821816",
        )
        hudson = lead(
            id="az:5981806172",
            location="Tyler Park, Hudson County",
            url="https://www.adzuna.com/details/5981806172",
        )
        # Hudson first, so keeper choice is by office rank, not input order.
        out = fj.collapse_nyc_page_twins([hudson, manhattan])
        self.assertEqual(len(out), 1)
        kept = out[0]
        self.assertEqual(kept["id"], "az:5981821816")
        self.assertEqual(kept["location"], "Grand Central, Manhattan")
        self.assertEqual(
            kept["twin_ids"],
            ["az:5981821816", "az:5981806172"],
        )
        self.assertIn("also Tyler Park, Hudson County", kept["notes"])
        self.assertTrue(kept["notes"].startswith("asks 1–3 yrs"))

    def test_higher_score_wins_over_exact_office(self):
        manhattan = lead(id="az:m", location="Grand Central, Manhattan", score=5)
        hudson = lead(id="az:h", location="Tyler Park, Hudson County", score=6)
        out = fj.collapse_nyc_page_twins([manhattan, hudson])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "az:h")
        self.assertEqual(out[0]["location"], "Tyler Park, Hudson County")
        self.assertIn("also Grand Central, Manhattan", out[0]["notes"])

    def test_bronx_preferred_over_westchester_when_scores_tie(self):
        white_plains = lead(
            id="az:wp",
            company="US Tech Solutions",
            title="Service Desk Specialist  26-28978",
            location="White Plains, Westchester County",
            score=3,
        )
        bronx = lead(
            id="az:bx",
            company="US Tech Solutions",
            title="Service Desk Specialist  26-28978",
            location="Pilgrim, Bronx",
            score=3,
        )
        out = fj.collapse_nyc_page_twins([white_plains, bronx])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "az:bx")
        self.assertEqual(out[0]["location"], "Pilgrim, Bronx")

    def test_regional_twin_is_untouched(self):
        manhattan = lead(id="az:m", location="Grand Central, Manhattan", loc_class="NYC")
        hudson = lead(id="az:h", location="Tyler Park, Hudson County", loc_class="NYC")
        jericho = lead(
            id="az:5981821802",
            location="Jericho, Nassau County",
            loc_class="Regional",
            score=4,
            notes="no years req. found",
        )
        nyc, regional, upstate = fj.split_leads_for_pages([manhattan, hudson, jericho])
        nyc = fj.collapse_nyc_page_twins(nyc)
        self.assertEqual(len(nyc), 1)
        self.assertEqual(nyc[0]["id"], "az:m")
        self.assertEqual([r["id"] for r in regional], ["az:5981821802"])
        self.assertEqual(regional[0]["location"], "Jericho, Nassau County")
        self.assertEqual(upstate, [])
        self.assertNotIn("Jericho", nyc[0]["notes"])
        # Regional rows are not passed to collapse_nyc_page_twins in main().

    def test_distinct_titles_at_same_company_are_untouched(self):
        veeva = [
            lead(
                id="lv:veeva:1",
                company="Veeva",
                title="Associate DevOps Engineer",
                location="Massachusetts - Boston (remote)",
                loc_class="Remote",
                source="Lever",
                score=6,
            ),
            lead(
                id="lv:veeva:2",
                company="Veeva",
                title="Associate QA Engineer",
                location="Massachusetts - Boston (remote)",
                loc_class="Remote",
                source="Lever",
                score=6,
            ),
            lead(
                id="lv:veeva:3",
                company="Veeva",
                title="QA Engineer - Ostro",
                location="Massachusetts - Boston (remote)",
                loc_class="Remote",
                source="Lever",
                score=2,
            ),
        ]
        out = fj.collapse_nyc_page_twins(veeva)
        self.assertEqual(len(out), 3)
        self.assertEqual([r["id"] for r in out], ["lv:veeva:1", "lv:veeva:2", "lv:veeva:3"])
        self.assertTrue(all("twin_ids" not in r for r in out))

    def test_remote_jobs_are_not_merged_with_nyc_or_each_other_when_titles_differ(self):
        fleetio = lead(
            id="gh:fleetio:5308396007",
            title="Associate Customer Support Specialist",
            company="Fleetio",
            location="Remote - USA, CAN",
            loc_class="Remote",
            source="Greenhouse",
            score=7,
            notes="entry-level / new grad, no years req. found",
        )
        nyc_same_title = lead(
            id="az:fleetio-nyc",
            title="Associate Customer Support Specialist",
            company="Fleetio",
            location="New York, NY",
            loc_class="NYC",
            score=7,
        )
        other_remote = lead(
            id="gh:fleetio:other",
            title="Implementation Specialist",
            company="Fleetio",
            location="Remote US",
            loc_class="Remote",
            source="Greenhouse",
            score=6,
        )
        out = fj.collapse_nyc_page_twins([fleetio, nyc_same_title, other_remote])
        self.assertEqual(len(out), 3)
        self.assertEqual(
            [r["id"] for r in out],
            ["gh:fleetio:5308396007", "az:fleetio-nyc", "gh:fleetio:other"],
        )


class ApplySeenFlags(unittest.TestCase):
    def test_any_seen_twin_makes_the_merged_row_seen_and_records_all_ids(self):
        manhattan = lead(id="az:m", location="Grand Central, Manhattan")
        hudson = lead(id="az:h", location="Tyler Park, Hudson County")
        merged = fj.collapse_nyc_page_twins([manhattan, hudson])
        seen = {"az:h": "2026-11-26"}
        fj.apply_seen_flags(merged, seen, "2026-11-28")
        self.assertFalse(merged[0]["new"])
        self.assertEqual(seen["az:h"], "2026-11-26")
        self.assertEqual(seen["az:m"], "2026-11-28")

    def test_unseen_twins_are_new_and_all_ids_are_recorded(self):
        manhattan = lead(id="az:m", location="Grand Central, Manhattan")
        hudson = lead(id="az:h", location="Tyler Park, Hudson County")
        merged = fj.collapse_nyc_page_twins([manhattan, hudson])
        seen = {}
        fj.apply_seen_flags(merged, seen, "2026-11-28")
        self.assertTrue(merged[0]["new"])
        self.assertEqual(seen["az:m"], "2026-11-28")
        self.assertEqual(seen["az:h"], "2026-11-28")

    def test_singleton_still_uses_its_own_id(self):
        row = lead(id="gh:fleetio:1", company="Fleetio", title="Support")
        seen = {"gh:fleetio:1": "2026-11-25"}
        fj.apply_seen_flags([row], seen, "2026-11-28")
        self.assertFalse(row["new"])
        self.assertEqual(seen["gh:fleetio:1"], "2026-11-25")


if __name__ == "__main__":
    unittest.main()
