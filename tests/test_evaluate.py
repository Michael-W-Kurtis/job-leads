"""Title, exclusion, and cap regressions for fetch_jobs.evaluate.

No network, no Telegram, no writes to .seen.json.
"""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj

# Previous title regex, frozen so this file can say what already matched.
OLD_RELEVANT = (
    r"windows engineer|devops|dev ops|\bsre\b|site reliability|cloud|linux|unix|sys ?admin|"
    r"systems? (administrator|engineer|analyst|integrat)|infrastructure|platform engineer|\bit\b|"
    r"information technology|help ?desk|service desk|desktop|technical support|tech support|"
    r"support (engineer|specialist|analyst|technician|associate|representative)|customer support|"
    r"customer engineer|\bnoc\b|network|production engineer|reliability|operations engineer|security|cyber|"
    r"\bsoc\b|threat|incident response|vulnerability|identity|\biam\b|database|\bdba\b|implementation|"
    r"integration|solutions engineer|onboarding engineer|deployment engineer|project coordinator|"
    r"program coordinator|project associate|hardware|data ?cent(er|re)|field (service|engineer)|"
    r"ai ops|ai operations|technical operations|tech ops"
)


def job(title, **kw):
    today = datetime.now(timezone.utc).date().isoformat()
    base = dict(
        id="t1", title=title, company="Example", location="New York, NY",
        url="https://example.com/j", posted=today, desc="Join the team.",
        salary="", source="Greenhouse",
    )
    base.update(kw)
    return base


class TitleCoverage(unittest.TestCase):
    def assert_kept(self, title, category, **kw):
        got, why = fj.evaluate(job(title, **kw))
        self.assertIsNotNone(got, f"{title} rejected as {why}")
        self.assertEqual(got["category"], category, title)
        self.assertNotIn("JS:", got["notes"])
        return got

    def assert_dropped(self, title, reason, **kw):
        got, why = fj.evaluate(job(title, **kw))
        self.assertIsNone(got, title)
        self.assertEqual(why, reason, title)

    def test_sre_and_cyber_already_matched_and_still_match(self):
        already = [
            "SRE",
            "sre",
            "(SRE)",
            "SRE,",
            "Site Reliability Engineer",
            "site reliability engineer",
            "SITE RELIABILITY ENGINEER",
            "site-reliability engineer",
            "Site  Reliability Engineer",
            "site - reliability engineer",
            "SiteReliability Engineer",
            "Security Engineer",
            "security engineer",
            "Cybersecurity Engineer",
            "CYBERSECURITY ANALYST",
            "Cyber Security Engineer",
            "cyber  security analyst",
            "Cyber-Security Engineer",
            "cyber-security engineer",
            "Cyber Engineer",
            "Cyber Analyst",
            "CYBER Engineer",
            "Production Support Engineer",
            "Production Support Specialist",
        ]
        old = re.compile(OLD_RELEVANT, re.I)
        for title in already:
            self.assertTrue(old.search(title), f"expected old regex to match {title}")
            self.assertTrue(fj.TITLE_RE.search(title), title)

    def test_cyber_prefix_inside_an_unrelated_word_no_longer_matches(self):
        old = re.compile(OLD_RELEVANT, re.I)
        for title in ("Cybernetics Engineer", "Cybercafe Host"):
            self.assertTrue(old.search(title), title)
            self.assertIsNone(fj.TITLE_RE.search(title), title)
            self.assert_dropped(title, "irrelevant title")

    def test_new_qa_performance_and_release_titles(self):
        old = re.compile(OLD_RELEVANT, re.I)
        kept = [
            ("QA Engineer", "QA/Testing"),
            ("qa engineer", "QA/Testing"),
            ("Junior QA Engineer", "QA/Testing"),
            ("SQA Engineer", "QA/Testing"),
            ("Quality Assurance Engineer", "QA/Testing"),
            ("QUALITY ASSURANCE ANALYST", "QA/Testing"),
            ("QA Tester", "QA/Testing"),
            ("Manual QA Tester", "QA/Testing"),
            ("Manual Tester", "QA/Testing"),
            ("Manual Testing", "QA/Testing"),
            ("Test Engineer", "QA/Testing"),
            ("Testing Engineer", "QA/Testing"),
            ("Test Analyst", "QA/Testing"),
            ("Testing Analyst", "QA/Testing"),
            ("Software Tester", "QA/Testing"),
            ("Software Testers", "QA/Testing"),
            ("Software Test Engineer", "QA/Testing"),
            ("Software Testing Engineer", "QA/Testing"),
            ("Application Tester", "QA/Testing"),
            ("Application Testing", "QA/Testing"),
            ("Application Testing Specialist", "QA/Testing"),
            ("Application Test Engineer", "QA/Testing"),
            ("Performance Engineer", "QA/Testing"),
            ("Junior Performance Engineer", "QA/Testing"),
            ("Jr. Performance Engineer", "QA/Testing"),
            ("Performance Testing", "QA/Testing"),
            ("Performance Test Engineer", "QA/Testing"),
            ("Performance Testing Engineer", "QA/Testing"),
            ("Performance Tester", "QA/Testing"),
            ("Performance Test Analyst", "QA/Testing"),
            ("Load Testing", "QA/Testing"),
            ("Load Tester", "QA/Testing"),
            ("Load Test Engineer", "QA/Testing"),
            ("Load Testing Engineer", "QA/Testing"),
            ("Application Performance Engineer", "QA/Testing"),
            ("Application Performance Testing", "QA/Testing"),
            ("Systems Performance Engineer", "QA/Testing"),
            ("Systems Performance Analyst", "QA/Testing"),
            ("System Performance Test Engineer", "QA/Testing"),
            ("Release Engineer", "DevOps/Cloud"),
        ]
        for title, category in kept:
            self.assertIsNone(old.search(title), f"{title} was already matched")
            got = self.assert_kept(title, category)
            self.assertGreaterEqual(got["score"], 2, title)

    def test_engineer_word_is_not_the_software_exclusion(self):
        for title, category in (
            ("Site Reliability Engineer", "DevOps/Cloud"),
            ("Junior Site Reliability Engineer", "DevOps/Cloud"),
            ("Security Engineer", "Security"),
            ("Junior Security Engineer", "Security"),
            ("Cybersecurity Engineer", "Security"),
            ("DevOps Engineer", "DevOps/Cloud"),
            ("Linux Engineer", "Sysadmin/Linux"),
            ("Systems Engineer", "Sysadmin/Linux"),
            ("Network Engineer", "Networking"),
            ("QA Engineer", "QA/Testing"),
            ("Test Engineer", "QA/Testing"),
            ("Performance Engineer", "QA/Testing"),
            ("Release Engineer", "DevOps/Cloud"),
            ("Production Support Engineer", "Support/IT"),
            ("IT Support Engineer", "Support/IT"),
        ):
            self.assertIsNone(fj.CODING_RE.search(title), title)
            got = self.assert_kept(title, category)
            if title.startswith("Junior") or title.startswith("Jr"):
                self.assertIn("entry-level", got["notes"])
        self.assert_kept("Software Support Engineer", "Support/IT")
        self.assert_kept("Developer Support Engineer", "Support/IT")

    def test_coding_exclusions_still_win(self):
        for title in (
            "Software Engineer",
            "Software Developer",
            "Senior Software Engineer",
            "Staff Software Engineer",
            "Frontend Engineer",
            "Backend Engineer",
            "Member of Technical Staff",
            "SDET",
            "SDET II",
            "Software Development Engineer in Test",
            "Software Engineer in Test",
            "Developer in Test",
            "Engineer in Test",
            "Software Development Engineer",
            "QA Software Engineer",
            "Software QA Engineer",
            "Software Engineer, Site Reliability",
            "SRE Software Engineer",
            "Software Engineer (SRE)",
            "Member of Technical Staff, SRE",
            "Software Performance Engineer",
            "Performance Software Engineer",
            "Software Engineer, Performance",
            "Frontend Performance Engineer",
            "Backend Performance Engineer",
            "Web Performance Engineer",
            "Game Performance Engineer",
            "iOS Performance Engineer",
            "Software Release Engineer",
            "Software Test Development Engineer",
            "Full Stack Engineer",
            "Data Engineer",
            "Software Systems Engineer",
            "Systems Software Engineer",
            "Software Infrastructure Engineer",
            "Associate Software Solutions Architect",
        ):
            got, why = fj.evaluate(job(title))
            self.assertIsNone(got, title)
            self.assertIn(why, ("coding role", "irrelevant title", "senior title"), f"{title} -> {why}")

    def test_explicit_dev_in_test_is_coding_role(self):
        for title in (
            "SDET",
            "Software Development Engineer in Test",
            "Software Engineer in Test",
            "Developer in Test",
            "Engineer in Test",
        ):
            self.assert_dropped(title, "coding role")

    def test_seniority_still_drops_qualifying_families(self):
        for title in (
            "Senior SRE",
            "Sr. SRE",
            "Sr SRE",
            "Staff Site Reliability Engineer",
            "Lead SRE",
            "SRE Manager",
            "Principal Security Engineer",
            "Security Manager",
            "QA Manager",
            "QA Lead",
            "Lead QA Engineer",
            "Senior Test Engineer",
            "Senior Software Tester",
            "Performance Engineer 5",
            "Release Engineer III",
            "Director of Site Reliability",
            "Head of Security",
            "Quality Assurance Manager",
        ):
            self.assert_dropped(title, "senior title")

    def test_level_i_and_junior_still_eligible(self):
        got = self.assert_kept("SRE I", "DevOps/Cloud")
        # A trailing I is a grade, not an entry-level declaration.
        self.assertNotIn("entry-level", got["notes"])
        self.assert_kept("SRE II", "DevOps/Cloud")
        self.assert_kept("QA Engineer I", "QA/Testing")
        self.assert_kept("Security Engineer I", "Security")
        self.assert_kept("Systems Engineer 1", "Sysadmin/Linux")
        self.assert_kept("Systems Engineer 2", "Sysadmin/Linux")
        self.assert_kept("NOC Engineer, 12 Noon - 8 Pm", "Networking")
        self.assert_dropped("Site Reliability Engineer 5", "senior title")
        self.assert_dropped("Operations Engineer 3", "senior title")
        self.assert_dropped("Security Engineer III", "senior title")
        self.assert_dropped("QA Analyst IV", "senior title")

    def test_nontech_and_broad_performance_false_positives(self):
        for title in (
            "Tester",
            "Fragrance Tester",
            "Quality Engineer",
            "Performance Analyst",
            "Business Performance Analyst",
            "Performance Engineering",
            "High Performance Computing Engineer",
            "Release Engineering",
            "Release Manager",
            "Test Lead",
            "Download Tester",
            "Payload Specialist",
        ):
            self.assert_dropped(title, "irrelevant title")
        for title in (
            "Marketing Performance Engineer",
            "Sales Performance Analyst",
            "Performance Marketing Manager",
            "QA Intern",
            "Quality Assurance Internship",
            "Junior SRE Intern",
            "Cyber Sales Engineer",
            "Security Recruiter",
        ):
            self.assert_dropped(title, "irrelevant title")

    def test_experience_pay_location_age_still_apply(self):
        self.assert_dropped(
            "Site Reliability Engineer", "experience",
            desc="Candidates need 3+ years of experience operating Linux.",
        )
        self.assert_dropped(
            "QA Engineer", "experience",
            desc="We need at least three years of experience in testing.",
        )
        kept, why = fj.evaluate(job(
            "Test Engineer",
            desc="2+ years of experience is enough. 5+ years of experience preferred.",
        ))
        self.assertIsNotNone(kept, why)
        self.assertIn("asks 2+ yrs", kept["notes"])
        kept, why = fj.evaluate(job(
            "Release Engineer",
            desc="4 years of experience preferred, not required.",
        ))
        self.assertIsNotNone(kept, why)

        self.assert_dropped("Performance Engineer", "pay", salary="$150,000–$180,000")
        self.assert_dropped("Cybersecurity Engineer", "pay", salary="$160K–$190K")
        got = self.assert_kept("Load Test Engineer", "QA/Testing", salary="$90,000–$120,000")
        self.assertEqual(got["salary"], "$90K–$120K")
        got = self.assert_kept("Security Engineer", "Security", salary="$140,000–$160,000")
        self.assertIn("top of range", got["notes"])

        self.assert_dropped("SRE", "location", location="London, United Kingdom")
        self.assert_dropped("QA Engineer", "location", location="Remote - Germany")
        nyc = self.assert_kept("Testing Engineer", "QA/Testing", location="Brooklyn, NY")
        self.assertEqual(nyc["loc_class"], "NYC")
        remote = self.assert_kept("Application Tester", "QA/Testing", location="Remote - USA")
        self.assertEqual(remote["loc_class"], "Remote")
        remote = self.assert_kept("Manual Tester", "QA/Testing", location="Remote, Global")
        self.assertEqual(remote["loc_class"], "Remote")

        old = (datetime.now(timezone.utc).date() - timedelta(days=200)).isoformat()
        self.assert_dropped("Release Engineer", "older than 6 months", posted=old)
        mid = (datetime.now(timezone.utc).date() - timedelta(days=150)).isoformat()
        aged = self.assert_kept("Site Reliability Engineer", "DevOps/Cloud", posted=mid)
        self.assertIn("old post", aged["notes"])

    def test_jane_street_excluded_entirely(self):
        desc = "New grad. Graduating with a BS in 2026. No years of experience stated."
        for company in ("Jane Street", "jane street", "Jane Street, LLC", "JaneStreet"):
            self.assert_dropped(
                "Cybersecurity Engineer", "excluded company",
                company=company, desc=desc, salary="",
            )
            self.assert_dropped(
                "Site Reliability Engineer", "excluded company",
                company=company, desc=desc, salary="$400,000–$500,000",
            )
        self.assertTrue(fj.excluded_company("Jane Street", "janestreet"))
        self.assertTrue(fj.excluded_company("Acme", "janestreet"))
        self.assertFalse(fj.excluded_company("Marjane Streetwear", "marjane"))
        self.assertIn("janestreet", fj.GREENHOUSE)

    def test_existing_page_titles_still_pass_for_other_companies(self):
        titles = [
            "Customer Support Engineer",
            # Social Support Specialist I is now dropped as non-IT CX.
            "Support Engineer I (NYC, Weekend Shift)",
            "Implementation Specialist I",
            "IT Specialist",
            "Associate DevOps Engineer",
            "Data Center Asset Management, Commercial Associate",
            "Billing Support Specialist",
            "IT Support Engineer",
            "Security Analyst",
            "Security Engineer, Privy",
            "Cybersecurity Engineer - Vulnerability Management",
            "IT Security Engineer",
            "Linux Engineer",
            "Security Operations Engineer",
            "Product Support Specialist, Eastern/Central Time",
            "Security Engineer, Detection and Response",
            "Threat Intelligence Platform Engineer",
            "Support Engineer, U.S. Government Support (shift)",
            "Security Analyst (Governance and Trust)",
            "Customer Support Specialist",
            "Technical Support Engineer",
            "People Tech Business Systems Analyst",
            "Hardware Engineer (FPGA/ASIC)",
            "IT Operations Engineer",
            "Production Engineer",
            "Windows Engineer",
            "GTM Systems Engineer",
            "Integration Engineer, Metronome",
            "Enterprise Implementation Consultant",
            "Integration Engineer (Chicago)",
            "Partner Solutions Engineer, Ecosystem",
            "Strategy & Operations, Infrastructure",
            "Cloud Platform Engineer",
            "Support Engineer (AMER)",
            "Security Scientist",
            "IT Security Specialist",
            "Security Engineer - Product Security",
            "AI Agent Support Specialist",
            "IT Engineer",
            "Platform Engineer - Compute",
            "Platform Engineer, Managed Postgres",
            "Implementation Engineer, Customer Support",
            "IT Security Administrator",
            "Platform Security Engineer (AMER/APAC)",
            "Site Reliability Engineer (US - Pacific time)",
            "Field Engineer",
            "Platform Engineer - Compute Capacity",
            "AI Platform Engineer",
            "Data Center Compute, OpenHouse Savannah 2026",
            "Enterprise Solutions Engineer - USA",
            "AI Operations Engineer, Enterprise Tech",
        ]
        for title in titles:
            got, why = fj.evaluate(job(title, company="Example Co"))
            self.assertIsNotNone(got, f"{title} -> {why}")
            got, why = fj.evaluate(job(title, company="Jane Street", desc="New grad role. No years stated."))
            self.assertIsNone(got, title)
            self.assertEqual(why, "excluded company")

    def test_security_category_beats_qa_and_sre_stays_devops(self):
        self.assert_kept("Security Test Engineer", "Security")
        self.assert_kept("IT Security Engineer", "Security")
        self.assert_kept("Site Reliability Engineer", "DevOps/Cloud")
        self.assert_kept("Production Support Engineer", "Support/IT")

    def test_keyword_fit_bump_for_new_families(self):
        for title in ("QA Engineer", "Test Engineer", "Performance Engineer", "Release Engineer", "SRE", "Cyber Analyst"):
            got, why = fj.evaluate(job(title, desc="No experience section."))
            self.assertIsNotNone(got, why)
            # entry signal absent, no years, keyword fit +2, posted today +2
            self.assertGreaterEqual(got["score"], 4, title)

    def test_systems_infra_and_datacenter_coverage(self):
        old = re.compile(OLD_RELEVANT, re.I)
        already = [
            ("Systems Engineer", "Sysadmin/Linux"),
            ("SYSTEMS ENGINEER", "Sysadmin/Linux"),
            ("System Engineer", "Sysadmin/Linux"),
            ("Junior Systems Engineer", "Sysadmin/Linux"),
            ("Linux Systems Engineer", "Sysadmin/Linux"),
            ("Infrastructure Engineer", "DevOps/Cloud"),
            ("infrastructure engineer", "DevOps/Cloud"),
            ("Cloud Infrastructure Engineer", "DevOps/Cloud"),
            ("Data Center Engineer", "Hardware"),
            ("Datacenter Engineer", "Hardware"),
            ("Data Centre Engineer", "Hardware"),
            ("DATA CENTER ENGINEER", "Hardware"),
        ]
        for title, category in already:
            self.assertTrue(old.search(title), f"expected previous regex to match {title}")
            got = self.assert_kept(title, category)
            if title.lower().startswith("junior"):
                self.assertIn("entry-level", got["notes"])
        # Abbreviation and hyphen were the gaps.
        for title in ("Infra Engineer", "Data-Center Engineer", "Data-Centre Engineer"):
            self.assertIsNone(old.search(title), title)
        self.assert_kept("Infra Engineer", "DevOps/Cloud")
        self.assert_kept("Data-Center Engineer", "Hardware")
        self.assert_kept("Data-Centre Engineer", "Hardware")
        # IT in the title still lands on Support/IT, ahead of the infra/systems labels.
        self.assert_kept("IT Infrastructure Engineer", "Support/IT")
        self.assert_kept("IT Systems Engineer", "Support/IT")
        self.assert_dropped("Senior Systems Engineer", "senior title")
        self.assert_dropped("Staff Infrastructure Engineer", "senior title")
        self.assert_dropped("Lead Data Center Engineer", "senior title")
        self.assert_kept("Datacenter Engineer II", "Hardware")
        self.assert_dropped("Datacenter Engineer III", "senior title")
        self.assert_dropped(
            "Infrastructure Engineer", "experience",
            desc="This role needs 5+ years of experience with Linux.",
        )

    def test_solutions_architect_junior_exception_only(self):
        kept = [
            "Associate Solutions Architect",
            "associate solutions architect",
            "Junior Solutions Architect",
            "Jr. Solutions Architect",
            "Jr Solutions Architect",
            "New Grad Solutions Architect",
            "Early Career Solutions Architect",
            "Entry-Level Solutions Architect",
            "Entry Level Solutions Architect",
            "Apprentice Solutions Architect",
            "Junior Cloud Solutions Architect",
            "Associate Infrastructure Solutions Architect",
            "Associate Technical Solutions Architect",
            "Solutions Architect I",
            "Cloud Solutions Architect I",
            "Associate Solutions Architect II",
            "Solutions Architect, Associate",
            "Solutions Architect (Associate)",
        ]
        for title in kept:
            got = self.assert_kept(title, "Integration/PM")
            self.assertNotRegex(got["notes"], r"0-2|asks 0")
        plain = self.assert_kept("Associate Solutions Architect", "Integration/PM", desc="Join the team.")
        self.assertIn("no years req. found", plain["notes"])
        self.assertIn("entry-level", plain["notes"])
        # A new-grad sentence, or silence on years, does not waive the architect rule.
        for title, desc in (
            ("Solutions Architect", "New grad. No years of experience stated."),
            ("Solutions Architect", "Join the team."),
            ("Cloud Solutions Architect", "0 years of experience required."),
            ("Technical Solutions Architect", "Early career team. No years stated."),
            ("Infrastructure Architect", "Associate-level work. No years stated."),
            ("Cloud Architect", "Junior team. No years stated."),
            ("Enterprise Architect", "No years stated."),
            ("Associate Cloud Architect", "No years stated."),
            ("Senior Solutions Architect", "No years stated."),
            ("Staff Solutions Architect", "No years stated."),
            ("Principal Solutions Architect", "No years stated."),
            ("Lead Solutions Architect", "No years stated."),
            ("Solutions Architect II", "No years stated."),
            ("Senior Associate Solutions Architect", "No years stated."),
            ("Systems Architect", "No years stated."),
        ):
            got, why = fj.evaluate(job(title, desc=desc))
            self.assertIsNone(got, f"{title} kept with {desc}")
            self.assertIn(why, ("senior title", "irrelevant title"), f"{title} -> {why}")
        self.assert_dropped("Solutions Architect", "senior title")
        self.assert_dropped("Senior Solutions Architect", "senior title")
        self.assert_dropped("Cloud Architect", "senior title")
        self.assert_dropped("Infrastructure Architect", "senior title")
        self.assert_dropped("Data Center Architect", "senior title")
        self.assert_dropped("Associate Cloud Architect", "senior title")
        self.assert_dropped(
            "Associate Solutions Architect", "experience",
            desc="Requires 4+ years of experience as a solutions architect.",
        )
        self.assert_dropped("Associate Solutions Architect", "pay", salary="$160,000–$180,000")
        self.assert_dropped("Junior Solutions Architect", "location", location="London, United Kingdom")
        self.assert_dropped("Associate Solutions Architect", "excluded company", company="Jane Street")

    def test_forward_deployed_engineer_stays_out(self):
        infra_desc = (
            "Customer deployment and integration across infrastructure and systems. "
            "No years of experience stated."
        )
        software_desc = (
            "Write production software in Python and deploy it to customer environments. "
            "No years stated."
        )
        for title, desc in (
            ("Forward Deployed Engineer", infra_desc),
            ("Forward Deployed Engineer", software_desc),
            ("Forward-Deployed Engineer", infra_desc),
            ("Forward Deployed Software Engineer", software_desc),
            ("Software Engineer, Forward Deployed", software_desc),
            ("Forward Deployed Developer", software_desc),
            ("Forward Deployed SWE", software_desc),
        ):
            got, why = fj.evaluate(job(title, desc=desc))
            self.assertIsNone(got, f"{title} kept")
            self.assertIn(why, ("irrelevant title", "coding role", "senior title"), f"{title} -> {why}")
        self.assertTrue(fj.coding_excluded("Forward Deployed Software Engineer"))
        self.assertFalse(fj.coding_excluded("Forward Deployed Engineer"))
        self.assert_dropped("Forward Deployed Engineer", "irrelevant title", desc=infra_desc)
        # The qualifying noun is what keeps these, not the forward-deployed words.
        self.assert_kept("Forward Deployed Infrastructure Engineer", "Integration/PM")
        self.assert_kept("Forward Deployed Systems Engineer", "Integration/PM")
        self.assert_kept("Forward Deployed Data Center Engineer", "Integration/PM")
        self.assert_kept("Deployment Engineer", "Integration/PM")
        self.assert_kept("Field Engineer", "Integration/PM")
        self.assert_kept("Infrastructure Engineer", "DevOps/Cloud")


class PayAndRoleQuality(TitleCoverage):

    def test_clinical_and_bare_coordinator_titles_are_dropped(self):
        for title in (
            "Project Coordinator I - Cardiology",
            "Project Coordinator I – Cardiology",
            "Cardiology Project Coordinator",
            "Program Coordinator",
            "Project Coordinator",
            "Project Associate",
            "Oncology Program Coordinator",
        ):
            self.assert_dropped(title, "irrelevant title")
        self.assert_kept("IT Project Coordinator", "Integration/PM")
        self.assert_kept("Technical Program Coordinator", "Integration/PM")
        self.assert_kept("Infrastructure Project Coordinator", "Integration/PM")
        self.assert_kept("Implementation Coordinator", "Integration/PM")

    def test_social_support_is_dropped_customer_support_stays(self):
        self.assert_dropped("Social Support Specialist I", "irrelevant title")
        self.assert_dropped("Community Support Specialist", "irrelevant title")
        self.assert_kept("Associate Customer Support Specialist", "Support/IT")
        self.assert_kept("Customer Support Specialist", "Support/IT")
        self.assert_kept("Technical Support Engineer", "Support/IT")

    def test_equity_only_is_kept_and_labeled_unpaid_is_dropped(self):
        got = self.assert_kept(
            "DevOps Engineer", "DevOps/Cloud",
            desc="THIS IS AN EQUITY (COMPANY SHARES) ROLE ONLY. THERE IS NO BASE SALARY.",
        )
        self.assertEqual(got["salary"], "Equity only")
        got = self.assert_kept(
            "DevOps Engineer", "DevOps/Cloud",
            desc="Bizmoni currently offers ONLY an equity-based compensation model. "
                 "Compensation is provided in company equity.",
        )
        self.assertEqual(got["salary"], "Equity only")
        # An estimated Adzuna figure must not replace the Equity only label.
        got = self.assert_kept(
            "DevOps Engineer", "DevOps/Cloud",
            desc="DevOps Engineer\n$155,319\nper year - estimated\n"
                 "THIS IS AN EQUITY (COMPANY SHARES) ROLE ONLY. THERE IS NO BASE SALARY.",
        )
        self.assertEqual(got["salary"], "Equity only")
        self.assert_dropped(
            "Linux Administrator", "pay",
            desc="This is an unpaid internship-style contributor role.",
        )
        # Salary plus equity remains eligible when the cash floor is under $150K.
        got = self.assert_kept(
            "DevOps Engineer", "DevOps/Cloud",
            salary="$90,000–$120,000",
            desc="Competitive base salary plus equity.",
        )
        self.assertEqual(got["salary"], "$90K–$120K")

    def test_single_and_unformatted_salaries_and_estimated_ignored(self):
        self.assert_dropped("DevOps Engineer", "pay", salary="$151,000")
        self.assert_dropped("DevOps Engineer", "pay", salary="$155K")
        self.assert_dropped(
            "DevOps Engineer", "pay",
            desc="The salary range for the role is $155000 - $175000 annually.",
        )
        got = self.assert_kept(
            "IT Support Technician", "Support/IT",
            desc="The salary range for the role is $66482.07 - $75000 Annually.",
        )
        self.assertEqual(got["salary"], "$66K–$75K")
        got = self.assert_kept(
            "IT Support Technician", "Support/IT",
            desc="Adzuna header\n$155,319\nper year - estimated\n?\n"
                 "The salary range for the role is $66,482.00 - $75,000 Annually.",
        )
        self.assertEqual(got["salary"], "$66K–$75K")
        # Estimated-only pay is treated as unknown, so the lead stays.
        got = self.assert_kept(
            "DevOps Engineer", "DevOps/Cloud",
            desc="DevOps Engineer\n$155,319\nper year - estimated\nFull time role with benefits.",
        )
        self.assertFalse(got["salary"])

    def test_retitled_software_role_and_gigs_are_dropped(self):
        self.assert_dropped(
            "Search Systems Engineer - Expert", "coding role",
            desc="Position: Software Engineer — Agentic Search Systems\n"
                 "Type: Contract\nCompensation: $80–$150 per task",
        )
        self.assert_dropped(
            "Search Systems Engineer - Expert", "pay",
            desc="Contract role. Compensation: $80–$150 per task. Remote.",
        )
        self.assert_dropped(
            "Hardware Expert - Remote", "irrelevant title",
            desc="We are seeking experienced Hardware Engineers to contribute to "
                 "AI training projects focused on complex, real-world engineering challenges.",
        )
        self.assert_kept("Field Service Engineer - Brooklyn NY", "Hardware")
        self.assert_kept("EPM Financial System Administrator", "DevOps/Cloud")




if __name__ == "__main__":
    unittest.main()
