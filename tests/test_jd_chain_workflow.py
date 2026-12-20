from datetime import timedelta

from jobinthebag import db, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.jd.base import Blocked
from jobinthebag.models import JDResult
from tests.test_workflow import NOW, PROFILE, FakeEmail, WorkflowCase, raw

JD_TEXT = "About the job. " + "We build payment services in C# and Angular for retail clients. " * 10


class FakeResolver:
    def __init__(self, name, results=None, block_on=None, raise_on=(), prefix=""):
        self.name, self.results, self.block_on = name, results or {}, block_on
        self.raise_on, self.prefix, self.calls = set(raise_on), prefix, []

    def applies(self, job):
        return job["key"].startswith(self.prefix)

    def resolve(self, job):
        self.calls.append(job["key"])
        if self.block_on is not None and len(self.calls) >= self.block_on:
            raise Blocked("429")
        if job["key"] in self.raise_on:
            raise ValueError("boom")
        return self.results.get(job["key"])


def jobs(n):
    return [raw(f"li:{i}", "Senior .NET Developer", f"Company{i}") for i in range(1, n + 1)]


class ChainWorkflowTests(WorkflowCase):
    profile_text = PROFILE.replace("fetch_per_run = 3", "fetch_per_run = 10") + '\n[jd]\nchain = ["boards"]\n'

    def run_to_report(self, sources, resolvers, now=NOW):
        a = workflow.next_action(self.home, sources=sources, now=now, resolvers=resolvers)
        self.assertIn(a["action"], ("score", "report"))
        return a

    def test_first_resolver_hit_wins(self):
        first = FakeResolver("first", {"li:1": JDResult(JD_TEXT)})
        second = FakeResolver("second", {"li:1": JDResult(JD_TEXT)})
        self.run_to_report([FakeEmail(jobs(1))], [first, second])
        self.assertEqual(second.calls, [])
        job = self.job("li:1")
        self.assertEqual(job["status"], "fetched")
        self.assertTrue((self.home / job["jd_path"]).is_file())
        self.assertEqual(self.counts()["jd_first"], 1)

    def test_blocked_resolver_skipped_rest_of_run(self):
        a = FakeResolver("a", block_on=2)
        b = FakeResolver("b", {f"li:{i}": JDResult(JD_TEXT) for i in range(1, 5)})
        self.run_to_report([FakeEmail(jobs(4))], [a, b])
        self.assertEqual(len(a.calls), 2)
        self.assertEqual(sorted(b.calls), ["li:1", "li:2", "li:3", "li:4"])
        self.assertEqual(self.counts()["_blocked"], ["a"])
        self.assertIn("a: blocked", self.report())

    def test_resolver_exception_is_logged_and_chain_continues(self):
        a = FakeResolver("a", raise_on={"li:1"})
        b = FakeResolver("b", {"li:1": JDResult(JD_TEXT)})
        self.run_to_report([FakeEmail(jobs(1))], [a, b])
        self.assertEqual(self.job("li:1")["status"], "fetched")
        self.assertTrue(any("li:1" in e and "boom" in e for e in self.counts()["errors"]))

    def test_no_hit_sets_needs_jd_with_tried_note(self):
        self.run_to_report([FakeEmail(jobs(1))], [FakeResolver("boards"), FakeResolver("linkedin")])
        job = self.job("li:1")
        self.assertEqual(job["status"], "needs_jd")
        self.assertEqual(job["reason"], "no JD from boards, linkedin")
        self.assertEqual(job["jd_tried_at"], db.iso(NOW))

    def test_resolver_that_does_not_apply_is_not_called_or_named(self):
        other = FakeResolver("other", prefix="gh:")
        self.run_to_report([FakeEmail(jobs(1))], [other])
        self.assertEqual(other.calls, [])
        self.assertEqual(self.job("li:1")["reason"], "no JD available")

    def test_closed_result_sets_closed(self):
        self.run_to_report([FakeEmail(jobs(1))], [FakeResolver("a", {"li:1": JDResult("", open=False)})])
        self.assertEqual(self.job("li:1")["status"], "closed")

    def test_existing_order_kept(self):
        chain = FakeResolver("a", {"li:1": JDResult(JD_TEXT)})
        self.run_to_report([FakeEmail(jobs(1), jds={"li:1": "JD from the source itself."})], [chain])
        self.assertEqual(chain.calls, [])
        self.assertEqual(self.job("li:1")["status"], "fetched")

    def test_needs_jd_retried_once_a_day(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        profile = load_profile(self.home)
        rid = db.start_run(conn, NOW - timedelta(days=1), NOW)
        for key, tried in (("li:1", NOW - timedelta(days=1, hours=1)), ("li:2", NOW - timedelta(hours=2)),
                           ("li:3", None)):
            row = workflow._raw_to_row(raw(key, "Senior .NET Developer", "Co" + key[-1]), NOW)
            db.insert_job(conn, row, NOW)
            db.set_status(conn, key, "needs_jd", "no JD", rid, NOW)
            if tried:
                db.update_job(conn, key, now=NOW, jd_tried_at=db.iso(tried))
        db.insert_job(conn, workflow._raw_to_row(raw("li:9", "Senior .NET Developer", "Queuedco"), NOW), NOW)
        db.set_status(conn, "li:9", "queued", "", rid, NOW)
        conn.commit()
        res = FakeResolver("a", {"li:1": JDResult(JD_TEXT)})
        workflow._fetch_step(conn, self.home, profile, rid, lambda: [], lambda: [res], NOW)
        self.assertEqual(res.calls[0], "li:9")                     # queued first
        self.assertEqual(sorted(res.calls[1:]), ["li:1", "li:3"])  # li:2 was tried 2 hours ago
        self.assertEqual(db.get_job(conn, "li:1")["status"], "fetched")
        self.assertEqual(db.get_job(conn, "li:3")["status"], "needs_jd")

    def test_daily_run_a_few_minutes_early_still_retries(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        profile = load_profile(self.home)
        rid = db.start_run(conn, NOW - timedelta(days=1), NOW)
        db.insert_job(conn, workflow._raw_to_row(raw("li:1", "Senior .NET Developer", "Co1"), NOW), NOW)
        db.set_status(conn, "li:1", "needs_jd", "", rid, NOW)
        db.update_job(conn, "li:1", now=NOW, jd_tried_at=db.iso(NOW - timedelta(hours=23, minutes=50)))
        conn.commit()
        res = FakeResolver("a")
        workflow._fetch_step(conn, self.home, profile, rid, lambda: [], lambda: [res], NOW)
        self.assertEqual(res.calls, ["li:1"])

    def test_resolver_state_survives_a_restart_within_the_run(self):
        class Counting(FakeResolver):
            def __init__(self):
                super().__init__("c")
                self.seen = 0

            def snapshot(self):
                return {"seen": self.seen}

            def restore(self, state):
                self.seen = state.get("seen", 0)

            def resolve(self, job):
                self.seen += 1
                return None
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        profile = load_profile(self.home)
        rid = db.start_run(conn, NOW - timedelta(days=1), NOW)
        for key in ("li:1", "li:2"):
            db.insert_job(conn, workflow._raw_to_row(raw(key, "Senior .NET Developer", "Co" + key[-1]), NOW), NOW)
            db.set_status(conn, key, "queued", "", rid, NOW)
        conn.commit()
        first = Counting()
        workflow._fetch_step(conn, self.home, profile, rid, lambda: [], lambda: [first], NOW)
        db.set_status(conn, "li:2", "queued", "", rid, NOW)        # as if the process was killed before li:2
        conn.commit()
        second = Counting()
        workflow._fetch_step(conn, self.home, profile, rid, lambda: [], lambda: [second], NOW)
        self.assertEqual(second.seen, 3)                             # restored 2, then one more

    def test_retries_share_the_fetch_cap(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        profile = load_profile(self.home)
        profile.limits.fetch_per_run = 2
        rid = db.start_run(conn, NOW - timedelta(days=1), NOW)
        for key, status in (("li:1", "queued"), ("li:2", "needs_jd"), ("li:3", "needs_jd")):
            db.insert_job(conn, workflow._raw_to_row(raw(key, "Senior .NET Developer", "Co" + key[-1]), NOW), NOW)
            db.set_status(conn, key, status, "", rid, NOW)
        conn.commit()
        res = FakeResolver("a")
        workflow._fetch_step(conn, self.home, profile, rid, lambda: [], lambda: [res], NOW)
        self.assertEqual(len(res.calls), 2)
        self.assertEqual(res.calls[0], "li:1")

    def test_report_jd_sources_line(self):
        first = FakeResolver("first", {"li:1": JDResult(JD_TEXT)})
        second = FakeResolver("second", {"li:2": JDResult(JD_TEXT), "li:3": JDResult(JD_TEXT)})
        self.run_to_report([FakeEmail(jobs(4))], [first, second])
        self.assertIn("JD sources: first 1, second 2, still need a JD 1", self.report())

    # -- helpers

    def counts(self):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_counts(conn, db.open_run(conn)["id"])
        finally:
            conn.close()

    def report(self):
        conn = db.connect(db_path(self.home))
        try:
            return workflow.build_report(conn, db.open_run(conn), self.home)
        finally:
            conn.close()


if __name__ == "__main__":
    import unittest
    unittest.main()
