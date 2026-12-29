import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from jobinthebag import db, workflow
from jobinthebag.config import db_path, ensure_dirs, load_profile, track_path
from jobinthebag.errors import WorkflowError
from jobinthebag.models import JDResult, RawJob
from jobinthebag.sources.base import SourceError
from tests.profiles import TRACKS_AB_TOML, UK_SEARCH_TOML

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)

PROFILE = UK_SEARCH_TOML + TRACKS_AB_TOML + """
[limits]
fetch_per_run = 3

[sources.email_alerts]
enabled = true
mode = "dir"
senders = ["alerts@example.com", "jobs@example.org"]
"""


def raw(key, role, company, source="email_alerts", location="London, United Kingdom", hours_old=2,
        **kw):
    return RawJob(key=key, source=source, company=company, role=role, location=location,
                  url=f"https://example.com/{key.replace(':', '/')}",
                  posted_at=NOW - timedelta(hours=hours_old), **kw)


class FakeEmail:
    name = "email_alerts"

    def __init__(self, jobs, jds=None):
        self.jobs, self.jds, self.since_seen = jobs, jds or {}, []
        self.parsed, self.skipped, self.skipped_old, self.skipped_unknown, self.failed = 4, 1, 0, 0, 0
        self.errors = ["bad.eml: could not parse"]

    def collect(self, since):
        self.since_seen.append(since)
        return list(self.jobs)

    def fetch_jd(self, job):
        text = self.jds.get(job.key)
        return JDResult(text) if text else None


class FakeATS:
    name = "greenhouse"

    def __init__(self, jobs):
        self.jobs = jobs

    def collect(self, since):
        return list(self.jobs)

    def fetch_jd(self, job):
        return None


class BrokenSource:
    name = "lever"

    def collect(self, since):
        raise SourceError("lever is down")

    def fetch_jd(self, job):
        return None


class WorkflowCase(unittest.TestCase):
    profile_text = PROFILE

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        ensure_dirs(self.home)
        (self.home / "profile.toml").write_text(self.profile_text, encoding="utf-8")
        track_path(self.home, load_profile(self.home).tracks[0]).write_text("A resume", encoding="utf-8")

    def job(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_job(conn, key)
        finally:
            conn.close()

    def events(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM events WHERE key = ? ORDER BY id", (key,))]
        finally:
            conn.close()

    def nxt(self, sources, now=NOW):
        return workflow.next_action(self.home, sources=sources, now=now)

    def submit(self, action, result, now=NOW):
        return workflow.submit(self.home, action["id"], result, now=now)


class EndToEnd(WorkflowCase):
    def make_sources(self):
        email = FakeEmail([
            raw("li:1", "Senior .NET Developer", "Examplecorp"),
            raw("li:2", "QA Engineer", "Qualityco"),
            raw("li:3", "Graduate Software Engineer", "Gradco"),
            raw("li:4", "Senior Java Developer", "Javaco"),
            raw("li:5", "Senior C# Engineer", "Lowpay", salary_text="£50K/yr - £60K/yr"),
            raw("li:6", "Backend Engineer", "Berlinco", location="Berlin, Germany"),
            raw("li:7", "Senior .NET Developer", "Examplecorp Ltd"),   # same company and title as li:1
            raw("li:8", "Software Developer", "Deltaco", hours_old=200),
            raw("li:9", "Lead React Engineer", "Zetaco"),
            raw("li:10", "Software Engineer", "Gammaco", hours_old=5),
            raw("li:11", "Platform Engineer", "Blockedco"),
        ], jds={"li:10": "Build services at Gammaco.", "li:2": "QA role details."})
        gh = FakeATS([raw("gh:examplecorp:1", "Senior .NET Developer", "Examplecorp", source="greenhouse",
                          jd_text="Examplecorp wants a senior .NET developer.")])
        return email, gh

    def test_full_run_and_carry_over(self):
        (self.home / "profile.toml").write_text(
            PROFILE.replace("[search]\n", '[search]\nblocked_companies = ["Blockedco"]\n', 1), encoding="utf-8")
        email, gh = self.make_sources()
        srcs = [email, gh]

        # Run 1: collect, rules, then the judge action.
        a = self.nxt(srcs)
        self.assertEqual(a["action"], "judge_titles")
        self.assertEqual([j["key"] for j in a["jobs"]], ["li:2"])
        self.assertIn("rules", a)
        self.assertIsNotNone(email.since_seen[0])

        # Rules and duplicates were applied.
        self.assertEqual(self.job("li:3")["status"], "dropped")
        self.assertIn("excluded title", self.job("li:3")["reason"])
        self.assertIn("excluded language", self.job("li:4")["reason"])
        self.assertIn("salary below floor", self.job("li:5")["reason"])
        self.assertIn("location outside", self.job("li:6")["reason"])
        self.assertEqual(self.job("li:11")["reason"], "blocked company")
        self.assertEqual(self.job("li:7")["reason"], "duplicate of li:1")
        self.assertEqual(self.job("gh:examplecorp:1")["reason"], "duplicate of li:1")
        self.assertEqual(self.job("li:1")["status"], "queued")
        self.assertTrue(self.job("li:1")["jd_path"])  # JD arrived from the watched board
        self.assertEqual([e["data"] and json.loads(e["data"]).get("to") for e in self.events("li:3")][1:],
                         ["dropped"])

        # Resume: the same open action comes back unchanged.
        self.assertEqual(self.nxt(srcs), a)
        self.assertEqual(self.nxt(None if False else srcs), a)

        # Malformed submits are rejected and the action stays open.
        for bad in ({"decisions": [{"key": "li:2", "keep": "yes", "reason": ""}]},
                    {"decisions": []},
                    {"decisions": [{"key": "li:2", "keep": False, "reason": ""}]},
                    {"decisions": [{"key": "li:99", "keep": True, "reason": "x"}]},
                    [1, 2]):
            with self.assertRaises(WorkflowError):
                self.submit(a, bad)
        self.assertEqual(self.nxt(srcs), a)
        with self.assertRaises(WorkflowError):
            self.submit({"id": 999}, {})

        self.submit(a, {"decisions": [{"key": "li:2", "keep": True, "reason": "backend QA tooling",
                                       "strong": True}]})
        with self.assertRaises(WorkflowError):
            self.submit(a, {"decisions": []})  # already submitted
        self.assertEqual(self.job("li:2")["status"], "queued")

        # Fetch step ran: limit 3 took the stars, the rest carried or aged out.
        s = self.nxt(srcs)
        self.assertEqual(s["action"], "score")
        self.assertEqual(self.job("li:9")["status"], "needs_jd")
        self.assertEqual(self.job("li:8")["status"], "dropped")
        self.assertEqual(self.job("li:8")["reason"], "aged out")
        self.assertEqual(self.job("li:10")["status"], "queued")  # over the fetch limit, carried over
        self.assertEqual(self.job("li:2")["status"], "fetched")  # strong flag ranks it in
        keys = [j["key"] for j in s["jobs"]]
        self.assertEqual(sorted(keys), ["li:1", "li:2"])
        self.assertEqual([t["name"] for t in s["tracks"]], ["A", "B"])
        self.assertEqual(Path(s["out_path"]), self.home / "work" / str(s["id"]) / "scores.json")
        text = Path(s["jobs"][0]["jd_path"]).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Key: "))
        self.assertIn("Company: ", text)
        name = Path(s["jobs"][0]["jd_path"]).name
        self.assertTrue(name.endswith(".txt") and ":" not in name)

        def entry(key, score, track="A"):
            return {"key": key, "score": score, "band": "ok", "track": track, "reason": "fit", "flags": []}

        for bad in ([entry("li:1", 150), entry("li:2", 10)],
                    [entry("li:1", 80)],
                    [entry("li:1", 80, "Z"), entry("li:2", 10)],
                    {"scores": []}):
            with self.assertRaises(WorkflowError):
                self.submit(s, bad)
        self.assertEqual(self.nxt(srcs), s)
        self.submit(s, [entry("li:1", 80), entry("li:2", 54.5, "B")])
        self.assertEqual(self.job("li:1")["status"], "shortlisted")
        self.assertEqual(self.job("li:1")["score"], 80)
        self.assertEqual(self.job("li:2")["status"], "skipped")

        # Report.
        r = self.nxt(srcs)
        self.assertEqual(r["action"], "report")
        for part in ("Collected: ", "Dropped:", "Judged: 1", "Shortlisted:", "Examplecorp",
                     "score 80", "li:9", "Source errors", "bad.eml", "Email alerts"):
            self.assertIn(part, r["text"])
        self.assertIn("Waiting for the next run: 1 (fetch_per_run is 3)", r["text"])
        self.assertEqual(self.nxt(srcs), r)
        self.submit(r, {})
        self.assertEqual(self.nxt(srcs), {"action": "done"})
        self.assertEqual(workflow.last_report(self.home), r["text"])

        # Run 2 the next day: same postings are duplicates, carried jobs are processed.
        later = NOW + timedelta(days=1)
        s2 = self.nxt(srcs, now=later)
        self.assertEqual(s2["action"], "score")
        self.assertEqual([j["key"] for j in s2["jobs"]], ["li:10"])
        self.assertEqual(s2["run_id"], 2)
        since = email.since_seen[-1]
        self.assertEqual(since, NOW - timedelta(days=1))
        self.submit(s2, [entry("li:10", 70)], now=later)
        r2 = self.nxt(srcs, now=later)
        self.assertEqual(r2["action"], "report")
        self.assertIn("duplicates: 12", r2["text"])
        self.assertNotIn("Waiting for the next run", r2["text"])
        self.submit(r2, {}, now=later)
        self.assertEqual(self.job("li:10")["status"], "shortlisted")
        # every status change left an event
        statuses = [json.loads(e["data"])["to"] for e in self.events("li:10") if e["kind"] == "status"]
        self.assertEqual(statuses, ["queued", "fetched", "shortlisted"])

    def test_judge_drop_and_error_source(self):
        email = FakeEmail([raw("li:2", "Support Engineer", "Helpco")])
        a = self.nxt([email, BrokenSource()])
        self.submit(a, {"decisions": [{"key": "li:2", "keep": False, "reason": "mainly support"}]})
        self.assertEqual(self.job("li:2")["status"], "dropped")
        self.assertEqual(self.job("li:2")["reason"], "mainly support")
        r = self.nxt([email, BrokenSource()])
        self.assertEqual(r["action"], "report")
        self.assertIn("lever: SourceError: lever is down", r["text"])
        self.assertIn("judge 1", r["text"])

    def test_closed_posting(self):
        class Closing(FakeEmail):
            def fetch_jd(self, job):
                return JDResult("gone", open=False)
        src = Closing([raw("li:1", "Senior .NET Developer", "Examplecorp")])
        r = self.nxt([src])
        self.assertEqual(r["action"], "report")
        self.assertEqual(self.job("li:1")["status"], "closed")

    def test_run_report_refreshes_dashboard(self):
        src = FakeEmail([raw("li:2", "QA Engineer", "Qualityco")])
        a = self.nxt([src])
        workflow.skip(self.home, a["id"], now=NOW)
        r = self.nxt([src])
        self.assertEqual(r["action"], "report")
        page = self.home / "out" / "dashboard.html"
        self.assertFalse(page.exists())
        msg = self.submit(r, {})
        self.assertTrue(page.is_file())
        self.assertIn("Qualityco", page.read_text(encoding="utf-8"))
        self.assertIn(f"dashboard: {page}", msg)
        self.assertIn("Last run ", page.read_text(encoding="utf-8"))

    def test_skip_actions(self):
        src = FakeEmail([raw("li:2", "QA Engineer", "Qualityco")])
        a = self.nxt([src])
        workflow.skip(self.home, a["id"], now=NOW)
        self.assertEqual(self.job("li:2")["status"], "queued")
        r = self.nxt([src])
        self.assertEqual(r["action"], "report")
        workflow.skip(self.home, r["id"], now=NOW)
        self.assertEqual(self.nxt([src]), {"action": "done"})


class EmailAgentMode(WorkflowCase):
    profile_text = PROFILE.replace('mode = "dir"', 'mode = "agent"')

    def test_save_emails_first_and_once(self):
        src = FakeEmail([raw("li:1", "Senior .NET Developer", "Examplecorp")])
        a = self.nxt([src])
        self.assertEqual(a["action"], "save_emails")
        self.assertEqual(a["query"], "from:(alerts@example.com OR jobs@example.org) after:2026/12/10")
        self.assertEqual(a["since_epoch"], int((NOW - timedelta(days=3)).timestamp()))
        self.assertEqual(a["inbox_dir"], str(self.home / "inbox"))
        self.assertEqual(src.since_seen, [])  # not collected yet
        for bad in ({"saved": "2"}, {"saved": -1}, {}, {"saved": True}):
            with self.assertRaises(WorkflowError):
                self.submit(a, bad)
        self.assertEqual(self.nxt([src]), a)
        self.submit(a, {"saved": 2})
        nxt = self.nxt([src])
        self.assertNotEqual(nxt["action"], "save_emails")
        self.assertEqual(len(src.since_seen), 1)

    def test_since_is_clamped_to_seven_days(self):
        conn = db.connect(db_path(self.home))
        rid = db.start_run(conn, NOW, NOW - timedelta(days=30))
        db.set_count(conn, rid, "_collected", True)
        db.finish_run(conn, rid, NOW - timedelta(days=30))
        conn.commit()
        conn.close()
        a = self.nxt([FakeEmail([])])
        self.assertEqual(a["since_epoch"], int((NOW - timedelta(days=7)).timestamp()))


class ManualAdd(WorkflowCase):
    def test_add_and_paste_jd(self):
        msg = workflow.add_manual(self.home, url="https://example.com/jobs/1", company="Examplecorp",
                                  role="Senior Engineer", now=NOW)
        key = workflow.manual_key("https://example.com/jobs/1")
        self.assertEqual(len(key), len("mn:") + 10)
        self.assertEqual(self.job(key)["status"], "needs_jd")
        with self.assertRaises(WorkflowError):
            workflow.add_manual(self.home, url="https://example.com/jobs/1", now=NOW)
        workflow.add_manual(self.home, key=key, jd_text="The description.", now=NOW)
        self.assertEqual(self.job(key)["status"], "fetched")
        self.assertIn("The description.", (self.home / self.job(key)["jd_path"]).read_text(encoding="utf-8"))
        s = self.nxt([FakeEmail([])])
        self.assertEqual(s["action"], "score")
        self.assertEqual(s["jobs"][0]["key"], key)
        self.assertTrue(msg.startswith(key))

    def test_add_needs_url_or_key(self):
        with self.assertRaises(WorkflowError):
            workflow.add_manual(self.home)
        with self.assertRaises(WorkflowError):
            workflow.add_manual(self.home, key="mn:0000000000", jd_text="x")


if __name__ == "__main__":
    unittest.main()
