"""Adzuna failure visibility: run status, 429 retry, page note, Telegram line, routine wiring."""
import io
import json
import os
import re
import runpy
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "page"))
import fetch_jobs as fj
import update_canvas as uc

TEMPLATE = (ROOT / "page" / "template.canvas.tsx").read_text()
ENV = {"ADZUNA_APP_ID": "test-id", "ADZUNA_APP_KEY": "test-key"}
PLANNED = 24  # 8 queries x 2 local pages + 8 remote


def http_error(code, retry_after=None):
    hdrs = {"Retry-After": retry_after} if retry_after is not None else None
    return urllib.error.HTTPError("https://example.invalid/secret-should-not-log", code, "x", hdrs=hdrs, fp=None)


def hit(i):
    return {
        "id": str(1000 + i), "title": "Linux Systems Administrator",
        "description": "Manage Linux servers in NYC. 1 year of experience.",
        "redirect_url": f"https://www.adzuna.com/jobs/land/ad/{1000 + i}",
        "created": "2026-11-20T18:07:39Z", "company": {"display_name": f"Co {i}"},
        "location": {"display_name": "New York, New York"},
    }


def page_of(n_results, start):
    return {"count": n_results, "results": [hit(start + k) for k in range(n_results)]}


def run(getter, retry_sleeps=None):
    logs = []
    sleeps = [] if retry_sleeps is None else retry_sleeps
    with mock.patch.dict(os.environ, ENV):
        out = fj.fetch_adzuna(get_fn=getter, log=logs.append, sleep_fn=lambda: None, retry_sleep_fn=sleeps.append)
    return out, logs


class RunStatus(unittest.TestCase):
    def test_clean_run_is_ok_with_no_error_or_message(self):
        n = [0]

        def getter(url):
            n[0] += 1
            return page_of(2, n[0] * 10)

        out, logs = run(getter)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["calls_ok"], 2 * len(fj.ADZUNA_QUERIES))
        self.assertEqual(out["calls_attempted"], out["calls_ok"])
        self.assertEqual(out["calls"], out["calls_ok"])
        self.assertEqual(out["retries"], 0)
        self.assertNotIn("error", out)
        self.assertNotIn("message", out)
        self.assertEqual(out["calls_planned"], PLANNED)
        self.assertTrue(out["jobs"])
        self.assertFalse([l for l in logs if "failed" in l or "partial" in l])

    def test_rate_limited_mid_run_is_partial_and_keeps_jobs(self):
        n = [0]

        def getter(url):
            n[0] += 1
            if n[0] > 12:
                raise http_error(429)
            return page_of(2, n[0] * 10)

        out, logs = run(getter)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["error"], "HTTP 429")
        self.assertEqual(out["calls_ok"], 12)
        self.assertEqual(out["calls_attempted"], 13)
        self.assertEqual(out["retries"], 1)
        self.assertEqual(out["message"], "Adzuna partial: rate-limited after 12 of 24 calls")
        # 8 local calls x 2 jobs; the 4 remote-pass calls only keep US-remote hits (none here)
        self.assertEqual(len(out["jobs"]), 16)
        # the run stops at the first hard failure: 12 ok + failed call + its one retry
        self.assertEqual(n[0], 14)
        self.assertTrue(all("test-key" not in l and "secret" not in l for l in logs))

    def test_failure_in_the_remote_pass_is_partial(self):
        n = [0]

        def getter(url):
            n[0] += 1
            if "where=" not in url:
                raise http_error(503)
            return page_of(1, n[0] * 10)

        out, _ = run(getter)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["error"], "HTTP 503")
        self.assertEqual(out["calls_ok"], len(fj.ADZUNA_QUERIES))
        self.assertEqual(out["message"], f"Adzuna partial: HTTP 503 after {len(fj.ADZUNA_QUERIES)} of 24 calls")

    def test_total_failure_on_first_call_is_failed(self):
        calls = []

        def getter(url):
            calls.append(url)
            raise http_error(401)

        out, logs = run(getter)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["jobs"], [])
        self.assertEqual(out["error"], "HTTP 401")
        self.assertEqual(out["calls_ok"], 0)
        self.assertEqual(out["calls_attempted"], 1)
        self.assertEqual(out["message"], "Adzuna failed: HTTP 401 on first call")
        self.assertEqual(len(calls), 1)  # 401 is never retried and the run stops
        self.assertTrue(all("test-key" not in l and "secret" not in l for l in logs))

    def test_non_http_exception_is_reported_by_type(self):
        def getter(url):
            raise TimeoutError("boom")

        out, _ = run(getter)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["error"], "TimeoutError: boom")
        self.assertEqual(out["message"], "Adzuna failed: TimeoutError: boom on first call")

    def test_malformed_payload_is_failed_not_a_crash(self):
        out, _ = run(lambda url: {"results": 5})
        self.assertEqual(out["status"], "failed")
        self.assertIn("TypeError", out["error"])
        self.assertIn("not iterable", out["error"])

    def test_credentials_unset_is_still_skipped(self):
        env = {k: v for k, v in os.environ.items() if k not in ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            out = fj.fetch_adzuna(get_fn=lambda u: {}, log=lambda *_: None)
        self.assertEqual(out["status"], "skipped")


class RetryOn429(unittest.TestCase):
    def test_one_retry_after_default_wait_then_success_is_ok(self):
        n = [0]

        def getter(url):
            n[0] += 1
            if n[0] == 3:
                raise http_error(429)
            return page_of(1, n[0] * 10)

        sleeps = []
        out, _ = run(getter, sleeps)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["retries"], 1)
        self.assertEqual(sleeps, [fj.ADZUNA_RETRY_WAIT])
        self.assertEqual(out["calls_ok"], out["calls_attempted"])

    def test_retry_wait_is_configurable_and_retry_after_is_honored_when_small(self):
        with mock.patch.dict(os.environ, {"ADZUNA_RETRY_WAIT": "2"}):
            self.assertEqual(fj.adzuna_retry_wait(http_error(429)), 2.0)
            self.assertEqual(fj.adzuna_retry_wait(http_error(429, "7")), 7.0)
            self.assertIsNone(fj.adzuna_retry_wait(http_error(429, "3600")))

    def test_long_retry_after_means_no_retry(self):
        n = [0]

        def getter(url):
            n[0] += 1
            raise http_error(429, "3600")

        sleeps = []
        out, _ = run(getter, sleeps)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["retries"], 0)
        self.assertEqual(n[0], 1)
        self.assertEqual(sleeps, [])

    def test_only_429_is_retried(self):
        for code in (401, 403, 500, 503):
            n = [0]

            def getter(url, code=code):
                n[0] += 1
                raise http_error(code)

            sleeps = []
            out, _ = run(getter, sleeps)
            self.assertEqual(n[0], 1, code)
            self.assertEqual(sleeps, [], code)
            self.assertEqual(out["retries"], 0)

    def test_second_429_fails_the_run_after_exactly_one_retry(self):
        n = [0]

        def getter(url):
            n[0] += 1
            raise http_error(429)

        sleeps = []
        out, _ = run(getter, sleeps)
        self.assertEqual(n[0], 2)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["message"], "Adzuna failed: rate-limited (HTTP 429) on first call")
        self.assertEqual(len(sleeps), 1)

    def test_default_getter_does_not_use_the_three_fold_shared_retry(self):
        with mock.patch.object(fj, "_get", side_effect=http_error(401)) as g, mock.patch.object(fj.time, "sleep") as sl:
            with self.assertRaises(urllib.error.HTTPError):
                fj.adzuna_get("https://example.invalid/x")
        self.assertEqual(g.call_count, 1)
        sl.assert_not_called()


class MainWiring(unittest.TestCase):
    """main() records the status on stats.sources.Adzuna and never crashes."""

    def _main(self, az=None, boom=None):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "latest.json")
        state = os.path.join(tmp, "seen.json")
        fake = mock.Mock(side_effect=boom) if boom else mock.Mock(return_value=az)
        skipped = {"status": "skipped", "jobs": [], "message": "skipped in test"}
        with mock.patch.object(fj, "GREENHOUSE", []), mock.patch.object(fj, "LEVER", []), \
                mock.patch.object(fj, "ASHBY", []), mock.patch.object(fj, "fetch_adzuna", fake), \
                mock.patch.object(fj, "fetch_usajobs", lambda **_k: skipped), \
                mock.patch.object(fj, "fetch_jobs_nyc", lambda **_k: skipped), \
                mock.patch.object(fj, "fetch_himalayas", lambda **_k: skipped), \
                mock.patch.object(fj, "OUT", out), mock.patch.object(fj, "STATE", state), \
                mock.patch.object(fj, "HERE", tmp), mock.patch.object(fj, "enrich_adzuna_jobs"), \
                mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}), \
                mock.patch("builtins.print"):
            fj.main()
        return json.load(open(out))["stats"]

    def test_partial_is_not_reported_as_plain_ok(self):
        az = fj.adzuna_result("partial", [], 13, 12, retries=1, error="HTTP 429")
        st = self._main(az)["sources"]["Adzuna"]
        self.assertEqual(st["status"], "partial")
        self.assertEqual(st["error_code"], "HTTP 429")
        self.assertEqual((st["calls_ok"], st["calls_attempted"], st["calls_planned"]), (12, 13, 24))
        self.assertEqual(st["message"], "Adzuna partial: rate-limited after 12 of 24 calls")
        self.assertEqual(st["boards_ok"], 1)

    def test_failed_counts_as_a_failed_board_with_status(self):
        az = fj.adzuna_result("failed", [], 1, 0, error="HTTP 401")
        stats = self._main(az)
        st = stats["sources"]["Adzuna"]
        self.assertEqual(st["status"], "failed")
        self.assertEqual(st["message"], "Adzuna failed: HTTP 401 on first call")
        self.assertEqual(st["boards_ok"], 0)
        self.assertEqual(stats["boards_failed"], 1)

    def test_clean_and_skipped_have_status_and_no_message(self):
        st = self._main(fj.adzuna_result("ok", [], 16, 16))["sources"]["Adzuna"]
        self.assertEqual(st["status"], "ok")
        self.assertNotIn("message", st)
        st = self._main({"status": "skipped", "jobs": [], "calls": 0})["sources"]["Adzuna"]
        self.assertEqual(st["status"], "skipped")
        self.assertEqual(st["skipped"], "credentials unset")

    def test_unexpected_exception_in_fetch_adzuna_does_not_crash_the_pipeline(self):
        st = self._main(boom=ValueError("bad"))["sources"]["Adzuna"]
        self.assertEqual(st["status"], "failed")
        self.assertEqual(st["error_code"], "ValueError: bad")


def stats_with(status=None, message=None, error=None):
    info = {"boards_ok": 1, "postings": 3}
    if status:
        info["status"] = status
    if message:
        info["message"] = message
    if error:
        info["error"] = error
    return {"sources": {"Greenhouse": {"boards_ok": 1, "postings": 1}, "Adzuna": info}, "rejected": {}}


def build(stats, src=TEMPLATE, label="Nov 28, 2026, 10:00 AM ET"):
    displayed = [dict(title="Linux Admin 1", company="Co 1", loc_class="NYC", location="New York, NY",
                      url="https://example.com/j1", posted="2026-11-28", salary="", notes="n",
                      category="Sysadmin/Linux", new=True, source="Greenhouse", score=5)]
    return uc.build_updated_source(src, displayed, label, "2026-11-28", stats)


class PageNote(unittest.TestCase):
    def test_partial_note_is_first_thing_inside_page_above_every_section(self):
        out = build(stats_with("partial", "Adzuna partial: rate-limited after 12 of 24 calls"))
        self.assertIn("Adzuna partial: rate-limited after 12 of 24 calls", out)
        note = out.index("Adzuna partial: rate-limited")
        self.assertLess(out.index("<Page "), note)
        self.assertLess(note, out.index("<Section"))
        self.assertNotIn("Adzuna partial", out[out.index('columns={["Source"'):][:400])

    def test_failed_note(self):
        out = build(stats_with("failed", "Adzuna failed: HTTP 401 on first call"))
        self.assertIn("Adzuna failed: HTTP 401 on first call", out)
        self.assertLess(out.index("Adzuna failed"), out.index("<Section"))

    def test_clean_skipped_and_legacy_runs_show_nothing(self):
        for st in (stats_with("ok"), stats_with("skipped"), stats_with(None)):
            out = build(st)
            self.assertNotIn("adzuna-note", out)
            self.assertNotIn("⚠", out)

    def test_clean_run_removes_a_note_left_by_an_earlier_run(self):
        bad = build(stats_with("partial", "Adzuna partial: rate-limited after 12 of 24 calls"))
        self.assertIn("adzuna-note:start", bad)
        good = build(stats_with("ok"), src=bad, label="Nov 29, 2026, 10:00 AM ET")
        self.assertNotIn("adzuna-note", good)
        self.assertNotIn("rate-limited", good)

    def test_note_is_replaced_not_duplicated(self):
        a = build(stats_with("partial", "Adzuna partial: rate-limited after 12 of 24 calls"))
        b = build(stats_with("failed", "Adzuna failed: HTTP 401 on first call"), src=a, label="Nov 29, 2026, 10:00 AM ET")
        self.assertEqual(b.count("adzuna-note:start"), 1)
        self.assertIn("HTTP 401", b)
        self.assertNotIn("rate-limited", b)

    def test_fallback_text_when_message_missing(self):
        out = build(stats_with("failed", error="HTTP 500"))
        self.assertIn("Adzuna failed: HTTP 500", out)

    def test_hostile_text_is_a_safe_js_string(self):
        out = build(stats_with("failed", 'Adzuna failed: </div>{x}"\' on first call'))
        m = re.search(r"\{(\"⚠ [^\n]*\")\}</div>", out)
        self.assertIsNotNone(m)
        self.assertIn("on first call", json.loads(m.group(1)))

    def test_note_adds_only_a_few_hundred_characters(self):
        base = len(build(stats_with("ok")))
        noted = len(build(stats_with("partial", "Adzuna partial: rate-limited after 12 of 24 calls")))
        self.assertLess(noted - base, 500)


class TelegramLine(unittest.TestCase):
    def _post(self, stats):
        tmp = tempfile.mkdtemp()
        Path(tmp, ".channel_id").write_text("123")
        lead = dict(title="Linux Admin", company="Acme", url="https://example.com/1", loc_class="NYC",
                    salary="", category="Sysadmin/Linux", score=5, new=True)
        Path(tmp, "latest.json").write_text(json.dumps({"stats": stats, "leads": [lead]}))
        script = Path(tmp, "tg_jobs.py")
        script.write_text((ROOT / "tg_jobs.py").read_text())
        sent = []

        def fake_urlopen(url, data=None, timeout=None):
            sent.append(data.decode())
            return io.BytesIO(b'{"ok": true}')

        from urllib.parse import parse_qs
        with mock.patch.dict(os.environ, {"TELEGRAM_JOBLEADS_BOT_TOKEN": "t"}), \
                mock.patch.object(sys, "argv", ["tg_jobs.py", "--page", "https://example.com/p"]), \
                mock.patch("urllib.request.urlopen", fake_urlopen), mock.patch("builtins.print"):
            runpy.run_path(str(script), run_name="__main__")
        return [parse_qs(s)["text"][0] for s in sent]

    def test_partial_adds_one_compact_line_in_the_header(self):
        msgs = self._post(stats_with("partial", "Adzuna partial: rate-limited after 12 of 24 calls"))
        self.assertEqual(len(msgs), 1)
        lines = msgs[0].split("\n")
        warn = [l for l in lines if "Adzuna" in l]
        self.assertEqual(warn, ["\u26a0\ufe0f Adzuna partial: rate-limited after 12 of 24 calls"])
        self.assertLess(lines.index(warn[0]), 4)  # in the header, before the first lead

    def test_failed_adds_line(self):
        msgs = self._post(stats_with("failed", "Adzuna failed: HTTP 401 on first call"))
        self.assertIn("Adzuna failed: HTTP 401 on first call", msgs[0])

    def test_ok_skipped_and_legacy_add_nothing(self):
        for st in (stats_with("ok"), stats_with("skipped"), stats_with(None)):
            self.assertNotIn("Adzuna", self._post(st)[0])

    def test_message_is_html_escaped(self):
        msgs = self._post(stats_with("failed", "Adzuna failed: <b>&x on first call"))
        self.assertIn("&lt;b&gt;&amp;x", msgs[0])


class DailyRoutine(unittest.TestCase):
    TS = (ROOT / "page" / "daily_routine_cell.ts").read_text()

    def test_summary_reads_status_not_just_presence(self):
        self.assertEqual(self.TS.count("'adzuna_status'"), 2)
        self.assertIn("adzuna_message", self.TS)

    def test_partial_or_failed_takes_the_missing_credentials_path(self):
        i = self.TS.index('summary.adzuna_status === "partial"')
        block = self.TS[i:i + 600]
        self.assertIn('summary.adzuna_status === "failed"', block)
        self.assertIn("adzunaSkipped = true", block)
        self.assertIn('rec.adzuna = "skipped"', block)  # -> notify path -> "skipped-notified"
        self.assertIn("adzunaDegraded", self.TS)
        self.assertIn("failures.push(redact(adzunaDegraded))", self.TS)

    def test_status_ok_path_is_unchanged(self):
        self.assertIn('rec.adzuna = "ok"', self.TS)
        self.assertIn('"Adzuna was skipped (keys file missing or Adzuna did not run)"', self.TS)

    def test_python_summary_snippets_match_what_fetch_writes(self):
        stats = {"sources": {"Adzuna": {"status": "partial", "message": "m"}}, "run_at": "x"}
        s = stats
        got = {"adzuna": "Adzuna" in (s.get("sources") or {}),
               "adzuna_status": ((s.get("sources") or {}).get("Adzuna") or {}).get("status"),
               "adzuna_message": ((s.get("sources") or {}).get("Adzuna") or {}).get("message")}
        self.assertEqual(got, {"adzuna": True, "adzuna_status": "partial", "adzuna_message": "m"})


if __name__ == "__main__":
    unittest.main()
