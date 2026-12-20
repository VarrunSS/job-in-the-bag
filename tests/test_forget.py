import json
import tempfile
import unittest
from pathlib import Path

from jobinthebag import cli, costs, dashboard, db, gaps, workflow
from jobinthebag.config import db_path, job_out_dir, job_work_dir, key_safe, load_profile, work_dir
from jobinthebag.errors import WorkflowError
from jobinthebag.forget import forget_job
from tests.resume_fixtures import EXAMPLE, copy_home
from tests.test_tailoring_workflow import NOW
import contextlib
import io
import os
from unittest import mock


class ForgetCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.jd = (EXAMPLE / "jd" / "examplecorp-senior-dotnet.txt").read_text(encoding="utf-8")
        self.key = self.add("https://example.com/jobs/1", "One")
        self.other = self.add("https://example.com/jobs/2", "Two")

    def add(self, url, role):
        workflow.add_manual(self.home, url=url, company="Examplecorp", role=role, jd_text=self.jd, now=NOW)
        return workflow.manual_key(url)

    def conn(self):
        return db.connect(db_path(self.home))

    def job(self, key):
        conn = self.conn()
        try:
            return db.get_job(conn, key)
        finally:
            conn.close()

    def count(self, sql, *params):
        conn = self.conn()
        try:
            return conn.execute(sql, params).fetchone()[0]
        finally:
            conn.close()

    def make_files(self, key):
        for d in (job_work_dir(self.home, key), job_out_dir(self.home, key), job_out_dir(self.home, key + "-adhoc")):
            d.mkdir(parents=True, exist_ok=True)
            (d / "file.txt").write_text("x", encoding="utf-8")

    def make_action(self, payload, run_id=1, closed=False):
        conn = self.conn()
        try:
            if not conn.execute("SELECT 1 FROM runs").fetchone():
                db.start_run(conn, NOW, NOW)
            aid = db.create_action(conn, run_id, "tailor", payload, NOW)
            if closed:
                db.close_action(conn, aid, {}, NOW)
            conn.commit()
            return aid
        finally:
            conn.close()


class ForgetTests(ForgetCase):
    def test_without_yes_it_only_describes(self):
        self.make_files(self.key)
        done, lines = forget_job(self.home, self.key, yes=False)
        self.assertFalse(done)
        text = "\n".join(lines)
        self.assertIn(self.key, text)
        self.assertIn("work", text)
        self.assertIn("out", text)
        self.assertTrue(job_work_dir(self.home, self.key).is_dir())
        self.assertIsNotNone(self.job(self.key))

    def test_deletes_row_events_files_and_jd(self):
        self.make_files(self.key)
        self.make_files(self.other)
        jd = self.home / self.job(self.key)["jd_path"]
        self.assertTrue(jd.is_file())
        self.assertGreater(self.count("SELECT COUNT(*) FROM events WHERE key = ?", self.key), 0)
        done, _ = forget_job(self.home, self.key, yes=True)
        self.assertTrue(done)
        self.assertIsNone(self.job(self.key))
        self.assertEqual(self.count("SELECT COUNT(*) FROM events WHERE key = ?", self.key), 0)
        self.assertFalse(jd.exists())
        for d in (job_work_dir(self.home, self.key), job_out_dir(self.home, self.key),
                  job_out_dir(self.home, self.key + "-adhoc")):
            self.assertFalse(d.exists(), d)

    def test_a_month_folder_is_deleted(self):
        folder = job_out_dir(self.home, self.key, "Acme", "Dev")
        folder.mkdir(parents=True)
        (folder / "Sam_Resume.pdf").write_bytes(b"%PDF")
        done, _ = forget_job(self.home, self.key, yes=True)
        self.assertTrue(done)
        self.assertFalse(folder.exists())

    def test_other_jobs_are_untouched(self):
        self.make_files(self.other)
        before = self.count("SELECT COUNT(*) FROM events WHERE key = ?", self.other)
        other_jd = self.home / self.job(self.other)["jd_path"]
        forget_job(self.home, self.key, yes=True)
        self.assertIsNotNone(self.job(self.other))
        self.assertEqual(self.count("SELECT COUNT(*) FROM events WHERE key = ?", self.other), before)
        self.assertTrue(other_jd.is_file())
        self.assertTrue(job_work_dir(self.home, self.other).is_dir())
        self.assertTrue(job_out_dir(self.home, self.other).is_dir())

    def test_a_shared_jd_file_is_kept_while_another_job_uses_it(self):
        conn = self.conn()
        shared = self.job(self.other)["jd_path"]
        db.update_job(conn, self.key, now=NOW, jd_path=shared)
        conn.commit()
        conn.close()
        forget_job(self.home, self.key, yes=True)
        self.assertTrue((self.home / shared).is_file())

    def test_open_actions_are_closed_as_skipped(self):
        a = self.make_action({"key": self.key})
        b = self.make_action({"key": self.other})
        c = self.make_action({"jobs": [{"key": self.key}]})
        d = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        e = self.make_action({"key": self.key}, closed=True)
        forget_job(self.home, self.key, yes=True)
        conn = self.conn()
        try:
            def row(i):
                return db.get_action(conn, i)

            for i in (a, c):
                self.assertIsNotNone(row(i)["submitted_at"], i)
                self.assertEqual(json.loads(row(i)["result"]), {"forgotten": True})
            self.assertIsNone(row(b)["submitted_at"])
            self.assertIsNone(row(d)["submitted_at"])          # another job still needs it
            self.assertEqual(json.loads(row(d)["payload"])["jobs"], [{"key": self.other}])
            self.assertEqual(row(e)["result"], "{}")
            self.assertNotIn(self.key, row(e)["payload"])
        finally:
            conn.close()

    def test_gaps_go_and_the_users_answers_stay(self):
        conn = self.conn()
        try:
            gaps.collect(conn, self.key, [{"topic": "Kafka", "text": "No Kafka"}, {"topic": "Go", "text": "No Go"}], NOW)
            gaps.collect(conn, self.other, [{"topic": "Rust", "text": "No Rust"}], NOW)
            conn.execute("UPDATE gap_topics SET status = 'no' WHERE name = 'Go'")
            conn.commit()
        finally:
            conn.close()
        forget_job(self.home, self.key, yes=True)
        self.assertEqual(self.count("SELECT COUNT(*) FROM gaps WHERE key = ?", self.key), 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM gaps WHERE key = ?", self.other), 1)
        self.assertEqual(self.count("SELECT COUNT(*) FROM gap_topics WHERE name = 'Kafka'"), 0)
        self.assertEqual(self.count("SELECT COUNT(*) FROM gap_topics WHERE name IN ('Go', 'Rust')"), 2)

    def test_past_actions_no_longer_hold_the_job_but_keep_their_cost(self):
        one = self.make_action({"key": self.key, "company": "Secretcorp"})
        batch = self.make_action({"jobs": [{"key": self.key, "company": "Secretcorp"}, {"key": self.other}]})
        skipped = self.make_action({"key": self.key})
        conn = self.conn()
        try:
            conn.execute("UPDATE actions SET kind = 'score' WHERE id = ?", (batch,))
            db.close_action(conn, one, {"key": self.key, "text": "Secretcorp"}, NOW)
            db.close_action(conn, batch, [{"key": self.key, "reason": "Secretcorp"}, {"key": self.other, "score": 70}], NOW)
            db.close_action(conn, skipped, {"skipped": True}, NOW)
            conn.commit()
            profile = load_profile(self.home)
            before = costs.run_estimate(conn, 1, profile)
        finally:
            conn.close()
        forget_job(self.home, self.key, yes=True)
        conn = self.conn()
        try:
            for a in conn.execute("SELECT * FROM actions"):
                for text in (a["payload"], a["result"]):
                    self.assertNotIn(self.key, text)
                    self.assertNotIn("Secretcorp", text)
            self.assertIn({"key": self.other, "score": 70}, json.loads(db.get_action(conn, batch)["result"]))
            self.assertEqual(costs.run_estimate(conn, 1, profile), before)
        finally:
            conn.close()

    def test_files_exchanged_with_claude_go_too(self):
        done = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]}, closed=True)
        still_open = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        for action in (done, still_open):
            folder = work_dir(self.home) / str(action)
            folder.mkdir(parents=True)
            for key in (self.key, self.other):
                (folder / workflow.jd_file_name(key)).write_text("page", encoding="utf-8")
        forget_job(self.home, self.key, yes=True)
        for action in (done, still_open):
            left = [p.name for p in (work_dir(self.home) / str(action)).iterdir()]
            self.assertEqual(left, [workflow.jd_file_name(self.other)])

    def test_result_files_of_a_batch_lose_only_this_job(self):
        batch = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        folder = work_dir(self.home) / str(batch)
        folder.mkdir(parents=True)
        (folder / "scores.json").write_text(json.dumps([{"key": self.key, "score": 80}, {"key": self.other, "score": 70}]),
                                            encoding="utf-8")
        (folder / "result.json").write_text(json.dumps({"saved": [self.key, self.other], "closed": []}), encoding="utf-8")
        (folder / "broken.json").write_text('[{"key": "' + self.key, encoding="utf-8")
        forget_job(self.home, self.key, yes=True)
        self.assertEqual(json.loads((folder / "scores.json").read_text(encoding="utf-8")), [{"key": self.other, "score": 70}])
        self.assertEqual(json.loads((folder / "result.json").read_text(encoding="utf-8")), {"saved": [self.other], "closed": []})
        self.assertFalse((folder / "broken.json").exists())

    def test_a_past_page_fetch_loses_its_plain_keys(self):
        a = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        conn = self.conn()
        try:
            db.close_action(conn, a, {"saved": [self.key, self.other], "closed": [self.key],
                                      "failed": [{"key": self.key, "reason": "x"}]}, NOW)
            conn.commit()
        finally:
            conn.close()
        forget_job(self.home, self.key, yes=True)
        conn = self.conn()
        try:
            self.assertEqual(json.loads(db.get_action(conn, a)["result"]),
                             {"saved": [self.other], "closed": [], "failed": []})
        finally:
            conn.close()

    def test_open_actions_still_count_toward_the_budget(self):
        self.make_action({"key": self.key})
        batch = self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        alone = self.make_action({"jobs": [{"key": self.key}]})
        conn = self.conn()
        try:
            conn.execute("UPDATE actions SET kind = 'score' WHERE id IN (?, ?)", (batch, alone))
            conn.commit()
            profile = load_profile(self.home)
            before = costs.run_estimate(conn, 1, profile)
            forget_job(self.home, self.key, yes=True)
            self.assertAlmostEqual(costs.run_estimate(conn, 1, profile), before)
            forget_job(self.home, self.other, yes=True)
            self.assertAlmostEqual(costs.run_estimate(conn, 1, profile), before)
        finally:
            conn.close()

    def test_a_locked_file_keeps_the_job_so_it_can_be_retried(self):
        self.make_files(self.key)
        with mock.patch("jobinthebag.forget.shutil.rmtree", side_effect=PermissionError(13, "in use")):
            done, lines = forget_job(self.home, self.key, yes=True)
        self.assertFalse(done)
        self.assertIn("could not delete", "\n".join(lines))
        self.assertIn(str(job_out_dir(self.home, self.key)), "\n".join(lines))
        self.assertIsNotNone(self.job(self.key))
        self.assertTrue(forget_job(self.home, self.key, yes=True)[0])
        self.assertFalse(job_out_dir(self.home, self.key).exists())
        self.assertIsNone(self.job(self.key))

    def test_run_errors_that_name_it_are_dropped(self):
        self.make_action({"key": self.other})          # starts run 1
        conn = self.conn()
        try:
            for item in (f"{self.key}: tailoring failed", f"{self.key}9: another job", "greenhouse: timeout"):
                db.append_count(conn, 1, "errors", item)
            db.append_count(conn, 1, "_gap_after_yes", f"RxJS for Examplecorp ({self.key})")
            conn.commit()
            forget_job(self.home, self.key, yes=True)
            self.assertEqual(db.get_counts(conn, 1)["errors"], [f"{self.key}9: another job", "greenhouse: timeout"])
            self.assertEqual(db.get_counts(conn, 1)["_gap_after_yes"], [])
        finally:
            conn.close()

    def test_the_preview_tells_closed_trimmed_and_past_actions_apart(self):
        self.make_action({"key": self.key})
        self.make_action({"jobs": [{"key": self.key}, {"key": self.other}]})
        self.make_action({"key": self.key}, closed=True)
        conn = self.conn()
        try:
            gaps.collect(conn, self.key, [{"topic": "Kafka", "text": "No Kafka"}], NOW)
            conn.commit()
        finally:
            conn.close()
        text = "\n".join(forget_job(self.home, self.key)[1])
        self.assertIn("open actions closed: 1", text)
        self.assertIn("open batches that go on without it: 1", text)
        self.assertIn("past actions stripped of its details: 1", text)
        self.assertIn("gap topics nothing else asks for: Kafka", text)
        self.assertIn("kept: run reports already written", text)

    def test_a_shared_jd_is_named_as_kept(self):
        conn = self.conn()
        try:
            db.update_job(conn, self.other, now=NOW, jd_path=self.job(self.key)["jd_path"])
            conn.commit()
        finally:
            conn.close()
        text = "\n".join(forget_job(self.home, self.key)[1])
        self.assertIn("kept: the job description file, which another job uses", text)

    def test_action_folders_outside_the_profile_or_of_another_job_are_safe(self):
        a = self.make_action({"key": self.key}, closed=True)
        conn = self.conn()
        try:                                            # an odd key whose work folder has the action's name
            db.insert_job(conn, dict(key=str(a), source="manual", company="Odd", role="Role", url="https://example.com/o",
                                     found_at=db.iso(NOW), flags=[]), NOW)
            conn.commit()
        finally:
            conn.close()
        folder = work_dir(self.home) / str(a)
        folder.mkdir(parents=True)
        (folder / "plan.json").write_text("{}", encoding="utf-8")
        forget_job(self.home, self.key, yes=True)
        self.assertTrue((folder / "plan.json").is_file())
        outside = Path(self.tmp.name) / "elsewhere"
        outside.mkdir()
        with mock.patch("jobinthebag.forget.work_dir", return_value=outside):
            b = self.make_action({"key": self.other}, closed=True)
            (outside / str(b)).mkdir()
            (outside / str(b) / "precious.txt").write_text("x", encoding="utf-8")
            forget_job(self.home, self.other, yes=True)
        self.assertTrue((outside / str(b) / "precious.txt").is_file())

    def test_a_topic_merged_into_a_dropped_one_goes_too(self):
        conn = self.conn()
        try:
            gaps.collect(conn, self.key, [{"topic": "Kafka", "text": "No Kafka"}, {"topic": "Streaming", "text": "No streams"}], NOW)
            gaps.retopic(conn, "Kafka", "Streaming", NOW)
            conn.commit()
            forget_job(self.home, self.key, yes=True)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM gap_topics").fetchone()[0], 0)
        finally:
            conn.close()

    def test_a_duplicate_of_a_forgotten_job_can_be_restored(self):
        conn = self.conn()
        try:
            db.set_status(conn, self.other, "dropped", f"duplicate of {self.key}", None, NOW)
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(WorkflowError):
            workflow.restore(self.home, self.other)
        forget_job(self.home, self.key, yes=True)
        self.assertIn("restored", workflow.restore(self.home, self.other))

    def test_unknown_key_is_an_error(self):
        with self.assertRaises(WorkflowError):
            forget_job(self.home, "mn:nope", yes=True)

    def test_hostile_keys_stay_inside_the_profile(self):
        outside = Path(self.tmp.name) / "victim"
        outside.mkdir()
        (outside / "keep.txt").write_text("x", encoding="utf-8")
        for key in ("../../victim", "..", "a/../../victim", str(outside)):
            conn = self.conn()
            row = dict(key=key, source="manual", company="Evil", role="Role", url="https://example.com/e",
                       found_at=db.iso(NOW), flags=[])
            db.insert_job(conn, row, NOW)
            db.update_job(conn, key, now=NOW, jd_path="../../victim/keep.txt")
            conn.commit()
            conn.close()
            forget_job(self.home, key, yes=True)
            self.assertTrue((outside / "keep.txt").is_file(), key)
            self.assertIsNone(self.job(key))

    def test_paths_use_the_safe_key(self):
        self.assertEqual(key_safe(self.key), self.key.replace(":", "_"))
        self.make_files(self.key)
        self.assertEqual(job_work_dir(self.home, self.key).name, self.key.replace(":", "_"))
        self.assertTrue(self.home.joinpath("work", self.key.replace(":", "_")).is_dir())


class ForgetCLI(ForgetCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(list(argv))
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME", None)
            else:
                os.environ["JOBINTHEBAG_HOME"] = old
        return code, out.getvalue(), err.getvalue()

    def test_without_yes_exits_1_and_deletes_nothing(self):
        code, out, _ = self.run_cli("forget", self.key)
        self.assertEqual(code, 1)
        self.assertIn(self.key, out)
        self.assertIn("--yes", out)
        self.assertIsNotNone(self.job(self.key))

    def test_yes_deletes_and_exits_0(self):
        code, out, _ = self.run_cli("forget", self.key, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("forgot", out)
        self.assertIsNone(self.job(self.key))

    def test_the_dashboard_no_longer_shows_it(self):
        page = dashboard.write(self.home, NOW)
        self.assertIn(self.key, Path(page).read_text(encoding="utf-8"))
        self.run_cli("forget", self.key, "--yes")
        self.assertFalse(self.key in Path(page).read_text(encoding="utf-8"))

    def test_unknown_key_exits_1(self):
        code, _, err = self.run_cli("forget", "mn:nope", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("no job", err)


if __name__ == "__main__":
    unittest.main()
