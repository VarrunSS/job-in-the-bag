"""Critique gaps carry topics; topics answered no reach the critic; gaps on yes topics are noted."""
import json
import unittest
from pathlib import Path

from jobinthebag import db, gaps
from jobinthebag.config import db_path
from jobinthebag.errors import WorkflowError
from tests.test_tailoring_workflow import NOW, TailorCase

TAGGED = {"score": 80, "verdict": "send", "fixes": [],
          "gaps": [{"topic": "RxJS", "text": "RxJS missing"}, "Go"]}


class CritiqueGapTopics(TailorCase):
    def conn(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        return conn

    def test_critique_accepts_topic_objects(self):
        self.add_job()
        c = self.tailor_pass()
        self.submit(c, TAGGED)
        saved = json.loads(Path(c["critique_out"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["gaps"], TAGGED["gaps"])
        conn = self.conn()
        self.assertEqual([t["topic"] for t in gaps.list_topics(conn)], ["RxJS"])
        self.assertEqual([u["text"] for u in gaps.untagged(conn)], ["Go"])

    def test_critique_rejects_bad_gap_objects(self):
        self.add_job()
        c = self.tailor_pass()
        for bad in ({"topic": "", "text": "x"}, {"text": "x"}, 3):
            with self.assertRaises(WorkflowError) as e:
                self.submit(c, {"score": 80, "verdict": "send", "fixes": [], "gaps": [bad]})
            self.assertIn("gaps", str(e.exception))

    def test_fix_payload_gaps_are_plain_text(self):
        self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": 60, "verdict": "fix", "fixes": ["Lead with Angular"],
                        "gaps": [{"topic": "RxJS", "text": "RxJS missing"}]})
        f = self.nxt()
        self.assertEqual(f["action"], "fix")
        self.assertEqual(f["gaps"], ["RxJS missing"])

    def test_critique_brief_lists_no_topics(self):
        conn = self.conn()
        db.insert_job(conn, {"key": "t:9", "source": "test", "company": "Acme", "role": "Dev"}, NOW)
        gaps.collect(conn, "t:9", [{"topic": "Go", "text": "Go is the core language"}], NOW)
        gaps.set_status(conn, "Go", "no", NOW)
        self.add_job()
        c = self.tailor_pass()
        self.assertEqual(c["action"], "critique")
        self.assertEqual(c["no_topics"], ["Go"])

    def test_gap_on_yes_topic_noted_once(self):
        conn = self.conn()
        db.insert_job(conn, {"key": "t:9", "source": "test", "company": "Acme", "role": "Dev"}, NOW)
        gaps.collect(conn, "t:9", [{"topic": "RxJS", "text": "old"}], NOW)
        gaps.set_status(conn, "RxJS", "yes", NOW)
        self.add_job()
        c = self.tailor_pass()
        self.submit(c, TAGGED)
        counts = db.get_counts(conn, c["run_id"])
        self.assertEqual(counts.get("_gap_after_yes"), [f"RxJS for Examplecorp ({c['key']})"])


if __name__ == "__main__":
    unittest.main()
