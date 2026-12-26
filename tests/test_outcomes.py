import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import cli, db, outcomes
from jobinthebag.config import db_path
from jobinthebag.errors import WorkflowError
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


class OutcomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))

    def add(self, key, status="exported", company="Examplecorp", role="Senior Engineer"):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key=key, source="manual", company=company, role=role), NOW)
        db.set_status(conn, key, status, "test", None, NOW)
        conn.commit()
        conn.close()
        return key

    def mark(self, key, status, date=None, note="", now=NOW):
        return outcomes.mark(self.home, key, status, date, note, now)

    def query(self, sql, *args):
        conn = db.connect(db_path(self.home))
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def app(self, key):
        rows = self.query("SELECT * FROM applications WHERE key = ?", key)
        return rows[0] if rows else None


class MarkTests(OutcomeCase):
    def test_applied_sets_date_outcome_status_and_event(self):
        key = self.add("mn:1")
        lines = self.mark(key, "applied", "2026-12-01", "via careers page")
        self.assertEqual(lines, ["mn:1: marked applied (2026-12-01)"])
        app = self.app(key)
        self.assertEqual((app["applied_at"], app["outcome"]), ("2026-12-01", "applied"))
        self.assertEqual(self.query("SELECT status FROM jobs WHERE key = ?", key)[0][0], "applied")
        ev = json.loads(self.query("SELECT data FROM events WHERE key = ? AND kind = 'outcome'", key)[0][0])
        self.assertEqual((ev["status"], ev["date"], ev["note"]), ("applied", "2026-12-01", "via careers page"))

    def test_default_date_is_today(self):
        key = self.add("mn:1", "ready")
        self.mark(key, "applied")
        self.assertEqual(self.app(key)["applied_at"], "2026-12-14")

    def test_later_status_keeps_applied_date_and_takes_the_latest_outcome(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        self.mark(key, "replied", "2026-12-05")
        self.mark(key, "interview", "2026-12-08")
        app = self.app(key)
        self.assertEqual((app["applied_at"], app["outcome"]), ("2026-12-01", "interview"))
        self.assertEqual(len(self.query("SELECT 1 FROM events WHERE key = ? AND kind = 'outcome'", key)), 3)

    def test_applying_to_a_job_that_is_not_ready_warns_but_works(self):
        key = self.add("mn:1", "shortlisted")
        lines = self.mark(key, "applied")
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("warning:") and "shortlisted" in lines[0])
        self.assertEqual(self.app(key)["outcome"], "applied")

    def test_no_warning_for_ready_or_exported(self):
        for i, status in enumerate(("ready", "exported")):
            key = self.add(f"mn:{i}", status)
            self.assertEqual(len(self.mark(key, "applied")), 1)

    def test_other_status_without_an_applied_date_warns(self):
        key = self.add("mn:1")
        lines = self.mark(key, "replied")
        self.assertTrue(lines[0].startswith("warning:") and "never marked applied" in lines[0])
        self.assertIsNone(self.app(key)["applied_at"])

    def test_withdrawn_is_a_status(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        self.mark(key, "withdrawn")
        self.assertEqual(self.app(key)["outcome"], "withdrawn")

    def test_refusals(self):
        key = self.add("mn:1")
        with self.assertRaises(WorkflowError):
            self.mark("mn:nope", "applied")
        with self.assertRaises(WorkflowError):
            self.mark(key, "hired")
        for bad in ("14/12/2026", "2026-13-40", "2026-1-1"):
            with self.assertRaises(WorkflowError):
                self.mark(key, "applied", bad)

    def test_cli(self):
        key = self.add("mn:1")
        import os
        from contextlib import redirect_stdout
        from io import StringIO
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        try:
            buf = StringIO()
            with redirect_stdout(buf):
                code = cli.main(["mark", key, "applied", "--date", "2026-12-02", "--note", "hi"])
            self.assertEqual(code, 0)
            self.assertIn("marked applied (2026-12-02)", buf.getvalue())
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME")
            else:
                os.environ["JOBINTHEBAG_HOME"] = old


class StaleTests(OutcomeCase):
    def test_marks_only_old_applied_jobs_without_a_later_outcome(self):
        old = self.add("mn:old")
        edge = self.add("mn:edge")
        fresh = self.add("mn:fresh")
        replied = self.add("mn:replied")
        self.mark(old, "applied", "2026-11-20")        # 24 days
        self.mark(edge, "applied", "2026-11-23")       # exactly 21 days: not older than 21
        self.mark(fresh, "applied", "2026-12-10")
        self.mark(replied, "applied", "2026-11-01")
        self.mark(replied, "replied", "2026-11-05")
        conn = db.connect(db_path(self.home))
        db.update_job(conn, old, role="Dev\nmn:fresh | x")   # a title from a job board: it must not look like a line of its own
        conn.commit()
        conn.close()
        lines = outcomes.mark_stale(self.home, 21, NOW)
        self.assertIn("1 job(s)", lines[0])
        self.assertEqual(len(lines), 2)
        self.assertIn("mn:old", lines[1])
        self.assertEqual(self.app(old)["outcome"], "no-reply")
        self.assertEqual(self.app(old)["applied_at"], "2026-11-20")
        for k, want in ((edge, "applied"), (fresh, "applied"), (replied, "replied")):
            self.assertEqual(self.app(k)["outcome"], want)
        self.assertEqual(self.query("SELECT status FROM jobs WHERE key = ?", old)[0][0], "no-reply")
        self.assertTrue(all(len(line.splitlines()) == 1 for line in lines))
        again = outcomes.mark_stale(self.home, 21, NOW)
        self.assertEqual(len(again), 1)
        self.assertIn("no applied jobs", again[0])

    def test_days_option(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        self.assertEqual(self.app(key)["outcome"], "applied")
        outcomes.mark_stale(self.home, 7, NOW)
        self.assertEqual(self.app(key)["outcome"], "no-reply")


class SyncTests(OutcomeCase):
    def setUp(self):
        super().setUp()
        self.a = self.add("mn:a", company="Examplecorp", role="Senior .NET Engineer")
        self.b = self.add("mn:b", company='Sample "Soft" Ltd', role="Backend Engineer")
        self.c = self.add("mn:c", company="Testco", role="Engineer")
        self.d = self.add("mn:d", company="Modelworks", role="Engineer")
        self.mark(self.a, "applied", "2026-12-01")
        self.mark(self.b, "applied", "2026-12-02")
        self.mark(self.c, "applied", "2026-12-03")
        self.mark(self.c, "rejected")
        self.mark(self.d, "applied", "2026-12-04")
        self.mark(self.d, "withdrawn")

    def test_plan_lists_open_applications_and_a_query(self):
        plan = outcomes.sync_plan(self.home, 14)
        self.assertEqual([j["key"] for j in plan["jobs"]], ["mn:a", "mn:b"])
        self.assertEqual(plan["jobs"][0], {"key": "mn:a", "company": "Examplecorp", "role": "Senior .NET Engineer",
                                           "applied_at": "2026-12-01", "status": "applied"})
        q = plan["query"]
        self.assertTrue(q.startswith("newer_than:14d ("), q)
        self.assertIn('"Examplecorp"', q)
        self.assertIn("Sample  Soft  Ltd", q)            # quotes inside a name are removed
        self.assertIn("-from:me", q)
        self.assertEqual(plan["days"], 14)
        self.assertEqual(plan["statuses"], ["rejected", "replied", "interview", "offer"])

    def test_plan_with_nothing_open(self):
        with tempfile.TemporaryDirectory() as d:
            home = copy_home(Path(d))
            plan = outcomes.sync_plan(home)
            self.assertEqual((plan["jobs"], plan["query"], plan["days"]), ([], "", 30))

    def apply(self, items, force=False):
        return outcomes.sync_apply(self.home, items, force=force, now=NOW)

    def test_apply_moves_forward_and_records_evidence(self):
        lines = self.apply([{"key": self.a, "status": "interview", "evidence": "Subject: Interview invitation"}])
        self.assertIn("applied -> interview", lines[0])
        self.assertEqual(lines[-1], "sync: 0 applied from receipts, 1 updated, 0 skipped")
        self.assertEqual(self.app(self.a)["outcome"], "interview")
        self.assertEqual(self.app(self.a)["applied_at"], "2026-12-01")
        data = json.loads(self.query("SELECT data FROM events WHERE key = ? AND kind = 'outcome' "
                                     "ORDER BY id DESC", self.a)[0][0])
        self.assertEqual(data["evidence"], "Subject: Interview invitation")
        self.assertEqual(data["source"], "sync")

    def test_never_moves_backwards_without_force(self):
        self.apply([{"key": self.a, "status": "interview", "evidence": "invite"}])
        lines = self.apply([{"key": self.a, "status": "replied", "evidence": "thanks for your time"}])
        self.assertIn("backwards", lines[0])
        self.assertEqual(self.app(self.a)["outcome"], "interview")
        self.apply([{"key": self.a, "status": "replied", "evidence": "thanks"}], force=True)
        self.assertEqual(self.app(self.a)["outcome"], "replied")

    def test_rejection_after_an_interview_is_allowed(self):
        self.apply([{"key": self.a, "status": "interview", "evidence": "invite"}])
        self.apply([{"key": self.a, "status": "rejected", "evidence": "we will not proceed"}])
        self.assertEqual(self.app(self.a)["outcome"], "rejected")

    def test_rejection_after_an_offer_needs_force(self):
        self.apply([{"key": self.a, "status": "offer", "evidence": "offer letter"}])
        self.assertIn("backwards", self.apply([{"key": self.a, "status": "rejected", "evidence": "x"}])[0])

    def test_late_reply_after_no_reply_is_forward(self):
        self.mark(self.a, "no-reply")
        self.apply([{"key": self.a, "status": "replied", "evidence": "late reply"}])
        self.assertEqual(self.app(self.a)["outcome"], "replied")

    def test_skips_same_status_unknown_unapplied_and_withdrawn(self):
        self.apply([{"key": self.a, "status": "replied", "evidence": "hello"}])
        lines = self.apply([
            {"key": self.a, "status": "replied", "evidence": "again"},
            {"key": "mn:nope", "status": "replied", "evidence": "x"},
            {"key": self.d, "status": "replied", "evidence": "x"}])
        self.assertIn("already replied", lines[0])
        self.assertIn("not marked applied", lines[1])
        self.assertIn("withdrawn", lines[2])
        self.assertEqual(lines[-1], "sync: 0 applied from receipts, 0 updated, 3 skipped")

    def test_bad_shape_changes_nothing(self):
        good = {"key": self.a, "status": "replied", "evidence": "hello"}
        bad_inputs = [
            {"key": self.a},                                              # not a list
            [good, "text"],
            [good, {"key": self.b, "status": "no-reply", "evidence": "x"}],     # status not allowed
            [good, {"key": self.b, "status": "offer", "evidence": ""}],         # empty evidence
            [good, {"key": self.b, "status": "offer"}],                         # no evidence
            [good, {"status": "offer", "evidence": "x"}],                       # no key
            [good, {"key": self.a, "status": "offer", "evidence": "x"}],        # key twice
            [good, {"key": self.b, "status": "offer", "evidence": "x" * 600}],  # not short
        ]
        for items in bad_inputs:
            with self.assertRaises(WorkflowError, msg=str(items)[:60]):
                self.apply(items)
        self.assertEqual(self.app(self.a)["outcome"], "applied")
        self.assertEqual(self.apply([]), ["sync: 0 applied from receipts, 0 updated, 0 skipped"])


def receipt(company="Examplecorp", role="Senior Engineer", date="2026-12-10", evidence="Your application was sent to Examplecorp"):
    return {"company": company, "role": role, "date": date, "evidence": evidence}


class ReceiptTests(OutcomeCase):
    def apply(self, receipts=(), updates=(), force=False):
        return outcomes.sync_apply(self.home, {"updates": list(updates), "receipts": list(receipts)},
                                   force=force, now=NOW)

    def outcome_events(self, key):
        return [json.loads(r[0]) for r in self.query(
            "SELECT data FROM events WHERE key = ? AND kind = 'outcome' ORDER BY id", key)]

    def job_status(self, key):
        return self.query("SELECT status FROM jobs WHERE key = ?", key)[0][0]

    def test_norm_company_drops_suffixes_and_punctuation(self):
        self.assertEqual(outcomes.norm_company("Examplecorp Ltd."), "examplecorp")
        self.assertEqual(outcomes.norm_company("examplecorp"), "examplecorp")
        self.assertEqual(outcomes.norm_company("Acme Group UK Limited"), "acme")

    def test_role_matches_ignores_seniority(self):
        self.assertTrue(outcomes.role_matches("Senior Software Engineer", "Software Engineer"))
        self.assertFalse(outcomes.role_matches("Data Analyst", "Software Engineer"))
        self.assertTrue(outcomes.role_matches("Engineer, Software", "Software Engineer"))

    def test_receipt_marks_single_live_job_applied_with_receipt_date(self):
        key = self.add("mn:1", "exported")
        lines = self.apply([receipt("Examplecorp Ltd")])
        self.assertEqual(self.app(key)["applied_at"], "2026-12-10")
        self.assertEqual(self.job_status(key), "applied")
        ev = self.outcome_events(key)[-1]
        self.assertEqual((ev["status"], ev["source"]), ("applied", "sync-receipt"))
        self.assertIn("Your application was sent", ev["evidence"])
        self.assertTrue(lines[0].startswith("mn:1: applied 2026-12-10 from receipt"))
        self.assertEqual(lines[-1], "sync: 1 applied from receipts, 0 updated, 0 skipped")

    def test_receipt_without_role_matches_single_candidate(self):
        key = self.add("mn:1")
        self.apply([receipt(role="")])
        self.assertEqual(self.app(key)["outcome"], "applied")

    def test_receipt_on_a_not_ready_job_warns(self):
        key = self.add("mn:1", "tailoring")
        lines = self.apply([receipt()])
        self.assertEqual(self.app(key)["outcome"], "applied")
        self.assertTrue(any(line.startswith("warning: mn:1 had status tailoring") for line in lines))

    def test_two_live_candidates_without_role_is_ambiguous(self):
        a = self.add("mn:1", role="Backend Engineer")
        b = self.add("mn:2", role="Data Analyst")
        lines = self.apply([receipt(role="")])
        self.assertIsNone(self.app(a))
        self.assertIsNone(self.app(b))
        self.assertTrue(any(line.startswith("ambiguous: Examplecorp") and "(2 jobs)" in line for line in lines), lines)

    def test_role_picks_one_of_several_candidates(self):
        a = self.add("mn:1", role="Backend Engineer")
        b = self.add("mn:2", role="Data Analyst")
        self.apply([receipt(role="Senior Data Analyst")])
        self.assertIsNone(self.app(a))
        self.assertEqual(self.app(b)["outcome"], "applied")

    def test_live_candidates_shadow_dropped_ones(self):
        live = self.add("mn:1", "shortlisted", role="Data Analyst")
        dead = self.add("mn:2", "dropped", role="Senior Engineer")
        lines = self.apply([receipt(role="Senior Engineer")])
        self.assertIsNone(self.app(live))
        self.assertIsNone(self.app(dead))
        self.assertTrue(any(line.startswith("mismatch:") for line in lines), lines)

    def test_dropped_job_matched_when_no_live_candidate(self):
        dead = self.add("mn:1", "dropped")
        self.apply([receipt()])
        self.assertEqual(self.job_status(dead), "applied")
        self.assertEqual(self.app(dead)["applied_at"], "2026-12-10")

    def test_receipt_never_moves_an_outcome_back_to_applied(self):
        key = self.add("mn:1")
        self.mark(key, "rejected", "2026-12-12")
        lines = self.apply([receipt()])
        self.assertEqual(self.job_status(key), "rejected")
        app = self.app(key)
        self.assertEqual((app["outcome"], app["applied_at"]), ("rejected", "2026-12-10"))
        self.assertTrue(any(line.startswith("mn:1: applied date 2026-12-10 set from receipt; kept rejected")
                            for line in lines))

    def test_blank_company_names_never_match(self):
        self.add("mn:1", company="")
        lines = self.apply([receipt("Group Ltd", "")])
        self.assertIn("unmatched: Group Ltd | ", lines)
        self.assertEqual(self.query("SELECT * FROM applications"), [])

    def test_dropped_only_candidate_needs_a_role(self):
        dead = self.add("mn:1", "dropped")
        lines = self.apply([receipt(role="")])
        self.assertIsNone(self.app(dead))
        self.assertTrue(any(line.startswith("role needed: Examplecorp") for line in lines))

    def test_unknown_company_is_unmatched(self):
        self.add("mn:1")
        lines = self.apply([receipt("Nowhereco", "Engineer")])
        self.assertIn("unmatched: Nowhereco | Engineer", lines)
        self.assertEqual(self.query("SELECT * FROM applications"), [])

    def test_already_applied_job_is_not_a_candidate(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        lines = self.apply([receipt(date="2026-12-05")])
        self.assertEqual(self.app(key)["applied_at"], "2026-12-01")
        self.assertTrue(any(line.startswith("already applied:") for line in lines), lines)

    def test_earliest_of_duplicate_receipts_wins(self):
        key = self.add("mn:1")
        lines = self.apply([receipt(date="2026-12-09", evidence="second mail"),
                            receipt(date="2026-12-05", evidence="first mail")])
        self.assertEqual(self.app(key)["applied_at"], "2026-12-05")
        self.assertEqual(len(self.outcome_events(key)), 1)
        self.assertTrue(any(line.startswith("duplicate:") for line in lines), lines)

    def test_invalid_receipt_rejects_whole_file(self):
        a = self.add("mn:1")
        b = self.add("mn:2", company="Testco")
        self.mark(b, "applied", "2026-12-01")
        with self.assertRaises(WorkflowError) as cm:
            self.apply([receipt(), receipt("Testco", date="2026-13-01")],
                       [{"key": b, "status": "replied", "evidence": "hello"}])
        self.assertIn("nothing was changed", str(cm.exception))
        self.assertIsNone(self.app(a))
        self.assertEqual(self.app(b)["outcome"], "applied")

    def test_future_receipt_date_rejected(self):
        self.add("mn:1")
        with self.assertRaises(WorkflowError):
            self.apply([receipt(date="2026-12-15")])

    def test_other_bad_receipts_rejected(self):
        self.add("mn:1")
        for bad in (receipt(company=" "), receipt(evidence=""), receipt(evidence="x" * 501),
                    {"company": "Examplecorp", "date": "2026-12-01"}, "text", receipt(date="12/01/2026")):
            with self.assertRaises(WorkflowError, msg=str(bad)[:40]):
                self.apply([bad])
        with self.assertRaises(WorkflowError):
            outcomes.sync_apply(self.home, {"receipts": [], "other": 1}, now=NOW)
        with self.assertRaises(WorkflowError):
            outcomes.sync_apply(self.home, {"receipts": {}}, now=NOW)
        self.assertEqual(self.query("SELECT * FROM applications"), [])

    def test_bare_list_still_works_as_updates(self):
        key = self.add("mn:1")
        self.mark(key, "applied", "2026-12-01")
        lines = outcomes.sync_apply(self.home, [{"key": key, "status": "replied", "evidence": "hi"}], now=NOW)
        self.assertEqual(self.app(key)["outcome"], "replied")
        self.assertEqual(lines[-1], "sync: 0 applied from receipts, 1 updated, 0 skipped")

    def test_receipt_and_update_in_one_file(self):
        a = self.add("mn:1")
        b = self.add("mn:2", company="Testco")
        self.mark(b, "applied", "2026-12-01")
        lines = self.apply([receipt()], [{"key": b, "status": "replied", "evidence": "hello"}])
        self.assertEqual(self.app(a)["outcome"], "applied")
        self.assertEqual(self.app(b)["outcome"], "replied")
        self.assertEqual(lines[-1], "sync: 1 applied from receipts, 1 updated, 0 skipped")

    def test_sync_plan_has_receipt_query_even_with_no_open_applications(self):
        plan = outcomes.sync_plan(self.home)
        self.assertEqual(plan["jobs"], [])
        q = plan["receipts"]["query"]
        self.assertTrue(q.startswith("newer_than:30d ("), q)
        self.assertIn('"thanks for applying"', q)
        self.assertTrue(q.endswith(") -from:me"))
        self.assertTrue(outcomes.sync_plan(self.home, 7)["receipts"]["query"].startswith("newer_than:7d ("))
        self.assertEqual(set(plan["receipts"]["result_shape"][0]), {"company", "role", "date", "evidence"})


if __name__ == "__main__":
    unittest.main()
