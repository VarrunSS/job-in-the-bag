import io
import json
import shutil
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from jobinthebag import cli, dashboard, runpage, runshow
from tests.test_tailoring_workflow import TailorCase

STEPS = [{"name": n, "mark": m, "detail": d} for n, m, d in zip(
    runshow.STEPS, ("done", "done", "done", "now", "todo"), ("31 new jobs", "12 ready, 9 waiting", "5 shortlisted", "2 of 3, Northwind", ""), strict=True)]

BACK = {"usual": "2026-12-28", "asked": "", "missed": [], "week": "2026-12-22", "fortnight": "2026-12-15", "first": "2026-11-29", "today": "2026-12-29"}


def info(state, **more):
    return {"state": state, "run": 4, "started": "2026-12-29T09:10:00Z", "moved": "2026-12-29T09:20:00Z", "took": 720, "why": "", "resets": "", "redo": "",
            "steps": STEPS if state in ("running", "quiet", "elsewhere", "paused", "finished") else [], "ready": 2, "shortlisted": 5, "new": 31, "jobs": 33,
            "pages_waiting": 0, "undescribed": 0, "walled": "", "notes": [], "can_take_over": False, "watcher_lost": False, "bill": "", "last": None, "looked": "", "brought": 0, "back": BACK} | more


class CardTest(unittest.TestCase):
    def card(self, state, **more):
        return runpage.card(info(state, **more))

    def acts(self, html):
        return [p.split('data-scout="')[1].split('"')[0] for p in html.split("<button")[1:]]

    def says(self, html, *texts):
        for text in texts:
            self.assertIn(text, html)

    def test_first(self):
        html = self.card("first")
        self.says(html, "Let the scout run from this app?", "Search and read your job alert emails.", "Score jobs and write resumes in your JobInTheBag folder.",
                  "Never applies, sends mail or signs in anywhere.", ">Allow and run<", ">Not now<", ">Run scout<")
        self.assertEqual(self.acts(html), ["allow", "later", "open"])
        self.says(html, "It uses your Claude plan, or your API key")
        self.says(self.card("first", bill="plan"), "It uses your Claude plan.")
        self.says(self.card("first", bill="key"), "It uses your API key, which is billed.")

    def test_ready(self):
        html = self.card("ready")
        self.says(html, "The scout has not run yet.", ">Run scout<")
        self.assertEqual(self.acts(html), ["start"])
        last = {"when": "2026-12-28T09:10:00Z", "new": 1, "ready": 2}
        self.says(self.card("ready", last=last), "28 Dec", "1 new job, 2 resumes written")
        self.says(self.card("ready", last=last | {"new": 0, "ready": 0}), "no new jobs")

    def test_running(self):
        html = self.card("running")
        self.says(html, "The scout is running", "Started 29 Dec", "Write and check resumes", "2 of 3, Northwind", 'aria-current="step"',
                  'data-said="Write and check resumes, step 4 of 5"', "going")
        self.assertEqual(self.acts(html), ["stop"])
        self.assertNotIn("Keep this window open", html)
        with mock.patch.object(runpage.runner, "OUTLIVES", False):
            self.says(self.card("running"), "Keep this window open while it runs.")
            self.says(self.card("first"), "Keep this window open while it runs.")

    def test_quiet(self):
        html = self.card("quiet")
        self.says(html, "Nothing has moved for 20 minutes. It may be stuck.")
        self.assertEqual(self.acts(html), ["stop"])

    def test_elsewhere(self):
        html = self.card("elsewhere")
        self.says(html, "Started in a Claude chat", "Last moved 29 Dec")
        self.assertEqual(self.acts(html), [])
        self.assertEqual(self.acts(self.card("elsewhere", can_take_over=True)), ["takeover"])

    def test_paused(self):
        html = self.card("paused", why="limit", resets="2026-12-29T14:00:00Z", redo="Northwind")
        self.says(html, "The scout stopped early", "Write and check resumes", "Your Claude limit was reached. It resets 29 Dec",
                  "The resume for Northwind will be written again.", ">Continue<")
        self.assertEqual(self.acts(html), ["continue"])
        self.assertNotIn("going", html)
        for why, words in (("stopped", "You stopped it"), ("signed_out", "sign in"), ("offline", "internet"), ("ended", "before the report was in"),
                           ("no_skill", "could not load"), ("changed", "changed during the run"), ("made <up>", "before the report was in")):
            with self.subTest(why=why):
                self.says(self.card("paused", why=why), words)
        self.assertEqual(self.acts(self.card("paused", why="signed_out", run=None, steps=[])), ["again"])

    def test_finished(self):
        html = self.card("finished")
        self.says(html, "The scout is finished", "2 resumes written", "31 new jobs", "See this run", "It took 12 minutes")
        self.assertEqual(self.acts(html), ["see", "close"])
        html = self.card("finished", ready=0, new=0, jobs=0, took=30, pages_waiting=9, notes=[
            {"code": "mail", "why": "no mail tool"}, {"code": "refused", "names": ["Bash", "<b>odd</b>"]}, {"code": "budget"}, {"code": "new one"}])
        self.says(html, "No new jobs. It took less than a minute", "9 jobs wait for their page to be read", ">Continue in Claude<",
                  "Your email was not read. Connect Gmail", "run another command", "&lt;b&gt;odd", "cost limit")
        self.assertEqual(self.acts(html), ["pages", "close"])
        self.says(self.card("finished", ready=0, new=0), "No new jobs since the last run")
        self.assertNotIn("See this run", self.card("finished", ready=0, new=5, jobs=0))      # all five were filtered out
        html = self.card("finished", notes=[{"code": "mail", "why": "saving was <b>refused</b>"}])      # Gmail itself was fine
        self.says(html, "Your email was not read: saving was &lt;b&gt;refused&lt;/b&gt;. The next run looks back over those days.")
        self.assertNotIn("Connect Gmail", html)
        self.says(self.card("finished", notes=[{"code": "source"}]), "could not be read")
        self.says(self.card("finished", notes=[{"code": "boards", "names": ["Reed", "Workable"]}]), "Not everything could be read from Reed and Workable.")
        self.says(self.card("finished", notes=[{"code": "mailbox"}]), "Your mailbox was not read")

    def test_jobs_without_a_description(self):
        html = self.card("finished", undescribed=23)
        self.says(html, "23 jobs have no description, so they were not scored. Paste it for the ones you like, and the next run scores them.", ">Add descriptions<")
        self.assertEqual(self.acts(html), ["see", "describe", "close"])
        html = self.card("finished", undescribed=23, pages_waiting=23)
        self.assertEqual(self.acts(html), ["see", "pages", "close"])
        html = self.card("finished", undescribed=23, pages_waiting=23, walled="LinkedIn asked for a sign-in")
        self.says(html, "LinkedIn asked for a sign-in, so 23 jobs have no description. Paste it")
        self.assertEqual(self.acts(html), ["see", "describe", "close"])
        self.says(self.card("finished", undescribed=1), "1 job has no description, so it was not scored. Paste it here, and the next run scores it.")

    def test_after_a_chat_was_blocked_the_ready_card_says_so(self):
        ready = {"last": {"when": "2026-12-29T09:10:00Z", "new": 0, "ready": 0}}
        html = self.card("ready", undescribed=23, walled="LinkedIn asked for a sign-in", **ready)
        self.says(html, "LinkedIn asked for a sign-in, so 23 jobs have no description.")
        self.assertEqual(self.acts(html), ["start", "describe"])
        self.assertEqual(self.acts(self.card("ready", undescribed=23, **ready)), ["start"])
        self.assertEqual(self.acts(self.card("ready", walled="LinkedIn asked for a sign-in", **ready)), ["start"])

    def test_look_further_back(self):
        html = self.card("ready")
        self.says(html, 'Looks for jobs since <span id="lookfrom">28 Dec</span>.', "Look further back", 'value="" data-day="28 Dec" checked>Since the last run, 28 Dec',
                  'value="2026-12-22" data-day="22 Dec">7 days, since 22 Dec', 'value="2026-12-15"', 'type="date" aria-label="The date" min="2026-11-29" max="2026-12-29"')
        self.assertNotIn("No run has read", html)
        html = self.card("ready", back=BACK | {"missed": ["2026-12-19", "2026-12-22"]})
        self.says(html, "No run has read the days from 19 Dec to 22 Dec.", 'value="2026-12-19" data-day="19 Dec">Since 19 Dec, to read the days that were missed')
        self.assertNotIn("7 days, since", self.card("ready", back=BACK | {"usual": "2026-12-22"}))      # the same day twice
        html = self.card("ready", back=BACK | {"asked": "2026-12-19"})
        self.says(html, "Looks for jobs since 19 Dec, as you asked", ">Look back as usual<")
        self.assertEqual(self.acts(html), ["start", "asusual"])
        self.assertNotIn("<details", html)
        self.says(self.card("running", looked="2026-12-19"), "Looks for jobs since 19 Dec.")
        self.says(self.card("finished", new=0, ready=0, looked="2026-12-19", brought=5), "No new jobs since 19 Dec, 5 older jobs brought back")
        self.says(runpage.CSS, "#scout .back{display:none", ":root[data-back] #scout .back{display:block}")      # an older app would start a usual run

    def test_blocked(self):
        for why, words, buttons in (("no_profile", "Set up your profile first", ["setup"]), ("no_resume", "Add your resume first", ["setup"]),
                                    ("no_source", "where your jobs come from", ["setup"]), ("no_claude", "command line", ["again", "guide", "copy"]),
                                    ("signed_out", "Open a terminal", ["again", "copy"])):
            with self.subTest(why=why):
                html = self.card("blocked", why=why)
                self.says(html, words)
                self.assertEqual(self.acts(html), buttons)

    def test_made_up_markup_in_a_company_name_is_text(self):
        steps = [*STEPS[:3], {"name": STEPS[3]["name"], "mark": "now", "detail": '1 of 1, <img src=x onerror="a">'}, STEPS[4]]
        for state in ("running", "paused"):
            html = self.card(state, steps=steps, redo="<script>x</script>")
            self.assertNotIn("<img", html)
            self.assertNotIn("<script", html)

    def test_every_state_is_one_section(self):
        for state in ("first", "ready", "running", "quiet", "elsewhere", "paused", "finished", "blocked"):
            html = self.card(state)
            self.assertTrue(html.startswith('<section id="scout"') and html.endswith("</section>"))
            self.assertEqual(html.count("<section"), 1)
            self.assertNotRegex(html, "[\u2013\u2014]")

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_pages_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("scout_card.mjs"))], input=runpage.SCRIPT,
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class PagesTest(TailorCase):
    """The card's place in the Jobs tab and in the setup, and `run show --app`."""
    def setUp(self):
        super().setUp()
        (self.home / "setup.json").write_text("{}", encoding="utf-8")
        p = mock.patch.dict("os.environ", {"JOBINTHEBAG_CLAUDE": "claude"})
        p.start()
        self.addCleanup(p.stop)

    def run_show(self, *args):
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out):
            self.assertEqual(cli.main(["run", "show", *args]), 0)
        return json.loads(out.getvalue())

    def test_run_show_for_the_app(self):
        got = self.run_show("--app")
        self.assertEqual(set(got), {"version", "allow", "state", "run", "started", "moved", "ready", "watcher_lost", "html"})
        self.assertEqual((got["version"], got["state"]), (1, "first"))
        self.assertIn('id="scout"', got["html"])
        self.assertIn("steps", self.run_show())

    def test_an_app_that_does_not_know_the_card_keeps_the_copy_button(self):
        self.add_job()
        html = dashboard.app_payload(self.home)["html"]
        self.assertIn('<section id="scout"></section>', html)
        self.assertIn('class="noscout" data-cmd="/jobinthebag:scout">Run scout</button>', html)
        self.assertIn("#scout{display:none}", html)
        self.assertIn(":root[data-scout] .noscout{display:none}", html)
        dashboard.write(self.home)
        offline = next(p for p in self.home.rglob("dashboard.html")).read_text(encoding="utf-8")
        self.assertNotIn('id="scout"', offline)
        self.assertNotIn("Run scout", offline)

    def test_the_card_waits_for_the_setup(self):
        html = dashboard.app_payload(self.home)["html"]
        self.assertIn("Copy Run scout", html)                       # only the first jobs are left
        self.assertIn('<section id="scout"></section>', html)
        (self.home / "setup.json").unlink()
        html = dashboard.app_payload(self.home)["html"]
        self.assertIn('data-tab="setup"', html)
        self.assertNotIn('<section id="scout">', html)

    def test_the_setup_end_shows_the_card(self):
        html = dashboard.app_payload(self.home, view="setup")["html"]
        self.assertIn("id:'scout'", html)
        self.assertIn(runpage.SCRIPT, html)
        self.assertIn(runpage.CSS, html)
        self.assertIn("Copy Run scout", html)


if __name__ == "__main__":
    unittest.main()
