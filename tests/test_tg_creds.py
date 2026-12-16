"""Lead posting uses TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID when the old names are absent."""
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs

import tg_run

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "123456:ABC-DEF_lead-token"
CHAT = "998877"
OLD_TOKEN = "999:OLD-JOBLEADS-token"


def lead(new=True):
    return dict(title="Linux Admin", company="Acme", url="https://example.com/1",
                loc_class="NYC", salary="", category="Sysadmin/Linux", score=5, new=new)


class Creds(unittest.TestCase):
    def test_fallback_when_old_names_are_absent(self):
        token, chat, missing = tg_run.telegram_creds(
            {"TELEGRAM_BOT_TOKEN": "  " + TOKEN + " ", "TELEGRAM_CHAT_ID": CHAT},
            here=tempfile.mkdtemp())
        self.assertEqual(token, TOKEN)
        self.assertEqual(chat, CHAT)
        self.assertEqual(missing, [])

    def test_old_names_win(self):
        here = tempfile.mkdtemp()
        Path(here, ".channel_id").write_text(" 555 \n")
        token, chat, missing = tg_run.telegram_creds({
            "TELEGRAM_JOBLEADS_BOT_TOKEN": OLD_TOKEN,
            "TELEGRAM_BOT_TOKEN": TOKEN,
            "TELEGRAM_CHAT_ID": CHAT,
        }, here=here)
        self.assertEqual((token, chat, missing), (OLD_TOKEN, "555", []))

    def test_empty_channel_file_uses_chat_id(self):
        here = tempfile.mkdtemp()
        Path(here, ".channel_id").write_text(" \n")
        token, chat, missing = tg_run.telegram_creds(
            {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}, here=here)
        self.assertEqual(chat, CHAT)
        self.assertEqual(missing, [])

    def test_missing_names_do_not_include_secret_values(self):
        token, chat, missing = tg_run.telegram_creds({}, here=tempfile.mkdtemp())
        self.assertEqual(token, "")
        self.assertEqual(chat, "")
        self.assertIn("TELEGRAM_BOT_TOKEN", " ".join(missing))
        self.assertIn("TELEGRAM_CHAT_ID", " ".join(missing))
        self.assertNotIn(TOKEN, " ".join(missing))


class Post(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        Path(self.tmp, "latest.json").write_text(json.dumps({"stats": {}, "leads": [lead()]}))

    def _main(self, env, opener, argv=None):
        logs = []
        with mock.patch.object(tg_run, "HERE", self.tmp), \
                mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(tg_run.urllib.request, "urlopen", opener), \
                mock.patch("builtins.print", side_effect=logs.append):
            code = tg_run.main(argv or ["--run", "nyc"])
        return code, logs

    def test_posts_with_the_fallback_creds_and_does_not_print_the_token(self):
        sent = []

        def opener(url, data=None, timeout=None):
            sent.append((url, data))
            return io.BytesIO(b'{"ok": true}')

        code, logs = self._main({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}, opener)
        self.assertEqual(code, 0)
        self.assertEqual(logs, ["ok"])
        self.assertIn("/bot" + TOKEN + "/sendMessage", sent[0][0])
        self.assertEqual(parse_qs(sent[0][1].decode())["chat_id"], [CHAT])
        self.assertNotIn(TOKEN, "\n".join(str(x) for x in logs))

    def test_missing_creds_exit_nonzero_without_a_traceback(self):
        def opener(*a, **k):
            raise AssertionError("should not send")

        code, logs = self._main({}, opener)
        self.assertEqual(code, 1)
        text = "\n".join(str(x) for x in logs)
        self.assertIn("Telegram leads not sent:", text)
        self.assertIn("TELEGRAM_BOT_TOKEN", text)
        self.assertIn("TELEGRAM_CHAT_ID", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn(TOKEN, text)

    def test_no_new_leads_is_quiet_and_does_not_need_creds(self):
        Path(self.tmp, "latest.json").write_text(json.dumps({"stats": {}, "leads": [lead(new=False)]}))
        called = []
        code, logs = self._main({}, lambda *a, **k: called.append(1))
        self.assertEqual(code, 0)
        self.assertEqual(logs, ["no new leads; nothing sent"])
        self.assertEqual(called, [])


class TgJobsScript(unittest.TestCase):
    def test_copied_script_posts_with_fallback_creds(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "latest.json").write_text(json.dumps({"stats": {}, "leads": [lead()]}))
        script = tmp / "tg_jobs.py"
        script.write_text((ROOT / "tg_jobs.py").read_text())
        sent = []

        def opener(url, data=None, timeout=None):
            sent.append((url, data))
            return io.BytesIO(b'{"ok": true}')

        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}, clear=True), \
                mock.patch.object(sys, "argv", ["tg_jobs.py"]), \
                mock.patch("urllib.request.urlopen", opener), mock.patch("builtins.print"):
            runpy.run_path(str(script), run_name="__main__")
        self.assertIn("/bot" + TOKEN + "/sendMessage", sent[0][0])
        self.assertEqual(parse_qs(sent[0][1].decode())["chat_id"], [CHAT])

    def test_copied_script_missing_creds_exits_nonzero(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "latest.json").write_text(json.dumps({"stats": {}, "leads": [lead()]}))
        script = tmp / "tg_jobs.py"
        script.write_text((ROOT / "tg_jobs.py").read_text())
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(sys, "argv", ["tg_jobs.py"]), \
                mock.patch("builtins.print") as pr:
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(raised.exception.code, 1)
        text = " ".join(str(c.args[0]) for c in pr.call_args_list if c.args)
        self.assertIn("Telegram leads not sent:", text)
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
