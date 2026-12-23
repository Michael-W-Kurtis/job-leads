#!/usr/bin/env python3
import os, sys, unittest, urllib.error
from io import BytesIO
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import fetch_jobs as fj


CURSOR_INDEX_HTML = """
<a href="/careers/field-engineer">Field Engineer</a>
<a href="/careers/field-engineer-life-sciences">Field Engineer, Life Sciences</a>
<a href="/careers/forward-deployed-strategist-london-new-york-ny-remote">FDS London</a>
<a href="/careers/forward-deployed-engineer-australiasingapore">FDE AU/SG</a>
<a href="/careers/marketing-strategy-operations-lead">Mkt</a>
"""

POSTHOG_SITEMAP = """
<url><loc>https://posthog.com/careers/technical-support-engineer</loc></url>
<url><loc>https://posthog.com/careers/site-reliability-engineer-(us-pacific-time)</loc></url>
<url><loc>https://posthog.com/careers/animator-and-motion-graphics-designer</loc></url>
<url><loc>https://posthog.com/careers/product-manager-observability-(ex-founder-or-ex-product-engineer)</loc></url>
"""


class Slugify(unittest.TestCase):
    def test_cursor_examples_from_live_board(self):
        cases = {
            "Field Engineer": "field-engineer",
            "Field Engineer, Life Sciences": "field-engineer-life-sciences",
            "Forward Deployed Strategist (London / New York, NY / Remote)":
                "forward-deployed-strategist-london-new-york-ny-remote",
            "Forward Deployed Engineer (Australia/Singapore)":
                "forward-deployed-engineer-australiasingapore",
            "Marketing Strategy & Operations Lead": "marketing-strategy-operations-lead",
            "Field Engineering - Japan": "field-engineering-japan",
        }
        for title, slug in cases.items():
            self.assertEqual(fj.slugify_cursor(title), slug, title)

    def test_posthog_examples_from_sitemap(self):
        cases = {
            " Technical Support Engineer": "technical-support-engineer",
            "Site Reliability Engineer (US - Pacific time)":
                "site-reliability-engineer-(us-pacific-time)",
            "Animator & Motion Graphics Designer": "animator-and-motion-graphics-designer",
            "Product Manager, Observability (ex-founder or ex-product engineer)":
                "product-manager-observability-(ex-founder-or-ex-product-engineer)",
            "Technical Customer Success Manager - Americas":
                "technical-customer-success-manager-americas",
        }
        for title, slug in cases.items():
            self.assertEqual(fj.slugify_posthog(title), slug, title)


class ExtractAndMatch(unittest.TestCase):
    def test_extract_slugs_from_html_and_sitemap(self):
        self.assertIn("field-engineer-life-sciences", fj.extract_career_slugs(CURSOR_INDEX_HTML))
        self.assertIn("site-reliability-engineer-(us-pacific-time)", fj.extract_career_slugs(POSTHOG_SITEMAP))
        self.assertNotIn("careers", fj.extract_career_slugs('href="/careers"'))

    def test_cursor_title_matches_listed_slug(self):
        slugs = fj.extract_career_slugs(CURSOR_INDEX_HTML)
        self.assertEqual(
            fj.hosted_job_url("cursor", "Field Engineer", slugs),
            "https://cursor.com/careers/field-engineer",
        )
        self.assertEqual(
            fj.hosted_job_url("cursor", "Field Engineer, Life Sciences", slugs),
            "https://cursor.com/careers/field-engineer-life-sciences",
        )
        # Exact match only: a shorter title must not steal a longer sibling slug.
        self.assertNotEqual(
            fj.hosted_job_url("cursor", "Field Engineer", slugs),
            "https://cursor.com/careers/field-engineer-life-sciences",
        )

    def test_unmatched_or_ambiguous_title_falls_back_to_index(self):
        slugs = fj.extract_career_slugs(CURSOR_INDEX_HTML)
        self.assertEqual(
            fj.hosted_job_url("cursor", "Forward Deployed Strategist", slugs),
            "https://cursor.com/careers",
        )
        self.assertEqual(
            fj.hosted_job_url("cursor", "Totally Unknown Role", slugs),
            "https://cursor.com/careers",
        )

    def test_posthog_title_matches_listed_slug(self):
        slugs = fj.extract_career_slugs(POSTHOG_SITEMAP)
        self.assertEqual(
            fj.hosted_job_url("posthog", " Technical Support Engineer", slugs),
            "https://posthog.com/careers/technical-support-engineer",
        )
        self.assertEqual(
            fj.hosted_job_url("posthog", "Site Reliability Engineer (US - Pacific time)", slugs),
            "https://posthog.com/careers/site-reliability-engineer-(us-pacific-time)",
        )

    def test_apply_rewrites_url_but_keeps_id(self):
        pages = {
            "https://cursor.com/careers": CURSOR_INDEX_HTML,
            "https://posthog.com/sitemap/sitemap-0.xml": POSTHOG_SITEMAP,
            "https://posthog.com/careers": "",
        }
        leads = [
            {"id": "ab:cursor:d02cb5cc-496f-4998-80a7-87c20312c82c",
             "title": "Field Engineer, Life Sciences", "company": "Cursor",
             "url": "https://jobs.ashbyhq.com/cursor/d02cb5cc-496f-4998-80a7-87c20312c82c",
             "notes": "no years req. found"},
            {"id": "ab:posthog:db808740-242e-4a40-ad43-d41f26c049d7",
             "title": " Technical Support Engineer", "company": "Posthog",
             "url": "https://jobs.ashbyhq.com/PostHog/db808740-242e-4a40-ad43-d41f26c049d7",
             "notes": "no years req. found"},
        ]
        fj.apply_hosted_career_urls(leads, get_text_fn=pages.__getitem__)
        self.assertEqual(leads[0]["id"], "ab:cursor:d02cb5cc-496f-4998-80a7-87c20312c82c")
        self.assertEqual(leads[0]["url"], "https://cursor.com/careers/field-engineer-life-sciences")
        self.assertEqual(leads[1]["id"], "ab:posthog:db808740-242e-4a40-ad43-d41f26c049d7")
        self.assertEqual(leads[1]["url"], "https://posthog.com/careers/technical-support-engineer")


class FakeResponse:
    def __init__(self, code, url, body=""):
        self.status = code
        self._url = url
        self._body = body.encode("utf-8") if isinstance(body, str) else (body or b"")
    def geturl(self):
        return self._url
    def getcode(self):
        return self.status
    def read(self, n=-1):
        if n is None or n < 0:
            return self._body
        return self._body[:n]
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


def make_urlopen(mapping):
    """mapping[url][method] -> code, (code, body), or Exception instance/class."""
    calls = []
    def urlopen(req, timeout=None):
        url = req.full_url
        method = getattr(req, "get_method", lambda: "GET")()
        calls.append((method, url))
        action = mapping.get(url, {}).get(method, mapping.get(url, {}).get("*", 200))
        body = ""
        final = url
        if isinstance(action, tuple):
            action, extra = action[0], action[1]
            if isinstance(extra, str) and extra.startswith("http"):
                final = extra
            else:
                body = extra
        if isinstance(action, Exception):
            raise action
        if isinstance(action, type) and issubclass(action, Exception):
            raise action()
        if isinstance(action, int) and action >= 400:
            raise urllib.error.HTTPError(url, action, "err", hdrs=None, fp=BytesIO())
        return FakeResponse(action, final, body)
    urlopen.calls = calls
    return urlopen


class LinkCheck(unittest.TestCase):
    def test_404_then_get_200_is_ok(self):
        opener = make_urlopen({"https://ex/job": {"HEAD": 404, "GET": 200}})
        kind, code, _ = fj.link_status("https://ex/job", urlopen=opener)
        self.assertEqual((kind, code), ("ok", 200))

    def test_confirmed_404_is_dead(self):
        opener = make_urlopen({"https://ex/missing": {"HEAD": 404, "GET": 404}})
        kind, code, _ = fj.link_status("https://ex/missing", urlopen=opener)
        self.assertEqual((kind, code), ("dead", 404))

    def test_410_is_dead(self):
        opener = make_urlopen({"https://ex/gone": {"HEAD": 410, "GET": 410}})
        kind, code, _ = fj.link_status("https://ex/gone", urlopen=opener)
        self.assertEqual((kind, code), ("dead", 410))

    def test_403_is_ok_without_get(self):
        opener = make_urlopen({"https://ex/forbid": {"HEAD": 403, "GET": 404}})
        kind, code, _ = fj.link_status("https://ex/forbid", urlopen=opener)
        self.assertEqual((kind, code), ("ok", 403))
        self.assertEqual(opener.calls, [("HEAD", "https://ex/forbid")])

    def test_timeout_is_ok(self):
        opener = make_urlopen({"https://ex/slow": {"HEAD": TimeoutError(), "GET": TimeoutError()}})
        kind, code, _ = fj.link_status("https://ex/slow", urlopen=opener)
        self.assertEqual(kind, "ok")
        self.assertIsNone(code)

    def test_cache_reuses_first_result(self):
        opener = make_urlopen({"https://ex/job": {"HEAD": 200}})
        cache = {}
        a = fj.link_status("https://ex/job", cache=cache, urlopen=opener)
        b = fj.link_status("https://ex/job", cache=cache, urlopen=opener)
        self.assertEqual(a, b)
        # HEAD 200 is followed by GET so a closed-job body can be read.
        self.assertEqual(len(opener.calls), 2)

    def test_dead_link_uses_company_fallback(self):
        leads = [{"id": "ab:cursor:abc", "title": "Field Engineer",
                  "url": "https://jobs.ashbyhq.com/cursor/abc", "notes": "no years req. found"}]
        slugs = {"cursor": {"field-engineer"}}
        def check(url):
            if "ashbyhq.com" in url:
                return ("dead", 404, url)
            return ("ok", 200, url)
        fj.annotate_dead_links(leads, slugs_by_board=slugs, check_fn=check)
        self.assertEqual(leads[0]["url"], "https://cursor.com/careers/field-engineer")
        self.assertNotIn(fj.DEAD_NOTE, leads[0]["notes"])
        self.assertEqual(leads[0]["id"], "ab:cursor:abc")

    def test_dead_link_without_fallback_is_noted_not_dropped(self):
        leads = [{"id": "ab:replit:xyz", "title": "Support Engineer",
                  "url": "https://jobs.ashbyhq.com/replit/xyz", "notes": "asks 2+ yrs"}]
        def check(url):
            return ("dead", 404, url)
        kept = fj.annotate_dead_links(leads, check_fn=check)
        self.assertEqual(len(kept), 1)
        self.assertEqual(leads[0]["url"], "https://jobs.ashbyhq.com/replit/xyz")
        self.assertIn(fj.DEAD_NOTE, leads[0]["notes"])
        self.assertIn("asks 2+ yrs", leads[0]["notes"])

    def test_403_does_not_add_dead_note(self):
        leads = [{"id": "gh:foo:1", "title": "Linux Admin",
                  "url": "https://example.com/job", "notes": "ok"}]
        fj.annotate_dead_links(leads, check_fn=lambda url: ("ok", 403, url))
        self.assertEqual(leads[0]["notes"], "ok")

    def test_soft_404_dice_closed_body_is_dead(self):
        opener = make_urlopen({
            "https://www.dice.com/job-detail/technipros": {
                "HEAD": 200,
                "GET": (200, "Sorry this job is no longer available."),
            }
        })
        kind, code, _ = fj.link_status("https://www.dice.com/job-detail/technipros", urlopen=opener)
        self.assertEqual((kind, code), ("dead", 200))

    def test_soft_404_pwc_closed_body_is_dead(self):
        opener = make_urlopen({
            "https://jobs-us.pwc.com/job/123": {
                "HEAD": 200,
                "GET": (200, "This job is no longer available. This position is no longer accepting applications."),
            }
        })
        kind, code, _ = fj.link_status("https://jobs-us.pwc.com/job/123", urlopen=opener)
        self.assertEqual((kind, code), ("dead", 200))

    def test_live_200_body_is_ok(self):
        opener = make_urlopen({
            "https://ex/job": {
                "HEAD": 200,
                "GET": (200, "Apply now. The hiring team is reviewing applications."),
            }
        })
        kind, code, _ = fj.link_status("https://ex/job", urlopen=opener)
        self.assertEqual((kind, code), ("ok", 200))

    def test_follows_redirect_final_url(self):
        opener = make_urlopen({
            "https://ex/redirect": {
                "HEAD": 200,
                "GET": (200, "https://ex/final"),
            },
            "https://ex/final": {"HEAD": 200, "GET": (200, "Open role")},
        })
        kind, code, final = fj.link_status("https://ex/redirect", urlopen=opener)
        self.assertEqual((kind, code, final), ("ok", 200, "https://ex/final"))

    def test_closed_and_expired_phrases(self):
        for body in (
            "This job is closed.",
            "This position is closed.",
            "This posting has expired.",
            "Sorry this job is no longer available.",
        ):
            self.assertTrue(fj.expired_posting_body(body), body)
        self.assertFalse(fj.expired_posting_body("We are no longer a startup."))
        self.assertFalse(fj.expired_posting_body("Apply before the listing ages out."))


if __name__ == "__main__":
    unittest.main()
