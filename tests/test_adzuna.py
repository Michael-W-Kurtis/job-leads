"""Adzuna source: normalization, credentials skip, and mocked HTTP."""
import os
import sys
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj

SAMPLE = {
    "id": "129698749",
    "title": "Linux Systems Administrator",
    "description": "Manage <b>Linux</b> servers in NYC. 1 year of experience required.",
    "redirect_url": "https://www.adzuna.com/jobs/land/ad/129698749",
    "created": "2026-11-20T18:07:39Z",
    "salary_min": 80000,
    "salary_max": 95000,
    "salary_is_predicted": 0,
    "company": {"display_name": "Example Ops"},
    "location": {"display_name": "New York, New York", "area": ["US", "New York", "New York"]},
}


def sample(**kw):
    raw = dict(SAMPLE)
    raw.update(kw)
    return raw


class Normalize(unittest.TestCase):
    def test_typical_hit_maps_to_common_job_dict(self):
        j = fj.adzuna_job(SAMPLE)
        self.assertEqual(j["id"], "az:129698749")
        self.assertEqual(j["title"], "Linux Systems Administrator")
        self.assertEqual(j["company"], "Example Ops")
        self.assertEqual(j["location"], "New York, New York")
        self.assertEqual(j["url"], "https://www.adzuna.com/jobs/land/ad/129698749")
        self.assertEqual(j["posted"], "2026-11-20")
        self.assertEqual(j["salary"], "$80,000–$95,000")
        self.assertEqual(j["source"], "Adzuna")
        self.assertIn("Linux", j["desc"])
        self.assertNotIn("<b>", j["desc"])

    def test_predicted_salary_is_omitted(self):
        j = fj.adzuna_job(sample(salary_is_predicted="1"))
        self.assertEqual(j["salary"], "")

    def test_missing_company_location_and_salary(self):
        j = fj.adzuna_job(sample(company=None, location={}, salary_min=None, salary_max=None))
        self.assertEqual(j["company"], "")
        self.assertEqual(j["location"], "")
        self.assertEqual(j["salary"], "")
        self.assertEqual(j["id"], "az:129698749")

    def test_single_sided_salary_still_a_range(self):
        j = fj.adzuna_job(sample(salary_max=None))
        self.assertEqual(j["salary"], "$80,000–$80,000")

    def test_normalized_job_passes_existing_filters(self):
        kept, why = fj.evaluate(fj.adzuna_job(SAMPLE))
        self.assertIsNotNone(kept, why)
        self.assertEqual(kept["category"], "Sysadmin/Linux")

    def test_jane_street_and_coding_titles_still_dropped(self):
        js = fj.adzuna_job(sample(company={"display_name": "Jane Street"}, title="Linux Engineer"))
        got, why = fj.evaluate(js)
        self.assertIsNone(got)
        self.assertEqual(why, "excluded company")
        swe = fj.adzuna_job(sample(title="Software Engineer"))
        self.assertIsNone(fj.evaluate(swe)[0])
        devops_swe = fj.adzuna_job(sample(title="DevOps Software Engineer"))
        got, why = fj.evaluate(devops_swe)
        self.assertIsNone(got)
        self.assertEqual(why, "coding role")


class CredentialsAndFetch(unittest.TestCase):
    def test_skip_when_credentials_unset(self):
        logs = []
        calls = []

        def getter(url):
            calls.append(url)
            raise AssertionError("HTTP should not be used when credentials are unset")

        env = {k: v for k, v in os.environ.items() if k not in ("ADZUNA_APP_ID", "ADZUNA_APP_KEY")}
        with mock.patch.dict(os.environ, env, clear=True):
            out = fj.fetch_adzuna(get_fn=getter, log=logs.append, sleep_fn=lambda: None)
        self.assertEqual(out, {"status": "skipped", "jobs": [], "calls": 0})
        self.assertEqual(logs, ["Adzuna skipped: ADZUNA_APP_ID or ADZUNA_APP_KEY is unset"])
        self.assertEqual(calls, [])

    def test_skip_when_only_one_credential_is_set(self):
        logs = []
        with mock.patch.dict(os.environ, {"ADZUNA_APP_ID": "only-id", "ADZUNA_APP_KEY": ""}, clear=False):
            out = fj.fetch_adzuna(get_fn=lambda url: {}, log=logs.append, sleep_fn=lambda: None)
        self.assertEqual(out["status"], "skipped")
        self.assertEqual(out["jobs"], [])
        self.assertTrue(logs and "unset" in logs[0])

    def test_mock_http_normalizes_dedupes_and_builds_query(self):
        urls = []

        def getter(url):
            urls.append(url)
            parsed = urlparse(url)
            qs = parse_qs(parsed.query)
            # Dummy test credentials only — never assert live secret values.
            self.assertEqual(qs.get("app_id"), ["test-id"])
            self.assertEqual(qs.get("app_key"), ["test-key"])
            self.assertEqual(qs.get("results_per_page"), [str(fj.ADZUNA_RESULTS_PER_PAGE)])
            self.assertEqual(qs.get("max_days_old"), [str(fj.ADZUNA_MAX_DAYS_OLD)])
            self.assertEqual(qs.get("category"), ["it-jobs"])
            self.assertTrue(parsed.path.endswith("/jobs/us/search/1"))
            if "where" in qs:
                self.assertEqual(qs.get("where"), [fj.ADZUNA_WHERE])
                self.assertEqual(qs.get("distance"), [str(fj.ADZUNA_DISTANCE_KM)])
            else:
                self.assertNotIn("distance", qs)
                self.assertEqual(qs.get("what_and"), ["remote"])
            return {
                "count": 2,
                "results": [
                    SAMPLE,
                    sample(id="129698749"),  # duplicate of the first hit
                    sample(id="555", title="Cybersecurity Analyst", company={"display_name": "Blue Team"}),
                ],
            }

        with mock.patch.dict(os.environ, {"ADZUNA_APP_ID": "test-id", "ADZUNA_APP_KEY": "test-key"}):
            out = fj.fetch_adzuna(get_fn=getter, log=lambda *_: None, sleep_fn=lambda: None)

        self.assertEqual(out["status"], "ok")
        # Local queries (8, 1 page each here) then a nationwide remote pass (8 more).
        self.assertEqual(out["calls"], 2 * len(fj.ADZUNA_QUERIES))
        self.assertEqual(out["calls"], len(urls))
        self.assertLessEqual(out["calls"], fj.ADZUNA_MAX_CALLS)
        local_urls = [u for u in urls if "where=" in u]
        remote_urls = [u for u in urls if "where=" not in u]
        self.assertEqual(len(local_urls), len(fj.ADZUNA_QUERIES))
        self.assertEqual(len(remote_urls), len(fj.ADZUNA_QUERIES))
        for u in local_urls:
            qs = parse_qs(urlparse(u).query)
            self.assertEqual(qs.get("where"), [fj.ADZUNA_WHERE])
            self.assertEqual(qs.get("distance"), [str(fj.ADZUNA_DISTANCE_KM)])
            self.assertEqual(qs.get("category"), ["it-jobs"])
        # These sample hits are NYC on-site, so the remote pass adds no extra jobs.
        ids = [j["id"] for j in out["jobs"]]
        self.assertEqual(ids.count("az:129698749"), 1)
        self.assertIn("az:555", ids)
        self.assertEqual(out["jobs"][0]["company"], "Example Ops")
        self.assertEqual(out["jobs"][0]["source"], "Adzuna")
        # First query should carry what_or; the URL must not be logged by fetch_adzuna.
        first_qs = parse_qs(urlparse(urls[0]).query)
        self.assertIn("what_or", first_qs)

    def test_http_error_without_jobs_is_failed_and_does_not_log_url(self):
        logs = []

        def getter(url):
            raise urllib_http_error(403)

        import urllib.error
        def urllib_http_error(code):
            return urllib.error.HTTPError("https://example.invalid/secret-should-not-log", code, "no", hdrs=None, fp=None)

        with mock.patch.dict(os.environ, {"ADZUNA_APP_ID": "test-id", "ADZUNA_APP_KEY": "test-key"}):
            out = fj.fetch_adzuna(get_fn=getter, log=logs.append, sleep_fn=lambda: None)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["jobs"], [])
        self.assertEqual(out["calls"], 0)
        self.assertEqual(logs, ["Adzuna request failed: HTTP 403: no"])
        self.assertTrue(all("test-key" not in line and "secret" not in line for line in logs))

    def test_search_url_uses_us_endpoint_and_page_number(self):
        url = fj.adzuna_search_url(2, "test-id", "test-key", {"what": "devops"})
        parsed = urlparse(url)
        self.assertEqual(parsed.netloc, "api.adzuna.com")
        self.assertEqual(parsed.path, "/v1/api/jobs/us/search/2")
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["what"], ["devops"])
        self.assertEqual(qs["app_id"], ["test-id"])


class RemotePass(unittest.TestCase):
    def test_remote_search_url_omits_where_and_distance_and_sets_what_and(self):
        local = fj.adzuna_search_url(1, "test-id", "test-key", {"what": "devops"}, remote=False)
        remote = fj.adzuna_search_url(1, "test-id", "test-key", {"what": "devops"}, remote=True)
        local_qs = parse_qs(urlparse(local).query)
        remote_qs = parse_qs(urlparse(remote).query)
        self.assertEqual(urlparse(local).path, "/v1/api/jobs/us/search/1")
        self.assertEqual(urlparse(remote).path, "/v1/api/jobs/us/search/1")
        self.assertEqual(local_qs.get("where"), [fj.ADZUNA_WHERE])
        self.assertEqual(local_qs.get("distance"), [str(fj.ADZUNA_DISTANCE_KM)])
        self.assertNotIn("what_and", local_qs)
        self.assertNotIn("where", remote_qs)
        self.assertNotIn("distance", remote_qs)
        self.assertEqual(remote_qs.get("what_and"), ["remote"])
        self.assertEqual(remote_qs.get("what"), ["devops"])
        self.assertEqual(remote_qs.get("category"), ["it-jobs"])
        self.assertEqual(local_qs.get("category"), ["it-jobs"])

    def test_remote_pass_keeps_us_remote_drops_others_and_dedupes_local(self):
        urls = []

        def loc(display, *area):
            return {"display_name": display, "area": list(area)}

        local_hit = sample(id="local-1", title="Linux Systems Administrator")
        # Same id returned on the remote pass must be deduped, not double-counted.
        local_again = sample(id="local-1", title="Linux Systems Administrator", location=loc("Remote, United States", "US"))
        us_remote = sample(
            id="us-remote-1",
            title="Remote Linux Systems Administrator",
            location=loc("Remote, United States", "US"),
            description="US-only remote. 1 year of experience required.",
        )
        onsite_nationwide = sample(
            id="onsite-tx",
            title="Linux Systems Administrator",
            location=loc("Austin, TX", "US", "Texas", "Austin"),
            description="On-site in Austin. 1 year of experience required.",
        )
        uk_remote = sample(
            id="uk-remote",
            title="Remote Linux Systems Administrator",
            location=loc("Remote, London, UK", "UK", "London"),
            description="Remote in the United Kingdom. 1 year of experience required.",
        )
        worldwide = sample(
            id="worldwide-remote",
            title="Remote Linux Systems Administrator",
            location=loc("Remote, Global", "World"),
            description="Worldwide remote. 1 year of experience required.",
        )

        def getter(url):
            urls.append(url)
            qs = parse_qs(urlparse(url).query)
            if "where" in qs:
                return {"count": 1, "results": [local_hit]}
            return {
                "count": 5,
                "results": [local_again, us_remote, onsite_nationwide, uk_remote, worldwide],
            }

        with mock.patch.dict(os.environ, {"ADZUNA_APP_ID": "test-id", "ADZUNA_APP_KEY": "test-key"}):
            out = fj.fetch_adzuna(get_fn=getter, log=lambda *_: None, sleep_fn=lambda: None)

        self.assertEqual(out["status"], "ok")
        local_urls = [u for u in urls if "where=" in u]
        remote_urls = [u for u in urls if "where=" not in u]
        self.assertTrue(local_urls and remote_urls)
        self.assertTrue(all("distance=" in u for u in local_urls))
        self.assertTrue(all("distance=" not in u and "where=" not in u for u in remote_urls))
        self.assertTrue(all("what_and=remote" in u for u in remote_urls))
        ids = [j["id"] for j in out["jobs"]]
        self.assertEqual(ids.count("az:local-1"), 1)
        self.assertIn("az:us-remote-1", ids)
        self.assertNotIn("az:onsite-tx", ids)
        self.assertNotIn("az:uk-remote", ids)
        self.assertNotIn("az:worldwide-remote", ids)
        # Local queries still used New York, NY + 50km and were issued first.
        first_qs = parse_qs(urlparse(urls[0]).query)
        self.assertEqual(first_qs.get("where"), [fj.ADZUNA_WHERE])
        self.assertEqual(first_qs.get("distance"), [str(fj.ADZUNA_DISTANCE_KM)])
        self.assertEqual(len(local_urls), len(fj.ADZUNA_QUERIES))


if __name__ == "__main__":
    unittest.main()
