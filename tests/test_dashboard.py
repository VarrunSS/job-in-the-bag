import json
import re
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from html import unescape as html_unescape
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from jobinthebag import dashboard, db, gaps, outcomes
from jobinthebag.config import db_path, job_out_dir, job_work_dir, load_profile
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 16, 9, 40, tzinfo=UTC)


class DashboardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.n = 0

    def add(self, status="exported", company=None, role="Engineer", score=None, key=None, url="", reason=""):
        self.n += 1
        key = key or f"mn:{self.n}"
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key=key, source="manual", company=company or f"Co{self.n}", role=role,
                                 score=score, url=url), NOW)
        db.set_status(conn, key, status, reason, None, NOW)
        conn.commit()
        conn.close()
        return key

    def collect(self):
        conn = db.connect(db_path(self.home))
        try:
            return dashboard.collect(conn, self.home, load_profile(self.home), NOW)
        finally:
            conn.close()

    def finished_run(self, work, minutes=5):
        """A run that did `work(conn, run id)` and ended."""
        conn = db.connect(db_path(self.home))
        rid = db.start_run(conn, NOW, NOW + timedelta(minutes=minutes))
        self.at = NOW + timedelta(minutes=minutes + 1)
        work(conn, rid)
        conn.execute("UPDATE runs SET finished_at = ? WHERE id = ?", (db.iso(NOW + timedelta(minutes=minutes + 2)), rid))
        conn.commit()
        conn.close()

    def found(self, conn, key, status):
        db.insert_job(conn, dict(key=key, source="manual", company="Found", role="Engineer", status=status), self.at)

    def job(self, data, key):
        return next(j for j in data["jobs"] if j["key"] == key)


class CollectTests(DashboardCase):
    def test_what_the_last_run_did(self):
        wrote, scored, tried, other = (self.add("shortlisted") for _ in range(4))

        def work(conn, rid):
            self.found(conn, "mn:90", "queued")
            self.found(conn, "mn:91", "dropped")
            db.set_status(conn, wrote, "ready", "", rid, self.at)
            db.set_status(conn, wrote, "exported", "", None, self.at)      # exported since: still this run's
            db.set_status(conn, scored, "skipped", "", rid, self.at)
            db.set_status(conn, tried, "needs_jd", "", rid, self.at)       # nothing came of it
            db.set_status(conn, other, "ready", "", None, self.at)         # not the run's work
        self.finished_run(work)
        self.add("queued", key="mn:92")
        d = self.collect()
        self.assertEqual({j["key"] for j in d["jobs"] if j["run"]}, {wrote, scored, "mn:90"})
        self.assertEqual({j["key"] for j in d["jobs"] if j["new"]}, {"mn:90"})
        self.assertEqual(d["filters"]["run"], 3)
        self.finished_run(lambda conn, rid: None, minutes=20)      # the next run takes its place
        self.assertEqual(self.collect()["filters"]["run"], 0)

    def test_counts_and_filters(self):
        self.add("exported", company="Alpha")
        self.add("ready", company="Beta")
        self.add("needs_review")
        self.add("needs_jd")
        self.add("dropped", reason="title")
        old, replied = self.add("exported"), self.add("exported")
        outcomes.mark(self.home, old, "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, replied, "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, replied, "interview", "2026-12-05", now=NOW)
        d = self.collect()
        self.assertEqual(d["counts"], {"ready": 2, "applied": 2, "replies": 1, "interviews": 1})
        self.assertEqual(d["filters"], {"run": 0, "all": 6, "ready": 2, "review": 1, "jd": 1, "followup": 1, "applied": 2, "dropped": 1})

    def test_review_note_counts_open_issues_and_keeps_the_found_date(self):
        key = self.add("needs_review", company="Orbit Data")
        wd = job_work_dir(self.home, key)
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "issues.json").write_text(json.dumps({"issues": ["a", "b"]}), encoding="utf-8")
        self.assertEqual(self.job(self.collect(), key)["note"], "2 open issues, found 16 Dec")

    def test_jobs_sorted_todo_first_then_score(self):
        low_ready = self.add("exported", score=60)
        high_ready = self.add("ready", score=90)
        review = self.add("needs_review", score=95)
        short_hi = self.add("shortlisted", score=99)
        short_lo = self.add("shortlisted", score=70)
        unscored = self.add("new")
        keys = [j["key"] for j in self.collect()["jobs"]]
        self.assertEqual(keys, [high_ready, low_ready, review, short_hi, short_lo, unscored])

    def test_commands_per_status(self):
        ready = self.add("exported", key="mn:r")
        review = self.add("needs_review", key="mn:v")
        jd = self.add("needs_jd", key="mn:j")
        short = self.add("shortlisted", key="mn:s")
        d = self.collect()

        def cmds(k):
            return {c["label"]: c["command"] for c in self.job(d, k)["commands"]}
        self.assertEqual(cmds(ready), {"Export": "jobinthebag export mn:r", "Mark applied": "jobinthebag mark mn:r applied"})
        self.assertEqual(cmds(review), {"Tailor it": "jobinthebag tailor mn:v"})   # no plan to check yet
        self.assertEqual(cmds(jd), {"Paste description": "jobinthebag add --key mn:j --jd-file FILE"})
        self.assertEqual(cmds(short), {"Tailor it": "jobinthebag tailor mn:s"})

    def test_review_job_with_a_plan_offers_see_issues(self):
        key = self.add("needs_review", key="mn:p")
        wd = job_work_dir(self.home, key)
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "plan.json").write_text("{}", encoding="utf-8")
        cmds = {c["label"]: c["command"] for c in self.job(self.collect(), key)["commands"]}
        self.assertEqual(cmds, {"See issues": "jobinthebag check mn:p"})

    def test_dropped_jobs_offer_restore_except_duplicates(self):
        kept = self.add("dropped", key="mn:p", reason="location outside search area (Paris)")
        twin = self.add("dropped", key="mn:q", reason="duplicate of mn:p")
        d = self.collect()
        self.assertEqual(self.job(d, kept)["commands"], [{"label": "Restore", "command": "jobinthebag restore mn:p"}])
        self.assertEqual(self.job(d, twin)["commands"], [])

    def test_unsafe_key_gets_no_copy_commands(self):
        key = self.add("exported", key="mn:1; rm -rf x")
        self.assertEqual(self.job(self.collect(), key)["commands"], [])

    def test_pdf_path_found_when_present(self):
        key = self.add("exported", key="li:123")
        out = job_out_dir(self.home, key)
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF-1.4")
        j = self.job(self.collect(), key)
        self.assertEqual(j["pdf"], "li_123/resume.pdf")
        self.assertEqual([c["label"] for c in j["commands"]], ["Mark applied"])

    def test_pdf_path_in_a_month_folder(self):
        key = self.add("exported", key="li:124")
        out = job_out_dir(self.home, key, "Acme Ltd", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF-1.4")
        j = self.job(self.collect(), key)
        self.assertEqual(j["pdf"], f"{out.parent.name}/Acme Ltd - Dev (li_124)/resume.pdf")

    def test_details_show_location_salary_and_posting_age(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:d1", source="manual", company="Acme", role="Dev", location="London, UK",
                                 salary_min=70000, salary_max=80000, currency="GBP", salary_period="year",
                                 posted_at="2026-12-12T08:00:00Z"), NOW)
        db.insert_job(conn, dict(key="mn:d2", source="manual", company="Beta", role="Dev",
                                 salary_text="\u00a3500 a day", posted_at="2026-11-01T08:00:00Z"), NOW)
        db.insert_job(conn, dict(key="mn:d3", source="manual", company="Gamma", role="Dev"), NOW)
        for k in ("mn:d1", "mn:d2", "mn:d3"):
            db.set_status(conn, k, "shortlisted", "", None, NOW)
        conn.commit()
        conn.close()
        d = self.collect()
        self.assertEqual(self.job(d, "mn:d1")["details"],
                         "London, UK \u00b7 \u00a370,000 to \u00a380,000 a year \u00b7 Posted 4 days ago")
        self.assertFalse(self.job(d, "mn:d1")["stale"])
        self.assertEqual(self.job(d, "mn:d2")["details"], "\u00a3500 a day \u00b7 Posted 45 days ago")
        self.assertTrue(self.job(d, "mn:d2")["stale"])
        self.assertEqual(self.job(d, "mn:d3")["details"], "")
        html = dashboard.render(d)
        self.assertIn("Posted 45 days ago", html)
        self.assertIn('class="muted small stale"', html)

    def test_posting_age_hidden_once_applied(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:a1", source="manual", company="Acme", role="Dev", location="Leeds",
                                 posted_at="2026-11-01T08:00:00Z"), NOW)
        db.set_status(conn, "mn:a1", "exported", "", None, NOW)
        conn.commit()
        conn.close()
        outcomes.mark(self.home, "mn:a1", "applied", "2026-12-01", now=NOW)
        j = self.job(self.collect(), "mn:a1")
        self.assertEqual(j["details"], "Leeds")
        self.assertFalse(j["stale"])

    def test_follow_up_after_14_days_without_reply(self):
        old = self.add("exported", company="Old Co")
        fresh = self.add("exported", company="Fresh Co")
        answered = self.add("exported", company="Answered Co")
        outcomes.mark(self.home, old, "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, fresh, "applied", "2026-12-10", now=NOW)
        outcomes.mark(self.home, answered, "applied", "2026-11-20", now=NOW)
        outcomes.mark(self.home, answered, "replied", "2026-11-25", now=NOW)
        d = self.collect()
        self.assertTrue(self.job(d, old)["followup"])
        self.assertFalse(self.job(d, fresh)["followup"])
        self.assertFalse(self.job(d, answered)["followup"])
        self.assertEqual(self.job(d, old)["note"], "Applied 1 Dec, marked by you. No reply after 15 days")
        self.assertIn({"label": "Mark no reply", "command": f"jobinthebag mark {old} no-reply"},
                      self.job(d, old)["commands"])
        self.assertEqual(d["filters"]["followup"], 1)

    def test_non_web_url_is_blanked(self):
        bad = self.add(url="javascript:alert(1)")
        good = self.add(url="https://example.com/j/1")
        d = self.collect()
        self.assertEqual(self.job(d, bad)["url"], "")
        self.assertEqual(self.job(d, good)["url"], "https://example.com/j/1")

    def test_notes_and_labels(self):
        k = self.add("exported", company="Alpha", role="Dev")
        outcomes.sync_apply(self.home, {"receipts": [
            {"company": "Alpha", "role": "Dev", "date": "2026-12-02", "evidence": "x"}]}, now=NOW)
        j = self.job(self.collect(), k)
        self.assertEqual((j["label"], j["group"], j["from_email"]), ("Applied", "applied", True))
        self.assertEqual(j["note"], "Applied 2 Dec, from email")
        d = self.add("dropped", reason="title: not a fit")
        self.assertEqual(self.job(self.collect(), d)["note"], "title: not a fit")
        self.assertEqual(self.job(self.collect(), d)["label"], "Filtered out")


class CommandPrefixTests(DashboardCase):
    """The buttons must copy something that runs, with or without `pip install`."""

    def prefix(self, found, platform="linux", script=True):
        with mock.patch("jobinthebag.dashboard.shutil.which", side_effect=lambda name: name if name in found else None), \
                mock.patch("jobinthebag.dashboard.sys.platform", platform), \
                mock.patch("jobinthebag.dashboard.Path.is_file", return_value=script):
            return dashboard.command_prefix()

    def test_the_installed_command_is_used_when_there_is_one(self):
        self.assertEqual(self.prefix({"jobinthebag", "py"}, "win32"), "jobinthebag")

    def test_without_it_the_script_is_run_by_the_same_python(self):
        v = f"{sys.version_info[0]}.{sys.version_info[1]}"
        script = (Path(dashboard.__file__).resolve().parents[2] / "scripts" / "jobinthebag.py").as_posix()
        self.assertEqual(self.prefix({"py"}, "win32"), f'py -{v} "{script}"')
        self.assertRegex(self.prefix({f"python{v}"}), rf"^python{re.escape(v)} .*scripts/jobinthebag\.py'?$")

    def test_without_a_launcher_the_interpreter_path_is_used(self):
        self.assertIn(Path(sys.executable).name, self.prefix(set()))

    def test_installed_but_not_on_the_path(self):
        self.assertTrue(self.prefix({"py"}, "win32", script=False).endswith(" -m jobinthebag"))

    def test_the_page_copies_the_full_command(self):
        self.add("shortlisted", key="mn:s")
        prefix = 'py -3.12 "C:/My Tools/scripts/jobinthebag.py"'
        with mock.patch("jobinthebag.dashboard.command_prefix", return_value=prefix):
            page = dashboard.render(self.collect())
        quoted = "py -3.12 &quot;C:/My Tools/scripts/jobinthebag.py&quot;"
        self.assertIn(f'data-cmd="{quoted} tailor mn:s"', page)
        self.assertIn(f'data-cmd="{quoted} remove mn:s"', page)
        self.assertIn(f"<code>{quoted} dashboard</code>", page)

    def test_a_slash_command_is_for_claude_not_the_terminal(self):
        self.assertIn("Paste it in Claude.", dashboard.render(self.collect()))


class RenderTests(DashboardCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch("jobinthebag.dashboard.command_prefix", return_value="jobinthebag")
        patch.start()
        self.addCleanup(patch.stop)

    def page(self):
        return dashboard.render(self.collect())

    def outside_scripts(self, html):
        return re.sub(r"<script.*?</script>", "", html, flags=re.S)

    def test_page_has_csp_and_no_remote_urls(self):
        self.add(url="https://example.com/j/1")
        html = self.page()
        self.assertIn("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
                      "style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:\">", html)
        self.assertIn('<meta name="color-scheme" content="light dark">', html)
        self.assertNotIn('src="http', html)
        self.assertNotIn("@import", html)
        self.assertNotIn("url(http", html)
        hrefs = re.findall(r'href="([^"]*)"', html)
        self.assertEqual({h for h in hrefs if h.startswith("http")}, {"https://example.com/j/1"})

    def test_hostile_text_is_inert(self):
        company, role = "</script><img src=x onerror=alert(1)>", "\"'><b>x"
        self.add(company=company, role=role, status="needs_review", url="https://example.com/a?b=\"><i>")
        html = self.page()
        self.assertNotIn(company, html)
        self.assertNotIn("<img", html)
        self.assertNotIn("<b>x", html)
        self.assertNotIn("<i>", html)
        self.assertIn("&lt;/script&gt;", html)

    def test_only_web_urls_become_links(self):
        self.add(url="https://example.com/j/1")
        self.add(url="javascript:alert(1)")
        self.add(url="file:///c:/x")
        html = self.page()
        self.assertIn('href="https://example.com/j/1"', html)
        self.assertNotIn('href="javascript:', html)
        self.assertNotIn('href="file:', html)

    def test_pdf_link_is_relative(self):
        key = self.add("exported", key="li:123")
        out = job_out_dir(self.home, key)
        out.mkdir(parents=True)
        (out / "my resume.pdf").write_bytes(b"%PDF")
        self.assertIn('href="li_123/my%20resume.pdf"', self.page())

    def test_ready_row_links_posting_pdf_and_folder(self):
        key = self.add("exported", key="li:125", url="https://example.com/j/9")
        out = job_out_dir(self.home, key, "Acme Ltd", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        row = re.search(r'<li class="job".*?</li>', self.page(), re.S).group(0)
        folder = quote(f"{out.parent.name}/Acme Ltd - Dev (li_125)/", safe="/")
        self.assertIn('<a class="role" href="https://example.com/j/9" target="_blank" rel="noopener noreferrer">', row)
        self.assertLess(row.index(f'href="{folder}resume.pdf"'), row.index(f'href="{folder}"'))
        self.assertIn(">Open folder<", row)

    def heading(self):
        return re.sub(r"<[^>]+>", "", re.search(r"<h1>(.*?)</h1>", self.page(), re.S).group(1))

    def test_heading_says_how_many_can_be_sent(self):
        self.assertEqual(self.heading(), "Nothing to send right now")
        self.add("exported")
        self.add("needs_review")
        self.assertEqual(self.heading(), "1 resume is ready to send")
        self.add("ready")
        self.assertEqual(self.heading(), "2 resumes are ready to send")

    def test_the_line_below_has_only_the_numbers_there_are(self):
        self.assertIn(">No applications yet.<", self.page())
        a, b = self.add("exported"), self.add("exported")
        outcomes.mark(self.home, a, "applied", "2026-12-01", now=NOW)
        self.assertIn(">1 applied.<", self.page())
        outcomes.mark(self.home, b, "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, b, "interview", now=NOW)
        conn = db.connect(db_path(self.home))
        db.finish_run(conn, db.start_run(conn, NOW), NOW)
        conn.commit()
        conn.close()
        self.assertIn(">2 applied, 1 reply, 1 interview. Last run 16 Dec.<", self.page())

    def test_theme_switch_light_dark_auto(self):
        html = self.page()
        button = re.search(r'<button[^>]*id="theme"[^>]*>', html).group(0)
        self.assertIn("needs-js", button)
        self.assertIn("jobinthebag-theme", html)
        self.assertIn(":root[data-theme=dark]", html)
        self.assertIn(":root:not([data-theme=light])", html)
        for name in ("auto", "light", "dark"):
            self.assertIn(f"'{name}'", html)

    def test_each_row_has_at_most_one_primary_button(self):
        self.add("shortlisted", key="mn:s1")
        self.add("exported", key="mn:e1")
        self.add("dropped", key="mn:d1", reason="title")
        old = self.add("exported", key="mn:o1", company="Old Co")
        outcomes.mark(self.home, old, "applied", "2026-12-01", now=NOW)
        for app in (False, True):
            html = dashboard.render(self.collect(), app=app)
            rows = re.findall(r'<li class="job.*?</li>', html, re.S)
            self.assertEqual(sorted(row.count("needs-js primary") for row in rows), [0, 0, 1, 1])
        self.assertIn('class="needs-js primary" data-cmd="jobinthebag tailor mn:s1"', self.page())

    def test_follow_up_has_one_button_for_all(self):
        self.assertNotIn('id="bulk"', self.page())
        old = self.add("exported")
        outcomes.mark(self.home, old, "applied", "2026-12-01", now=NOW)
        self.assertIn('data-cmd="jobinthebag mark-stale --days 14">Mark all as no reply<', self.page())
        self.assertIn('data-run="[&quot;mark-stale&quot;, &quot;--days&quot;, &quot;14&quot;]"', dashboard.render(self.collect(), app=True))

    def test_gap_prompt_is_about_skills_and_never_in_the_rows(self):
        self.assertNotIn('id="gaps"', self.page())
        conn = db.connect(db_path(self.home))
        for key, topics in (("gp:1", ("Go", "Rust")), ("gp:2", ("Go",))):
            self.add("exported", key=key)
            gaps.collect(conn, key, [{"topic": t, "text": f"No {t}"} for t in topics], NOW)
        conn.close()
        html = dashboard.render(self.collect(), app=True)
        card = re.search(r'<section class="prompt".*?</section>', html, re.S).group(0)
        self.assertIn("2 skills are missing from your resume", card)
        self.assertIn("2 of your jobs ask for them.", card)
        self.assertIn('data-tab="gaps">Answer now<', card)
        self.assertIn('data-run="[&quot;gaps&quot;, &quot;later&quot;]">Later<', card)
        self.assertIn('data-cmd="/jobinthebag:gaps">Answer now<', self.page())
        gaps.later(self.home)
        self.assertNotIn('id="gaps"', dashboard.render(self.collect(), app=True))

    def test_scores_are_coloured_by_what_they_earn(self):
        th = self.collect()["thresholds"]
        for score in (th["tailor"], th["tailor"] - 1, th["shortlist"], th["shortlist"] - 1, None):
            self.add("exported", score=score)
        self.assertEqual(sorted(re.findall(r'<div class="(fit[^"]*)"', self.page())), ["fit", "fit", "fit ok", "fit warn", "fit warn"])

    def test_every_row_can_be_found_again_when_the_app_sends_a_new_page(self):
        self.add("exported", key="li:1")
        page = dashboard.render(self.collect(), app=True)
        self.assertIn('data-key="li:1" data-group="ready"', page)
        self.assertIn("'newpage'", page)

    def test_actions_have_icons(self):
        self.add("shortlisted", key="ic:s1", url="https://example.com/j/1")
        self.assertRegex(self.page(), r'data-cmd="jobinthebag tailor ic:s1"><svg[^>]*aria-hidden="true".*?</svg>Tailor it</button>')

    def test_remove_button_on_live_rows_not_dropped(self):
        self.add("shortlisted", key="rv:s")
        self.add("dropped", key="rv:d", reason="title")
        html = self.page()
        self.assertRegex(html, r'data-cmd="jobinthebag remove rv:s"><svg.*?</svg>Remove</button>')
        self.assertNotIn("jobinthebag remove rv:d", html)

    def test_removed_job_is_struck_out_and_left_out_of_counts(self):
        from jobinthebag import workflow
        self.add("exported", key="rv:a", company="Kept Co")
        gone = self.add("exported", key="rv:b", company="Gone Co")
        workflow.remove(self.home, gone, now=NOW)
        data = self.collect()
        self.assertEqual((data["counts"]["ready"], data["filters"]["ready"], data["filters"]["all"]), (1, 1, 1))
        j = self.job(data, gone)
        self.assertTrue(j["removed"])
        self.assertEqual(j["commands"], [{"label": "Undo", "command": "jobinthebag unremove rv:b"}])
        self.assertEqual(data["jobs"][-1]["key"], gone)
        row = re.search(r'<li class="job removed"[^>]*data-removed="1".*?</li>', self.page(), re.S).group(0)
        self.assertIn("Gone Co", row)
        self.assertNotIn("primary", row)
        self.assertNotIn("More actions", row)

    def test_page_size_menu_defaults_to_ten(self):
        html = self.page()
        sel = re.search(r'<select id="size".*?</select>', html, re.S).group(0)
        self.assertEqual(re.findall(r'<option value="(\d+)"', sel), ["10", "25", "50"])
        self.assertIn("PAGE=10", html)
        self.assertIn("jobinthebag-page-size", html)

    def test_pager_is_rendered_for_script(self):
        html = self.page()
        nav = re.search(r'<nav id="pager".*?</nav>', html, re.S).group(0)
        self.assertIn('class="needs-js"', nav)
        self.assertIn('id="prev"', nav)
        self.assertIn('id="next"', nav)
        self.assertIn('id="pageinfo"', nav)
        self.assertIn("PAGE=10", html)

    def test_this_run_is_a_filter_on_the_same_table(self):
        self.add("ready", company="Older")
        self.finished_run(lambda conn, rid: self.found(conn, "mn:90", "queued"))
        html = self.page()
        self.assertRegex(html, r'data-filter-chip="run"[^>]*>This run <span class="n">1</span>')
        self.assertEqual(html.count('<ul id="rows">'), 1)
        rows = {re.search(r'data-key="([^"]+)"', r).group(1): r for r in re.findall(r'<li class="job.*?</li>', html, re.S)}
        self.assertIn('data-thisrun="1"', rows["mn:90"])
        self.assertIn(">New</span>", rows["mn:90"])
        self.assertIn("Waiting", rows["mn:90"])      # "New" has one meaning
        self.assertIn('data-thisrun="0"', rows["mn:1"])
        self.assertNotIn(">New</span>", rows["mn:1"])

    def test_sort_choices_and_row_sort_keys(self):
        self.add("exported", company="Zeta Ltd", score=81.6)
        self.add("needs_jd", company="Alpha", score=None)
        html = self.page()
        sel = re.search(r'<select id="sort".*?</select>', html, re.S).group(0)
        self.assertEqual(re.findall(r'<option value="(\w+)"', sel), ["next", "fit", "new", "company"])
        rows = re.findall(r'<li class="job"[^>]*>', html)
        self.assertIn('data-i="0"', rows[0])
        self.assertIn('data-score="81.6"', rows[0])
        self.assertIn('data-company="zeta ltd"', rows[0])
        self.assertIn('data-found="2026-12-16', rows[0])
        self.assertIn('data-score="-1"', rows[1])

    def split_row(self, html, company):
        row = next(x for x in re.findall(r'<li class="job.*?</li>', html, re.S) if f">{company}<" in x)
        line, _, menu = re.search(r'<div class="acts">(.*)</div></li>', row, re.S).group(1).partition('<details class="more">')
        return row, line, menu

    def test_ready_row_is_one_line_with_the_rest_in_a_menu(self):
        key = self.add("exported", key="li:7", company="Acme", url="https://example.com/j/7")
        out = job_out_dir(self.home, key, "Acme", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        _, line, menu = self.split_row(self.page(), "Acme")
        self.assertIn("Mark applied", line)
        self.assertIn(">PDF<", line)
        self.assertEqual(re.findall(r"</svg>([^<]+)</", menu), ["Open folder", "Remove"])
        self.assertIn('aria-label="More actions"', menu)
        self.assertLess(menu.index("Open folder"), menu.index("Remove"))

    def test_filtered_out_row_has_only_restore(self):
        self.add("dropped", company="Gone Co", reason="title")
        _, line, menu = self.split_row(self.page(), "Gone Co")
        self.assertIn("Restore", line)
        self.assertEqual(menu, "")

    def test_job_title_links_to_the_posting(self):
        self.add("shortlisted", company="Linked", role="Dev Lead", url="https://example.com/j/1")
        self.add("shortlisted", company="Plain", role="QA Lead")
        html = self.page()
        row, _, _ = self.split_row(html, "Linked")
        self.assertIn('<a class="role" href="https://example.com/j/1" target="_blank" rel="noopener noreferrer">'
                      'Dev Lead</a>', row)
        row, _, _ = self.split_row(html, "Plain")
        self.assertIn('<div class="role">QA Lead</div>', row)
        self.assertLess(row.index("QA Lead"), row.index("Plain"))   # the title comes before the company

    def test_linked_title_has_a_dotted_underline(self):
        html = self.page()
        self.assertIn("a.role,button.role{text-decoration:underline dotted", html)

    def test_rows_with_a_folder_open_it_on_double_click(self):
        key = self.add("applied", key="li:8", company="Folder Co")
        job_out_dir(self.home, key, "Folder Co", "Dev").mkdir(parents=True)
        self.add("shortlisted", company="No Folder")
        html = self.page()
        row, _, menu = self.split_row(html, "Folder Co")
        self.assertIn('data-folder="1"', row)
        self.assertIn('title="Double-click to open the folder"', row)
        self.assertIn("Open folder", menu)
        row, _, _ = self.split_row(html, "No Folder")
        self.assertNotIn("data-folder", row)
        self.assertIn("dblclick", html)

    def test_script_keeps_place_in_the_address(self):
        html = self.page()
        self.assertIn("history.replaceState", html)
        self.assertIn("function readHash", html)

    def test_rows_render_without_script(self):
        self.add("exported", company="Northwind Labs", role="Staff Dev")
        self.add("dropped", company="Harbor Fintech", role="Clerk", reason="title")
        html = self.outside_scripts(self.page())
        self.assertIn("Northwind Labs", html)
        self.assertIn("Harbor Fintech", html)
        self.assertIn("Ready to send", html)

    def test_a_row_says_what_where_and_when(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:w", source="manual", company="Acme", role="Dev", location="London, UK",
                                 posted_at="2026-12-12T08:00:00Z"), NOW)
        db.set_status(conn, "mn:w", "shortlisted", "", None, NOW)
        conn.commit()
        conn.close()
        row, _, _ = self.split_row(self.page(), "Acme")
        text = re.sub(r"<[^>]+>", " ", row)
        for want in ("Dev", "Acme", "London, UK \u00b7 Posted 4 days ago", "Shortlisted", "Found 16 Dec"):
            self.assertIn(want, text)

    def test_search_finds_a_status(self):
        self.add("rejected", company="R Co")
        self.assertIn('data-search="r co engineer rejected"', self.page())

    def test_no_en_or_em_dashes_in_page(self):
        self.add("exported", company="Alpha", role="Dev", score=84)
        html = self.page()
        self.assertEqual(html.count(chr(8211)) + html.count(chr(8212)), 0)


class WriteTests(DashboardCase):
    def test_write_creates_page_atomically(self):
        self.add("exported", company="Alpha")
        path = dashboard.write(self.home, NOW)
        self.assertEqual(path, self.home / "out" / "dashboard.html")
        self.assertIn("Alpha", path.read_text(encoding="utf-8"))
        self.assertEqual([p.name for p in path.parent.iterdir()], ["dashboard.html"])
        dashboard.write(self.home, NOW)   # rewriting replaces the file
        self.assertEqual([p.name for p in path.parent.iterdir()], ["dashboard.html"])

    def test_refresh_returns_none_on_success_and_a_warning_on_failure(self):
        from unittest import mock
        self.assertIsNone(dashboard.refresh(self.home, NOW))
        with mock.patch.object(dashboard, "render", side_effect=ValueError("bug here\nsecond line")):
            msg = dashboard.refresh(self.home, NOW)
        self.assertEqual(msg, "warning: could not update the dashboard: bug here")

    def test_write_can_use_an_open_connection_with_uncommitted_rows(self):
        conn = db.connect(db_path(self.home))
        db.insert_job(conn, dict(key="mn:u", source="manual", company="Unsaved Co", role="Dev"), NOW)
        path = dashboard.write(self.home, NOW, conn=conn)
        conn.rollback()
        conn.close()
        self.assertIn("Unsaved Co", path.read_text(encoding="utf-8"))


class AppModeTests(DashboardCase):
    """`render(data, app=True)`: the page the desktop app hosts. Buttons ask the app (parent window) to act."""

    def page(self):
        return dashboard.render(self.collect(), app=True)

    def row(self, html, key):
        return re.search(r'<li class="job[^"]*"[^>]*>(?:(?!</li>).)*?' + re.escape(key) + r'.*?</li>', html, re.S).group(0)

    def runs(self, html):
        return [json.loads(html_unescape(a)) for a in re.findall(r'data-run="([^"]*)"', html)]

    def test_engine_commands_become_run_buttons(self):
        self.add("exported", key="ap:r")
        self.add("dropped", key="ap:d", reason="title: not a fit")
        html = self.page()
        runs = self.runs(html)
        self.assertIn(["export", "ap:r"], runs)
        self.assertIn(["remove", "ap:r"], runs)
        self.assertIn(["restore", "ap:d"], runs)
        buttons = re.sub(r"<script.*?</script>", "", html, flags=re.S)
        self.assertNotIn(" mark ap:r", buttons)
        self.assertNotIn(" remove ap:r", buttons)

    def test_export_check_and_undo_are_run_buttons(self):
        from jobinthebag import workflow
        self.add("ready", key="ap:x")
        checked = self.add("needs_review", key="ap:c")
        job_work_dir(self.home, checked).mkdir(parents=True, exist_ok=True)
        (job_work_dir(self.home, checked) / "plan.json").write_text("{}", encoding="utf-8")
        gone = self.add("shortlisted", key="ap:g")
        workflow.remove(self.home, gone, now=NOW)
        runs = self.runs(self.page())
        self.assertIn(["export", "ap:x"], runs)
        self.assertIn(["check", "ap:c"], runs)
        self.assertIn(["unremove", "ap:g"], runs)

    def test_claude_and_file_steps_stay_copy_buttons(self):
        self.add("shortlisted", key="ap:t")
        self.add("needs_jd", key="ap:j")
        html = self.page()
        self.assertRegex(html, r'data-cmd="[^"]* tailor ap:t"')
        self.assertRegex(html, r'data-cmd="[^"]* add --key ap:j --jd-file FILE"')
        self.assertNotIn('"tailor"', " ".join(re.findall(r'data-run="[^"]*"', html)))

    def test_app_title_link_and_applied_row(self):
        key = self.add("applied", key="ap:t1", company="App Co", role="Dev", url="https://example.com/j/t")
        out = job_out_dir(self.home, key, "App Co", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        row = self.row(self.page(), "ap:t1")
        self.assertIn('<button type="button" class="role" data-url="https://example.com/j/t">Dev</button>', row)
        self.assertNotIn("primary", row)
        self.assertIn(">PDF<", row)
        self.assertRegex(row, r'data-open="[^"]*\(ap_t1\)/"')
        self.assertIn('data-folder="1"', row)

    def test_open_to_apply_comes_first_and_mark_applied_after_it(self):
        key = self.add("exported", key="ap:o", company="Open Co", role="Dev", url="https://example.com/j/9?a=1&b=2")
        out = job_out_dir(self.home, key, "Open Co", "Dev")
        out.mkdir(parents=True)
        self.assertIn(">Export<", self.row(self.page(), "ap:o"))   # no PDF yet
        (out / "resume.pdf").write_bytes(b"%PDF")
        row = self.row(self.page(), "ap:o")
        ask = json.loads(html_unescape(re.search(r'data-apply="([^"]*)"', row).group(1)))
        self.assertEqual(ask, {"key": key, "url": "https://example.com/j/9?a=1&b=2", "path": f"{out.parent.name}/{out.name}/"})
        self.assertNotIn("Mark applied", row)
        outcomes.opened(self.home, key, NOW)
        row = self.row(self.page(), "ap:o")
        self.assertNotIn("data-apply", row)
        self.assertIn(">Mark applied<", row)

    def test_a_ready_job_without_a_posting_goes_straight_to_mark_applied(self):
        key = self.add("exported", key="ap:n")
        out = job_out_dir(self.home, key)
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        self.assertIn(">Mark applied<", self.row(self.page(), "ap:n"))

    def test_links_become_open_buttons(self):
        key = self.add("exported", key="li:125", url="https://example.com/j/9")
        out = job_out_dir(self.home, key, "Acme Ltd", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        row = self.row(self.page(), "li:125")
        folder = f"{out.parent.name}/Acme Ltd - Dev (li_125)/"
        self.assertIn('data-url="https://example.com/j/9"', row)
        self.assertIn(f'data-open="{folder}resume.pdf"', row)
        self.assertIn(f'data-open="{folder}"', row)
        self.assertNotIn("href=", row)
        self.assertIn(">PDF<", row)

    def test_the_status_is_the_menu_that_changes_it(self):
        ready = self.add("exported", key="ap:m1")
        applied = self.add("exported", key="ap:m2")
        outcomes.mark(self.home, applied, "applied", "2026-12-01", now=NOW)
        self.add("shortlisted", key="ap:m3")
        html = self.page()
        everything = ["applied", "replied", "interview", "offer", "rejected", "no-reply", "withdrawn"]
        self.assertEqual(self.menu_values(html, ready), everything)
        self.assertEqual(self.menu_values(html, applied), everything[1:])
        self.assertEqual(self.menu_values(html, "ap:m3"), ["applied"])   # applied without a tailored resume
        self.assertIn('<option value="">Shortlisted</option>', self.row(html, "ap:m3"))

    def menu_values(self, html, key):
        menu = re.search(r'<select class="tag[^"]* markas" data-key="' + re.escape(key) + r'".*?</select>', self.row(html, key), re.S)
        return re.findall(r'<option value="([^"]+)"', menu.group(0)) if menu else None

    def test_mark_menu_leaves_out_the_current_status_and_applied_once_applied(self):
        interview = self.add("exported", key="ap:i")
        outcomes.mark(self.home, interview, "applied", "2026-12-01", now=NOW)
        outcomes.mark(self.home, interview, "interview", "2026-12-05", now=NOW)
        html = self.page()
        self.assertEqual(self.menu_values(html, interview), ["replied", "offer", "rejected", "no-reply", "withdrawn"])

    def test_keys_starting_with_a_dash_get_no_buttons(self):
        self.add("exported", key="-h")
        html = self.page()
        self.assertNotIn("data-run=", html)
        self.assertNotIn("<select class=\"tag", html)

    def test_urls_with_quotes_or_angle_brackets_are_not_offered(self):
        self.add("exported", key="ap:u1", url='https://example.com/a"b')
        self.add("exported", key="ap:u2", url="https://example.com/a<b>")
        self.add("exported", key="ap:u3", url="https://example.com/jobs?id=1&ref=x")
        data = self.collect()
        self.assertEqual(self.job(data, "ap:u1")["url"], "")
        self.assertEqual(self.job(data, "ap:u2")["url"], "")
        self.assertEqual(self.job(data, "ap:u3")["url"], "https://example.com/jobs?id=1&ref=x")

    def test_unsafe_key_gets_no_run_buttons(self):
        self.add("exported", key="bad key;rm")
        html = self.page()
        self.assertNotIn("data-run=", html)
        self.assertNotIn("<select class=\"tag", html)

    def test_hostile_text_is_inert_in_app_mode(self):
        company = "</script><img src=x onerror=alert(1)>"
        self.add(company=company, status="exported", key="ap:h", url="https://example.com/a?b=\"><i>")
        html = self.page()
        self.assertNotIn(company, html)
        self.assertNotIn("<img", html)
        self.assertNotIn("<i>", html)

    def test_page_talks_only_to_its_parent(self):
        html = self.page()
        self.assertIn("parent.postMessage", html)
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("data-scroll", html)
        self.assertIn(".markas{", html)
        self.assertIn("Buttons here run on this computer", html)
        self.assertNotIn("Read-only page", html)

    def test_file_page_is_unchanged(self):
        self.add("exported", key="ap:f", url="https://example.com/j/1")
        html = dashboard.render(self.collect())
        self.assertNotIn("data-run=", html)
        self.assertNotIn("postMessage", html)
        self.assertNotIn("<select class=\"tag", html)
        self.assertIn("Read-only page", html)

    def test_no_en_or_em_dashes_in_app_page(self):
        self.add("exported")
        html = self.page()
        self.assertNotIn("\u2013", html)
        self.assertNotIn("\u2014", html)

    def test_app_payload_is_json_with_html_and_out_dir(self):
        self.add("exported", company="Alpha")
        payload = dashboard.app_payload(self.home, NOW)
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["out_dir"], str(self.home / "out"))
        self.assertIn("Alpha", payload["html"])
        self.assertIn("parent.postMessage", payload["html"])
        self.assertFalse((self.home / "out" / "dashboard.html").exists())
        json.dumps(payload, ensure_ascii=True)


class SwitchedOffButtons(unittest.TestCase):
    """A button that is switched off must still be readable: it says what will be possible."""

    @staticmethod
    def light(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def test_the_words_stand_out_in_both_themes(self):
        rule = re.search(r"button:disabled[^{]*\{([^}]*)\}", dashboard._CSS)[1]
        self.assertNotIn("opacity", rule)      # it fades the words with the button
        used = dict(re.findall(r"(?:^|;)(color|background):var\(--([\w-]+)\)", rule))
        for theme in (dashboard._LIGHT, dashboard._DARK):
            colours = dict(re.findall(r"--([\w-]+):(#[0-9a-f]{6})", theme))
            low, high = sorted(self.light(colours[used[k]]) for k in ("color", "background"))
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5)


if __name__ == "__main__":
    unittest.main()
