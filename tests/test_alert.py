"""NY Metro source-problem Telegram alerts and exit codes. HTTP is mocked."""
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

import fetch_jobs as fj

TOKEN = "123456:ABC-DEF_test-token"
CHAT = "4242"


def ok_body(url, data, timeout):
    return b'{"ok": true}'


def stats_with(**sources):
    return {
        "run": "nyc",
        "label": "NYC Metro + Remote",
        "leads": 12,
        "new": 3,
        "sources": sources,
    }


class Problems(unittest.TestCase):
    def test_failed_partial_and_credential_skips_alert_a_clean_run_does_not(self):
        problems = fj.source_problems(stats_with(
            Greenhouse={"boards_ok": 1, "postings": 4, "leads": 1},
            Adzuna={"status": "skipped", "skipped": "credentials unset"},
            USAJOBS={"status": "skipped", "message": "USAJOBS skipped: USAJOBS_EMAIL is unset", "skipped": "USAJOBS skipped: USAJOBS_EMAIL is unset"},
            **{"Jobs NYC": {"status": "failed", "message": "Jobs NYC failed: HTTP 503", "error": "HTTP 503"}},
            Himalayas={"status": "partial", "message": "Himalayas partial: HTTP 429"},
            Other={"status": "skipped", "message": "skipped in test", "skipped": "skipped in test"},
            Fine={"status": "ok"},
        ))
        by = {p["source"]: p for p in problems}
        self.assertEqual(set(by), {"Adzuna", "USAJOBS", "Jobs NYC", "Himalayas"})
        self.assertEqual(by["Jobs NYC"]["status"], "failed")
        self.assertIn("HTTP 503", by["Jobs NYC"]["detail"])
        self.assertEqual(by["Himalayas"]["status"], "partial")
        self.assertEqual(by["Adzuna"]["status"], "skipped")
        self.assertEqual(fj.source_problems(stats_with(
            Adzuna={"status": "ok"}, USAJOBS={"status": "ok"},
            **{"Jobs NYC": {"status": "ok"}, "Himalayas": {"status": "ok"}},
        )), [])
        self.assertEqual(fj.source_problems({"sources": {}, "leads": 0}), [])

    def test_message_names_the_run_the_source_and_the_lead_count(self):
        text = fj.alert_text(stats_with(Adzuna={"status": "failed", "message": "Adzuna failed: HTTP 401"}),
                             fj.source_problems(stats_with(Adzuna={"status": "failed", "message": "Adzuna failed: HTTP 401"})))
        self.assertIn("NYC Metro + Remote (nyc):", text)
        self.assertIn("Adzuna: failed", text)
        self.assertIn("HTTP 401", text)
        self.assertIn("Leads still written: 12 (3 new)", text)


class Send(unittest.TestCase):
    def env(self):
        return {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}

    def test_one_message_on_problems_and_none_on_a_clean_run(self):
        posts = []

        def post(url, data, timeout):
            posts.append((url, data, timeout))
            return b'{"ok": true}'

        logs = []
        code = fj.notify_source_problems(
            stats_with(
                Adzuna={"status": "partial", "message": "Adzuna partial: rate-limited after 1 of 24 calls"},
                USAJOBS={"status": "skipped", "skipped": "USAJOBS skipped: API key is unset",
                         "message": "USAJOBS skipped: API key is unset"},
            ),
            log=logs.append, env=self.env(), post_fn=post)
        self.assertEqual(code, 2)
        self.assertEqual(len(posts), 1)
        url, data, timeout = posts[0]
        self.assertEqual(timeout, 15)
        self.assertTrue(url.endswith("/sendMessage"))
        body = urllib.parse.parse_qs(data.decode())
        self.assertEqual(body["chat_id"], [CHAT])
        text = body["text"][0]
        self.assertIn("Adzuna: partial", text)
        self.assertIn("USAJOBS: skipped", text)
        self.assertIn("Leads still written: 12", text)
        self.assertIn("Telegram alert sent", logs)
        self.assertNotIn(TOKEN, "\n".join(logs))
        self.assertNotIn(TOKEN, text)

        posts.clear()
        code = fj.notify_source_problems(
            stats_with(Adzuna={"status": "ok"}, USAJOBS={"status": "ok"}),
            log=logs.append, env=self.env(), post_fn=post)
        self.assertEqual(code, 0)
        self.assertEqual(posts, [])

    def test_token_is_redacted_when_the_send_raises_and_the_run_does_not(self):
        def post(url, data, timeout):
            raise urllib.error.URLError("failed opening " + url)

        logs = []
        code = fj.notify_source_problems(
            stats_with(**{"Jobs NYC": {"status": "failed", "error": "HTTP 500", "message": "Jobs NYC failed: HTTP 500"}}),
            log=logs.append, env=self.env(), post_fn=post)
        self.assertEqual(code, 2)
        blob = "\n".join(logs)
        self.assertIn("Telegram alert failed", blob)
        self.assertNotIn(TOKEN, blob)
        self.assertNotIn("ABC-DEF", blob)
        self.assertIn("/bot***", blob)

    def test_unset_vars_log_one_warning_and_a_false_ok_is_a_failed_send(self):
        logs = []
        code = fj.notify_source_problems(
            stats_with(Adzuna={"status": "failed", "message": "Adzuna failed: HTTP 401"}),
            log=logs.append, env={}, post_fn=ok_body)
        self.assertEqual(code, 2)
        self.assertEqual(logs, ["Telegram alert not sent: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID unset"])

        logs.clear()
        code = fj.notify_source_problems(
            stats_with(Adzuna={"status": "failed", "message": "x"}),
            log=logs.append, env=self.env(), post_fn=lambda *a: b'{"ok": false}')
        self.assertEqual(code, 2)
        self.assertEqual(logs, ["Telegram alert failed"])
        self.assertNotIn(TOKEN, logs[0])

    def test_test_alert_sends_or_returns_2(self):
        posts = []

        def post(url, data, timeout):
            posts.append(urllib.parse.parse_qs(data.decode())["text"][0])
            return b'{"ok": true}'

        logs = []
        self.assertEqual(fj.send_test_alert(log=logs.append, env=self.env(), post_fn=post), 0)
        self.assertEqual(posts, ["Job leads test alert: Telegram is configured."])
        self.assertIn("Telegram test alert sent", logs)
        logs.clear()
        self.assertEqual(fj.send_test_alert(log=logs.append, env={"TELEGRAM_BOT_TOKEN": TOKEN}, post_fn=post), 2)
        self.assertIn("TELEGRAM_CHAT_ID", logs[0])
        self.assertNotIn(TOKEN, "\n".join(logs))


class MainExit(unittest.TestCase):
    def _main(self, argv, sources, env, post):
        tmp = tempfile.mkdtemp()
        out = os.path.join(tmp, "latest.json")
        state = os.path.join(tmp, "seen.json")
        logs = []
        with mock.patch.object(fj, "GREENHOUSE", []), mock.patch.object(fj, "LEVER", []), \
                mock.patch.object(fj, "ASHBY", []), \
                mock.patch.object(fj, "fetch_adzuna", lambda run="nyc": sources["adzuna"]), \
                mock.patch.object(fj, "fetch_usajobs", lambda **k: sources["usajobs"]), \
                mock.patch.object(fj, "fetch_jobs_nyc", lambda **k: sources["nyc"]), \
                mock.patch.object(fj, "fetch_himalayas", lambda **k: sources["him"]), \
                mock.patch.object(fj, "OUT", out), mock.patch.object(fj, "STATE", state), \
                mock.patch.object(fj, "HERE", tmp), mock.patch.object(fj, "enrich_adzuna_jobs"), \
                mock.patch.object(fj, "post_telegram", post), \
                mock.patch.dict(os.environ, env, clear=False), \
                mock.patch("builtins.print", side_effect=logs.append):
            code = fj.main(argv)
        run = "nyc"
        if "--run" in argv:
            run = argv[argv.index("--run") + 1]
        path = out if run == "nyc" else os.path.join(tmp, f"latest-{run}.json")
        written = json.load(open(path)) if os.path.exists(path) else None
        return code, written, logs

    def _sources(self, adzuna):
        empty = {"status": "ok", "jobs": []}
        return {"adzuna": adzuna, "usajobs": empty, "nyc": empty, "him": empty}

    def test_clean_nyc_exits_0_and_does_not_send(self):
        calls = []
        code, written, logs = self._main(
            ["--run", "nyc"],
            self._sources(fj.adzuna_result("ok", [], 1, 1)),
            {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT},
            lambda token, chat, text, post_fn=None, timeout=15: calls.append(text) or True)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertEqual(written["stats"]["leads"], 0)
        self.assertNotIn(TOKEN, "\n".join(str(x) for x in logs))

    def test_credential_skip_and_failure_exit_2_after_the_file_is_written(self):
        calls = []

        def explode(token, chat, text, post_fn=None, timeout=15):
            calls.append(text)
            raise urllib.error.URLError("boom https://api.telegram.org/bot" + token + "/sendMessage")

        code, written, logs = self._main(
            ["--run", "nyc"],
            self._sources({"status": "skipped", "jobs": [], "calls": 0}),
            {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT},
            explode)
        self.assertEqual(code, 2)
        self.assertIsNotNone(written)
        self.assertEqual(written["stats"]["sources"]["Adzuna"]["status"], "skipped")
        self.assertEqual(len(calls), 1)
        self.assertIn("Adzuna", calls[0])
        self.assertIn("skipped", calls[0])
        blob = "\n".join(str(x) for x in logs)
        self.assertNotIn(TOKEN, blob)
        self.assertIn("Telegram alert failed", blob)

        calls.clear()

        def accept(token, chat, text, post_fn=None, timeout=15):
            calls.append(text)
            return True

        failed = {"status": "failed", "jobs": [], "error": "HTTP 503", "message": "Jobs NYC failed: HTTP 503"}
        sources = self._sources(fj.adzuna_result("ok", [], 1, 1))
        sources["nyc"] = failed
        code, written, logs = self._main(
            [], sources, {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}, accept)
        self.assertEqual(code, 2)
        self.assertIsNotNone(written)
        self.assertEqual(written["stats"]["sources"]["Jobs NYC"]["status"], "failed")
        self.assertIn("Jobs NYC", calls[0])
        self.assertIn("failed", calls[0])
        self.assertIn("Leads still written:", calls[0])

    def test_regional_does_not_alert_or_exit_2(self):
        calls = []
        code, written, logs = self._main(
            ["--run", "regional"],
            self._sources({"status": "skipped", "jobs": [], "calls": 0}),
            {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT},
            lambda token, chat, text, post_fn=None, timeout=15: calls.append(text) or True)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertEqual(written["stats"]["run"], "regional")

    def test_test_alert_does_not_fetch(self):
        calls = []
        fetched = []
        logs = []
        with mock.patch.object(fj, "fetch_adzuna", lambda **k: fetched.append(1)), \
                mock.patch.object(fj, "post_telegram", lambda *a, **k: calls.append(a) or True), \
                mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}), \
                mock.patch("builtins.print", side_effect=logs.append):
            code = fj.main(["--test-alert"])
        self.assertEqual(code, 0)
        self.assertEqual(fetched, [])
        self.assertEqual(len(calls), 1)
        self.assertNotIn(TOKEN, "\n".join(str(x) for x in logs))

        logs.clear()
        with mock.patch.object(fj, "fetch_adzuna", lambda **k: fetched.append(1)), \
                mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}, clear=False), \
                mock.patch("builtins.print", side_effect=logs.append):
            code = fj.main(["--test-alert", "--run", "nyc"])
        self.assertEqual(code, 2)
        self.assertEqual(fetched, [])
        self.assertTrue(any("TELEGRAM_BOT_TOKEN" in str(x) for x in logs))
        self.assertNotIn(TOKEN, "\n".join(str(x) for x in logs))


if __name__ == "__main__":
    unittest.main()
