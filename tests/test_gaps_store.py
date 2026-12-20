"""Gap store: topics, merging, ranking, backfill and when the interview is due."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobinthebag import db, gaps
from jobinthebag.config import db_path, job_work_dir
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


class GapStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = copy_home(Path(self.tmp.name))
        self.conn = db.connect(db_path(self.home))
        self.facts = model.load_facts(self.home / "facts.toml")
        for i, company in enumerate(("Acme", "Bolt", "Cove", "Dune"), 1):
            db.insert_job(self.conn, {"key": f"t:{i}", "source": "test", "company": company, "role": "Dev"}, NOW)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def names(self, **kw):
        return [t["topic"] for t in gaps.list_topics(self.conn, **kw)]

    def test_topic_key_folds_case_dots_and_spaces(self):
        self.assertEqual(gaps.topic_key("Node.js"), gaps.topic_key("node js"))
        self.assertEqual(gaps.topic_key("Node.js"), gaps.topic_key("NodeJS"))

    def test_topic_key_uses_facts_alias(self):
        self.assertEqual(gaps.topic_key("MSSQL", self.facts), gaps.topic_key("SQL Server", self.facts))

    def test_collect_accepts_strings_and_objects_and_is_idempotent(self):
        items = ["Go", {"topic": "RxJS", "text": "RxJS missing"}]
        gaps.collect(self.conn, "t:1", items, NOW)
        rows = gaps.collect(self.conn, "t:1", items, NOW)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM gaps").fetchone()[0], 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual([u["text"] for u in gaps.untagged(self.conn)], ["Go"])
        self.assertEqual(self.names(), ["RxJS"])

    def test_collect_cleans_and_caps_text(self):
        gaps.collect(self.conn, "t:1", [("ab\ncd\x07 " * 300)], NOW)
        text = gaps.untagged(self.conn)[0]["text"]
        self.assertNotIn("\n", text)
        self.assertNotIn("\x07", text)
        self.assertLessEqual(len(text), 300)

    def test_list_topics_ranks_open_by_job_count_then_skipped(self):
        gaps.collect(self.conn, "t:1", [{"topic": "A", "text": "a1"}, {"topic": "B", "text": "b1"},
                                        {"topic": "C", "text": "c1"}], NOW)
        gaps.collect(self.conn, "t:2", [{"topic": "A", "text": "a2"}, {"topic": "C", "text": "c2"}], NOW)
        gaps.collect(self.conn, "t:3", [{"topic": "C", "text": "c3"}], NOW)
        gaps.set_status(self.conn, "C", "skipped", NOW)
        self.assertEqual(self.names(), ["A", "B", "C"])
        top = gaps.list_topics(self.conn)[0]
        self.assertEqual(sorted(j["company"] for j in top["jobs"]), ["Acme", "Bolt"])

    def test_no_topic_is_never_listed_even_with_new_gaps(self):
        gaps.collect(self.conn, "t:1", [{"topic": "A", "text": "a1"}], NOW)
        gaps.set_status(self.conn, "A", "no", NOW)
        gaps.collect(self.conn, "t:2", [{"topic": "a", "text": "a2"}], NOW)
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(include_all=True), ["A"])

    def test_tag_and_retopic_merge_counts(self):
        gaps.collect(self.conn, "t:1", ["no logs"], NOW)
        gaps.collect(self.conn, "t:2", ["no monitoring"], NOW)
        ids = {u["text"]: u["id"] for u in gaps.untagged(self.conn)}
        gaps.tag(self.conn, {str(ids["no logs"]): "Logging", str(ids["no monitoring"]): "Monitoring and logging"}, NOW)
        self.assertEqual(len(self.names()), 2)
        gaps.retopic(self.conn, "Monitoring and logging", "Logging", NOW)
        topics = gaps.list_topics(self.conn)
        self.assertEqual([t["topic"] for t in topics], ["Logging"])
        self.assertEqual(len(topics[0]["jobs"]), 2)

    def test_retopic_keeps_stronger_status(self):
        gaps.collect(self.conn, "t:1", [{"topic": "A", "text": "a1"}, {"topic": "B", "text": "b1"}], NOW)
        gaps.set_status(self.conn, "B", "no", NOW)
        gaps.retopic(self.conn, "A", "B", NOW)
        self.assertEqual(self.names(), [])

    def test_empty_topic_refused(self):
        gaps.collect(self.conn, "t:1", ["x", {"topic": "Logging", "text": "y"}], NOW)
        gid = str(gaps.untagged(self.conn)[0]["id"])
        with self.assertRaises(JobInTheBagError):
            gaps.tag(self.conn, {gid: "  "}, NOW)
        with self.assertRaises(JobInTheBagError):
            gaps.retopic(self.conn, "Logging", "", NOW)
        with self.assertRaises(JobInTheBagError):
            gaps.tag(self.conn, {"9999": "Go"}, NOW)
        with self.assertRaises(JobInTheBagError):
            gaps.set_status(self.conn, "Nope", "no", NOW)
        self.assertEqual(len(gaps.untagged(self.conn)), 1)
        self.assertEqual(self.names(), ["Logging"])

    def test_backfill_reads_critique_files_once(self):
        for key, items in (("t:1", ["Go", {"topic": "RxJS", "text": "r"}]), ("t:2", ["Oracle"])):
            wd = job_work_dir(self.home, key)
            wd.mkdir(parents=True, exist_ok=True)
            (wd / "critique.json").write_text(json.dumps({"score": 70, "verdict": "send", "fixes": [],
                                                          "gaps": items}), encoding="utf-8")
        self.assertEqual(gaps.backfill(self.conn, self.home, NOW), 3)
        self.assertEqual(gaps.backfill(self.conn, self.home, NOW), 0)

    def test_due_rules(self):
        self.assertFalse(gaps.due(self.conn, NOW)["due"])
        gaps.collect(self.conn, "t:1", [{"topic": "A", "text": "a"}], NOW)
        self.assertEqual(gaps.due(self.conn, NOW), {"due": True, "topics": 1, "jobs": 1})
        gaps.set_last_interview(self.conn, NOW - timedelta(days=6))
        self.assertFalse(gaps.due(self.conn, NOW)["due"])
        gaps.set_last_interview(self.conn, NOW - timedelta(days=7))
        self.assertTrue(gaps.due(self.conn, NOW)["due"])
        self.assertEqual(gaps.last_interview(self.conn), NOW - timedelta(days=7))

    def test_topic_found_by_its_own_name_before_facts_aliases(self):
        gaps.collect(self.conn, "t:1", [{"topic": "MSSQL", "text": "m"}], NOW)          # stored before the alias was known
        gaps.collect(self.conn, "t:2", [{"topic": "SQL Server", "text": "s"}], NOW, self.facts)
        gaps.set_status(self.conn, "SQL Server", "yes", NOW, facts=self.facts)
        gaps.set_status(self.conn, "MSSQL", "no", NOW, facts=self.facts)
        status = {t["topic"]: t["status"] for t in gaps.list_topics(self.conn, include_all=True)}
        self.assertEqual(status, {"MSSQL": "no", "SQL Server": "yes"})

    def test_retopic_merge_sticks_for_new_gaps(self):
        gaps.collect(self.conn, "t:1", [{"topic": "Kafka streams", "text": "k1"}, {"topic": "Kafka", "text": "k2"}], NOW)
        gaps.retopic(self.conn, "Kafka streams", "Kafka", NOW)
        gaps.set_status(self.conn, "Kafka", "no", NOW)
        gaps.collect(self.conn, "t:2", [{"topic": "Kafka streams", "text": "k3"}], NOW)
        self.assertEqual(self.names(), [])
        merged = gaps.list_topics(self.conn, include_all=True)
        self.assertEqual([(t["topic"], len(t["jobs"])) for t in merged], [("Kafka", 2)])
        gaps.set_status(self.conn, "Kafka streams", "yes", NOW)        # the old name reaches the merged topic
        self.assertEqual(gaps.list_topics(self.conn, include_all=True)[0]["status"], "yes")


if __name__ == "__main__":
    unittest.main()
