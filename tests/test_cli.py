import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from jobinthebag import cli, db
from jobinthebag.config import db_path


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "h"
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("JOBINTHEBAG_HOME", old) if old is not None
                        else os.environ.pop("JOBINTHEBAG_HOME", None))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_init_doctor_refuses_overwrite(self):
        self.assertEqual(self.run_cli("init")[0], 0)
        self.assertTrue((self.home / "profile.toml").is_file())
        self.assertTrue((self.home / "tracks" / "main.txt").is_file())
        self.assertFalse((self.home / "tracks" / "a.txt").exists())
        code, _, err = self.run_cli("init")
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("profile", out)
        self.assertIn("ok   JD chain: boards\n", out)

    def test_doctor_fails_on_bad_profile(self):
        self.run_cli("init")
        (self.home / "profile.toml").write_text("[limits]\nfetch_per_run = 'x'\n", encoding="utf-8")
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    def test_next_without_profile_is_user_error(self):
        code, _, err = self.run_cli("next", "--json")
        self.assertEqual(code, 1)
        self.assertIn("jobinthebag init", err)

    def add_job(self):
        self.run_cli("init")
        self.run_cli("add", "--url", "https://example.com/j/1", "--company", "Examplecorp", "--role", "Senior Engineer")
        _, out, _ = self.run_cli("status", "--status", "needs_jd")
        return out.splitlines()[1].split()[0]

    def test_status_prints_a_key_that_other_commands_accept(self):
        self.run_cli("init")
        key = "ab:examplecorp:0f8fad5b-d9cb-469f-a165-70867728950e"
        conn = db.connect(db_path(self.home))
        try:
            db.insert_job(conn, dict(key=key, source="ashby", company="Examplecorp", role="Engineer",
                                     url="https://example.com/j/9", found_at=db.iso(db.utcnow()), flags=[]), db.utcnow())
            conn.commit()
        finally:
            conn.close()
        shown = self.run_cli("status")[1].splitlines()[1].split()[0]
        self.assertEqual(shown, key)
        self.assertEqual(self.run_cli("mark", shown, "applied")[0], 0)

    def test_cli_dashboard_prints_path(self):
        self.add_job()
        code, out, _ = self.run_cli("dashboard")
        self.assertEqual(code, 0)
        path = self.home / "out" / "dashboard.html"
        self.assertEqual(out.strip(), f"dashboard: {path}")
        self.assertIn("Examplecorp", path.read_text(encoding="utf-8"))

    def test_cli_dashboard_app_prints_json_and_writes_no_file(self):
        self.add_job()
        code, out, _ = self.run_cli("dashboard", "--app")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["version"], 1)
        self.assertIn("Examplecorp", payload["html"])
        self.assertEqual(payload["out_dir"], str(self.home / "out"))
        self.assertFalse((self.home / "out" / "dashboard.html").exists())
        out.encode("ascii")

    def profile_base(self):
        return json.loads(self.run_cli("profile", "show")[1])["base"]

    def test_profile_set_and_undo(self):
        self.add_job()
        page = self.home / "out" / "dashboard.html"
        before = (self.home / "profile.toml").read_bytes()
        change = json.dumps({"base": self.profile_base(), "changes": {"tailor": 81}})
        code, out, _ = self.run_cli("profile", "set", "--json", change)
        self.assertEqual((code, out.strip()), (0, "saved: Write a resume at"))
        self.assertTrue(page.is_file())
        self.assertEqual(json.loads(self.run_cli("profile", "show")[1])["values"]["tailor"], 81)
        self.assertEqual(self.run_cli("profile", "undo")[0], 0)
        self.assertEqual((self.home / "profile.toml").read_bytes(), before)

    def test_profile_set_refusals_are_one_line(self):
        self.run_cli("init")
        base = self.profile_base()
        for text in ("[]", "{}", '{"base": "x"}', "not json", json.dumps({"base": base, "changes": {"tailor": 101}}),
                     json.dumps({"base": "old", "changes": {"tailor": 81}})):
            with self.subTest(text=text):
                code, _, err = self.run_cli("profile", "set", "--json", text)
                self.assertEqual((code, len(err.strip().splitlines())), (1, 1), err)
                self.assertTrue(err.startswith("error: "))

    def test_dashboard_view_needs_app(self):
        self.run_cli("init")
        self.assertEqual(self.run_cli("dashboard", "--view", "preferences")[0], 1)
        code, out, _ = self.run_cli("dashboard", "--app", "--view", "preferences")
        self.assertEqual((code, json.loads(out)["view"]), (0, "preferences"))

    def test_mark_refreshes_dashboard(self):
        key = self.add_job()
        page = self.home / "out" / "dashboard.html"
        self.assertFalse(page.exists())
        code, out, _ = self.run_cli("mark", key, "applied")
        self.assertEqual(code, 0)
        text = page.read_text(encoding="utf-8")
        self.assertIn("Examplecorp", text)
        self.assertRegex(text, r'<span class="tag plain">Applied</span>')

    def test_mark_stale_and_sync_apply_refresh_dashboard(self):
        key = self.add_job()
        self.run_cli("mark", key, "applied", "--date", "2026-01-01")
        page = self.home / "out" / "dashboard.html"
        page.unlink()
        self.assertEqual(self.run_cli("mark-stale")[0], 0)
        self.assertTrue(page.is_file())
        page.unlink()
        f = self.home / "sync.json"
        f.write_text('{"updates": [], "receipts": []}', encoding="utf-8")
        self.assertEqual(self.run_cli("sync-apply", "--file", str(f))[0], 0)
        self.assertTrue(page.is_file())

    def test_refresh_failure_warns_and_does_not_fail_mark(self):
        from unittest import mock

        from jobinthebag import dashboard
        key = self.add_job()
        with mock.patch.object(dashboard, "write", side_effect=OSError("disk full")):
            code, out, _ = self.run_cli("mark", key, "applied")
        self.assertEqual(code, 0)
        warnings = [line for line in out.splitlines() if line.startswith("warning: could not update the dashboard")]
        self.assertEqual(len(warnings), 1, out)
        self.assertIn("marked applied", out)

    def test_add_status_report_submit_errors(self):
        self.run_cli("init")
        code, out, _ = self.run_cli("add", "--url", "https://example.com/j/1", "--company", "Examplecorp",
                                    "--role", "Senior Engineer")
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_cli("status", "--status", "needs_jd")
        self.assertIn("Examplecorp", out)
        key = out.splitlines()[1].split()[0]
        jd = Path(self.tmp.name) / "jd.txt"
        jd.write_text("Great job.", encoding="utf-8")
        self.assertEqual(self.run_cli("add", "--key", key, "--jd-file", str(jd))[0], 0)
        self.assertIn("fetched", self.run_cli("status")[1])
        self.assertIn("no report", self.run_cli("report")[1])
        self.assertEqual(self.run_cli("submit", "99", "--json", "{}")[0], 1)
        self.assertEqual(self.run_cli("submit", "1", "--json", "{not json")[0], 1)

    def test_submit_accepts_the_data_change_flag(self):
        parse = cli.build_parser().parse_args
        self.assertFalse(parse(["submit", "1", "--json", "{}"]).accept_data_change)
        self.assertTrue(parse(["submit", "1", "--json", "{}", "--accept-data-change"]).accept_data_change)

    def test_the_flag_that_takes_changed_data_cannot_be_shortened(self):
        from jobinthebag.cli import build_parser
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            build_parser().parse_args(["submit", "1", "--json", "{}", "--accept"])
        self.assertTrue(build_parser().parse_args(["submit", "1", "--json", "{}", "--accept-data-change"]).accept_data_change)

    def test_doctor_imap_mode_checks_the_password_variable(self):
        self.run_cli("init")
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8").replace('mode = "agent"', 'mode = "imap"\n'
                     'imap_user = "me@example.com"\nimap_password_env = "JOBINTHEBAG_TEST_IMAP_PW"'), encoding="utf-8")
        os.environ.pop("JOBINTHEBAG_TEST_IMAP_PW", None)
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"FAIL.*JOBINTHEBAG_TEST_IMAP_PW is not set")
        os.environ["JOBINTHEBAG_TEST_IMAP_PW"] = "s3cret-app-password"
        self.addCleanup(os.environ.pop, "JOBINTHEBAG_TEST_IMAP_PW", None)
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"ok .*JOBINTHEBAG_TEST_IMAP_PW is set")
        self.assertNotIn("s3cret-app-password", out)

    def test_doctor_does_not_check_imap_in_other_modes(self):
        self.run_cli("init")
        self.assertNotIn("IMAP", self.run_cli("doctor")[1])

    def test_next_json_is_one_line(self):
        self.run_cli("init")
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8").replace('mode = "agent"', 'mode = "dir"')
                     .replace('enabled = true', 'enabled = false', 1), encoding="utf-8")
        code, out, _ = self.run_cli("next", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["action"], "report")


if __name__ == "__main__":
    unittest.main()
