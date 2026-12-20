from datetime import timedelta
from pathlib import Path

from jobinthebag import db, workflow
from jobinthebag.config import db_path
from jobinthebag.errors import WorkflowError
from tests.test_jd_chain_workflow import JD_TEXT, jobs
from tests.test_workflow import NOW, PROFILE, FakeEmail, WorkflowCase, raw

LOGIN = "Sign in to see this job. Join now. " * 5


class BrowserStepTests(WorkflowCase):
    profile_text = PROFILE.replace("fetch_per_run = 3", "fetch_per_run = 10") + '\n[jd]\nchain = ["boards", "browser"]\n'

    def nxt(self, sources, now=NOW, resolvers=()):
        return workflow.next_action(self.home, sources=sources, now=now, resolvers=list(resolvers))

    def pages_action(self, n=2, extra=()):
        a = self.nxt([FakeEmail(jobs(n) + list(extra))])
        self.assertEqual(a["action"], "fetch_pages")
        return a

    def write(self, a, key, text):
        out = next(j["out_path"] for j in a["jobs"] if j["key"] == key)
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")

    def test_action_issued_after_fetch_and_before_score(self):
        a = self.pages_action(1)
        self.assertEqual([j["key"] for j in a["jobs"]], ["li:1"])
        self.assertEqual(Path(a["jobs"][0]["out_path"]).parent, self.home / "work" / str(a["id"]))
        self.write(a, "li:1", JD_TEXT)
        self.submit(a, {"saved": ["li:1"], "closed": [], "failed": []})
        s = self.nxt([FakeEmail(jobs(1))])
        self.assertEqual(s["action"], "score")
        self.assertEqual([j["key"] for j in s["jobs"]], ["li:1"])
        self.assertEqual(self.job("li:1")["reason"], "JD from browser")

    def test_not_issued_without_browser_in_chain(self):
        (self.home / "profile.toml").write_text(PROFILE + '\n[jd]\nchain = ["boards"]\n', encoding="utf-8")
        self.assertEqual(self.nxt([FakeEmail(jobs(1))])["action"], "report")

    def test_not_issued_by_an_offline_harness(self):
        a = workflow.next_action(self.home, sources=[FakeEmail(jobs(1))], now=NOW)   # no resolvers given
        self.assertEqual(a["action"], "report")

    def test_li_url_built_from_id_and_other_urls_kept(self):
        a = self.pages_action(1, extra=[raw("tj:77", "Senior .NET Developer", "Otherco")])
        urls = {j["key"]: j["url"] for j in a["jobs"]}
        self.assertEqual(urls["li:1"], "https://www.linkedin.com/jobs/view/1/")
        self.assertEqual(urls["tj:77"], "https://example.com/tj/77")

    def test_capped_by_browser_max_per_run(self):
        (self.home / "profile.toml").write_text(
            PROFILE + '\n[jd]\nchain = ["browser"]\n[jd.browser]\nmax_per_run = 2\n', encoding="utf-8")
        a = self.pages_action(3)
        self.assertEqual(len(a["jobs"]), 2)

    def test_payload_carries_gap_seconds(self):
        self.assertEqual(self.pages_action(1)["gap_seconds"], 20)

    def test_payload_gap_seconds_from_profile(self):
        (self.home / "profile.toml").write_text(
            PROFILE + '\n[jd]\nchain = ["browser"]\n[jd.browser]\ngap_seconds = 45\n', encoding="utf-8")
        self.assertEqual(self.pages_action(1)["gap_seconds"], 45)

    def test_bad_page_stays_needs_jd_others_pass(self):
        a = self.pages_action(2)
        self.write(a, "li:1", LOGIN)
        self.write(a, "li:2", JD_TEXT)
        msg = self.submit(a, {"saved": ["li:1", "li:2"], "closed": [], "failed": []})
        self.assertNotIn("payment services", msg)       # JD text is never echoed
        self.assertEqual(self.job("li:1")["status"], "needs_jd")
        self.assertEqual(self.job("li:1")["reason"], "browser: looks like a login page")
        self.assertEqual(self.job("li:2")["status"], "fetched")

    def test_closed_and_failed_lists(self):
        a = self.pages_action(2)
        self.submit(a, {"saved": [], "closed": ["li:1"], "failed": [{"key": "li:2", "reason": "page did not load"}]})
        self.assertEqual(self.job("li:1")["status"], "closed")
        self.assertEqual(self.job("li:2")["status"], "needs_jd")
        self.assertEqual(self.job("li:2")["reason"], "browser: page did not load")

    def test_unknown_key_or_missing_file_rejected(self):
        a = self.pages_action(1)
        for bad in ({"saved": ["li:99"], "closed": [], "failed": []},
                    {"saved": [{"key": "li:1"}], "closed": [], "failed": []},   # not a plain key
                    {"saved": [], "closed": [["li:1"]], "failed": []},
                    {"saved": "li:1"}, [1]):
            with self.subTest(bad=bad), self.assertRaises(WorkflowError):
                self.submit(a, bad)
        self.assertEqual(self.nxt([FakeEmail(jobs(1))])["id"], a["id"])     # still open

    def test_missing_file_counts_as_failed(self):
        a = self.pages_action(2)
        self.write(a, "li:2", JD_TEXT)
        self.submit(a, {"saved": ["li:1", "li:2"], "closed": [], "failed": []})
        self.assertEqual(self.job("li:1")["status"], "needs_jd")
        self.assertEqual(self.job("li:1")["reason"], "browser: no file saved")
        self.assertEqual(self.job("li:2")["status"], "fetched")

    def test_only_web_urls_are_sent_to_the_browser(self):
        extra = [raw("mn:1", "Senior .NET Developer", "Fileco"), raw("mn:2", "Senior .NET Developer", "Jsco"),
                 raw("mn:3", "Senior .NET Developer", "Webco")]
        extra[0].url, extra[1].url, extra[2].url = "file:///C:/secret.txt", "javascript:alert(1)", "https://careers.webco.example/jobs/3"
        a = self.pages_action(1, extra=extra)
        self.assertEqual(sorted(j["key"] for j in a["jobs"]), ["li:1", "mn:3"])

    def test_missing_lists_default_to_empty(self):
        a = self.pages_action(1)
        self.write(a, "li:1", JD_TEXT)
        self.submit(a, {"saved": ["li:1"]})
        self.assertEqual(self.job("li:1")["status"], "fetched")

    def test_skip_leaves_jobs_needs_jd(self):
        a = self.pages_action(1)
        workflow.skip(self.home, a["id"], now=NOW)
        self.assertEqual(self.job("li:1")["status"], "needs_jd")
        self.assertEqual(self.nxt([FakeEmail(jobs(1))])["action"], "report")

    def stopped_action(self, stopped="sign-in wall"):
        a = self.pages_action(2)
        self.write(a, "li:1", JD_TEXT)
        msg = self.submit(a, {"saved": ["li:1"], "closed": [],
                              "failed": [{"key": "li:2", "reason": "not read: stopped (sign-in wall)"}],
                              "stopped": stopped})
        return a, msg

    def report_text(self):
        conn = db.connect(db_path(self.home))
        try:
            return workflow.build_report(conn, db.open_run(conn), self.home)
        finally:
            conn.close()

    def test_stopped_reason_reaches_reply_and_report(self):
        _, msg = self.stopped_action()
        self.assertIn("stopped: sign-in wall", msg)
        self.assertEqual(self.job("li:2")["status"], "needs_jd")
        self.assertEqual(self.job("li:1")["status"], "fetched")
        self.assertIn("browser: stopped after 1 page(s) (sign-in wall)", self.report_text())

    def test_signed_in_stop_tells_the_user_to_sign_out(self):
        a = self.pages_action(1)
        self.submit(a, {"failed": [{"key": "li:1", "reason": "not read: browser is signed in to LinkedIn"}],
                        "stopped": "browser pane is signed in to LinkedIn"})
        self.assertIn("Sign out of LinkedIn in the Claude browser pane", self.report_text())

    def test_no_stop_line_without_stopped(self):
        a = self.pages_action(1)
        self.write(a, "li:1", JD_TEXT)
        msg = self.submit(a, {"saved": ["li:1"]})
        self.assertNotIn("stopped", msg)
        self.assertNotIn("browser: stopped", self.report_text())

    def test_stopped_must_be_text(self):
        a = self.pages_action(1)
        with self.assertRaises(WorkflowError):
            self.submit(a, {"saved": [], "stopped": 5})
        self.assertEqual(self.nxt([FakeEmail(jobs(1))])["id"], a["id"])     # still open

    def test_stopped_is_one_short_line(self):
        self.stopped_action("a\nb" + "x" * 300)
        line = next(line for line in self.report_text().splitlines() if line.startswith("browser: stopped"))
        reason = line.split("page(s) (", 1)[1].rsplit(")", 1)[0]
        self.assertTrue(reason.startswith("a b"))
        self.assertLessEqual(len(reason), 120)

    def test_stopped_job_offered_next_run(self):
        a = self.pages_action(2)
        self.submit(a, {"failed": [{"key": k, "reason": "not read: stopped (sign-in wall)"} for k in ("li:1", "li:2")],
                        "stopped": "sign-in wall"})
        r = self.nxt([FakeEmail([])])
        self.assertEqual(r["action"], "report")
        self.submit(r, {})
        a = self.nxt([FakeEmail([])], now=NOW + timedelta(days=1))
        self.assertEqual(a["action"], "fetch_pages")
        self.assertEqual(sorted(j["key"] for j in a["jobs"]), ["li:1", "li:2"])

    def test_count_jd_browser(self):
        a = self.pages_action(1)
        self.write(a, "li:1", JD_TEXT)
        self.submit(a, {"saved": ["li:1"], "closed": [], "failed": []})
        conn = db.connect(db_path(self.home))
        try:
            counts = db.get_counts(conn, db.open_run(conn)["id"])
            self.assertEqual(counts["jd_browser"], 1)
            self.assertIn("browser 1", workflow.build_report(conn, db.open_run(conn), self.home))
        finally:
            conn.close()


if __name__ == "__main__":
    import unittest
    unittest.main()
