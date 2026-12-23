"""Filters for language, location mis-tags, RFP bids, physical security, and internships."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


def job(title="Network Technician", **kw):
    today = datetime.now(timezone.utc).date().isoformat()
    base = dict(
        id="t1", title=title, company="Example", location="New York, NY",
        url="https://example.com/j", posted=today, desc="Join the team.",
        salary="", source="Greenhouse",
    )
    base.update(kw)
    return base


class LanguageRequirements(unittest.TestCase):
    DROP = [
        ("Help Desk support (SAP) - Japanese", "Language: English/Japanese"),
        ("Japanese Bilingual IT Technician", "English: Proficient / Japanese: Basic"),
        ("Scientific Implementation Associate",
         "Professional fluency in French and English, at C1 level"),
        ("Help Desk Support Agent- Bilingual English/French", "Support tickets."),
        ("Bilingual-Spanish Client Support Technician", "Help customers."),
    ]
    KEEP = [
        ("IT Support Technician", "Bilingual skills are welcomed."),
        ("IT Support Technician", "Spanish bilingual is a plus."),
        ("IT Support Technician", "Bilingual French preferred."),
        ("IT Support Technician", "Japanese is nice to have."),
        ("IT Support Technician", "Must know a programming language such as Python."),
        ("IT Support Technician", "English required. Excellent written English."),
        ("Help Desk Technician", "Language: English"),
    ]

    def test_required_non_english_is_dropped(self):
        for title, desc in self.DROP:
            got, why = fj.evaluate(job(title, desc=desc))
            self.assertIsNone(got, title)
            self.assertEqual(why, "language", title)

    def test_optional_english_and_programming_language_stay(self):
        for title, desc in self.KEEP:
            got, why = fj.evaluate(job(title, desc=desc))
            self.assertIsNotNone(got, f"{title!r} / {desc!r} rejected as {why}")


class LocationAndBids(unittest.TestCase):
    TEK_DESC = (
        "Data Center Technician | Barker, NY\n"
        "Location: Barker, NY\n"
        "Work Location: 100% On-Site\n"
        "This is a Contract position based out of Barker, NY.\n"
        "Workplace Type: This is a fully onsite position in Barker,NY\n"
    )
    FUNTO_DESC = (
        "Client / Source: Pierce County Schools\n"
        "Location: Blackshear, Georgia; software delivery remotely, with physical installation by district staff\n"
        "Type: Consulting / Individual Consultant\n"
        "FuntoNetwork is seeking a Infrastructure Validation & Training Consultant "
        "for upcoming project opportunity: Server Virtualization Project — RFP 26-11.\n"
        "Proposed FuntoNetwork consulting workshare for a competitive procurement.\n"
        "Apply using this role’s individual consultant application form.\n"
    )

    def test_teksystems_barker_overrides_nyc_tag(self):
        raw = job(
            "Data Center Technician",
            company="TEKsystems",
            location="New York City, New York",
            desc=self.TEK_DESC,
            source="Adzuna",
        )
        got, why = fj.evaluate_wide(raw)
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Upstate")
        self.assertIn("Barker", got["location"])
        self.assertNotEqual(fj.assign_run(got), "nyc")
        page, why = fj.evaluate(job(
            "Data Center Technician",
            company="TEKsystems",
            location="New York City, New York",
            desc=self.TEK_DESC,
            source="Adzuna",
        ))
        self.assertIsNotNone(page, why)
        self.assertEqual(page["loc_class"], "Upstate")

    def test_funtonetwork_rfp_is_dropped(self):
        raw = job(
            "Infrastructure Validation Consultant",
            company="FuntoNetwork",
            location="Remote, United States",
            desc=self.FUNTO_DESC,
            source="Himalayas",
        )
        got, why = fj.evaluate_wide(raw)
        self.assertIsNone(got)
        self.assertEqual(why, "contract bid")

    def test_himalayas_location_line_overrides_remote_tag(self):
        raw = job(
            "Infrastructure Engineer",
            location="Remote, United States",
            desc="Location: Blackshear, Georgia\nInstall and validate the cluster.",
            source="Himalayas",
        )
        got, why = fj.evaluate_wide(raw)
        self.assertIsNotNone(got, why)
        self.assertEqual(got["location"], "Blackshear, Georgia")
        self.assertEqual(got["loc_class"], "Other")
        self.assertNotEqual(fj.assign_run(got), "nyc")
        dropped, why = fj.evaluate(job(
            "Infrastructure Engineer",
            location="Remote, United States",
            desc="Location: Blackshear, Georgia\nInstall and validate the cluster.",
            source="Himalayas",
        ))
        self.assertIsNone(dropped)
        self.assertEqual(why, "location")

    def test_multi_city_keeps_nyc(self):
        got, why = fj.evaluate(job(
            "IT Support Technician",
            location="Remote, United States",
            desc="Location: Austin, TX or New York, NY\nSupport the office.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "NYC")

    def test_nyc_onsite_description_stays_nyc(self):
        got, why = fj.evaluate(job(
            "Data Center Technician",
            location="New York City, New York",
            desc="Location: New York, NY\nThis is a fully onsite position in New York, NY.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "NYC")

    def test_remote_location_line_stays_remote(self):
        got, why = fj.evaluate(job(
            "Linux Systems Administrator",
            location="Remote, United States",
            desc="Location: Remote, United States\nWork from anywhere in the US.",
        ))
        self.assertIsNotNone(got, why)
        self.assertEqual(got["loc_class"], "Remote")


class PhysicalSecurityTitles(unittest.TestCase):
    def test_alarm_and_guard_titles_are_dropped(self):
        for title in (
            "Security Alarm Systems Technical Support Supervisor",
            "Alarm Systems Technician",
            "Security Patrol Officer",
            "Loss Prevention Specialist",
            "Security Systems Technician",
            "Security Guard",
        ):
            got, why = fj.evaluate(job(title))
            self.assertIsNone(got, title)
            self.assertEqual(why, "irrelevant title", title)

    def test_cyber_titles_and_cctv_descriptions_stay(self):
        got, why = fj.evaluate(job(
            "Information Security Officer",
            desc="Review access control lists and CCTV retention policy.",
        ))
        self.assertIsNotNone(got, why)
        got, why = fj.evaluate(job(
            "Cybersecurity Analyst",
            desc="Monitor access control and CCTV alerts in the SOC.",
        ))
        self.assertIsNotNone(got, why)
        got, why = fj.evaluate(job(
            "Security Engineer",
            desc="Harden access control and camera networks.",
        ))
        self.assertIsNotNone(got, why)


class InternshipRequirements(unittest.TestCase):
    def test_labcorp_prior_internship_is_dropped(self):
        got, why = fj.evaluate(job(
            "Database Administrator",
            company="Labcorp",
            desc="Requirements: Previous and/or active Labcorp Internship. SQL required.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "internship")

    def test_prior_former_and_active_internship_wording(self):
        for desc in (
            "Must be a former intern on the platform team.",
            "Current internship with the company is required.",
            "Previous and/or active Labcorp Internship",
            "Prior internship required.",
            "Candidates must have completed a previous internship.",
        ):
            got, why = fj.evaluate(job("Database Administrator", desc=desc))
            self.assertIsNone(got, desc)
            self.assertEqual(why, "internship", desc)

    def test_false_positives_stay(self):
        for desc in (
            "Reliable internet access is required.",
            "Work with internal stakeholders and internal tools.",
            "Intern, and Temporary employees are not eligible for this benefit.",
            "A previous internship is a plus.",
            "Prior internship preferred.",
            "Internship experience is nice to have.",
        ):
            got, why = fj.evaluate(job("Database Administrator", desc=desc))
            self.assertIsNotNone(got, f"{desc!r} rejected as {why}")


class AdzunaStableUrls(unittest.TestCase):
    def test_signed_land_redirect_becomes_details_url(self):
        j = fj.adzuna_job({
            "id": "129698749",
            "title": "Linux Systems Administrator",
            "redirect_url": "https://www.adzuna.com/land/ad/129698749?se=abc&v=def&utm_source=app",
            "company": {"display_name": "Example"},
            "location": {"display_name": "New York, NY"},
        })
        self.assertEqual(j["url"], "https://www.adzuna.com/details/129698749")
        self.assertNotIn("/land/ad/", j["url"])
        self.assertNotIn("se=", j["url"])


if __name__ == "__main__":
    unittest.main()
