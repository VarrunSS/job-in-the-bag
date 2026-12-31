"""The Job sources card: what it shows, what a save writes, the key file, and the questions it asks the web."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from jobinthebag import dashboard, db, mydata, prefspage, profileedit, setupedit, sourceedit, sourcescard, workflow
from jobinthebag.config import db_path, load_profile, parse_profile, profile_path
from jobinthebag.errors import JobInTheBagError, ProfileError
from jobinthebag.sources.reed import key_path, read_key
from tests.test_prefspage import copy_home
from tests.test_sources_more import Web, http_error, posting

NOW = datetime(2026, 12, 31, 9, 0, tzinfo=UTC)
KEY = "0a1b2c3d-made-up"


class SourcesCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = copy_home(Path(tmp.name))

    def values(self):
        return profileedit.current(self.home)["values"]

    def save(self, **changes):
        return profileedit.save(self.home, profileedit.current(self.home)["base"], changes, NOW)


class SaveTests(SourcesCase):
    def test_boards_come_and_go(self):
        self.save(boards="lever:testco,workable:sampleworks,smartrecruiters:Examplecorp")
        got = load_profile(self.home).sources
        self.assertEqual([got[k]["boards"] for k in ("lever", "workable", "smartrecruiters")], [["testco"], ["sampleworks"], ["Examplecorp"]])
        self.assertEqual(self.values()["boards"], "lever:testco,workable:sampleworks,smartrecruiters:Examplecorp")
        self.save(boards="workable:sampleworks")
        got = load_profile(self.home).sources
        self.assertEqual((got["lever"]["boards"], got["workable"]["boards"]), ([], ["sampleworks"]))

    def test_bad_boards_are_refused(self):
        for bad in ("other:x", "lever:", "lever:a/b", "lever", 'lever:"]', 5, None):
            with self.subTest(bad=bad), self.assertRaises(JobInTheBagError):
                self.save(boards=bad)

    def test_the_mail_switch_keeps_the_senders(self):
        before = load_profile(self.home).sources["email_alerts"]
        self.save(email_on=not self.values()["email_on"])
        after = load_profile(self.home).sources["email_alerts"]
        self.assertEqual({**after, "enabled": 0}, {**before, "enabled": 0})
        self.assertNotEqual(after["enabled"], before["enabled"])

    def test_a_profile_without_sources_keeps_its_mail(self):
        p = profile_path(self.home)
        text = re.sub(r"(?ms)^\[sources\.[^\n]*\n.*?(?=^\[|\Z)", "", p.read_text(encoding="utf-8"))
        p.write_text(text, encoding="utf-8")
        self.assertTrue(self.values()["email_on"])
        self.save(boards="lever:testco")
        self.assertTrue(self.values()["email_on"])

    def test_reed_needs_a_key_and_a_search(self):
        with self.assertRaisesRegex(JobInTheBagError, "Reed key"):
            self.save(reed_on=True, reed_searches=["developer"])
        key_path(self.home).write_text(KEY, encoding="utf-8")
        with self.assertRaisesRegex(JobInTheBagError, "search for Reed"):
            self.save(reed_on=True)
        with self.assertRaisesRegex(JobInTheBagError, "at most 10"):
            self.save(reed_on=True, reed_searches=[f"t{i}" for i in range(11)])
        self.save(reed_on=True, reed_searches=["C# developer"], reed_agencies=False)
        self.assertEqual(load_profile(self.home).sources["reed"], {"enabled": True, "searches": ["C# developer"], "agencies": False})
        self.assertNotIn(KEY, profile_path(self.home).read_text(encoding="utf-8"))
        profileedit.undo(self.home, NOW)
        self.assertEqual((self.values()["reed_on"], read_key(self.home)), (False, KEY))

    def test_a_key_in_the_profile_is_refused(self):
        base = {"tracks": [{"name": "a", "resume": "a.txt"}]}
        for bad in ({"key": "x"}, {"api_key": "x"}, {"searches": "x"}, {"enabled": 1}, {"agencies": "no"}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ProfileError, "sources.reed"):
                parse_profile({**base, "sources": {"reed": bad}})


class AskTests(SourcesCase):
    def ask(self, value, answer=lambda u: {}):
        self.web = Web(answer)
        return sourceedit.ask(self.home, value, self.web)

    def test_links(self):
        for link, want in (("https://apply.workable.com/sampleworks/j/AB12CD/", ("workable", "sampleworks")), ("https://sampleworks.workable.com/jobs/1", ("workable", "sampleworks")),
                           ("https://jobs.smartrecruiters.com/Examplecorp/744-engineer", ("smartrecruiters", "Examplecorp")),
                           ("careers.smartrecruiters.com/Examplecorp", ("smartrecruiters", "Examplecorp")),
                           ("https://jobs.smartrecruiters.com/oneclick-ui/company/Examplecorp/publication/1", ("smartrecruiters", "Examplecorp")),
                           ("https://testco.recruitee.com/o/tester", ("recruitee", "testco"))):
            self.assertEqual(sourceedit.board(link), want)
            self.assertEqual(setupedit.board(link), want)
        with self.assertRaisesRegex(JobInTheBagError, "does not say which company"):
            sourceedit.board("https://apply.workable.com/j/AB12CD")
        for link in ("https://www.recruitee.com/", "https://evil.example.com/recruitee.com", "https://recruitee.com.example.com/o/x", "https://a.b.recruitee.com/o/x"):
            with self.subTest(link=link), self.assertRaises(JobInTheBagError):
                sourceedit.board(link)

    def test_a_board_is_looked_at_before_it_is_added(self):
        got = self.ask({"board": "https://jobs.smartrecruiters.com/Examplecorp/1"}, lambda u: {"totalFound": 258, "content": [posting(1)]})
        self.assertEqual(got, {"id": "smartrecruiters:Examplecorp", "name": "Example Corp", "kind": "SmartRecruiters", "jobs": 258})
        self.assertEqual(self.ask({"board": "https://jobs.smartrecruiters.com/Nobody/1"}, lambda u: {"totalFound": 0, "content": []})["jobs"], 0)
        with self.assertRaisesRegex(JobInTheBagError, "no job board"):
            self.ask({"board": "https://jobs.lever.co/nobody"}, lambda u: http_error(404))
        with self.assertRaisesRegex(JobInTheBagError, "could not be reached"):
            self.ask({"board": "https://jobs.lever.co/testco"}, lambda u: OSError("down"))
        self.assertNotIn("testco", profile_path(self.home).read_text(encoding="utf-8"))

    def test_the_key_is_checked_then_kept(self):
        with self.assertRaisesRegex(JobInTheBagError, "did not accept"):
            self.ask({"key": KEY}, lambda u: http_error(401))
        self.assertFalse(key_path(self.home).exists())
        self.assertEqual(self.ask({"key": f"  {KEY}\n"}, lambda u: {"totalResults": 5}), {"key": True, "checked": True})
        self.assertEqual(read_key(self.home), KEY)
        if os.name != "nt":
            self.assertEqual(key_path(self.home).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.ask({"key": KEY}, lambda u: OSError("down")), {"key": True, "checked": False})
        self.assertEqual(self.ask({"key": ""}), {"key": False, "checked": True})
        self.assertFalse(key_path(self.home).exists())
        for bad in ("two words", "x" * 300, "käse", 5, "a:b"):
            with self.subTest(bad=bad), self.assertRaises(JobInTheBagError) as e:
                self.ask({"key": bad})
            self.assertNotIn(str(bad), str(e.exception))

    def test_a_trial_of_the_searches_on_the_page(self):
        with self.assertRaisesRegex(JobInTheBagError, "Reed key"):
            self.ask({"try": {"searches": ["developer"], "agencies": True}})
        key_path(self.home).write_text(KEY, encoding="utf-8")
        got = self.ask({"try": {"searches": ["developer", "tester"], "agencies": False}}, lambda u: {"totalResults": 7, "results": []})
        self.assertEqual([x["search"] for x in got["found"]], ["developer", "tester"])
        self.assertTrue(all("postedByDirectEmployer" in u for u in self.web.urls))
        with self.assertRaisesRegex(JobInTheBagError, "search for Reed"):
            self.ask({"try": {"searches": [], "agencies": True}})

    def test_other_questions_are_refused(self):
        for bad in (None, {}, {"other": 1}, {"key": "a", "board": "b"}):
            with self.subTest(bad=bad), self.assertRaises(JobInTheBagError):
                self.ask(bad)


class KeyAndClearTests(SourcesCase):
    def test_clear_everything_deletes_the_key_and_backs_up_none(self):
        key_path(self.home).write_text(KEY, encoding="utf-8")
        self.assertTrue(mydata.current(self.home, NOW)["key"])
        mydata.clear(self.home, "all", NOW)
        self.assertFalse(key_path(self.home).exists())
        self.assertFalse([f for f in self.home.rglob("*") if f.is_file() and KEY.encode() in f.read_bytes()])

    def test_the_key_never_reaches_a_page(self):
        key_path(self.home).write_text(KEY, encoding="utf-8")
        self.assertNotIn(KEY, prefspage.render(profileedit.current(self.home), mydata.current(self.home, NOW)))


class CardTests(SourcesCase):
    def result(self, **results):
        conn = db.connect(db_path(self.home))
        conn.execute("INSERT OR REPLACE INTO meta (name, value) VALUES ('sources', ?)", (json.dumps(results),))
        conn.commit()
        self.assertEqual(workflow.source_results(conn), results)
        conn.close()

    def last(self):
        return profileedit.current(self.home)["sources"]["last"]

    def test_what_the_last_run_found(self):
        self.assertEqual(self.last(), {})
        self.save(boards="workable:sampleworks,lever:testco")
        at = "2026-12-30T12:00:00Z"
        self.result(email_alerts={"at": at, "found": 31, "new": 4, "error": "", "failed": []}, reed={"at": at, "found": 0, "new": 0, "error": "Reed did not accept the key", "failed": []},
                    workable={"at": at, "found": 1, "new": 1, "error": "", "failed": []}, lever={"at": at, "found": 2, "new": 0, "error": "x", "failed": ["testco"]},
                    ashby={"at": at, "found": 9, "new": 9, "error": "x", "failed": ["gone"]})
        last = self.last()
        self.assertEqual(last["mail"], {"text": "30 Dec: 31 jobs, 4 new.", "bad": False})
        self.assertEqual(last["reed"], {"text": "30 Dec: Reed did not accept the key.", "bad": True})
        self.assertEqual(last["boards"], {"text": "30 Dec: 3 jobs, 1 new. Could not read Testco (Lever).", "bad": True})

    def test_the_card_shares_no_id_with_the_jobs_page(self):
        html = prefspage.render(profileedit.current(self.home))
        card = html.split('<section class="card srcs">')[1].split('<section class="card runs">')[0]
        mine = set(re.findall(r' id="([\w-]+)"', card))
        self.assertIn("f-reed_on", mine)
        self.assertEqual(mine & set(re.findall(r"#([a-z][\w-]*)[^{};]*\{", dashboard._CSS)), set())
        self.assertIn('type="password"', card)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_the_script(self):
        r = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("sources_card.mjs"))], input=sourcescard.SCRIPT,
                           capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
