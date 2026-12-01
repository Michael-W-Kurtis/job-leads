"""Experience-cap parsing, including titles, 2+/2-4 ranges (kept), and Adzuna typography."""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


def job(title, **kw):
    today = datetime.now(timezone.utc).date().isoformat()
    base = dict(
        id="t1", title=title, company="Example", location="New York, NY",
        url="https://example.com/j", posted=today, desc="Join the team.",
        salary="", source="Greenhouse",
    )
    base.update(kw)
    return base


class YearsReq(unittest.TestCase):
    def test_title_6_to_9_years_exp_is_over_cap(self):
        over, label = fj.years_req("Cybersecurity Contractor: 6-9 years Exp", "Remote contract.")
        self.assertEqual(over, 6)
        self.assertIsNone(label)

    def test_spaced_hyphen_2_5_years_of_experience(self):
        self.assertEqual(
            fj.years_req("Release Engineer", "2 5 years of experience in Release Engineering, DevOps."),
            (None, "asks 2–5 yrs"),
        )
        self.assertEqual(
            fj.years_req("Release Engineer", "2-5 years of experience in Release Engineering."),
            (None, "asks 2–5 yrs"),
        )

    def test_minimum_of_two_or_less_is_kept(self):
        cases = (
            ("1-3 years of experience", "asks 1–3 yrs"),
            ("2+ years of experience", "asks 2+ yrs"),
            ("2-4 years of experience", "asks 2–4 yrs"),
            ("2–4 years of experience in implementations.", "asks 2–4 yrs"),
            ("requires 2-4 years", "asks 2–4 yrs"),
            ("at least 2 years of experience", "asks 2+ yrs"),
        )
        for desc, label in cases:
            over, got = fj.years_req("Embedded Implementation Consultant", desc)
            self.assertIsNone(over, desc)
            self.assertEqual(got, label, desc)

    def test_minimum_above_two_is_dropped(self):
        for desc in (
            "3+ years of experience operating Linux.",
            "3-5 years of experience.",
            "3–5 years of experience in implementations.",
            "minimum of 3 years of experience",
        ):
            over, label = fj.years_req("QA Engineer", desc)
            self.assertIsNotNone(over, desc)
            self.assertIsNone(label, desc)

    def test_minimum_of_three_and_at_least_three(self):
        self.assertIsNotNone(fj.years_req("QA Engineer", "minimum of 3 years of experience")[0])
        self.assertIsNotNone(fj.years_req("QA Engineer", "We need at least three years of experience in testing.")[0])
        self.assertIsNotNone(fj.years_req("SRE", "Candidates need 3+ years of experience operating Linux.")[0])

    def test_eligible_zero_to_two_and_plain_two(self):
        self.assertEqual(fj.years_req("Linux Admin", "1-2 years of experience"), (None, "asks 1–2 yrs"))
        self.assertEqual(fj.years_req("Linux Admin", "2 years of experience"), (None, "asks 2 yrs"))
        self.assertEqual(fj.years_req("Linux Admin", "0-2 years of experience"), (None, "asks 0–2 yrs"))
        self.assertEqual(fj.years_req("Linux Admin", "up to 2 years of experience"), (None, "asks up to 2 yrs"))
        self.assertEqual(fj.years_req("Linux Admin", "1+ years of experience"), (None, "asks 1+ yrs"))

    def test_preferred_only_years_are_ignored(self):
        over, label = fj.years_req("Release Engineer", "4 years of experience preferred, not required.")
        self.assertIsNone(over)
        self.assertIsNone(label)

    def test_preferred_in_a_later_sentence_does_not_hide_required_two_plus(self):
        over, label = fj.years_req(
            "Test Engineer",
            "2+ years of experience is enough. 5+ years of experience preferred.",
        )
        self.assertIsNone(over)
        self.assertEqual(label, "asks 2+ yrs")

    def test_later_preferred_heading_does_not_hide_required_seven_plus(self):
        # Flattened ATS text: list items have no periods, so the next "." is
        # far below a Preferred Qualifications heading (Anthropic Controls Engineer).
        desc = (
            "Define network topology, redundancy, and high-availability requirements "
            "for control nodes and servers. Responsibilities include design work "
            "Minimum Qualifications Bachelor's degree in Engineering (Electrical, "
            "Controls, Mechanical, Computer) or equivalent practical experience "
            "7+ years of experience in control systems design and implementation "
            "for industrial automation, building automation, or datacenter systems "
            "Deep familiarity with industrial communication protocols: BACnet, "
            "Modbus TCP/IP, OPC-UA, MQTT, SNMP, Ethernet-IP Experience with "
            "instrumentation selection, control panel design, and control system "
            "integration Working knowledge of network architecture including "
            "subnets, VLANs, firewall rules, and IP management Strong documentation "
            "skills and ability to work effectively in cross-functional teams "
            "Preferred Qualifications 10+ years in datacenter, critical facilities, "
            "or mission-critical infrastructure environments Experience with liquid "
            "cooling systems including CDUs. Benefits follow."
        )
        over, label = fj.years_req("Data Center Controls Engineer", desc)
        self.assertEqual(over, 7)
        self.assertIsNone(label)

    def test_required_low_years_kept_when_preferred_section_is_higher(self):
        desc = (
            "Minimum Qualifications 1-2 years of experience in systems administration "
            "and Linux. Preferred Qualifications 5+ years in datacenter environments."
        )
        over, label = fj.years_req("Linux Admin", desc)
        self.assertIsNone(over)
        self.assertEqual(label, "asks 1–2 yrs")


class FlaggedPostings(unittest.TestCase):
    def test_conexess_cybersecurity_contractor_dropped_from_title(self):
        got, why = fj.evaluate(job(
            "Cybersecurity Contractor: 6-9 years Exp",
            company="Conexess Group", source="Adzuna",
            desc="Fully remote 12-month contract.",
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")

    def test_ova_release_engineer_2_5_is_kept(self):
        got, why = fj.evaluate(job(
            "Release Engineer", company="Ova Technologies", source="Adzuna",
            desc="2 5 years of experience in Release Engineering, DevOps, Build Engineering.",
        ))
        self.assertIsNotNone(got, why)
        self.assertIn("asks 2–5 yrs", got["notes"])

    def test_brex_embedded_implementation_2_4_is_kept(self):
        got, why = fj.evaluate(job(
            "Embedded Implementation Consultant", company="Brex",
            source="Greenhouse", salary="$119,000–$182,000",
            desc="This role requires 2-4 years of experience in customer implementations.",
        ))
        self.assertIsNotNone(got, why)
        self.assertIn("asks 2–4 yrs", got["notes"])

    def test_anthropic_controls_engineer_greenhouse_html_is_experience(self):
        # boards-api.greenhouse.io returns job content with escaped tags (&lt;p&gt;).
        raw = (
            "&lt;h2 class=&quot;heading&quot;&gt;&lt;strong&gt;Minimum Qualifications"
            "&lt;/strong&gt;&lt;/h2&gt;&lt;ul&gt;&lt;li&gt;&lt;p&gt;Bachelor's degree "
            "in Engineering (Electrical, Controls, Mechanical, Computer) or equivalent "
            "practical experience&lt;/p&gt;&lt;/li&gt;&lt;li&gt;&lt;p&gt;7+ years of "
            "experience in control systems design and implementation for industrial "
            "automation, building automation, or datacenter systems&lt;/p&gt;&lt;/li&gt;"
            "&lt;li&gt;&lt;p&gt;Deep familiarity with industrial communication protocols: "
            "BACnet, Modbus TCP/IP, OPC-UA&lt;/p&gt;&lt;/li&gt;&lt;/ul&gt;"
            "&lt;h2 class=&quot;heading&quot;&gt;&lt;strong&gt;Preferred Qualifications"
            "&lt;/strong&gt;&lt;/h2&gt;&lt;ul&gt;&lt;li&gt;&lt;p&gt;10+ years in "
            "datacenter, critical facilities, or mission-critical infrastructure "
            "environments&lt;/p&gt;&lt;/li&gt;&lt;/ul&gt;"
        )
        desc = fj.strip(raw)
        self.assertIn("7+ years of experience", desc)
        self.assertIn("\n", desc)
        got, why = fj.evaluate(job(
            "Data Center Controls Engineer",
            company="Anthropic",
            location="Remote-Friendly (Travel Required) | San Francisco, CA",
            source="Greenhouse",
            desc=desc,
        ))
        self.assertIsNone(got)
        self.assertEqual(why, "experience")


class AdzunaFullText(unittest.TestCase):
    HTML = """
    <html><body><div class="ui-adp-content">
    <p>Release Engineer</p>
    <p>$86,266</p>
    <p>per year - estimated</p>
    <p>Job Description</p>
    <p>2 5 years of experience in Release Engineering, DevOps.</p>
    <p>The salary range is $90,000–$110,000 per year.</p>
    <p>Stats for this job</p>
    <p>Similar jobs</p>
    <p>Systems Integration Contractor: 10 years (Expert)</p>
    </div></body></html>
    """

    def test_html_headers_include_accept_language(self):
        # A bare User-Agent is answered 403; these headers are required.
        self.assertIn("Accept-Language", fj.ADZUNA_HTML_HEADERS)
        self.assertIn("Accept", fj.ADZUNA_HTML_HEADERS)

    def test_extract_drops_similar_jobs_and_estimated_widget(self):

        text = fj.extract_adzuna_details_text(self.HTML)
        self.assertIn("2 5 years of experience", text)
        self.assertIn("$90,000–$110,000", text)
        self.assertNotIn("10 years (Expert)", text)
        self.assertNotIn("Stats for this job", text)
        self.assertNotIn("Similar jobs", text)

    def test_enrich_then_evaluate_keeps_ova_and_parses_salary(self):
        j = job(
            "Release Engineer", company="Ova Technologies", source="Adzuna",
            id="az:5978696559", desc="We are seeking a Release Engineer.",
        )
        kept, why = fj.evaluate(dict(j))
        self.assertIsNotNone(kept, why)
        fj.enrich_adzuna_jobs(
            [j], get_text_fn=lambda url: self.HTML,
            use_disk=False, sleep_fn=lambda: None, cache={},
        )
        self.assertFalse(j.get("desc_truncated"))
        self.assertIn("2 5 years", j["desc"])
        self.assertTrue(j["salary"].startswith("$90,000"))
        got, why = fj.evaluate(j)
        self.assertIsNotNone(got, why)
        self.assertIn("asks 2–5 yrs", got["notes"])

    def test_enrich_marks_truncated_when_fetch_fails_and_skips_http_when_cached(self):
        j = job("Release Engineer", source="Adzuna", id="az:1", desc="A short snippet.")
        calls = []

        def getter(url):
            calls.append(url)
            raise TimeoutError("nope")

        cache = {}
        fj.enrich_adzuna_jobs(
            [j], get_text_fn=getter, use_disk=False, sleep_fn=lambda: None, cache=cache,
        )
        self.assertTrue(j.get("desc_truncated"))
        self.assertEqual(len(calls), 1)
        # Second enrich with the same cache must not hit the network again.
        j2 = job("Release Engineer", source="Adzuna", id="az:1", desc="A short snippet.")
        fj.enrich_adzuna_jobs(
            [j2], get_text_fn=getter, use_disk=False, sleep_fn=lambda: None, cache=cache,
        )
        self.assertEqual(len(calls), 1)
        kept, why = fj.evaluate(j)
        self.assertIsNotNone(kept, why)
        self.assertIn("description truncated", kept["notes"])

    def test_enrich_cap_marks_overflow_truncated_without_fetch(self):
        jobs = [
            job("Release Engineer", source="Adzuna", id=f"az:{i}", desc="Seeking a release engineer.", score=10 - i)
            for i in range(3)
        ]
        calls = []
        fj.enrich_adzuna_jobs(
            jobs, get_text_fn=lambda url: calls.append(url) or self.HTML,
            use_disk=False, sleep_fn=lambda: None, cache={}, limit=1,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(sum(1 for j in jobs if j.get("desc_truncated")), 2)


class NetworkingTitles(unittest.TestCase):
    def test_network_and_noc_titles_are_kept_and_noc_gets_fit_bump(self):
        for title, category in (
            ("Network Engineer", "Networking"),
            ("Network Administrator", "Networking"),
            ("Network Technician", "Networking"),
            ("Network Analyst", "Networking"),
            ("Jr. Network Specialist", "Networking"),
            ("Cloud Network Engineer", "Networking"),
            ("Network Support Engineer", "Networking"),
            ("NOC Technician", "Networking"),
            ("NOC Engineer", "Networking"),
            ("NOC Analyst", "Networking"),
            ("Network Operations Engineer", "Networking"),
            ("Network Operations Center Analyst", "Networking"),
        ):
            got, why = fj.evaluate(job(title))
            self.assertIsNotNone(got, f"{title} rejected as {why}")
            self.assertEqual(got["category"], category, title)
        noc, _ = fj.evaluate(job("NOC Technician"))
        # FIT bump of 2 plus recency of a same-day posting (2). No years bonus.
        self.assertGreaterEqual(noc["score"], 4)
        self.assertTrue(fj.FIT_RE.search("NOC Technician"))
        # Network-on-Chip hardware design is not a NOC operations role.
        got, why = fj.evaluate(job("RTL Design Engineer, Networking / NoC"))
        self.assertIsNone(got)
        self.assertEqual(why, "irrelevant title")
        # A real NOC ops title is still kept.
        self.assertIsNotNone(fj.evaluate(job("NOC Network Security Engineer"))[0])


class WidenedYearsPhrases(unittest.TestCase):
    def test_years_in_across_supporting_building(self):
        self.assertEqual(fj.years_req("Analyst", "- 5+ years in analytics, strategy and operations")[0], 5)
        self.assertEqual(fj.years_req("SRE", "Have 5+ years across infrastructure engineering, SRE, or platform.")[0], 5)
        self.assertEqual(fj.years_req("Support Engineer", "You've spent 3+ years supporting enterprise customers.")[0], 3)
        self.assertEqual(fj.years_req("Engineer", "3+ years building production services in Go.")[0], 3)
        self.assertEqual(fj.years_req("Support Engineer", "3+ years under your belt with Linux, Docker and Kubernetes.")[0], 3)

    def test_bullet_start_without_the_word_experience(self):
        over, label = fj.years_req("QA Engineer", "Requirements:\n- 3+ years in software quality assurance")
        self.assertEqual(over, 3)
        self.assertIsNone(label)

    def test_ideally_is_preferred(self):
        over, label = fj.years_req(
            "Platform Engineer",
            "Proficient in TypeScript and/or Go, ideally with 5+ years building production services.",
        )
        self.assertIsNone(over)
        self.assertIsNone(label)
        # "ideally" later in the bullet (workplace, not the years) does not hide a required ask.
        over, label = fj.years_req(
            "Platform Engineer",
            "Have 5+ years across infrastructure engineering, SRE, or platform, ideally at a SaaS company.",
        )
        self.assertEqual(over, 5)
        self.assertIsNone(label)

    def test_years_in_a_row_is_not_an_ask(self):
        over, label = fj.years_req(
            "Security Engineer, Threat Intelligence",
            "We've earned a spot on the Forbes Cloud 100 for four years in a row and teamed up with partners.",
        )
        self.assertIsNone(over)
        self.assertIsNone(label)

    def test_lieu_of_degree_is_not_a_years_ask(self):
        over, label = fj.years_req(
            "Junior Database Engineer",
            "Bachelor's degree in a technical discipline, or five years of database engineering experience in lieu of the degree.",
        )
        self.assertIsNone(over)
        self.assertIsNone(label)
        over, label = fj.years_req(
            "Systems Administrator",
            "A bachelor's degree, or 4 years of experience instead of a degree.",
        )
        self.assertIsNone(over)
        self.assertIsNone(label)
        # A real years ask still counts when a degree is also required.
        self.assertEqual(
            fj.years_req("SRE", "3+ years of experience required. Bachelor's degree in CS required.")[0],
            3,
        )

    def test_benefits_and_company_age_are_still_ignored(self):
        self.assertEqual(
            fj.years_req("Support Specialist", "Paid month off after 4 years & every 2 years thereafter"),
            (None, None),
        )
        self.assertEqual(
            fj.years_req("Engineer", "We've been automating processes for more than 25 years and have proven expertise."),
            (None, None),
        )


class CareerpilotFeed(unittest.TestCase):
    def _job(self, **kw):
        j = job("Business Systems Analyst", source="Adzuna", id="az:1", company="Aramco",
                salary=kw.pop("salary", "$125,000–$175,000"), desc=kw.pop("desc", "Analyze enterprise systems."))
        j.update(kw)
        return j

    def test_high_salary_careerpilot_ad_without_years_is_dropped(self):
        j = self._job(adzuna_source_id="518836")
        got, why = fj.evaluate(j)
        self.assertIsNone(got)
        self.assertEqual(why, "experience")
        self.assertTrue(fj.careerpilot_hidden_experience(j, j["title"], j["desc"]))

    def test_salary_below_floor_and_entry_level_stay(self):
        low = self._job(company="Hunter Douglas", title="EPM Financial System Administrator",
                        salary="$115,000–$145,000", adzuna_source_id="518836")
        got, why = fj.evaluate(low)
        self.assertIsNotNone(got, why)
        year_up = self._job(company="Year Up United", title="Entry-Level Desktop Support Trainee",
                            salary="$125,000–$140,000", adzuna_source_id="518836",
                            desc="Paid training program for new grads.")
        got, why = fj.evaluate(year_up)
        self.assertIsNotNone(got, why)
        synnex = self._job(company="TD Synnex", title="Field IT Support Technician",
                           salary="$70,000–$95,000", adzuna_source_id="518837")
        got, why = fj.evaluate(synnex)
        self.assertIsNotNone(got, why)

    def test_other_source_ids_are_untouched(self):
        j = self._job(adzuna_source_id="504423", salary="$125,000–$140,000")
        got, why = fj.evaluate(j)
        self.assertIsNotNone(got, why)

    def test_extract_source_id_from_details_html(self):
        html = '<script>{"source_id": "518836", "ad_id": "1"}</script>'
        self.assertEqual(fj.extract_adzuna_source_id(html), "518836")
        self.assertIsNone(fj.extract_adzuna_source_id("<p>no id</p>"))

    def test_enrich_default_fetches_every_job(self):
        jobs = [
            job("Release Engineer", source="Adzuna", id=f"az:{i}", desc="Seeking a release engineer.", score=10 - i)
            for i in range(3)
        ]
        calls = []
        fj.enrich_adzuna_jobs(
            jobs, get_text_fn=lambda url: calls.append(url) or self._html(),
            use_disk=False, sleep_fn=lambda: None, cache={},
        )
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(j.get("desc_truncated") is False for j in jobs))

    def _html(self):
        return AdzunaFullText.HTML


if __name__ == "__main__":
    unittest.main()
