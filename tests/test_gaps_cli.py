"""`jobinthebag gaps` commands: list, tag, retopic, answer, done and due."""
import contextlib
import io
import json
import os
import unittest

from jobinthebag import cli, db, gaps, workflow
from jobinthebag.config import db_path, facts_path, job_work_dir
from tests.test_tailoring_workflow import GOOD, NOW, TailorCase

RXJS_YES = {"answer": "yes", "skill": {"name": "RxJS", "roles": ["Examplecorp"], "depth": "strong"}}


class GapsCLI(TailorCase):
    def setUp(self):
        super().setUp()
        old = os.environ.get("JOBINTHEBAG_HOME")
        os.environ["JOBINTHEBAG_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("JOBINTHEBAG_HOME", old) if old is not None
                        else os.environ.pop("JOBINTHEBAG_HOME", None))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def conn(self):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        return conn

    def add_gap_job(self, key, company, status, items):
        conn = self.conn()
        db.insert_job(conn, {"key": key, "source": "test", "company": company, "role": "Dev", "status": status}, NOW)
        conn.commit()
        wd = job_work_dir(self.home, key)
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "critique.json").write_text(json.dumps({"score": 70, "verdict": "send", "fixes": [], "gaps": items}),
                                          encoding="utf-8")

    def test_list_backfills_and_prints_ranked_topics(self):
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS missing"}, "Go is core"])
        self.add_gap_job("t:2", "Bolt", "ready", [{"topic": "rxjs", "text": "no RxJS"}])
        code, out, err = self.run_cli("gaps", "list")
        self.assertEqual(code, 0, err)
        self.assertIn("RxJS", out)
        self.assertIn("2 job", out)
        self.assertIn("Go is core", out)                    # the untagged gap, with its id
        code, out, _ = self.run_cli("gaps", "list", "--json")
        data = json.loads(out)
        self.assertEqual([t["topic"] for t in data["topics"]], ["RxJS"])
        self.assertEqual(len(data["untagged"]), 1)

    def test_tag_and_retopic(self):
        self.add_gap_job("t:1", "Acme", "ready", ["no logs"])
        self.add_gap_job("t:2", "Bolt", "ready", ["no monitoring"])
        _, out, _ = self.run_cli("gaps", "list", "--json")
        ids = {u["text"]: u["id"] for u in json.loads(out)["untagged"]}
        mapping = json.dumps({str(ids["no logs"]): "Logging", str(ids["no monitoring"]): "Monitoring"})
        self.assertEqual(self.run_cli("gaps", "tag", "--json", mapping)[0], 0)
        self.assertEqual(self.run_cli("gaps", "retopic", "Monitoring", "Logging")[0], 0)
        _, out, _ = self.run_cli("gaps", "list", "--json")
        topics = json.loads(out)["topics"]
        self.assertEqual([(t["topic"], len(t["jobs"])) for t in topics], [("Logging", 2)])

    def test_answer_no_then_list_hides_it(self):
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "Go", "text": "Go is core"}])
        self.run_cli("gaps", "list")
        code, out, err = self.run_cli("gaps", "answer", "Go", "--json", '{"answer": "no"}')
        self.assertEqual(code, 0, err)
        _, out, _ = self.run_cli("gaps", "list", "--json")
        self.assertEqual(json.loads(out)["topics"], [])

    def test_answer_yes_writes_and_refreshes_open_hashes(self):
        self.add_job()
        a = self.nxt()
        self.assertEqual(a["action"], "tailor")
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS missing"}])
        self.run_cli("gaps", "list")
        code, out, err = self.run_cli("gaps", "answer", "RxJS", "--json", json.dumps(RXJS_YES))
        self.assertEqual(code, 0, err)
        self.assertIn("RxJS", out)
        conn = self.conn()
        payload = json.loads(db.get_action(conn, a["id"])["payload"])
        self.assertEqual(payload["_hashes"]["facts"], workflow._sha(facts_path(self.home)))
        self.submit(a, self.plan_result(a, GOOD))           # not refused with "profile data changed"
        self.assertEqual(self.nxt()["action"], "critique")

    def test_answer_refreshes_only_facts_and_bullets_hashes(self):
        self.add_job()
        a = self.nxt()
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS missing"}])
        self.run_cli("gaps", "list")
        track = self.home / "tracks" / "a.json"
        track.write_text(track.read_text(encoding="utf-8") + " ", encoding="utf-8")     # changed behind JobInTheBag's back
        self.run_cli("gaps", "answer", "RxJS", "--json", json.dumps(RXJS_YES))
        payload = json.loads(db.get_action(self.conn(), a["id"])["payload"])
        self.assertEqual(payload["_hashes"]["facts"], workflow._sha(facts_path(self.home)))
        self.assertNotEqual(payload["_hashes"]["track"], workflow._sha(track))
        with self.assertRaises(workflow.WorkflowError):
            self.submit(a, self.plan_result(a, GOOD))

    def test_answer_leaves_hashes_alone_when_facts_changed_before(self):
        self.add_job()
        a = self.nxt()
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS missing"}])
        self.run_cli("gaps", "list")
        old = json.loads(db.get_action(self.conn(), a["id"])["payload"])["_hashes"]
        ff = facts_path(self.home)
        ff.write_text(ff.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
        self.run_cli("gaps", "answer", "RxJS", "--json", json.dumps(RXJS_YES))
        self.assertEqual(json.loads(db.get_action(self.conn(), a["id"])["payload"])["_hashes"], old)

    def test_answer_bad_json_reports_and_changes_nothing(self):
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "RxJS", "text": "RxJS missing"}])
        self.run_cli("gaps", "list")
        before = facts_path(self.home).read_bytes()
        for bad in ("{not json", '{"answer": "maybe"}',
                    '{"answer": "yes", "skill": {"name": "RxJS", "roles": ["Nowhere"], "depth": "strong"}}'):
            code, _, err = self.run_cli("gaps", "answer", "RxJS", "--json", bad)
            self.assertEqual(code, 1, bad)
            self.assertTrue(err.startswith("error:"))
        self.assertEqual(facts_path(self.home).read_bytes(), before)
        _, out, _ = self.run_cli("gaps", "list", "--json")
        self.assertEqual(json.loads(out)["topics"][0]["status"], "open")

    def test_done_lists_affected_jobs_by_status(self):
        for key, company, status in (("t:1", "Acme", "ready"), ("t:2", "Bolt", "tailored"),
                                     ("t:3", "Cove", "applied")):
            self.add_gap_job(key, company, status, [{"topic": "RxJS", "text": f"RxJS missing at {company}"}])
        self.run_cli("gaps", "list")
        self.run_cli("gaps", "answer", "RxJS", "--json", json.dumps(RXJS_YES))
        code, out, err = self.run_cli("gaps", "done")
        self.assertEqual(code, 0, err)
        self.assertIn("jobinthebag tailor t:1", out)
        self.assertIn("Bolt", out)
        self.assertIn("being tailored now", out)
        self.assertNotIn("Cove", out)
        self.assertFalse(gaps.due(self.conn(), db.utcnow())["due"])

    def test_due_json(self):
        self.add_gap_job("t:1", "Acme", "ready", [{"topic": "Go", "text": "Go is core"}])
        code, out, _ = self.run_cli("gaps", "due", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"due": True, "topics": 1, "jobs": 1})


if __name__ == "__main__":
    unittest.main()
