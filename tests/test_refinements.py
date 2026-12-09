"""Refinements after the Nov 30, 2026 review: security clearance, degree
sentence parsing, years parsing, co-op titles, and Adzuna full-text extraction."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


def job(title="Network Technician", location="Chicago, IL", desc="Monitor the network.", **kw):
    today = datetime.now(timezone.utc).date().isoformat()
    base = dict(id="t1", title=title, company="Example", location=location,
                url="https://example.com/j", posted=today, desc=desc, salary="", source="Greenhouse")
    base.update(kw)
    return base


class Clearance(unittest.TestCase):
    EXCLUDE = [
        "Requirements: BS in Computer Science\nActive Secret security clearance required\n",
        "**To be successful in this role, you must have:** + An interim or active Secret security clearance. + U.S. Citizenship.",
        "Skills and Requirements Active Top Secret clearance\nBachelor's degree in a STEM field",
        "Clearance: Active TS/SCI",
        "Clearance: MUST CURRENTLY POSSESS AND ACTIVE TOP SECRET CLEARANCE",
        "**REQUIRES an ACTIVE TOP SECRET/SCI Clearance with Polygraph to Start**",
        "Minimum Clearance Required to Start: Secret",
        "Candidates must hold a Public Trust clearance.",
        "Must have an active Public Trust.",
        "A current DOD security clearance is required. Top Secret/SCI clearance is preferred.",
        "An existing TS/SCI with full-scope polygraph.",
        # Both an already-held ask and obtain wording: exclude.
        "Minimum Clearance Required to Start: TS/SCI. Ability to obtain additional clearance(s) as needed.",
    ]
    SPONSOR = [
        "Security Clearance: Must be eligible for and able to successfully obtain and maintain a U.S. Government Public Trust clearance.",
        "The position requires the ability to obtain a DOD Secret clearance.",
        "Must be able to obtain and maintain a Secret-level security clearance, if required.",
        "US Citizenship required and must be able to obtain Public Trust Clearance.",
        "Candidates must be willing to undergo a background investigation for a Secret clearance.",
        "We will sponsor your security clearance.",
    ]
    FLAG_PREF = [
        "Secret clearance preferred.",
        "An active Secret clearance is a plus.",
        "Strong preference for active Top-Secret/SCI government security clearance.",
        "Security Clearance may be required.",
        "Public Trust clearance is nice to have.",
    ]

    def test_already_held_is_excluded(self):
        for d in self.EXCLUDE:
            self.assertEqual(fj.clearance_status("Software Tester", d)[0], "exclude", d)

    def test_obtain_is_sponsored(self):
        for d in self.SPONSOR:
            self.assertEqual(fj.clearance_status("NOC Analyst Tier I", d), ("sponsor", "clearance sponsored"), d)

    def test_preferred_is_kept_and_flagged(self):
        for d in self.FLAG_PREF:
            self.assertEqual(fj.clearance_status("SOC Analyst", d), ("flag", "clearance preferred"), d)

    def test_other_mention_is_flagged(self):
        self.assertEqual(fj.clearance_status("Analyst", "You will be required to have a security clearance."),
                         ("flag", "clearance mentioned"))

    def test_titles(self):
        for t in ("IT Field Support Specialist (Cleared)", "Top Secret Test Engineer",
                  "Cyber Incident Response Specialist (Top Secret)", "Network Engineer - TS/SCI"):
            self.assertEqual(fj.clearance_status(t, "")[0], "exclude", t)

    def test_unrelated_secret_words_are_ignored(self):
        for d in ("Our globally distributed team is our secret weapon.",
                  "No secret sauce in engineering.",
                  "We do not discriminate based on citizenship status.",
                  "Lead security investigations and incident response."):
            self.assertEqual(fj.clearance_status("Support Engineer", d), (None, ""), d)

    def test_evaluate_excludes_held_and_boosts_sponsored(self):
        r, why = fj.evaluate_wide(job(desc="Active Secret security clearance required. Bachelor's degree required."))
        self.assertEqual((r, why), (None, "clearance"))
        base, _ = fj.evaluate_wide(job(desc="Monitor alerts. Bachelor's degree required."))
        boosted, _ = fj.evaluate_wide(job(desc="Monitor alerts. Must be able to obtain a Secret clearance. "
                                               "Bachelor's degree required."))
        self.assertEqual(boosted["score"], base["score"] + fj.CLEARANCE_SPONSOR_BONUS)
        self.assertIn("clearance sponsored", boosted["notes"])
        self.assertEqual(boosted["clearance"], "sponsor")
        flagged, _ = fj.evaluate_wide(job(desc="Monitor alerts. Secret clearance preferred."))
        self.assertIn("clearance preferred", flagged["notes"])
        self.assertEqual(flagged["score"], base["score"])

    def test_evaluate_nyc_page_also_excludes(self):
        r, why = fj.evaluate(job(location="New York, NY", desc="Clearance: Active TS/SCI"))
        self.assertEqual((r, why), (None, "clearance"))


class ClearanceRequiredWording(unittest.TestCase):
    """Dec 9, 2026: clearance wording the held-clearance patterns missed, and
    sponsored-clearance wording they wrongly treated as already held."""

    GDMS = (
        "Bachelor's degree in a specialized area or equivalent relevant experience is required.\n"
        "CLEARANCE REQUIREMENTS: \n"
        "Department of Defense TS/SCI security clearance is required at time of hire. Applicants selected "
        "will be subject to a U.S. Government security investigation and must meet eligibility requirements "
        "for access to classified information. Due to the nature of work performed within our facilities, "
        "U.S. citizenship is required.\n"
        "- DoD Security Clearance eligible (level TBD based on program requirements). \n"
    )
    LEIDOS = (
        "**Minimum Requirements:** + US Citizenship with TS/SCI and Counter-Intelligence Polygraph clearance "
        "+ 1-3 years of experience in DevOps, Systems Engineering, or Infrastructure Support"
    )
    SAIC = (
        "Minimum Clearance Required: Secret\n"
        "Clearance Level Must Be Able to Obtain: None\n"
        "Potential for Remote Work: ORA_ON_SITE\n"
    )

    def test_required_at_time_of_hire_is_excluded(self):
        for d in (self.GDMS,
                  "Department of Defense TS/SCI security clearance is required at time of hire.",
                  "TS/SCI clearance required at time of hire.",
                  "Final Top Secret clearance required at start of work.",
                  "- Secret clearance required",
                  "This is a full-time position, and requires a TS/SCI/Full Scope Polygraph Clearance.",
                  "Clearance Type Required: Secret",
                  "T5 (top Secret) or T3 (Secret) clearance and US Citizenship are required"):
            self.assertEqual(fj.clearance_status("Junior Network Administrator", d)[0], "exclude", d)

    def test_leidos_citizenship_with_tssci_is_excluded(self):
        self.assertEqual(fj.clearance_status("Junior DevOps Engineer", self.LEIDOS)[0], "exclude")

    def test_saic_minimum_clearance_required_is_excluded(self):
        self.assertEqual(fj.clearance_status("Database Engineer", self.SAIC)[0], "exclude")

    def test_gdms_job_dropped_by_evaluate(self):
        # The national run evaluates through evaluate_wide() after fetching full text.
        r, why = fj.evaluate_wide(job(title="Junior Network Administrator", location="San Antonio, TX",
                                      desc=self.GDMS))
        self.assertEqual((r, why), (None, "clearance"))

    def test_obtain_wording_is_sponsored(self):
        for d in ("Must be able to obtain TS/SCI",
                  "Ability to obtain a clearance is required",
                  "Ability to obtain the appropriate government security clearance is required.",
                  "- Ability to obtain an Interim Secret security clearance and ultimately a TS/SCI clearance",
                  "- Active Secret Clearance or ability to obtain one.",
                  "Eligible to obtain Interim Secret clearance by start date and Secret clearance; "
                  "U.S. citizenship required"):
            self.assertEqual(fj.clearance_status("NOC Analyst Tier I", d), ("sponsor", "clearance sponsored"), d)

    def test_preferred_and_ambiguous_stay_flagged(self):
        self.assertEqual(fj.clearance_status("SOC Analyst", "Secret clearance preferred."),
                         ("flag", "clearance preferred"))
        self.assertEqual(
            fj.clearance_status("Systems Test Engineer",
                                "Department of Defense Secret security clearance is preferred at time of hire. "
                                "Candidates must be able to obtain a Secret clearance within a reasonable amount "
                                "of time from date of hire."),
            ("sponsor", "clearance sponsored"))
        # Future-tense "will require" stays flagged, as before.
        self.assertEqual(
            fj.clearance_status("Analyst",
                                "THIS POSITION WILL REQUIRE U.S. CITIZENSHIP AS WELL AS A U.S. GOVERNMENT "
                                "SECURITY CLEARANCE AT THE TOP SECRET / SCI LEVEL."),
            ("flag", "clearance mentioned"))

    def test_boilerplate_and_citizenship_only_clearance_lines_stay_flagged(self):
        for d in ("For positions requiring a security clearance, selected applicants will be subject to a "
                  "government security investigation and must meet eligibility requirements for access to "
                  "classified information.",
                  "Clearance Required: US citizenship is required to attain and maintain a DHS/TSA clearance",
                  "Security clearance (as required by contract)",
                  "**Security Clearance Requirement:** None"):
            self.assertEqual(fj.clearance_status("Service Desk", d), ("flag", "clearance mentioned"), d)


class DegreeSentence(unittest.TestCase):
    def test_phd_does_not_split_the_sentence(self):
        d = fj.degree_req("Requirements: M.S. or a Ph.D. in Aerospace Engineering or the equivalent.")
        self.assertEqual(d["level"], "master")
        self.assertTrue(d["technical"])
        self.assertTrue(d["equivalent"])

    def test_eg_ie_and_bs_do_not_split(self):
        d = fj.degree_req("Required: B.S. in a technical field (e.g. Computer Science, i.e. a STEM major).")
        self.assertEqual(d["level"], "bachelor")
        self.assertTrue(d["technical"])
        text = "Requirements: a Ph.D. is not needed. A bachelor's degree in Computer Science is required."
        a, b = fj._sentence_bounds(text, text.find("bachelor"), text.find("bachelor") + 8)
        self.assertTrue(text[a:b].strip().startswith("A bachelor"))

    def test_real_sentence_end_still_splits(self):
        text = "We are a team. Bachelor's degree preferred. Ship code."
        a, b = fj._sentence_bounds(text, text.find("Bachelor"), text.find("Bachelor") + 8)
        self.assertEqual(text[a:b].strip(), "Bachelor's degree preferred")

    def test_bs_or_ms_is_bachelor(self):
        for s in ("BS or MS in Computer Science, Information Technology, or a related field, or equivalent experience.",
                  "B.S. or M.S. in Computer Engineering required.", "BS/MS in Computer Science required."):
            d = fj.degree_req("Experience you'll need: - " + s)
            self.assertEqual(d["level"], "bachelor", s)
            self.assertTrue(d["required"], s)


class YearsParsing(unittest.TestCase):
    def test_neighbouring_preferred_does_not_hide_required_ask(self):
        tanium = ("We're looking for someone with \n- Education\n- Bachelor's degree or equivalent experience \n"
                  "- CS Degree preferred \n- Experience\n- 3+ years industry experience, 5+ preferred \n"
                  "- Experience with product and application security")
        self.assertEqual(fj.years_req("Security Engineer", tanium)[0], 3)
        ustech = ("**Education & Certifications** + Associate degree in Information Systems; 4 year college "
                  "degree is preferred + Minimum 4 years prior demonstrated experience **About US Tech Solutions:**")
        self.assertEqual(fj.years_req("Service Desk Specialist", ustech)[0], 4)

    def test_same_item_preferred_still_ignored(self):
        self.assertEqual(fj.years_req("Linux Admin", "- 5+ years of experience preferred"), (None, None))
        self.assertEqual(fj.years_req("Linux Admin", "- 3+ years of Linux experience, preferred"), (None, None))
        self.assertEqual(fj.years_req("Linux Admin", "Preferred:\n- 4 years of experience with AWS"), (None, None))

    def test_benefit_years_are_not_an_ask(self):
        d = ("Requirements: support customers by email. Benefits - 4 months paid parental leave - "
             "Paid month off after 4 years & every 2 years thereafter - Regular team events")
        self.assertEqual(fj.years_req("Product Support Specialist", d), (None, None))
        self.assertIsNone(fj.min_required_years("Product Support Specialist", d))
        self.assertEqual(fj.years_req("Support", "Experience required: vesting after 3 years of service."), (None, None))


class CoopTitle(unittest.TestCase):
    def test_coop_titles_are_dropped(self):
        for t in ("Site Reliability Engineer Co-op", "IT Support Co-Op (Spring 2027)", "Network Coop"):
            r, why = fj.evaluate_wide(job(title=t))
            self.assertEqual((r, why), (None, "irrelevant title"), t)

    def test_cooperative_is_not_coop(self):
        r, why = fj.evaluate_wide(job(title="IT Support Specialist", company="Rural Electric Cooperative"))
        self.assertIsNotNone(r, why)


class AdzunaExtract(unittest.TestCase):
    def test_mid_sentence_job_description_is_not_the_start(self):
        html = ('<div class="ui-adp-content"><p>Network Development Engineer</p><p>Amazon</p>'
                "<p>This role requires an active Secret clearance.</p>"
                "<p>If you do not meet every item in the job description, we encourage candidates to apply.</p>"
                "<p>Basic qualifications</p></div>")
        text = fj.extract_adzuna_details_text(html)
        self.assertIn("active Secret clearance", text)
        self.assertTrue(text.startswith("Network Development Engineer"))

    def test_heading_still_used(self):
        html = ('<div class="ui-adp-content"><p>Release Engineer</p><p>$86,266</p><p>per year - estimated</p>'
                "<p>Job Description</p><p>Ship releases.</p></div>")
        text = fj.extract_adzuna_details_text(html)
        self.assertTrue(text.startswith("Job Description"))
        self.assertNotIn("$86,266", text)

    def test_cache_cut_mid_sentence_is_refetched(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(fj, "ADZUNA_CACHE", d):
            fj._cache_put("111", "job description, we encourage candidates to apply.")
            fj._cache_put("222", "Job Description Ship releases.")
            self.assertIsNone(fj._cache_get("111"))
            self.assertEqual(fj._cache_get("222"), ("Job Description Ship releases.", {}))
            fj._cache_put("333", "Ship releases.", source_id="518836")
            self.assertEqual(fj._cache_get("333"), ("Ship releases.", {"source_id": "518836"}))


if __name__ == "__main__":
    unittest.main()
