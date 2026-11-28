"""Scope classifier and scope-aware experience cap.

Suffolk County NY and New Jersey skip the years cap. NYC and Remote still
use the 2-year minimum rule. No geographic fetching is involved.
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
    def test_core_and_suffolk_and_nj(self):
        self.assertEqual(fj.classify_scope("New York, NY"), "NYC")
        self.assertEqual(fj.classify_scope("Brooklyn, NY"), "NYC")
        self.assertEqual(fj.classify_scope("Hauppauge, NY"), "Suffolk")
        self.assertEqual(fj.classify_scope("Huntington, NY"), "Suffolk")
        self.assertEqual(fj.classify_scope("Suffolk County, NY"), "Suffolk")
        self.assertEqual(fj.classify_scope("Jersey City, NJ"), "New Jersey")
        self.assertEqual(fj.classify_scope("Newark, New Jersey"), "New Jersey")
        self.assertEqual(fj.classify_scope("Remote - USA"), "Remote")
        self.assertEqual(fj.classify_scope("Remote, United States"), "Remote")

    def test_nyc_wins_when_another_region_also_appears(self):
        self.assertEqual(fj.classify_scope("New York, NY / Hauppauge"), "NYC")
        self.assertEqual(fj.classify_scope("Manhattan or Jersey City, NJ"), "NYC")

    def test_suffolk_town_without_ny_context_is_not_suffolk(self):
        self.assertIsNone(fj.classify_scope("Huntington, WV"))

    def test_loc_class_delegates_to_classify_scope(self):
        self.assertEqual(fj.loc_class("Hauppauge, NY"), "Suffolk")
        self.assertEqual(fj.loc_class("Jersey City, NJ"), "New Jersey")


class ScopeAwareExperience(unittest.TestCase):
    def test_nyc_5_plus_is_dropped(self):
        got, why = fj.evaluate(job(
            location="New York, NY",
            desc="5+ years of experience required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_nj_5_plus_is_kept(self):
        got, why = fj.evaluate(job(
            location="Jersey City, NJ",
            desc="5+ years of experience required.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "New Jersey")
        self.assertEqual(got["scope"], "New Jersey")
        self.assertIn("asks 5+ yrs", got["notes"])

    def test_suffolk_5_plus_is_kept(self):
        got, why = fj.evaluate(job(
            location="Hauppauge, NY",
            desc="5+ years of experience required.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Suffolk")
        self.assertEqual(got["scope"], "Suffolk")
        self.assertIn("asks 5+ yrs", got["notes"])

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
