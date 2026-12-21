import json
import re
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from html import unescape as html_unescape
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from jobinthebag import dashboard, db, outcomes, stats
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

    def job(self, data, key):
        return next(j for j in data["jobs"] if j["key"] == key)


class CollectTests(DashboardCase):
    def test_tiles_count_ready_applied_and_email(self):
        self.add("exported", company="Alpha", role="Dev")
        self.add("exported", company="Beta", role="Dev")
        by_hand = self.add("exported", company="Gamma", role="Dev")
        self.add("exported", company="Delta", role="Dev")
        outcomes.mark(self.home, by_hand, "applied", "2026-12-01", now=NOW)
        outcomes.sync_apply(self.home, {"receipts": [
            {"company": "Delta", "role": "Dev", "date": "2026-12-05", "evidence": "Thanks for applying"}]}, now=NOW)
        t = self.collect()["tiles"]
        self.assertEqual((t["ready"], t["applied"], t["from_email"]), (2, 2, 1))

    def test_todo_groups_hidden_when_empty_and_name_three_companies(self):
        for c in ("Alpha", "Beta", "Gamma", "Delta"):
            self.add("ready", company=c)
        todo = self.collect()["todo"]
        self.assertEqual([g["group"] for g in todo], ["ready"])
        self.assertEqual(todo[0]["count"], 4)
        self.assertEqual(len(todo[0]["companies"]), 3)

    def test_review_group_counts_open_issues(self):
        key = self.add("needs_review", company="Orbit Data")
        wd = job_work_dir(self.home, key)
        wd.mkdir(parents=True, exist_ok=True)
        (wd / "issues.json").write_text(json.dumps({"issues": ["a", "b"]}), encoding="utf-8")
        self.add("needs_jd", company="Pageless")
        todo = {g["group"]: g for g in self.collect()["todo"]}
        self.assertEqual(todo["review"]["issues"], 2)
        self.assertEqual(todo["review"]["companies"], ["Orbit Data"])
        self.assertEqual(todo["jd"]["count"], 1)
        self.assertIsNone(todo["jd"]["issues"])

    def test_funnel_matches_stats(self):
        self.add("dropped", score=None, reason="title: not a fit")
        self.add("shortlisted", score=80)
        k = self.add("exported", score=85)
        outcomes.mark(self.home, k, "applied", "2026-12-01", now=NOW)
        f = stats.compute(self.home)["funnel"]
        got = dict(self.collect()["funnel"])
        self.assertEqual([n for n, _ in self.collect()["funnel"]],
                         ["found", "matched filters", "scored", "shortlisted", "resumes made", "applied"])
        self.assertEqual((got["found"], got["scored"], got["applied"]), (f["collected"], f["scored"], f["applied"]))
        self.assertEqual(got["matched filters"], f["collected"] - f["dropped_total"])
        self.assertEqual((got["shortlisted"], got["resumes made"]), (f["shortlisted"], f["tailored"]))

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
        self.assertEqual(cmds(jd), {"Paste JD": "jobinthebag add --key mn:j --jd-file FILE"})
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
        self.assertIn("no reply after 15 days", self.job(d, old)["note"])
        self.assertIn({"label": "Mark no reply", "command": f"jobinthebag mark {old} no-reply"},
                      self.job(d, old)["commands"])
        todo = {g["group"]: g for g in d["todo"]}
        self.assertEqual((todo["followup"]["count"], todo["followup"]["companies"]), (1, ["Old Co"]))
        html = dashboard.render(d)
        self.assertIn("Follow up on 1 application", html)
        self.assertIn('data-show="followup"', html)
        self.assertIn('data-followup="1"', html)
        self.assertIn("1 thing needs you <span class=\"accent\">today.</span>", html)
        rows = {m.group(1): m.group(0) for m in re.finditer(r'<tr class="job".*?<div class="company">([^<]*)</div>.*?</tr>', html, re.S)}
        self.assertNotIn("Waiting for a reply", rows["Old Co"])
        self.assertIn("Waiting for a reply", rows["Fresh Co"])

    def test_non_web_url_is_blanked(self):
        bad = self.add(url="javascript:alert(1)")
        good = self.add(url="https://example.com/j/1")
        d = self.collect()
        self.assertEqual(self.job(d, bad)["url"], "")
        self.assertEqual(self.job(d, good)["url"], "https://example.com/j/1")

    def test_synced_at_is_last_sync_event(self):
        a = self.add("exported", company="Alpha", role="Dev")
        self.add("exported", company="Beta", role="Dev")
        outcomes.mark(self.home, a, "applied", "2026-12-01", now=NOW)
        self.assertIsNone(self.collect()["synced_at"])
        later = datetime(2026, 12, 15, 8, 15, tzinfo=UTC)
        outcomes.sync_apply(self.home, {"receipts": [
            {"company": "Beta", "role": "Dev", "date": "2026-12-10", "evidence": "x"}]}, now=later)
        self.assertEqual(self.collect()["synced_at"], db.iso(later))

    def test_notes_and_labels(self):
        k = self.add("exported", company="Alpha", role="Dev")
        outcomes.sync_apply(self.home, {"receipts": [
            {"company": "Alpha", "role": "Dev", "date": "2026-12-02", "evidence": "x"}]}, now=NOW)
        j = self.job(self.collect(), k)
        self.assertEqual((j["label"], j["group"], j["from_email"]), ("Applied", "applied", True))
        self.assertEqual(j["note"], "Applied 2 Dec \u00b7 from email")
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
        block = re.search(r'<script type="application/json" id="jobs-data">(.*?)</script>', html, re.S).group(1)
        self.assertNotIn("<", block)
        self.assertNotIn(">", block)
        self.assertNotIn("&", block)
        self.assertIn("\\u003c", block)
        data = json.loads(block)
        self.assertEqual(data["jobs"][0]["company"], company)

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
        row = re.search(r'<tr class="job".*?</tr>', self.page(), re.S).group(0)
        folder = quote(f"{out.parent.name}/Acme Ltd - Dev (li_125)/", safe="/")
        posting = row.index('href="https://example.com/j/9"')
        pdf = row.index(f'href="{folder}resume.pdf"')
        opened = row.index(f'href="{folder}"')
        self.assertLess(posting, pdf)
        self.assertLess(pdf, opened)
        self.assertIn(">Open posting<", row)
        self.assertIn(">Open folder<", row)
        self.assertIn('target="_blank"', row[posting - 80:posting + 80])

    def heading(self):
        return re.sub(r"<[^>]+>", "", re.search(r"<h1>(.*?)</h1>", self.page(), re.S).group(1))

    def test_heading_counts_todo_jobs(self):
        self.assertEqual(self.heading(), "Nothing needs you right now.")
        for c in ("A", "B", "C"):
            self.add("exported", company=c)
        self.add("needs_review", company="D")
        self.assertEqual(self.heading(), "4 things need you today.")

    def test_heading_singular(self):
        self.add("exported")
        self.assertEqual(self.heading(), "1 thing needs you today.")

    def test_heading_accents_today(self):
        self.add("exported")
        self.assertIn('<span class="accent">today.</span>', self.page())

    def test_theme_switch_light_dark_auto(self):
        html = self.page()
        button = re.search(r'<button[^>]*id="theme"[^>]*>', html).group(0)
        self.assertIn("needs-js", button)
        self.assertIn("jobinthebag-theme", html)
        self.assertIn(":root[data-theme=dark]", html)
        self.assertIn(":root:not([data-theme=light])", html)
        for name in ("auto", "light", "dark"):
            self.assertIn(f"'{name}'", html)

    def test_main_step_is_a_primary_button(self):
        self.add("shortlisted", key="mn:s1")
        old = self.add("exported", key="mn:o1", company="Old Co")
        outcomes.mark(self.home, old, "applied", "2026-12-01", now=NOW)
        html = self.page()
        self.assertRegex(html, r'<button type="button" class="needs-js primary" data-cmd="jobinthebag tailor mn:s1">')
        self.assertRegex(html, r'<button type="button" class="needs-js attn" data-cmd="jobinthebag mark mn:o1 no-reply">')
        self.assertRegex(html, r'<button type="button" class="needs-js primary" data-show="followup">')

    def test_zero_tiles_are_muted_and_pipeline_bars_scale(self):
        self.add("shortlisted", score=80)
        self.add("dropped", reason="title")
        html = self.outside_scripts(self.page())
        self.assertRegex(html, r'<div class="tile zero"><div class="num">0</div><div class="lab">Interviews')
        widths = re.findall(r'class="pbar[^"]*" style="width:(\d+)%"', html)
        self.assertEqual(widths, ["100", "90", "80", "70", "60", "50"])

    def test_pipeline_is_a_funnel_with_counts_inside(self):
        self.add("shortlisted", score=80)
        html = self.outside_scripts(self.page())
        self.assertRegex(html, r'<div class="pbar" style="width:100%"><strong>1</strong> found</div>')
        self.assertRegex(html, r'<div class="pbar last zero" style="width:50%"><strong>0</strong> applied</div>')

    def test_actions_have_icons(self):
        self.add("shortlisted", key="ic:s1", url="https://example.com/j/1")
        self.add("exported", key="ic:e1", company="Ready Co")
        html = self.page()
        self.assertRegex(html, r'data-cmd="jobinthebag tailor ic:s1"><svg[^>]*aria-hidden="true".*?</svg>Tailor it</button>')
        self.assertRegex(html, r'target="_blank" rel="noopener noreferrer"><svg.*?</svg>Posting</a>')
        self.assertRegex(html, r'data-show="ready"><svg.*?</svg>Show (it|them)</button>')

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
        self.assertEqual(data["tiles"]["ready"], 1)
        self.assertEqual(data["todo"][0]["count"], 1)
        self.assertEqual(data["todo"][0]["companies"], ["Kept Co"])
        j = self.job(data, gone)
        self.assertTrue(j["removed"])
        self.assertEqual(j["commands"], [{"label": "Undo", "command": "jobinthebag unremove rv:b"}])
        self.assertEqual(data["jobs"][-1]["key"], gone)
        row = re.search(r'<tr class="job removed"[^>]*data-removed="1".*?</tr>', self.page(), re.S).group(0)
        self.assertIn("Gone Co", row)
        self.assertNotIn("Open PDF", row)
        self.assertIn(".removed td", self.page())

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

    def test_sort_choices_and_row_sort_keys(self):
        self.add("exported", company="Zeta Ltd", score=81.6)
        self.add("needs_jd", company="Alpha", score=None)
        html = self.page()
        sel = re.search(r'<select id="sort".*?</select>', html, re.S).group(0)
        self.assertEqual(re.findall(r'<option value="(\w+)"', sel), ["next", "fit", "new", "company"])
        rows = re.findall(r'<tr class="job"[^>]*>', html)
        self.assertIn('data-i="0"', rows[0])
        self.assertIn('data-score="81.6"', rows[0])
        self.assertIn('data-company="zeta ltd"', rows[0])
        self.assertIn('data-found="2026-12-16', rows[0])
        self.assertIn('data-score="-1"', rows[1])

    def split_row(self, html, company):
        row = re.search(r'<tr class="job[^"]*"[^>]*>(?:(?!</tr>).)*?>' + re.escape(company) + r'<.*?</tr>', html, re.S).group(0)
        acts = re.search(r'<div class="acts">(.*)</div></td></tr>', row, re.S).group(1)
        line, _, menu = acts.partition('<details class="more">')
        return row, line, menu

    def test_ready_row_is_one_line_with_the_rest_in_a_menu(self):
        key = self.add("exported", key="li:7", company="Acme", url="https://example.com/j/7")
        out = job_out_dir(self.home, key, "Acme", "Dev")
        out.mkdir(parents=True)
        (out / "resume.pdf").write_bytes(b"%PDF")
        _, line, menu = self.split_row(self.page(), "Acme")
        self.assertIn("Mark applied", line)
        self.assertIn(">PDF<", line)
        for gone in ("Open posting", "Open folder", "Remove"):
            self.assertNotIn(gone, line)
            self.assertIn(gone, menu)
        self.assertIn('aria-label="More actions"', menu)
        self.assertLess(menu.index("Open folder"), menu.index("Remove"))

    def test_applied_and_review_rows_show_the_posting_button(self):
        self.add("applied", key="mn:a", company="Applied Co", url="https://example.com/j/a")
        self.add("needs_review", key="mn:r", company="Review Co", url="https://example.com/j/r")
        html = self.page()
        for company in ("Applied Co", "Review Co"):
            _, line, menu = self.split_row(html, company)
            self.assertIn(">Posting<", line)
            self.assertNotIn("Open posting", menu)
            self.assertIn("Remove", menu)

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
        self.assertIn('<div class="muted">QA Lead</div>', row)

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

    def test_status_menu_lists_present_statuses_with_counts(self):
        from jobinthebag import workflow
        self.add("withdrawn", company="W Co")
        self.add("rejected", company="R1")
        self.add("rejected", company="R2")
        self.add("exported", company="Ready Co")
        workflow.remove(self.home, self.add("offer", company="Gone"), now=NOW)
        html = self.page()
        sel = re.search(r'<select id="status".*?</select>', html, re.S).group(0)
        self.assertIn('aria-label="Filter by status"', sel)
        self.assertEqual(re.findall(r'<option value="([^"]*)">([^<]*)</option>', sel),
                         [("", "Any status"), ("Ready to send", "Ready to send (1)"),
                          ("Rejected", "Rejected (2)"), ("Withdrawn", "Withdrawn (1)")])
        row = re.search(r'<tr class="job"[^>]*>(?=<td><div class="company">W Co)', html).group(0)
        self.assertIn('data-status="Withdrawn"', row)

    def test_status_filter_overrides_chips_and_is_kept_in_the_address(self):
        html = self.page()
        self.assertIn("statusSel", html)
        self.assertIn("'st='", html)
        self.assertIn("data-status", html)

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

    def test_tiles_and_pipeline_show(self):
        k = self.add("exported", company="Alpha", role="Dev", score=84)
        outcomes.mark(self.home, k, "applied", "2026-12-01", now=NOW)
        html = self.outside_scripts(self.page())
        for text in ("Response rate", "Interviews", "Pipeline", "matched filters", "resumes made"):
            self.assertIn(text, html)

    def test_pipeline_says_resume_when_there_is_exactly_one(self):
        data = self.collect()
        for n, text in ((0, "resumes made"), (1, "resume made"), (2, "resumes made")):
            with self.subTest(n=n):
                data["funnel"] = [("resumes made", n)]
                self.assertIn(f"<strong>{n}</strong> {text}<", dashboard.render(data))

    def test_response_rate_with_no_applications_says_none_yet(self):
        self.add("exported", company="Alpha", role="Dev", score=84)
        html = self.outside_scripts(self.page())
        self.assertIn('<div class="num">None yet</div><div class="lab">Response rate</div>', html)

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
        return re.search(r'<tr class="job[^"]*"[^>]*>(?:(?!</tr>).)*?' + re.escape(key) + r'.*?</tr>', html, re.S).group(0)

    def runs(self, html):
        return [json.loads(html_unescape(a)) for a in re.findall(r'data-run="([^"]*)"', html)]

    def test_engine_commands_become_run_buttons(self):
        self.add("exported", key="ap:r")
        self.add("dropped", key="ap:d", reason="title: not a fit")
        html = self.page()
        runs = self.runs(html)
        self.assertIn(["mark", "ap:r", "applied"], runs)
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

    def test_app_title_link_and_applied_menu(self):
        key = self.add("applied", key="ap:t1", company="App Co", role="Dev", url="https://example.com/j/t")
        job_out_dir(self.home, key, "App Co", "Dev").mkdir(parents=True)
        row = self.row(self.page(), "ap:t1")
        self.assertIn('<button type="button" class="role" data-url="https://example.com/j/t">Dev</button>', row)
        line, _, menu = re.search(r'<div class="acts">(.*)</div></td></tr>', row, re.S).group(1).partition(
            '<details class="more">')
        self.assertIn('class="markas"', line)
        self.assertIn(">Posting<", line)
        self.assertRegex(menu, r'data-open="[^"]*\(ap_t1\)/"')
        self.assertIn('data-folder="1"', row)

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
        self.assertIn(">Open posting<", row)
        self.assertIn(">PDF<", row)

    def test_mark_as_menu_on_ready_and_applied_rows_only(self):
        ready = self.add("exported", key="ap:m1")
        applied = self.add("exported", key="ap:m2")
        outcomes.mark(self.home, applied, "applied", "2026-12-01", now=NOW)
        self.add("shortlisted", key="ap:m3")
        html = self.page()
        everything = ["applied", "replied", "interview", "offer", "rejected", "no-reply", "withdrawn"]
        self.assertEqual(self.menu_values(html, ready), everything)
        self.assertEqual(self.menu_values(html, applied), everything[1:])
        self.assertNotIn('class="markas"', self.row(html, "ap:m3"))

    def menu_values(self, html, key):
        menu = re.search(r'<select class="markas" data-key="' + re.escape(key) + r'".*?</select>', self.row(html, key), re.S)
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
        self.assertNotIn('class="markas"', html)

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
        self.assertNotIn('class="markas"', html)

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
        self.assertNotIn('class="markas"', html)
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


if __name__ == "__main__":
    unittest.main()
