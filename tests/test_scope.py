"""Scope classifier and scope-aware experience cap.

NY Metro ("NYC") is the five boroughs (plus Long Island City and a bare
New York/NYC label). Nearby NJ, Westchester, Rockland, Long Island and other
NJ are Regional; run 2 takes them by distance. In evaluate(), Regional skips
the years cap; NYC, Upstate, and Remote use the 2-year minimum rule. No geographic fetching is involved.
"""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


def job(title="Linux Systems Administrator", **kw):
    today = datetime.now(timezone.utc).date().isoformat()
    base = dict(
        id="t1", title=title, company="Example", location="New York, NY",
        url="https://example.com/j", posted=today, desc="Join the team.",
        salary="", source="Greenhouse",
    )
    base.update(kw)
    return base


class ClassifyScope(unittest.TestCase):
    def test_core_metro_regional_and_remote(self):
        self.assertEqual(fj.classify_scope("New York, NY"), "NYC")
        self.assertEqual(fj.classify_scope("Brooklyn, NY"), "NYC")
        self.assertEqual(fj.classify_scope("Hauppauge, NY"), "Regional")
        self.assertEqual(fj.classify_scope("Huntington, NY"), "Regional")
        self.assertEqual(fj.classify_scope("Suffolk County, NY"), "Regional")
        self.assertEqual(fj.classify_scope("Jersey City, NJ"), "Regional")
        self.assertEqual(fj.classify_scope("Newark, New Jersey"), "Regional")
        self.assertEqual(fj.classify_scope("Remote - USA"), "Remote")
        self.assertEqual(fj.classify_scope("Remote, United States"), "Remote")

    def test_upstate_is_not_metro(self):
        for loc in (
            "Albany, NY", "Buffalo, NY", "Rochester, NY", "Syracuse, NY",
            "Ithaca, NY", "Poughkeepsie, NY", "Upstate New York",
        ):
            self.assertEqual(fj.classify_scope(loc), "Upstate", loc)

    def test_long_island_is_regional_not_metro(self):
        for loc in (
            "Long Island, NY", "Hempstead, NY", "Garden City, NY",
            "Mineola, NY", "Hauppauge, NY", "Nassau County, NY",
        ):
            self.assertEqual(fj.classify_scope(loc), "Regional", loc)

    def test_metro_still_matches(self):
        for loc in (
            "Brooklyn, NY", "Manhattan, NY", "New York, NY", "New York City",
            "New York", "Staten Island, NY", "Bronx, NY", "Queens, NY",
            "Long Island City, NY", "Long Island City, Queens",
        ):
            self.assertEqual(fj.classify_scope(loc), "NYC", loc)

    def test_nearby_nj_westchester_rockland_are_regional_not_metro(self):
        for loc in (
            "Jersey City, NJ", "Jersey City, Hudson County", "Hoboken",
            "Newark, NJ, United States; Phoenix, AZ, United States",
            "White Plains, NY", "Yonkers, NY", "Rye Brook, Westchester County",
            "White Plains, Westchester County", "Nyack, NY", "Rockland County",
        ):
            self.assertEqual(fj.classify_scope(loc), "Regional", loc)
            self.assertFalse(fj.on_nyc_page(fj.classify_scope(loc)), loc)

    def test_nyc_listed_among_several_cities_is_metro(self):
        self.assertEqual(fj.classify_scope("New York, NY; Jersey City, NJ"), "NYC")
        self.assertEqual(fj.classify_scope("San Francisco, CA • New York, NY • United States"), "NYC")
        self.assertEqual(fj.classify_scope("White Plains, NY; Brooklyn, NY"), "NYC")

    def test_suffolk_county_massachusetts_is_not_long_island(self):
        self.assertIsNone(fj.classify_scope("Boston, Suffolk County"))
        self.assertEqual(fj.classify_scope("Melville, Suffolk County"), "Regional")
        self.assertEqual(fj.classify_scope("Suffolk County"), "Regional")
        self.assertEqual(fj.classify_scope("Rockville Centre, Nassau County"), "Regional")

    def test_long_island_city_is_metro_not_regional(self):
        self.assertEqual(fj.classify_scope("Long Island City, NY"), "NYC")
        self.assertNotEqual(fj.classify_scope("Long Island City, NY"), "Regional")

    def test_bare_ny_and_new_york_are_metro(self):
        self.assertEqual(fj.classify_scope("New York"), "NYC")
        self.assertEqual(fj.classify_scope("NY"), "NYC")
        self.assertEqual(fj.classify_scope("New York, United States"), "NYC")
        self.assertEqual(fj.classify_scope("Seattle, San Francisco, or New York"), "NYC")

    def test_unrecognized_ny_town_is_upstate_not_metro(self):
        self.assertEqual(fj.classify_scope("Somewhereville, NY"), "Upstate")

    def test_farther_nj_is_regional(self):
        self.assertEqual(fj.classify_scope("Princeton, NJ"), "Regional")
        self.assertEqual(fj.classify_scope("Trenton, New Jersey"), "Regional")

    def test_nyc_wins_when_another_region_also_appears(self):
        self.assertEqual(fj.classify_scope("New York, NY / Hauppauge"), "NYC")
        self.assertEqual(fj.classify_scope("Manhattan or Jersey City, NJ"), "NYC")
        self.assertEqual(fj.classify_scope("Albany, NY or New York, NY"), "NYC")

    def test_suffolk_town_without_ny_context_is_not_suffolk(self):
        self.assertIsNone(fj.classify_scope("Huntington, WV"))

    def test_loc_class_delegates_to_classify_scope(self):
        self.assertEqual(fj.loc_class("Hauppauge, NY"), "Regional")
        self.assertEqual(fj.loc_class("Jersey City, NJ"), "Regional")
        self.assertEqual(fj.loc_class("Albany, NY"), "Upstate")


class ScopeAwareExperience(unittest.TestCase):
    def test_nyc_5_plus_is_dropped(self):
        got, why = fj.evaluate(job(
            location="New York, NY",
            desc="5+ years of experience required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_nearby_nj_5_plus_is_dropped(self):
        got, why = fj.evaluate_wide(job(
            location="Jersey City, NJ",
            desc="5+ years of experience required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_farther_nj_5_plus_is_kept(self):
        got, why = fj.evaluate(job(
            location="Princeton, NJ",
            desc="5+ years of experience required.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Regional")
        self.assertEqual(got["scope"], "Regional")
        self.assertIn("asks 5+ yrs", got["notes"])

    def test_regional_long_island_5_plus_is_kept(self):
        got, why = fj.evaluate(job(
            location="Hauppauge, NY",
            desc="5+ years of experience required.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Regional")
        self.assertEqual(got["scope"], "Regional")
        self.assertIn("asks 5+ yrs", got["notes"])

    def test_upstate_5_plus_is_dropped(self):
        got, why = fj.evaluate(job(
            location="Albany, NY",
            desc="5+ years of experience required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_remote_5_plus_is_dropped(self):
        got, why = fj.evaluate(job(
            location="Remote - USA",
            desc="5+ years of experience required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_nyc_2_years_is_kept(self):
        got, why = fj.evaluate(job(
            location="New York, NY",
            desc="2 years of experience required.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "NYC")
        self.assertIn("asks 2", got["notes"])


class EvaluateLocationTags(unittest.TestCase):
    def test_upstate_job_is_tagged_upstate_not_metro(self):
        got, why = fj.evaluate(job(location="Albany, NY"))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Upstate")
        self.assertFalse(fj.on_nyc_page(got["loc_class"]))

    def test_long_island_job_is_tagged_regional_not_metro(self):
        got, why = fj.evaluate(job(location="Hempstead, NY"))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Regional")
        self.assertFalse(fj.on_nyc_page(got["loc_class"]))

    def test_metro_examples_are_kept_as_nyc(self):
        for loc in (
            "Brooklyn, NY", "New York, NY", "Long Island City, NY",
        ):
            got, why = fj.evaluate(job(location=loc))
            self.assertIsNotNone(got, why)
            self.assertEqual(got["loc_class"], "NYC", loc)
            self.assertTrue(fj.on_nyc_page(got["loc_class"]))


class NycPageSplit(unittest.TestCase):
    def test_on_nyc_page_is_metro_and_remote_only(self):
        self.assertTrue(fj.on_nyc_page("NYC"))
        self.assertTrue(fj.on_nyc_page("Remote"))
        self.assertFalse(fj.on_nyc_page("Regional"))
        self.assertFalse(fj.on_nyc_page("Upstate"))
        self.assertFalse(fj.on_nyc_page(None))

    def test_split_leads_for_pages(self):
        rows = [
            {"id": "1", "loc_class": "NYC", "title": "A"},
            {"id": "2", "loc_class": "Remote", "title": "B"},
            {"id": "3", "loc_class": "Regional", "title": "C"},
            {"id": "4", "loc_class": "Upstate", "title": "D"},
        ]
        nyc, regional, upstate = fj.split_leads_for_pages(rows)
        self.assertEqual([r["id"] for r in nyc], ["1", "2"])
        self.assertEqual([r["id"] for r in regional], ["3"])
        self.assertEqual([r["id"] for r in upstate], ["4"])


class IsUsRemote(unittest.TestCase):
    def test_us_remote_kept_examples(self):
        self.assertTrue(fj.is_us_remote("Remote - USA", "Linux Administrator", "US remote role."))
        self.assertTrue(fj.is_us_remote("United States", "Remote Linux Administrator", ""))
        self.assertTrue(fj.is_us_remote("", "IT Support", "This is a remote role in the United States."))

    def test_non_remote_is_false(self):
        self.assertFalse(fj.is_us_remote("Austin, TX", "Linux Administrator", "On-site in Austin."))

    def test_worldwide_and_non_us_are_false(self):
        self.assertFalse(fj.is_us_remote("Remote, Global", "Linux Administrator", "Worldwide remote."))
        self.assertFalse(fj.is_us_remote("Remote - London, UK", "Linux Administrator", ""))
        self.assertFalse(fj.is_us_remote("Remote, Canada", "Linux Administrator", "Work from Canada."))
        self.assertFalse(fj.is_us_remote("Remote", "Linux Administrator", "Anywhere in the world."))


if __name__ == "__main__":
    unittest.main()
