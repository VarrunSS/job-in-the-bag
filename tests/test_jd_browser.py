import json
from datetime import timedelta
from pathlib import Path

from jobinthebag import costs, db, workflow
from jobinthebag.config import db_path, load_profile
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


class PagesRunTests(WorkflowCase):
    """The app's run leaves page reading to a chat, and a chat asked by the app reads the pages and nothing else."""
    profile_text = PROFILE.replace("fetch_per_run = 3", "fetch_per_run = 10") + '\n[jd]\nchain = ["boards", "browser"]\n'

    def nxt(self, sources, now=NOW, driver="chat"):
        return workflow.next_action(self.home, sources=sources, now=now, resolvers=[], driver=driver)

    def counts(self):
        conn = db.connect(db_path(self.home))
        try:
            return json.loads(conn.execute("SELECT counts FROM runs ORDER BY id DESC").fetchone()["counts"])
        finally:
            conn.close()

    def waiting(self):
        conn = db.connect(db_path(self.home))
        try:
            return workflow.waiting_pages(conn, load_profile(self.home))
        finally:
            conn.close()

    def app_run(self, n=2):
        src = FakeEmail(jobs(n))
        a = self.nxt([src], driver="app")
        self.assertEqual(a["action"], "report")
        self.submit(a, {})
        self.assertEqual(self.nxt([src], driver="app")["action"], "done")

    def used(self, tailored):
        """As if the last run had written this many resumes."""
        conn = db.connect(db_path(self.home))
        db.set_count(conn, 1, "_tailor_started", tailored)
        conn.commit()
        conn.close()

    def test_an_app_run_never_reads_pages(self):
        self.app_run()
        self.assertEqual([self.job(k)["status"] for k in ("li:1", "li:2")], ["needs_jd", "needs_jd"])
        self.assertEqual(self.waiting(), 2)

    def test_an_app_run_does_not_take_a_request(self):
        self.app_run()
        workflow.request_pages(self.home, now=NOW)
        self.assertEqual(self.nxt([FakeEmail([])], driver="app")["action"], "report")   # an ordinary run
        self.assertFalse(self.counts().get("_pages_only"))

    def test_a_pages_step_left_by_a_chat_is_put_back(self):
        self.assertEqual(self.nxt([FakeEmail(jobs(1))])["action"], "fetch_pages")
        self.assertEqual(self.nxt([FakeEmail(jobs(1))], driver="app")["action"], "report")

    def test_a_pages_run_reads_pages_only(self):
        self.app_run()
        workflow.request_pages(self.home, now=NOW)
        src = FakeEmail(jobs(3))
        a = self.nxt([src])
        self.assertEqual((a["action"], len(a["jobs"])), ("fetch_pages", 2))
        self.assertEqual(src.since_seen, [])
        out = Path(a["jobs"][0]["out_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(JD_TEXT, encoding="utf-8")
        self.submit(a, {"saved": [a["jobs"][0]["key"]], "closed": [], "failed": []})
        s = self.nxt([src])
        self.assertEqual(s["action"], "score")
        workflow.skip(self.home, s["id"], now=NOW)
        r = self.nxt([src])
        self.assertEqual(r["action"], "report")
        self.submit(r, {})
        self.assertEqual(self.nxt([src])["action"], "done")
        self.assertEqual(src.since_seen, [])

    def test_a_pages_run_has_what_is_left_of_the_caps(self):
        (self.home / "profile.toml").write_text(self.profile_text.replace("[limits]\n", "[limits]\ntailor_per_run = 3\n")
                                                + "\n[costs]\nmax_per_run = 2.0\n", encoding="utf-8")
        self.app_run()
        self.used(2)
        workflow.request_pages(self.home, now=NOW)
        self.nxt([])
        self.assertEqual(self.counts()["_tailor_started"], 2)       # 1 of 3 left
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        db.set_count(conn, 2, "_cost_before", 1.5)
        self.assertEqual(costs.affordable(conn, 2, load_profile(self.home), 0.25, 9), 2)
        self.assertEqual(costs.run_estimate(conn, 2, load_profile(self.home)), 0)

    def test_the_request_is_used_once(self):
        self.app_run()
        workflow.request_pages(self.home, now=NOW)
        a = self.nxt([])
        self.submit(a, {"saved": [], "closed": [], "failed": [{"key": j["key"], "reason": "no"} for j in a["jobs"]]})
        r = self.nxt([])
        self.submit(r, {})
        self.nxt([])       # the done
        src = FakeEmail([])
        self.nxt([src])
        self.assertEqual(len(src.since_seen), 1)

    def test_a_request_older_than_an_hour_lapses(self):
        self.app_run()
        workflow.request_pages(self.home, now=NOW)
        src = FakeEmail([])
        self.nxt([src], now=NOW + timedelta(minutes=61))
        self.assertEqual(len(src.since_seen), 1)

    def test_a_pages_run_does_not_move_the_look_back(self):
        self.app_run()
        workflow.request_pages(self.home, now=NOW + timedelta(minutes=30))
        later = NOW + timedelta(minutes=40)
        a = self.nxt([], now=later)
        workflow.skip(self.home, a["id"], now=later)
        self.submit(self.nxt([], now=later), {}, now=later)
        src = FakeEmail([])
        self.nxt([src], now=NOW + timedelta(days=2))
        self.assertEqual(src.since_seen, [NOW - timedelta(days=1)])

    def test_when_a_request_is_refused(self):
        with self.assertRaisesRegex(WorkflowError, "no jobs wait"):
            workflow.request_pages(self.home, now=NOW)
        self.nxt([FakeEmail(jobs(1))], driver="app")       # its report is open
        with self.assertRaisesRegex(WorkflowError, "not finished"):
            workflow.request_pages(self.home, now=NOW)

    def test_nothing_waits_when_page_reading_is_off(self):
        self.app_run()
        (self.home / "profile.toml").write_text(PROFILE, encoding="utf-8")
        self.assertEqual(self.waiting(), 0)


if __name__ == "__main__":
    import unittest
    unittest.main()
