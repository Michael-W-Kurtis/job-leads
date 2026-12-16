"""USAJOBS, Jobs NYC, Himalayas, and cross-source dedup. HTTP is mocked."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj
from sources import himalayas, jobs_nyc, usajobs

TODAY = datetime.now(timezone.utc).date().isoformat()
SECRET = "usajobs-test-key-do-not-log"
EMAIL = "mike@example.com"


def http_error(code, retry_after=None):
    hdrs = {"Retry-After": str(retry_after)} if retry_after is not None else {}
    return urllib.error.HTTPError("https://example.invalid/secret-should-not-log", code, "x", hdrs=hdrs, fp=None)


def lead(**kw):
    row = dict(
        id="j1", title="IT Support Specialist", company="Acme", location="New York, NY",
        url="https://boards.example/jobs/1", posted=TODAY, desc="Help users.", salary="",
        source="Greenhouse", score=5, notes="no years req. found",
    )
    row.update(kw)
    return row


class CanonicalUrl(unittest.TestCase):
    def test_strips_tracking_params_and_trailing_slash(self):
        a = fj.canonical_job_url("https://boards.greenhouse.io/acme/jobs/1/?utm_source=x&gh_src=abc&ok=1")
        b = fj.canonical_job_url("http://Boards.Greenhouse.io/acme/jobs/1?ok=1")
        self.assertEqual(a, b)
        self.assertNotIn("utm_", a)
        self.assertNotIn("gh_src", a)
        self.assertTrue(a.startswith("https://"))

    def test_posting_channel_id_is_not_part_of_the_key(self):
        url = "https://www.usajobs.gov/job/9?PostingChannelID=RESTAPI"
        self.assertNotIn("PostingChannelID", fj.canonical_job_url(url))
        self.assertEqual(fj.canonical_job_url(""), "")
        self.assertEqual(fj.canonical_job_url("/relative"), "")


class Dedupe(unittest.TestCase):
    def test_same_apply_url_keeps_the_higher_score_and_every_source(self):
        hi = lead(id="gh:1", score=9, url="https://boards.example/jobs/1/?utm_source=mail", source="Greenhouse")
        lo = lead(id="usa:1", score=2, url="https://boards.example/jobs/1", source="USAJOBS", company="Other")
        out = fj.dedupe_leads([lo, hi])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "gh:1")
        self.assertEqual(out[0]["sources"], ["Greenhouse", "USAJOBS"])
        self.assertEqual(out[0]["twin_ids"], ["gh:1", "usa:1"])

    def test_fallback_is_company_title_and_location(self):
        a = lead(id="a", url="https://a.example/1", company="Acme", title="NOC Technician", location="Brooklyn, NY")
        b = lead(id="b", url="https://b.example/2", company=" acme ", title="NOC  Technician", location="Brooklyn, NY", source="Adzuna", score=1)
        out = fj.dedupe_leads([a, b])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["sources"], ["Greenhouse", "Adzuna"])

    def test_different_locations_stay_apart_when_urls_differ(self):
        a = lead(id="a", url="https://a.example/1", location="Brooklyn, NY")
        b = lead(id="b", url="https://b.example/2", location="Queens, NY", source="Adzuna")
        self.assertEqual(len(fj.dedupe_leads([a, b])), 2)

    def test_a_shared_url_merges_two_clusters(self):
        a = lead(id="a", score=5, url="https://ex.com/a", company="Acme", title="IT Support Specialist", location="New York, NY")
        b = lead(id="b", score=4, url="https://ex.com/b", company="Beta", title="Site Reliability Engineer",
                 location="Remote, United States", source="Adzuna")
        c = lead(id="c", score=1, url="https://ex.com/a?utm_campaign=z", company="Beta", title="Site Reliability Engineer",
                 location="Remote, United States", source="USAJOBS")
        out = fj.dedupe_leads([b, c, a])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "a")
        self.assertEqual(out[0]["sources"], ["Greenhouse", "Adzuna", "USAJOBS"])

    def test_note_names_the_other_sources(self):
        row = lead(source="Greenhouse", sources=["Greenhouse", "Jobs NYC"])
        self.assertEqual(fj.cross_source_note(row), "also listed on Jobs NYC")
        self.assertEqual(fj.cross_source_note(lead()), "")


class GitOpsTitle(unittest.TestCase):
    def test_gitops_is_devops_cloud(self):
        for title in ("GitOps Engineer", "Git Ops Engineer", "Git-Ops Engineer"):
            kept, why = fj.evaluate(lead(title=title, desc="Run the platform."))
            self.assertIsNotNone(kept, (title, why))
            self.assertEqual(kept["category"], "DevOps/Cloud")


USA_ITEM = {
    "MatchedObjectId": "21947200",
    "MatchedObjectDescriptor": {
        "PositionTitle": "IT SPECIALIST (SYSADMIN)",
        "PositionURI": "https://www.usajobs.gov/job/21947200",
        "ApplyURI": ["https://www.usajobs.gov/job/21947200?PostingChannelID=RESTAPI"],
        "PositionLocationDisplay": "New York, New York",
        "PositionLocation": [{
            "LocationName": "New York, New York", "Latitude": 40.75, "Longitude": -73.98,
        }],
        "OrganizationName": "Department of Example",
        "QualificationSummary": "<p>1 year of experience administering Linux.</p>",
        "PositionRemuneration": [{
            "MinimumRange": "60000", "MaximumRange": "80000", "RateIntervalCode": "PA",
        }],
        "PublicationStartDate": "2026-12-01T00:00:00Z",
        "UserArea": {"Details": {"JobSummary": "Keep the systems up.", "RemoteIndicator": False}},
    },
}


class USAJobs(unittest.TestCase):
    def _env(self, **extra):
        env = {"USAJOBS_EMAIL": EMAIL, "USAJOBS_KEY_PATH": os.path.join(self.tmp, "missing.key")}
        env.update(extra)
        return env

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_skip_when_key_or_email_missing_and_does_not_call(self):
        calls = []
        logs = []
        out = usajobs.fetch_usajobs(get_fn=lambda *a: calls.append(a), log=logs.append, env=self._env())
        self.assertEqual(out["status"], "skipped")
        self.assertEqual(calls, [])
        self.assertIn("API key", out["message"])
        out = usajobs.fetch_usajobs(
            get_fn=lambda *a: calls.append(a), log=logs.append,
            env={"USAJOBS_API_KEY": SECRET, "USAJOBS_KEY_PATH": self._env()["USAJOBS_KEY_PATH"]})
        self.assertIn("USAJOBS_EMAIL", out["message"])
        self.assertNotIn(SECRET, "\n".join(logs))
        self.assertEqual(calls, [])

    def test_env_key_beats_the_file_and_headers_are_set(self):
        path = os.path.join(self.tmp, "USAJOBS.key")
        with open(path, "w", encoding="utf-8") as f:
            f.write("file-key-should-not-win\n")
        seen = []

        def getter(url, headers):
            seen.append((url, headers))
            return {"SearchResult": {"SearchResultItems": [], "UserArea": {"NumberOfPages": "1"}}}

        logs = []
        out = usajobs.fetch_usajobs(
            get_fn=getter, log=logs.append,
            env=self._env(USAJOBS_API_KEY=SECRET, USAJOBS_KEY_PATH=path))
        self.assertEqual(out["status"], "ok")
        self.assertTrue(seen)
        headers = seen[0][1]
        self.assertEqual(headers["Host"], "data.usajobs.gov")
        self.assertEqual(headers["User-Agent"], EMAIL)
        self.assertEqual(headers["Authorization-Key"], SECRET)
        blob = "\n".join(logs)
        self.assertNotIn(SECRET, blob)
        self.assertNotIn(EMAIL, blob)
        urls = [u for u, _h in seen]
        self.assertTrue(any("JobCategoryCode=2210" in u and "LocationName=" in u and "Radius=20" in u for u in urls))
        self.assertTrue(any("JobCategoryCode=0391" in u for u in urls))
        self.assertTrue(any("Keyword=devops" in u and "LocationName=" in u for u in urls))
        remote = [u for u in urls if "RemoteIndicator=True" in u]
        self.assertTrue(remote)
        self.assertTrue(all("LocationName=" not in u for u in remote))

    def test_file_key_is_used_when_env_is_empty(self):
        path = os.path.join(self.tmp, "USAJOBS.key")
        with open(path, "w", encoding="utf-8") as f:
            f.write("  from-file-key \n")
        seen = []

        def getter(url, headers):
            seen.append(headers)
            return {"SearchResult": {"SearchResultItems": [], "UserArea": {"NumberOfPages": "1"}}}

        usajobs.fetch_usajobs(get_fn=getter, log=lambda *_: None, env=self._env(USAJOBS_KEY_PATH=path))
        self.assertEqual(seen[0]["Authorization-Key"], "from-file-key")

    def test_item_maps_and_a_later_failure_keeps_it(self):
        calls = {"n": 0}
        logs = []

        def getter(url, headers):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"SearchResult": {"SearchResultItems": [USA_ITEM], "UserArea": {"NumberOfPages": "1"}}}
            raise http_error(500)

        out = usajobs.fetch_usajobs(get_fn=getter, log=logs.append, env=self._env(USAJOBS_API_KEY=SECRET))
        self.assertEqual(out["status"], "partial")
        self.assertEqual(len(out["jobs"]), 1)
        job = out["jobs"][0]
        self.assertEqual(job["id"], "usajobs:21947200")
        self.assertEqual(job["source"], "USAJOBS")
        self.assertEqual(job["company"], "Department of Example")
        self.assertEqual(job["location"], "New York, New York")
        self.assertEqual(job["posted"], "2026-12-01")
        self.assertEqual(job["salary"], "$60,000–$80,000")
        self.assertIn("Linux", job["desc"])
        self.assertNotIn("<p>", job["desc"])
        self.assertEqual((job["lat"], job["lon"]), (40.75, -73.98))
        self.assertNotIn(SECRET, "\n".join(logs))
        self.assertGreater(calls["n"], 1)

    def test_401_stops_the_source(self):
        calls = {"n": 0}

        def getter(url, headers):
            calls["n"] += 1
            raise http_error(401)

        out = usajobs.fetch_usajobs(get_fn=getter, log=lambda *_: None, env=self._env(USAJOBS_API_KEY=SECRET))
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["jobs"], [])
        self.assertEqual(calls["n"], 1)
        self.assertIn("HTTP 401", out["message"])

    def test_remote_query_marks_the_location(self):
        item = json.loads(json.dumps(USA_ITEM))
        item["MatchedObjectDescriptor"]["PositionLocationDisplay"] = "San Diego, California"
        job = usajobs.usajobs_job(item, force_remote=True)
        self.assertTrue(job["location"].startswith("Remote,"))
        kept, why = fj.evaluate_wide(job)
        self.assertIsNotNone(kept, why)
        self.assertEqual(kept["loc_class"], "Remote")

    def test_list_duties_and_odd_shapes_do_not_raise(self):
        """Fields=full returns MajorDuties as a list. Joining that list used to TypeError."""
        item = json.loads(json.dumps(USA_ITEM))
        desc = item["MatchedObjectDescriptor"]
        desc["UserArea"] = {"Details": {
            "MajorDuties": ["Administer Linux servers.", "Monitor the network."],
            "JobSummary": "Keep the systems up.",
            "KeyRequirements": ["1 year of experience with Linux."],
            "WhoMayApply": {"Name": "United States Citizens", "Code": "15514"},
        }}
        desc["QualificationSummary"] = None
        desc["PositionRemuneration"] = {
            "MinimumRange": 60000, "MaximumRange": 80000,
            "RateIntervalCode": "PA", "Description": "Per Year",
        }
        desc["PositionLocation"] = desc["PositionLocation"][0]
        desc["ApplyURI"] = "https://www.usajobs.gov/job/21947200"
        desc["PublicationStartDate"] = 20261201
        desc["PositionStartDate"] = "2026-12-01T00:00:00Z"
        job = usajobs.usajobs_job(item)
        self.assertIsNotNone(job)
        self.assertIn("Administer Linux servers.", job["desc"])
        self.assertIn("Monitor the network.", job["desc"])
        self.assertIn("1 year of experience with Linux.", job["desc"])
        self.assertNotIn("United States Citizens", job["desc"])
        self.assertEqual(job["posted"], "2026-12-01")
        self.assertEqual(job["salary"], "$60,000–$80,000")
        self.assertEqual(job["url"], "https://www.usajobs.gov/job/21947200")
        self.assertEqual(job["location"], "New York, New York")
        kept, why = fj.evaluate_wide(job)
        self.assertIsNotNone(kept, why)

    def test_fetch_keeps_a_page_of_list_duties(self):
        item = json.loads(json.dumps(USA_ITEM))
        item["MatchedObjectDescriptor"]["UserArea"] = {
            "Details": {"MajorDuties": ["Administer Linux.", "1 year of experience."]}
        }

        def getter(url, headers):
            if "Page=1" in url and "JobCategoryCode=2210" in url and "RemoteIndicator" not in url:
                return {"SearchResult": {"SearchResultItems": [item], "UserArea": {"NumberOfPages": 1}}}
            return {"SearchResult": {"SearchResultItems": [], "UserArea": {"NumberOfPages": 1}}}

        out = usajobs.fetch_usajobs(
            get_fn=getter, log=lambda *_: None, env=self._env(USAJOBS_API_KEY=SECRET))
        self.assertEqual(out["status"], "ok", out.get("message"))
        self.assertEqual([j["id"] for j in out["jobs"]], ["usajobs:21947200"])
        self.assertIn("Administer Linux.", out["jobs"][0]["desc"])

    def test_request_exception_keeps_the_message_and_redacts_the_key(self):
        def getter(url, headers):
            raise TypeError("sequence item 2: expected str instance, list found " + SECRET)

        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            out = usajobs.fetch_usajobs(
                get_fn=getter, log=lambda *_: None, env=self._env(USAJOBS_API_KEY=SECRET))
        self.assertEqual(out["status"], "failed")
        self.assertIn("TypeError: sequence item 2", out["message"])
        self.assertNotIn(SECRET, out["message"])
        logged = err.getvalue()
        self.assertIn("Traceback", logged)
        self.assertIn("TypeError", logged)
        self.assertNotIn(SECRET, logged)

    def test_runner_keeps_the_exception_text_when_the_fetcher_raises(self):
        tmp = tempfile.mkdtemp()
        err = io.StringIO()

        def boom():
            raise TypeError("sequence item 2: expected str instance, list found " + SECRET)

        empty = {"status": "ok", "jobs": []}
        with mock.patch.object(fj, "GREENHOUSE", []), mock.patch.object(fj, "LEVER", []), \
                mock.patch.object(fj, "ASHBY", []), \
                mock.patch.object(fj, "fetch_adzuna", lambda run="nyc": fj.adzuna_result("ok", [], 1, 1)), \
                mock.patch.object(fj, "fetch_usajobs", boom), \
                mock.patch.object(fj, "fetch_jobs_nyc", lambda **k: empty), \
                mock.patch.object(fj, "fetch_himalayas", lambda **k: empty), \
                mock.patch.object(fj, "OUT", os.path.join(tmp, "latest.json")), \
                mock.patch.object(fj, "STATE", os.path.join(tmp, "seen.json")), \
                mock.patch.object(fj, "HERE", tmp), \
                mock.patch.object(fj, "enrich_adzuna_jobs"), \
                mock.patch.object(fj, "apply_hosted_career_urls", lambda leads, **k: {}), \
                mock.patch.object(fj, "annotate_dead_links", lambda leads, **k: leads), \
                mock.patch("sys.stderr", err), \
                mock.patch.dict(os.environ, {
                    "USAJOBS_API_KEY": SECRET, "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "",
                }):
            code = fj.main(["--run", "nyc"])
        stats = json.load(open(os.path.join(tmp, "latest.json")))["stats"]["sources"]["USAJOBS"]
        self.assertEqual(code, 2)
        self.assertEqual(stats["status"], "failed")
        self.assertIn("sequence item 2", stats["message"])
        self.assertNotIn(SECRET, stats["message"])
        logged = err.getvalue()
        self.assertIn("Traceback", logged)
        self.assertNotIn(SECRET, logged)


class JobsNYC(unittest.TestCase):
    def _row(self, **kw):
        row = {
            "job_id": "10", "posting_type": "External", "agency": "OFFICE OF TECHNOLOGY",
            "business_title": "IT Support Specialist", "civil_service_title": "COMPUTER SPECIALIST",
            "career_level": "Entry-Level", "salary_range_from": "50000", "salary_range_to": "60000",
            "salary_frequency": "Annual", "work_location": "1 Centre St",
            "job_description": "<p>Help staff with laptops.</p>",
            "minimum_qual_requirements": "1 year of experience.",
            "posting_date": "2026-12-01T00:00:00.000",
        }
        row.update(kw)
        return row

    def test_external_only_deduped_and_titled(self):
        rows = [
            self._row(posting_type="Internal"),
            self._row(),
            self._row(job_id="11", business_title="Machinist's Helper"),
            self._row(),
            self._row(job_id="12", business_title="Clerk", civil_service_title="SYSTEMS ADMINISTRATOR"),
        ]
        seen = {}

        def getter(url, headers):
            seen["url"] = url
            seen["headers"] = headers
            self.assertNotIn("app_token", url.lower())
            self.assertNotIn("socrata-token", url)
            if "offset=0" in url:
                return rows
            return []

        out = jobs_nyc.fetch_jobs_nyc(
            get_fn=getter, log=lambda *_: None,
            env={"SOCRATA_APP_TOKEN": "socrata-token"})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(seen["headers"].get("X-App-Token"), "socrata-token")
        ids = [j["id"] for j in out["jobs"]]
        self.assertEqual(ids, ["nyc:10", "nyc:12"])
        job = out["jobs"][0]
        self.assertEqual(job["source"], "Jobs NYC")
        self.assertEqual(job["company"], "OFFICE OF TECHNOLOGY")
        self.assertEqual(job["title"], "IT Support Specialist")
        self.assertEqual(job["url"], "https://cityjobs.nyc.gov/job/10")
        self.assertEqual(job["posted"], "2026-12-01")
        self.assertEqual(job["salary"], "$50,000–$60,000")
        self.assertTrue(job["location"].endswith("New York, NY"))
        self.assertIn("Entry-Level", job["desc"])
        self.assertNotIn("<p>", job["desc"])
        # Civil-service title is used when the business title is not a target role.
        self.assertIn("Systems Administrator", out["jobs"][1]["title"])
        kept, why = fj.evaluate(job)
        self.assertIsNotNone(kept, why)
        self.assertEqual(kept["loc_class"], "NYC")

    def test_daily_pay_is_not_an_annual_salary_and_a_borough_is_left_alone(self):
        self.assertEqual(jobs_nyc.nyc_salary(self._row(salary_frequency="Daily", salary_range_from="327.36", salary_range_to="327.36")), "")
        self.assertEqual(jobs_nyc.nyc_location(self._row(work_location="Brooklyn, NY")), "Brooklyn, NY")
        kingston = jobs_nyc.nyc_location(self._row(work_location="71 Smith Avenue, Kingston, Ny"))
        self.assertEqual(kingston, "71 Smith Avenue, Kingston, Ny")
        self.assertEqual(fj.loc_class(kingston), "Upstate")

    def test_no_token_header_when_unset_and_a_failure_is_skipped(self):
        def getter(url, headers):
            self.assertNotIn("X-App-Token", headers)
            raise http_error(503)

        logs = []
        out = jobs_nyc.fetch_jobs_nyc(get_fn=getter, log=logs.append, env={})
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["jobs"], [])
        self.assertNotIn("socrata-token", out["message"])
        self.assertNotIn("secret-should-not-log", "\n".join(logs))

    def test_later_page_failure_keeps_earlier_rows(self):
        def getter(url, headers):
            if "offset=0" in url:
                return [self._row(), self._row(job_id="13", business_title="NOC Technician")]
            raise http_error(500)

        with mock.patch.object(jobs_nyc, "PAGE_SIZE", 2):
            out = jobs_nyc.fetch_jobs_nyc(get_fn=getter, log=lambda *_: None, env={})
        self.assertEqual(out["status"], "partial")
        self.assertEqual(sorted(j["id"] for j in out["jobs"]), ["nyc:10", "nyc:13"])


def him_raw(i, **kw):
    row = {
        "title": "DevOps Engineer",
        "companyName": "Beta",
        "companySlug": "beta",
        "guid": f"https://himalayas.app/companies/beta/jobs/devops-{i}",
        "applicationLink": f"https://himalayas.app/companies/beta/jobs/devops-{i}?utm_source=api",
        "locationRestrictions": ["United States"],
        "seniority": ["Mid-level"],
        "description": "<p>Run the platform. 1 year of experience.</p>",
        "excerpt": "Run the platform.",
        "pubDate": 1797103874,
        "minSalary": 80000,
        "maxSalary": 90000,
        "salaryPeriod": "annual",
        "currency": "USD",
        "employmentType": "Full Time",
    }
    row.update(kw)
    return row


class Himalayas(unittest.TestCase):
    def test_filters_and_mapping(self):
        kept = himalayas.himalayas_job(him_raw(1))
        self.assertEqual(kept["source"], "Himalayas")
        self.assertEqual(kept["location"], "Remote, United States")
        self.assertEqual(kept["company"], "Beta")
        self.assertEqual(kept["salary"], "$80,000–$90,000")
        self.assertEqual(kept["posted"], "2026-12-12")
        self.assertIn("utm_source=api", kept["url"])
        self.assertNotIn("<p>", kept["desc"])
        self.assertIsNone(himalayas.himalayas_job(him_raw(2, locationRestrictions=["Germany"])))
        self.assertIsNone(himalayas.himalayas_job(him_raw(3, seniority=["Senior"])))
        self.assertIsNone(himalayas.himalayas_job(him_raw(4, seniority=["Manager", "Director"])))
        both = himalayas.himalayas_job(him_raw(5, seniority=["Senior", "Mid-level"]))
        self.assertIsNotNone(both)
        world = himalayas.himalayas_job(him_raw(6, locationRestrictions=[]))
        self.assertEqual(world["location"], "Remote")
        self.assertIsNone(himalayas.himalayas_job(him_raw(7, title="Software Engineer")))
        self.assertIsNone(himalayas.himalayas_job(him_raw(8, employmentType="Intern")))
        ireland = himalayas.himalayas_job(him_raw(9, locationRestrictions=["Ireland", "United States"]))
        self.assertEqual(ireland["location"], "Remote, United States")
        evaluated, why = fj.evaluate(kept)
        self.assertIsNotNone(evaluated, why)
        self.assertEqual(evaluated["loc_class"], "Remote")

    def test_search_uses_country_and_worldwide_and_stops_on_a_short_page(self):
        urls = []

        def getter(url, headers):
            urls.append(url)
            qs = parse_qs(urlparse(url).query)
            self.assertEqual(qs["ai_training"], ["hide"])
            self.assertEqual(qs["sort"], ["recent"])
            n = 20 if qs.get("page") == ["1"] else 1
            return {"jobs": [him_raw(f"{qs.get('country', ['ww'])[0]}-{qs['page'][0]}-{i}") for i in range(n)]}

        out = himalayas.fetch_himalayas(
            get_fn=getter, log=lambda *_: None, queries=("devops",), max_pages=3)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(any("country=US" in u for u in urls))
        self.assertTrue(any("worldwide=true" in u for u in urls))
        self.assertTrue(any("page=2" in u for u in urls))
        self.assertFalse(any("page=3" in u for u in urls))
        self.assertGreaterEqual(len(out["jobs"]), 1)
        # Same guid on two passes collapses to one.
        self.assertEqual(len(out["jobs"]), len({j["id"] for j in out["jobs"]}))

    def test_failure_keeps_jobs_already_fetched(self):
        def getter(url, headers):
            if "worldwide=true" in url:
                raise http_error(503)
            return {"jobs": [him_raw(1)]}

        out = himalayas.fetch_himalayas(
            get_fn=getter, log=lambda *_: None, queries=("devops",), max_pages=1)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(len(out["jobs"]), 1)
        self.assertIn("HTTP 503", out["message"])

    def test_429_retries_once(self):
        calls = {"n": 0}
        sleeps = []

        def getter(url, headers):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http_error(429, retry_after=2)
            return {"jobs": [him_raw(1)]}

        out = himalayas.fetch_himalayas(
            get_fn=getter, log=lambda *_: None, sleep_fn=sleeps.append,
            queries=("devops",), max_pages=1)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(sleeps[0], 2.0)
        self.assertEqual(len(out["jobs"]), 1)


class MainWiring(unittest.TestCase):
    def _run(self, run, **patches):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "latest.json")
        state = os.path.join(tmp, "seen.json")
        base = dict(
            GREENHOUSE=["x"], LEVER=[], ASHBY=[],
            gh=lambda tok: patches.get("gh_jobs", []),
            fetch_adzuna=lambda run="nyc": {"status": "skipped", "jobs": [], "calls": 0},
            fetch_usajobs=patches.get("usajobs", lambda: {"status": "skipped", "jobs": []}),
            fetch_jobs_nyc=patches.get("jobs_nyc", lambda: {"status": "skipped", "jobs": []}),
            fetch_himalayas=patches.get("himalayas", lambda: {"status": "skipped", "jobs": []}),
            OUT=out, STATE=state, HERE=tmp,
            apply_hosted_career_urls=lambda leads, **k: {},
            annotate_dead_links=lambda leads, **k: leads,
        )
        ctx = [mock.patch.object(fj, name, value) for name, value in base.items()]
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}), \
                mock.patch("builtins.print"):
            for c in ctx:
                c.start()
            try:
                fj.main(["--run", run])
            finally:
                for c in ctx:
                    c.stop()
        path = out if run == "nyc" else fj.run_paths(run, tmp)[0]
        with open(path) as f:
            return json.load(f)

    def test_one_source_failing_does_not_drop_the_others_and_urls_merge(self):
        shared = "https://boards.example/jobs/9"
        gh_jobs = [lead(
            id="gh:acme:9", url=shared + "?utm_source=gh&gh_src=abc",
            desc="Help users. 1 year of experience required.",
        )]
        usa_jobs = {"status": "ok", "jobs": [lead(
            id="usajobs:9", source="USAJOBS", url=shared + "/",
            company="Acme", desc="Help users. 1 year of experience required.", score=1,
        )]}
        him = {"status": "ok", "jobs": [lead(
            id="him:beta:sre", source="Himalayas", company="Beta", title="Site Reliability Engineer",
            location="Remote, United States", url="https://himalayas.app/companies/beta/jobs/sre?utm_source=api",
            desc="Keep the site up.",
        )]}

        def boom():
            raise RuntimeError("nyc open data down")

        payload = self._run("nyc", gh_jobs=gh_jobs, usajobs=lambda: usa_jobs, jobs_nyc=boom, himalayas=lambda: him)
        ids = sorted(l["id"] for l in payload["leads"])
        self.assertEqual(ids, ["gh:acme:9", "him:beta:sre"])
        merged = next(l for l in payload["leads"] if l["id"] == "gh:acme:9")
        self.assertEqual(merged["sources"], ["Greenhouse", "USAJOBS"])
        self.assertIn("usajobs:9", merged["twin_ids"])
        self.assertIn("also listed on USAJOBS", merged["notes"])
        nyc = payload["stats"]["sources"]["Jobs NYC"]
        self.assertEqual(nyc["status"], "failed")
        self.assertEqual(payload["stats"]["sources"]["Himalayas"]["leads"], 1)
        self.assertEqual(payload["stats"]["sources"]["USAJOBS"]["status"], "ok")

    def test_regional_run_does_not_call_the_new_sources(self):
        called = []

        def mark():
            called.append(1)
            return {"status": "ok", "jobs": []}

        self._run("regional", usajobs=mark, jobs_nyc=mark, himalayas=mark, gh_jobs=[])
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
