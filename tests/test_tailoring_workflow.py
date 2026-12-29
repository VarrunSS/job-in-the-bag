import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import config, db, workflow
from jobinthebag.config import db_path, job_out_dir, job_work_dir, out_dir
from jobinthebag.errors import ResumeError, WorkflowError
from jobinthebag.resume import model
from tests.resume_fixtures import EXAMPLE, FakeRunner, copy_home, mutated, render_kw

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
GOOD = model.read_json(EXAMPLE / "plan.json")
BAD = model.read_json(EXAMPLE / "plan-bad.json")
FIXED = mutated(GOOD, summary="Senior software engineer with 9 years of experience building .NET and Angular "
                              "systems. Strong in ASP.NET Core API design and event-driven processing on "
                              "Azure Functions. Mentors engineers and ships features end to end.")
SEND = {"score": 84, "verdict": "send", "fixes": [], "gaps": ["Kafka"]}


class TailorCase(unittest.TestCase):
    renderer, auto_export, extra = "html", False, ""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name), self.renderer, self.auto_export, self.extra)
        self.jd = (EXAMPLE / "jd" / "examplecorp-senior-dotnet.txt").read_text(encoding="utf-8")
        self.n = 0

    def add_job(self, score=82, status="shortlisted"):
        self.n += 1
        url = f"https://example.com/jobs/{self.n}"
        workflow.add_manual(self.home, url=url, company="Examplecorp", role=f"Senior .NET Engineer {self.n}",
                            jd_text=self.jd, now=NOW)
        key = workflow.manual_key(url)
        self.set_status(key, status, score=score, band="strong", track="A")
        return key

    def set_status(self, key, status, **fields):
        conn = db.connect(db_path(self.home))
        db.set_status(conn, key, status, "test", None, NOW, **fields)
        conn.commit()
        conn.close()

    def job(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return db.get_job(conn, key)
        finally:
            conn.close()

    def nxt(self):
        return workflow.next_action(self.home, sources=[], now=NOW)

    def submit(self, action, result, **kw):
        return workflow.submit(self.home, action["id"], result, now=NOW, **kw)

    def plan_result(self, action, plan):
        Path(action["plan_out"]).write_text(json.dumps(plan), encoding="utf-8")
        return {"plan": action["plan_out"]}

    def tailor_pass(self, key=None, plan=GOOD):
        """Issue a tailor action and submit a plan for it. Returns the next action (a critique)."""
        a = self.nxt()
        self.assertEqual(a["action"], "tailor", a)
        self.submit(a, self.plan_result(a, plan))
        return self.nxt()

    def to_ready(self, **kw):
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, SEND, **kw)
        return key


class TailorAction(TailorCase):
    def test_tailor_action_payload(self):
        key = self.add_job()
        a = self.nxt()
        self.assertEqual(a["action"], "tailor")
        self.assertEqual(a["key"], key)
        self.assertEqual(a["track"], "A")
        self.assertEqual((a["attempt"], a["max_attempts"], a["check_fails"]), (1, 3, []))
        for k in ("jd_path", "track_path", "bullets_path", "facts_path"):
            self.assertTrue(Path(a[k]).is_file(), k)
        self.assertEqual(Path(a["plan_out"]), job_work_dir(self.home, key) / "plan.json")
        self.assertEqual(self.job(key)["status"], "tailoring")
        self.assertEqual(self.nxt(), a)                  # the same open action comes back

    def limit(self, n):
        with open(self.home / "bullets.toml", "a", encoding="utf-8") as f:
            f.write(f"\n[most.A]\nExamplecorp = {n}\n")

    def test_a_plan_over_a_bullet_limit_is_sent_back(self):
        self.limit(1)
        self.add_job()
        a = self.nxt()
        self.assertEqual(a["most"], {"Examplecorp": 1})
        with self.assertRaisesRegex(WorkflowError, "may have at most 1"):
            self.submit(a, self.plan_result(a, GOOD))
        self.assertIn("bullet-limit", " ".join(self.nxt()["check_fails"]))
        short = {**GOOD, "roles": {**GOOD["roles"], "Examplecorp": GOOD["roles"]["Examplecorp"][:1]}}
        with self.assertRaises(WorkflowError) as e:   # what else is wrong with the shorter plan is not about the limit
            self.submit(a, self.plan_result(a, {**short, "headline": ""}))
        self.assertNotIn("at most", str(e.exception))

    def test_the_limit_reaches_a_fix_and_spares_a_resume_that_is_done(self):
        self.add_job()
        c = self.tailor_pass()
        self.limit(1)
        self.submit(c, {"score": 78, "verdict": "send", "fixes": ["Shorten the first bullet"], "gaps": []})
        self.assertEqual(self.nxt()["most"], {"Examplecorp": 1})

    def test_a_waiting_resume_ignores_a_later_limit(self):
        key = self.to_ready()
        self.limit(1)
        profile = config.load_profile(self.home)
        plan = job_work_dir(self.home, key) / "plan.json"
        data = workflow._load_tailor_data(self.home, profile, "A", plan.parent)
        self.assertEqual([r.name for r in workflow._evaluate(profile, data, plan)[1].results if r.level == "FAIL"], [])

    def test_threshold_and_status(self):
        self.add_job(score=69)                           # below thresholds.tailor
        self.add_job(score=90, status="skipped")
        a = self.nxt()
        self.assertEqual(a["action"], "report")
        self.assertNotIn("Tailoring:", a["text"])

    def test_highest_scores_first_and_cap(self):
        self.home.joinpath("profile.toml").write_text(
            self.home.joinpath("profile.toml").read_text(encoding="utf-8").replace("tailor_per_run = 3", "tailor_per_run = 2"),
            encoding="utf-8")
        low, high, mid = self.add_job(75), self.add_job(95), self.add_job(85)
        a = self.nxt()
        self.assertEqual(a["key"], high)
        workflow.skip(self.home, a["id"], now=NOW)
        b = self.nxt()
        self.assertEqual(b["key"], mid)
        workflow.skip(self.home, b["id"], now=NOW)
        r = self.nxt()
        self.assertEqual(r["action"], "report")           # cap of 2 reached
        self.assertEqual(self.job(low)["status"], "shortlisted")

    def test_manual_tailor_is_outside_the_cap(self):
        self.home.joinpath("profile.toml").write_text(
            self.home.joinpath("profile.toml").read_text(encoding="utf-8").replace("tailor_per_run = 3", "tailor_per_run = 1"),
            encoding="utf-8")
        first, second, third = self.add_job(95), self.add_job(90), self.add_job(88)
        a = self.nxt()
        self.assertEqual(a["key"], first)
        msg = workflow.request_tailor(self.home, second, now=NOW)
        self.assertIn("queued", msg)
        self.assertIn("tailor-requested", self.job(second)["flags"])
        workflow.skip(self.home, a["id"], now=NOW)
        b = self.nxt()
        self.assertEqual((b["action"], b["key"]), ("tailor", second))   # cap of 1 was already used
        self.assertNotIn("tailor-requested", self.job(second)["flags"])
        workflow.skip(self.home, b["id"], now=NOW)
        r = self.nxt()
        self.assertEqual(r["action"], "report")           # the third job is over the cap and not requested
        self.assertEqual(self.job(third)["status"], "shortlisted")

    def test_manual_tailor_can_start_a_skipped_job_and_restart_a_finished_one(self):
        key = self.add_job(score=40, status="skipped")
        workflow.request_tailor(self.home, key, now=NOW)
        a = self.nxt()
        self.assertEqual((a["action"], a["key"]), ("tailor", key))
        self.submit(a, self.plan_result(a, GOOD))
        c = self.nxt()
        self.submit(c, SEND)
        self.assertEqual(self.job(key)["status"], "ready")
        workflow.request_tailor(self.home, key, now=NOW)    # a finished job can be tailored again
        again = self.nxt()
        self.assertEqual((again["action"], again["key"], again["attempt"]), ("tailor", key, 1))
        self.assertEqual(self.job(key)["status"], "tailoring")

    def test_manual_request_refusals(self):
        with self.assertRaises(WorkflowError):
            workflow.request_tailor(self.home, "mn:nope", now=NOW)
        key = self.add_job(status="dropped")
        with self.assertRaises(WorkflowError) as cm:
            workflow.request_tailor(self.home, key, now=NOW)
        self.assertIn("status dropped", str(cm.exception))
        key = self.add_job()
        self.nxt()                                         # now tailoring
        with self.assertRaises(WorkflowError) as cm:
            workflow.request_tailor(self.home, key, now=NOW)
        self.assertIn("already being tailored", str(cm.exception))

    def test_manual_request_needs_valid_resume_data(self):
        key = self.add_job()
        (self.home / "bullets.toml").unlink()
        with self.assertRaises(ResumeError):
            workflow.request_tailor(self.home, key, now=NOW)

    def test_resume_data_problem_skips_auto_tailoring_for_the_run(self):
        key = self.add_job()
        (self.home / "facts.toml").write_text("[skills.X]\ndepth = 'bad'\n", encoding="utf-8")
        a = self.nxt()
        self.assertEqual(a["action"], "report")
        self.assertIn("tailoring skipped", a["text"])
        self.assertIn("validate-profile-data", a["text"])
        self.assertEqual(self.job(key)["status"], "shortlisted")


class RetryAndReview(TailorCase):
    def test_check_fails_go_back_on_the_same_action(self):
        key = self.add_job()
        a = self.nxt()
        with self.assertRaises(WorkflowError) as cm:
            self.submit(a, self.plan_result(a, BAD))
        msg = str(cm.exception)
        self.assertEqual(len(msg.splitlines()), 1)
        self.assertIn("try 1 of 3", msg)
        self.assertIn("bullet-ids", msg)
        again = self.nxt()
        self.assertEqual(again["id"], a["id"])
        self.assertEqual(again["attempt"], 2)
        self.assertTrue(any(f.startswith("bullet-ids:") for f in again["check_fails"]))
        self.assertTrue(any(f.startswith("never-claim:") for f in again["check_fails"]))
        self.assertEqual(self.job(key)["status"], "tailoring")
        # the second try passes: the job moves on to the critic, and the retry did not open a new action
        self.submit(again, self.plan_result(again, GOOD))
        self.assertEqual(self.job(key)["status"], "tailored")
        self.assertEqual(self.nxt()["action"], "critique")

    def test_three_failed_tries_end_in_needs_review(self):
        key = self.add_job()
        a = self.nxt()
        for _ in range(2):
            with self.assertRaises(WorkflowError):
                self.submit(self.nxt(), self.plan_result(a, BAD))
        msg = self.submit(self.nxt(), self.plan_result(a, BAD))
        self.assertIn("needs_review", msg)
        j = self.job(key)
        self.assertEqual(j["status"], "needs_review")
        issues = json.loads((job_work_dir(self.home, key) / "issues.json").read_text(encoding="utf-8"))["issues"]
        self.assertTrue(any(i.startswith("bullet-ids:") for i in issues))
        r = self.nxt()
        self.assertEqual(r["action"], "report")
        self.assertIn("Tailoring: started 1", r["text"])
        self.assertIn("Needs review (with open issues):", r["text"])
        self.assertIn(f"- {key} | Examplecorp", r["text"])
        self.assertIn("    - bullet-ids:", r["text"])

    def test_rejections_that_are_not_check_fails_do_not_use_a_try(self):
        self.add_job()
        a = self.nxt()
        for bad in ({}, {"plan": 5}, {"plan": str(self.home / "missing.json")}, []):
            with self.assertRaises(WorkflowError):
                self.submit(a, bad)
        self.assertEqual(self.nxt()["attempt"], 1)
        p = self.home / "notjson.json"
        p.write_text("{oops", encoding="utf-8")
        with self.assertRaises(WorkflowError) as cm:
            self.submit(a, {"plan": str(p)})
        self.assertIn("try 1 of 3", str(cm.exception))   # an unreadable plan is a failed check

    def test_a_new_plan_needs_top(self):
        self.add_job()
        a = self.nxt()
        with self.assertRaises(WorkflowError) as cm:
            self.submit(a, self.plan_result(a, {k: v for k, v in GOOD.items() if k != "top"}))
        self.assertIn('the plan has no "top"', str(cm.exception))

    def test_unknown_bullet_id_is_returned_as_a_fail(self):
        self.add_job()
        a = self.nxt()
        plan = json.loads(json.dumps(GOOD))
        plan["roles"]["Testco"][0]["id"] = "te-99"
        with self.assertRaises(WorkflowError) as cm:
            self.submit(a, self.plan_result(a, plan))
        self.assertIn("te-99", str(cm.exception))

    def test_skipping_a_tailor_action_needs_review(self):
        key = self.add_job()
        a = self.nxt()
        workflow.skip(self.home, a["id"], now=NOW)
        self.assertEqual(self.job(key)["status"], "needs_review")
        self.assertIn("skipped", self.job(key)["reason"])


class RoundTrip(TailorCase):
    def test_tailor_critique_fix_recheck_ready(self):
        key = self.add_job()
        wd = job_work_dir(self.home, key)
        c = self.tailor_pass()
        self.assertEqual(c["action"], "critique")
        self.assertEqual(self.job(key)["status"], "tailored")
        self.assertEqual(c["key"], key)
        self.assertEqual(Path(c["resume_path"]), wd / "resume.txt")
        self.assertIn("SAM EXAMPLE", Path(c["resume_path"]).read_text(encoding="utf-8"))
        self.assertTrue(Path(c["jd_path"]).is_file() and Path(c["facts_path"]).is_file())
        self.assertEqual(Path(c["critique_out"]), wd / "critique.json")
        for k in ("plan_out", "plan_path", "track_path", "bullets_path"):
            self.assertNotIn(k, c)                        # the critic sees the resume text, not the plan
        self.assertEqual(c["top"], GOOD["top"])           # except the needs the top was written to answer
        self.assertEqual(c["pages"], json.loads((wd / "check.json").read_text(encoding="utf-8"))["pages"])
        self.assertTrue((wd / "resume.json").is_file() and (wd / "check.json").is_file())
        self.assertEqual(json.loads((wd / "check.json").read_text(encoding="utf-8"))["result"], "PASS")

        # critique: send, but with a fix listed, means a fix round
        for bad in ({}, {"score": 120, "verdict": "send"}, {"score": 50, "verdict": "maybe"},
                    {"score": 50, "verdict": "fix", "fixes": []}, {"score": 50, "verdict": "send", "fixes": "x"}):
            with self.assertRaises(WorkflowError):
                self.submit(c, bad)
        self.assertEqual(self.nxt(), c)
        self.submit(c, {"score": 78, "verdict": "send", "fixes": ["Drop the 'and performance work' phrase"],
                        "gaps": ["Kafka"]})
        self.assertEqual(json.loads((wd / "critique.json").read_text(encoding="utf-8"))["score"], 78)
        self.assertEqual(self.job(key)["status"], "tailoring")
        f = self.nxt()
        self.assertEqual(f["action"], "fix")
        self.assertEqual(f["fixes"], ["Drop the 'and performance work' phrase"])
        self.assertEqual(Path(f["plan_path"]), wd / "plan.json")
        self.assertEqual(Path(f["critique_path"]), wd / "critique.json")
        self.assertEqual(Path(f["plan_out"]), wd / "plan-fix.json")
        self.assertEqual(f["pages"], json.loads((wd / "check.json").read_text(encoding="utf-8"))["pages"])
        self.assertEqual((f["attempt"], f["check_fails"]), (1, []))
        self.assertTrue(Path(f["track_path"]).is_file() and Path(f["bullets_path"]).is_file())

        # fix: a failing fix goes back on the same action, a passing one is rechecked (never skipped)
        with self.assertRaises(WorkflowError):
            self.submit(f, self.plan_result(f, BAD))
        self.assertEqual(self.nxt()["attempt"], 2)
        self.assertIn("Examplecorp", (wd / "resume.json").read_text(encoding="utf-8"))   # the old resume is kept
        self.submit(f, self.plan_result(f, FIXED))
        self.assertEqual(self.job(key)["status"], "tailored")
        r = self.nxt()
        self.assertEqual(r["action"], "recheck")
        self.assertEqual(Path(r["previous_critique_path"]), wd / "critique.json")
        self.assertEqual(Path(r["critique_out"]), wd / "recheck.json")
        self.assertEqual(r["fixes_applied"], ["Drop the 'and performance work' phrase"])
        self.assertNotIn("performance work", Path(r["resume_path"]).read_text(encoding="utf-8"))
        self.assertEqual(json.loads((wd / "plan.json").read_text(encoding="utf-8"))["summary"], FIXED["summary"])
        self.assertTrue((wd / "plan-v1.json").is_file())

        # recheck: send makes the job ready; with auto_export off there is a Word file and no PDF
        self.submit(r, SEND)
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertEqual(sorted(p.name for p in job_out_dir(self.home, key).iterdir()), [workflow.JD_COPY_NAME, "SamExample_Resume.docx"])
        rep = self.nxt()
        self.assertEqual(rep["action"], "report")
        self.assertIn("Ready to send", rep["text"])
        self.assertIn(key, rep["text"])
        self.assertIn("Tailoring: started 1, ready 1, needs review 0, exported 0", rep["text"])
        self.submit(rep, {})
        self.assertEqual(self.nxt(), {"action": "done"})
        events = [json.loads(e["data"])["to"] for e in self._events(key) if e["kind"] == "status"]
        self.assertEqual(events[-5:], ["tailoring", "tailored", "tailoring", "tailored", "ready"])

    def _events(self, key):
        conn = db.connect(db_path(self.home))
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM events WHERE key = ? ORDER BY id", (key,))]
        finally:
            conn.close()

    def test_send_without_fixes_is_ready_with_no_fix_round(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, SEND)
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertEqual(self.nxt()["action"], "report")

    def test_critique_fix_verdict_starts_a_fix_round(self):
        self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": 55, "verdict": "fix", "fixes": ["Lead with Azure Functions"]})
        self.assertEqual(self.nxt()["action"], "fix")

    def test_there_is_exactly_one_fix_round(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": 60, "verdict": "fix", "fixes": ["Shorten the summary"]})
        f = self.nxt()
        self.submit(f, self.plan_result(f, FIXED))
        r = self.nxt()
        self.assertEqual(r["action"], "recheck")
        self.submit(r, {"score": 62, "verdict": "fix", "fixes": ["Still too generic"], "gaps": []})
        j = self.job(key)
        self.assertEqual(j["status"], "needs_review")
        self.assertIn("recheck says fix", j["reason"])
        rep = self.nxt()
        self.assertEqual(rep["action"], "report")            # no second fix action
        self.assertIn("    - Still too generic", rep["text"])

    def test_recheck_send_with_notes_is_still_ready(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, {"score": 70, "verdict": "fix", "fixes": ["x"]})
        f = self.nxt()
        self.submit(f, self.plan_result(f, FIXED))
        self.submit(self.nxt(), {"score": 80, "verdict": "send", "fixes": ["minor wording"], "gaps": []})
        self.assertEqual(self.job(key)["status"], "ready")

    def test_ready_needs_a_passing_final_check(self):
        key = self.add_job()
        c = self.tailor_pass()
        plan = job_work_dir(self.home, key) / "plan.json"
        plan.write_text(json.dumps(BAD), encoding="utf-8")        # tampered after the check
        self.submit(c, SEND)
        self.assertEqual(self.job(key)["status"], "needs_review")
        self.assertIn("final check", self.job(key)["reason"])

    def test_skipping_a_critique_needs_review(self):
        key = self.add_job()
        c = self.tailor_pass()
        workflow.skip(self.home, c["id"], now=NOW)
        self.assertEqual(self.job(key)["status"], "needs_review")


class Export(TailorCase):
    renderer = "auto"

    def test_export_ready_job_with_a_fake_browser(self):
        key = self.to_ready()
        runner = FakeRunner(pages=2)
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(runner))
        self.assertEqual(self.job(key)["status"], "exported")
        self.assertIn(".pdf", msg)
        self.assertIn("2 page(s)", msg)
        pdfs = list(job_out_dir(self.home, key).glob("*.pdf"))
        self.assertEqual([p.name for p in pdfs], ["SamExample_Resume.pdf"])
        job = self.job(key)
        folder = pdfs[0].parent
        self.assertEqual(folder.parent.parent, out_dir(self.home))
        self.assertRegex(folder.parent.name, r"^\d{4}-\d{2}$")
        self.assertTrue(folder.name.startswith(f"{job['company']} - "))
        self.assertFalse((job_out_dir(self.home, key) / "resume.html").exists())   # only the way to the PDF

    def test_export_copies_the_job_description_into_the_folder(self):
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=2)))
        copy = job_out_dir(self.home, key) / workflow.JD_COPY_NAME
        self.assertEqual(copy.name, "Job description.txt")
        self.assertEqual(copy.read_text(encoding="utf-8"),
                         (self.home / self.job(key)["jd_path"]).read_text(encoding="utf-8"))

    def test_a_missing_job_description_copy_is_added_on_the_next_run(self):
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=2)))
        copy = job_out_dir(self.home, key) / workflow.JD_COPY_NAME
        copy.unlink()
        self.nxt()
        self.assertTrue(copy.is_file())

    def test_no_copy_and_no_error_when_the_cached_job_description_is_gone(self):
        key = self.to_ready()
        (self.home / self.job(key)["jd_path"]).unlink()
        (job_out_dir(self.home, key) / workflow.JD_COPY_NAME).unlink()      # made with the Word file
        workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=2)))
        self.assertEqual(self.job(key)["status"], "exported")
        self.assertFalse((job_out_dir(self.home, key) / workflow.JD_COPY_NAME).exists())
        self.nxt()
        self.assertFalse((job_out_dir(self.home, key) / workflow.JD_COPY_NAME).exists())

    def test_the_next_run_makes_no_job_folder(self):
        key = self.add_job()
        self.nxt()
        self.assertFalse(job_out_dir(self.home, key).exists())

    def test_export_file_name_override(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8") + '\n[export]\nfile_name = "Jane_CV"\n'
                     if "[export]" not in p.read_text(encoding="utf-8")
                     else p.read_text(encoding="utf-8").replace("[export]\n", '[export]\nfile_name = "Jane_CV"\n', 1),
                     encoding="utf-8")
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(pages=2)))
        self.assertEqual([p.name for p in job_out_dir(self.home, key).glob("*.pdf")], ["Jane_CV.pdf"])

    def test_export_refused_unless_ready(self):
        key = self.add_job()
        self.tailor_pass()
        with self.assertRaises(WorkflowError) as cm:
            workflow.export_job(self.home, key, now=NOW)
        self.assertIn("not ready", str(cm.exception))
        self.assertIn("--force", str(cm.exception))

    def test_force_exports_after_a_passing_check(self):
        key = self.add_job()
        self.tailor_pass()                                    # tailored, not yet ready
        workflow.export_job(self.home, key, force=True, now=NOW, render_kw=render_kw(FakeRunner()))
        self.assertEqual(self.job(key)["status"], "exported")

    def test_force_is_refused_when_the_check_fails(self):
        key = self.add_job()
        self.tailor_pass()
        (job_work_dir(self.home, key) / "plan.json").write_text(json.dumps(BAD), encoding="utf-8")
        with self.assertRaises(WorkflowError) as cm:
            workflow.export_job(self.home, key, force=True, now=NOW)
        self.assertIn("the check fails", str(cm.exception))
        self.assertEqual(self.job(key)["status"], "tailored")

    def test_force_does_not_apply_to_other_statuses(self):
        key = self.add_job()
        with self.assertRaises(WorkflowError):
            workflow.export_job(self.home, key, force=True, now=NOW)

    def test_export_without_a_browser_keeps_the_html(self):
        key = self.to_ready()
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=render_kw(FakeRunner(), which=lambda n: None))
        self.assertIn("resume.html", msg)
        self.assertEqual(self.job(key)["status"], "exported")


class AutoExportOn(TailorCase):
    renderer, auto_export = "auto", True

    def test_ready_job_is_rendered_and_exported(self):
        runner = FakeRunner(pages=2)
        key = self.to_ready(render_kw=render_kw(runner))
        self.assertEqual(self.job(key)["status"], "exported")
        pdf = next(job_out_dir(self.home, key).glob("*.pdf"))
        self.assertEqual(len(runner.calls), 1)
        rep = self.nxt()
        self.assertEqual(rep["action"], "report")
        self.assertIn("Exported (PDF paths):", rep["text"])
        self.assertIn(str(pdf), rep["text"])
        self.assertNotIn("Ready to send", rep["text"])
        self.assertIn("exported 1", rep["text"])

    def test_render_trouble_leaves_the_job_ready_and_is_reported(self):
        key = self.add_job()
        c = self.tailor_pass()

        def broken(name):
            raise RuntimeError("renderer blew up")
        self.submit(c, SEND, render_kw=render_kw(FakeRunner(), which=broken))
        self.assertEqual(self.job(key)["status"], "ready")
        rep = self.nxt()
        self.assertIn("auto export failed: RuntimeError: renderer blew up", rep["text"])
        self.assertIn("Ready to send", rep["text"])


class AutoExportFromAScore(TailorCase):
    renderer, auto_export = "html", True

    def outcome(self, score, asked=False):
        key = self.add_job(score=score)
        if asked:
            workflow.request_tailor(self.home, key, now=NOW)
        self.submit(self.tailor_pass(), SEND)
        return self.job(key)["status"]

    def test_from_75_up(self):
        self.assertEqual([self.outcome(s) for s in (75, 74)], ["exported", "ready"])

    def test_one_that_was_asked_for_needs_the_score_too(self):
        self.assertEqual(self.outcome(58, asked=True), "ready")

    def test_never_below_the_score_that_earns_a_resume(self):
        path = self.home / "profile.toml"
        path.write_text(path.read_text(encoding="utf-8").replace("tailor = 70", "tailor = 80"), encoding="utf-8")
        self.assertEqual(self.outcome(78, asked=True), "ready")

    def test_a_job_without_a_score_waits(self):
        self.assertEqual(self.outcome(None, asked=True), "ready")


class AutoExportOff(TailorCase):
    renderer, auto_export = "auto", False

    def test_ready_job_stays_ready_and_is_listed(self):
        runner = FakeRunner()
        key = self.to_ready(render_kw=render_kw(runner))
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertEqual(runner.calls, [])
        rep = self.nxt()
        self.assertIn("Ready to send", rep["text"])
        self.assertNotIn("Exported (PDF paths)", rep["text"])


class WithNoPdfProgram(TailorCase):
    renderer, auto_export = "html", True

    def test_exported_report_points_at_the_word_file(self):
        key = self.to_ready()
        self.assertEqual(self.job(key)["status"], "exported")
        rep = self.nxt()
        self.assertIn("SamExample_Resume.docx (DOCX: open it in Word and save as PDF)", rep["text"])


if __name__ == "__main__":
    unittest.main()
