import json
import tempfile
import unittest
from pathlib import Path

from jobinthebag import db
from jobinthebag.errors import DBError


class DBTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "t.db"

    def open(self):
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        return conn

    def test_fresh_db_has_schema(self):
        conn = self.open()
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"jobs", "events", "runs", "actions", "applications", "schema_version"} <= tables)
        self.assertEqual(db.schema_version(conn), max(db.MIGRATIONS))

    def test_reconnect_is_idempotent(self):
        self.open().close()
        conn = self.open()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0], 1)

    def test_incremental_migration_keeps_data(self):
        conn = self.open()
        db.insert_job(conn, dict(key="x:1", source="t", company="C", role="R"))
        conn.commit()
        nxt = max(db.MIGRATIONS) + 1
        newer = {**db.MIGRATIONS, nxt: "ALTER TABLE jobs ADD COLUMN extra TEXT;"}
        self.assertEqual(db.migrate(conn, newer), nxt)
        self.assertEqual(db.schema_version(conn), nxt)
        self.assertEqual(conn.execute("SELECT company, extra FROM jobs").fetchone()[:], ("C", None))

    def test_failed_migration_rolls_back(self):
        conn = self.open()
        before = db.schema_version(conn)
        bad = {**db.MIGRATIONS, before + 1: "CREATE TABLE ok_table (a); SELECT nope FROM missing;"}
        with self.assertRaises(DBError):
            db.migrate(conn, bad)
        self.assertEqual(db.schema_version(conn), before)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        self.assertNotIn("ok_table", names)

    def test_mail_state_roundtrip(self):
        conn = self.open()
        self.assertEqual(db.get_mail_state(conn, "a|b|INBOX"), ("", 0))
        db.set_mail_state(conn, "a|b|INBOX", "77", 12)
        db.set_mail_state(conn, "a|b|INBOX", "77", 15)
        self.assertEqual(db.get_mail_state(conn, "a|b|INBOX"), ("77", 15))
        self.assertEqual(db.get_mail_state(conn, "other"), ("", 0))

    def test_finish_run_keeps_a_note(self):
        conn = self.open()
        rid = db.start_run(conn, db.utcnow())
        db.finish_run(conn, rid, note="closed as stale")
        self.assertEqual(db.get_run(conn, rid)["notes"], "closed as stale")

    def test_newer_database_refused(self):
        conn = self.open()
        conn.execute("UPDATE schema_version SET version = 99")
        conn.commit()
        with self.assertRaises(DBError):
            db.migrate(conn)

    def test_status_change_writes_event(self):
        conn = self.open()
        db.insert_job(conn, dict(key="x:1", source="t", company="C", role="R"))
        db.set_status(conn, "x:1", "dropped", "because", run_id=3, score=5.0)
        job = db.get_job(conn, "x:1")
        self.assertEqual((job["status"], job["reason"], job["score"]), ("dropped", "because", 5.0))
        events = conn.execute("SELECT kind, data FROM events WHERE key = 'x:1' ORDER BY id").fetchall()
        self.assertEqual([e["kind"] for e in events], ["found", "status"])
        self.assertEqual(json.loads(events[1]["data"]),
                         {"from": "new", "to": "dropped", "reason": "because", "run": 3})

    def test_update_job_rejects_status_and_unknown(self):
        conn = self.open()
        db.insert_job(conn, dict(key="x:1", source="t"))
        with self.assertRaises(ValueError):
            db.update_job(conn, "x:1", status="queued")
        with self.assertRaises(ValueError):
            db.update_job(conn, "x:1", bogus=1)

    def test_runs_counts_and_actions(self):
        conn = self.open()
        now = db.utcnow()
        rid = db.start_run(conn, now)
        db.bump(conn, rid, "collected", 2)
        db.bump(conn, rid, "dropped", sub="a")
        db.bump(conn, rid, "dropped", sub="a")
        db.append_count(conn, rid, "errors", "boom")
        self.assertEqual(db.get_counts(conn, rid), {"collected": 2, "dropped": {"a": 2}, "errors": ["boom"]})
        self.assertEqual(db.open_run(conn)["id"], rid)
        aid = db.create_action(conn, rid, "report", {"text": "t"})
        self.assertEqual(db.open_action(conn, rid)["id"], aid)
        db.close_action(conn, aid, {})
        self.assertIsNone(db.open_action(conn, rid))
        db.finish_run(conn, rid)
        self.assertIsNone(db.open_run(conn))
        self.assertEqual(db.last_finished_run(conn)["id"], rid)

    def test_applications_upsert(self):
        conn = self.open()
        db.set_application(conn, "x:1", "2026-12-01")
        db.set_application(conn, "x:1", "2026-12-01", "rejected")
        self.assertEqual(conn.execute("SELECT outcome FROM applications").fetchall()[0][0], "rejected")


if __name__ == "__main__":
    unittest.main()
