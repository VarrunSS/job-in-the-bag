"""How a run uses company boards and Reed: failures stay apart, nearby jobs pass, and a double lends its description."""
import json
import unittest
from datetime import timedelta
from pathlib import Path

from jobinthebag import db, runner, triage, workflow
from jobinthebag.config import db_path, load_profile
from jobinthebag.jd.boards import BoardsResolver
from jobinthebag.models import JDResult
from tests.test_jd_boards import FakeHttp
from tests.test_jd_boards import job as board_job
from tests.test_sources_more import posting
from tests.test_workflow import NOW, BrokenSource, FakeEmail, WorkflowCase, raw

JD = "A long description of the role. " * 20


class Reed:
    """Finds jobs without a description, as Reed does."""
    name = "reed"

    def __init__(self, jobs, text=JD, errors=()):
        self.jobs, self.text, self.errors, self.since, self.asked = jobs, text, list(errors), [], []
        self.known = None

    def collect(self, since):
        self.since.append(since)
        return [j for j in self.jobs if not self.known(j.key)]

    def fetch_jd(self, job):
        self.asked.append(job.key)
        return JDResult(self.text) if self.text else None


def reed_job(n, company="Sample Ledger", location="Croydon", flags=("near",)):
    return raw(f"rd:{n}", "Senior .NET Developer", company, source="reed", location=location, flags=list(flags))


class RunTests(WorkflowCase):
    def results(self):
        conn = db.connect(db_path(self.home))
        try:
            return workflow.source_results(conn)
        finally:
            conn.close()

    def test_a_job_near_a_place_counts_as_there(self):
        profile = load_profile(self.home)
        self.assertIn("outside search area", triage.apply_rules(vars(reed_job(1, flags=())), profile)[1])
        self.assertEqual(triage.apply_rules(vars(reed_job(1)), profile)[0], "queued")

    def test_a_run_reads_descriptions_only_for_jobs_that_pass(self):
        src = Reed([reed_job(1), raw("rd:2", "Graduate Software Engineer", "Gradco", source="reed", flags=["near"])])
        a = self.nxt([src])
        self.assertEqual(([j["key"] for j in a["jobs"]], src.asked), (["rd:1"], ["rd:1"]))
        self.assertEqual({k: v for k, v in self.results()["reed"].items() if k != "at"}, {"found": 2, "new": 2, "error": "", "failed": []})

    def test_a_board_that_failed_does_not_read_the_mail_again(self):
        self.nxt([FakeEmail([]), BrokenSource()])
        conn = db.connect(db_path(self.home))
        counts = db.get_counts(conn, 1)
        conn.close()
        self.assertNotIn("_unread", counts)
        self.assertEqual(counts["_boards_failed"], ["Lever"])
        self.assertIn("lever is down", self.results()["lever"]["error"])

    def test_the_card_hears_why_the_mail_was_not_read(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8").replace('mode = "dir"', 'mode = "agent"'), encoding="utf-8")
        a = self.nxt([FakeEmail([])])
        self.submit(a, {"saved": 0, "unread": "no mail tool"})
        self.nxt([FakeEmail([])])
        self.assertEqual(self.results()["email_alerts"]["error"], "your email was not read: no mail tool")

    def test_boards_look_back_as_far_as_the_oldest_job_wanted(self):
        src, mail = Reed([]), FakeEmail([])
        self.nxt([mail, src])
        self.assertEqual((mail.since_seen, src.since), ([NOW - timedelta(days=3)], [NOW - timedelta(hours=96)]))

    def test_a_part_that_failed_is_kept_for_the_card(self):
        src = Reed([reed_job(1)], errors=["Reed has had too many requests for now. The next run tries again"])
        self.nxt([src])
        self.assertIn("too many requests", self.results()["reed"]["error"])

    def test_a_waiting_job_takes_the_description_of_its_double(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8") + "\n[jd]\nchain = []\n", encoding="utf-8")
        waiting = raw("li:1", "Senior .NET Developer", "Sample Ledger Ltd")
        r = self.nxt([FakeEmail([waiting])])
        self.assertEqual((r["action"], self.job("li:1")["status"]), ("report", "needs_jd"))
        self.submit(r, {})
        src = Reed([reed_job(1, location="London")])
        later = NOW + timedelta(hours=2)       # too soon to try the job again by itself
        self.assertEqual(self.nxt([src], now=NOW)["action"], "done")
        a = self.nxt([src], now=later)
        self.assertEqual((self.job("rd:1")["reason"], self.job("li:1")["status"], src.asked), ("duplicate of li:1", "fetched", ["rd:1"]))
        self.assertEqual([j["key"] for j in a["jobs"]], ["li:1"])


class ResolverTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conn = db.connect(Path(tmp.name) / "x.db")
        self.addCleanup(self.conn.close)

    def find(self, routes, company="Example Corp", role="Engineer 1"):
        http = FakeHttp(routes)
        return BoardsResolver(self.conn, http, NOW).resolve(board_job(company, role)), http

    def test_workable_by_name_only_when_the_company_matches(self):
        def board(name):
            return json.dumps({"name": name, "jobs": [{"title": "Engineer 1", "shortcode": "A", "description": JD}]}).encode()
        got, _ = self.find({"workable.com/api/v1/widget/accounts/example?": board("Another Company")})
        self.assertIsNone(got)
        self.conn.execute("DELETE FROM boards")
        got, _ = self.find({"workable.com/api/v1/widget/accounts/example?": board("Example Corp Ltd")})
        self.assertIn("A long description", got.text)
        self.assertEqual(db.get_board(self.conn, "example")["kind"], "workable")

    def test_smartrecruiters_reads_the_one_description(self):
        detail = json.dumps({"jobAd": {"sections": {"jobDescription": {"text": JD}}}}).encode()
        got, http = self.find({"/postings/1": detail, "companies/example/postings?": json.dumps({"totalFound": 2, "content": [posting(1), posting(2)]}).encode()})
        self.assertIn("A long description", got.text)
        self.assertEqual(sum("smartrecruiters.com/v1/companies/example/postings/" in u for u in http.urls), 1)
        self.assertEqual(db.get_board(self.conn, "example")["kind"], "smartrecruiters")

    def test_an_empty_smartrecruiters_answer_is_no_board(self):
        self.assertIsNone(self.find({"smartrecruiters": b'{"totalFound": 0, "content": []}'})[0])
        self.assertEqual(db.get_board(self.conn, "example")["kind"], "")

    def test_a_company_with_no_board_is_looked_up_again_when_there_are_new_kinds(self):
        db.set_board(self.conn, "example", "", "", NOW)          # what an older version wrote
        self.assertTrue(self.find({})[1].urls)
        self.assertEqual(self.find({})[1].urls, [])


class KeyFileTests(unittest.TestCase):
    def test_a_background_run_may_not_read_the_key(self):
        _, denied = runner.permissions("python", Path("/opt/x/scripts/jobinthebag.py"), Path("/home/sam/jobs"))
        self.assertIn("Read(//home/sam/jobs/reed.key)", denied)


if __name__ == "__main__":
    unittest.main()
