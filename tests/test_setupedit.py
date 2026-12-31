"""First-time setup: a profile, a resume Claude sorted and the user confirmed, and where jobs come from."""
import base64
import copy
import io
import tempfile
import unittest
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import setupedit
from jobinthebag.config import load_profile
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from jobinthebag.resume.validate import validate_profile_data
from tests.resume_fixtures import EXAMPLE_DOCX, copy_home

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
PREFS = {"locations": ["York"], "remote_ok": True, "contracts_ok": False, "salary_floor": 50000, "currency": "gbp",
         "include_titles": ["senior"], "stack_words": ["kotlin"]}
TEXT = """Alex Sample
Senior Developer
Developer with 9 years of experience in Kotlin services.
alex@example.com
Examplecorp, Senior Developer, 2021-03 to now
\u2022 Cut order processing time by 40% with
Kotlin services and Kafka.
\u2022 Led 14 upgrades to Java 21 \u2013 on time.
Testco, Developer, 2016 to 2021
\u2022 Built a booking screen in Angular.
University of Exampleshire, BSc Computer Science"""
ANSWER = {
    "name": "Alex Sample", "headline": "Senior Developer", "email": "alex@example.com",
    "summary": "Developer with 9 years of experience in Kotlin services.",
    "work": [
        {"company": "Examplecorp", "position": "Senior Developer", "start": "2021-03", "end": "", "tech": [], "bullets": [
            "Cut order processing time by 40% with Kotlin services and Kafka.", "Led 14 upgrades to Java 21 \u2013 on time."]},
        {"company": "Testco", "position": "Developer", "start": "2016", "end": "2021",
         "bullets": ["\u2022 Built a booking screen in Angular."]}],
    "skills": [{"name": "Kotlin", "group": "Backend", "companies": ["Examplecorp"]}, {"name": "Java", "group": "Backend"},
               {"name": "Kafka", "group": "Backend"}, {"name": "Angular", "group": "Frontend"}],
    "education": [{"institution": "University of Exampleshire", "degree": "BSc", "subject": "Computer Science"}],
}


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"

    def save(self, **step):
        return setupedit.save(self.home, "", step, NOW)

    def refused(self, pattern, **step):
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            self.save(**step)
        self.assertNotIn("\n", str(e.exception))
        self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, before)

    def confirmed(self, **depths):
        """The draft as the page sends it back, with every skill marked strong unless given."""
        d = setupedit.draft({"text": TEXT, "answer": copy.deepcopy(ANSWER)})
        for s in d["skills"]:
            s["depth"] = depths.get(s["name"], "strong")
        d["numbers"] = [n["number"] for n in d["numbers"]]
        return d | {"text": TEXT}


class CreateTest(SetupTest):
    def test_new_folder_has_nothing_done(self):
        self.assertEqual(set(setupedit.done(self.home).values()), {False})
        self.assertFalse(self.home.exists())

    def test_create_writes_the_choices_and_keeps_the_example_comments(self):
        self.save(create=PREFS)
        s = load_profile(self.home).search
        self.assertEqual((s.locations, s.contracts_ok, s.salary_floor, s.currency, s.stack_words),
                         (["York"], False, 50000, "GBP", ["kotlin"]))
        self.assertIn("# Ranking:", (self.home / "profile.toml").read_text(encoding="utf-8"))
        self.assertEqual(setupedit.done(self.home), {"preferences": True, "resume": False, "sources": False, "jobs": False})

    def test_an_existing_profile_is_never_replaced(self):
        self.save(create=PREFS)
        self.refused("already exists", create=PREFS)

    def test_bad_choices_create_nothing(self):
        for bad in ({"currency": "pounds"}, {"salary_floor": -1}, {"locations": "York"}, {"tailor": 5}, []):
            with self.subTest(bad=bad), self.assertRaises(JobInTheBagError):
                self.save(create=bad)
            self.assertFalse((self.home / "profile.toml").exists())

    def test_a_profile_set_up_another_way_counts(self):
        home = copy_home(Path(self.tmp.name) / "other")
        self.assertTrue(setupedit.done(home)["resume"])


class ReadTest(SetupTest):
    def test_word_file(self):
        text = setupedit.read_docx({"docx": base64.b64encode(EXAMPLE_DOCX.read_bytes()).decode()})["text"]
        self.assertIn("Sam Example", text)
        self.assertIn("Cut the pricing API's median response time from 12s to 4s", text)

    def test_not_a_word_file(self):
        for data in (b"hello", b"PK\x03\x04broken"):
            with self.assertRaisesRegex(JobInTheBagError, "Word file"):
                setupedit.read_docx({"docx": base64.b64encode(data).decode()})
        for bad in ({}, None, {"docx": "***"}, {"docx": 5}):
            with self.assertRaises(JobInTheBagError):
                setupedit.read_docx(bad)

    def test_draft_knows_what_is_word_for_word(self):
        answer = copy.deepcopy(ANSWER)
        answer["work"][0]["bullets"].append("Led a team of 12 engineers.")
        d = setupedit.draft({"text": TEXT, "answer": answer})
        self.assertEqual([b["sure"] for b in d["work"][0]["bullets"]], [True, True, False])
        self.assertEqual(d["work"][1]["bullets"], [{"text": "Built a booking screen in Angular.", "sure": True, "skills": ["Angular"]}])
        self.assertEqual((d["unsure"], d["work"][0]["unsure"], d["education"][0]["sure"]), ([], [], True))

    def test_a_changed_number_is_not_word_for_word(self):
        answer = copy.deepcopy(ANSWER)
        answer["work"][0]["bullets"][0] = "Cut order processing time by 45% with Kotlin services and Kafka."
        self.assertFalse(setupedit.draft({"text": TEXT, "answer": answer})["work"][0]["bullets"][0]["sure"])

    def test_draft_finds_the_jobs_a_skill_was_used_in(self):
        d = setupedit.draft({"text": TEXT, "answer": ANSWER})
        self.assertEqual({s["name"]: s["roles"] for s in d["skills"]},
                         {"Kotlin": ["j1"], "Java": ["j1"], "Kafka": ["j1"], "Angular": ["j2"]})

    def test_draft_lists_numbers_but_not_versions(self):
        d = setupedit.draft({"text": TEXT, "answer": ANSWER})
        self.assertEqual({n["number"] for n in d["numbers"]}, {"40%", "14", "9"})

    def test_two_jobs_at_one_company_get_names_of_their_own(self):
        answer = copy.deepcopy(ANSWER)
        answer["work"][1]["company"] = "Examplecorp"
        d = setupedit.draft({"text": TEXT, "answer": answer})
        self.assertEqual([w["company"] for w in d["work"]], ["Examplecorp", "Examplecorp (2016)"])

    def test_nothing_is_sure_when_claude_read_pictures(self):
        d = setupedit.draft({"text": "", "answer": ANSWER})
        self.assertFalse(any(b["sure"] for w in d["work"] for b in w["bullets"]))
        self.assertIn("name", d["unsure"])

    def test_other_sections_are_kept_as_written(self):
        text = TEXT + "\nWork Authorization\nCitizen of Exampleland, no sponsorship needed.\nCertifications\n\u2022 Cloud Developer, 2024\nLanguages\nEnglish, Spanish"
        d = setupedit.draft({"text": text, "answer": ANSWER | {
            "work_authorization": "Citizen of Exampleland, no sponsorship needed.",
            "sections": [{"heading": "Certifications", "lines": ["\u2022 Cloud Developer, 2024"]}, {"heading": "Languages", "lines": ["English", "Klingon"]},
                         {"heading": "Empty", "lines": []}, "x"]}})
        self.assertEqual((d["authorization"], d["unsure"]), ("Citizen of Exampleland, no sponsorship needed.", []))
        self.assertEqual(d["sections"], [{"name": "Certifications", "lines": ["Cloud Developer, 2024"], "sure": True},
                                         {"name": "Languages", "lines": ["English", "Klingon"], "sure": False}])

    def test_every_place_a_number_stands_is_shown(self):
        answer = copy.deepcopy(ANSWER)
        answer["work"][1]["bullets"].append("Cut cost by 40%.")
        d = setupedit.draft({"text": TEXT, "answer": answer})
        self.assertEqual(sum(n["number"] == "40%" for n in d["numbers"]), 2)

    def test_draft_names_the_skills_of_a_bullet(self):
        d = setupedit.draft({"text": TEXT, "answer": ANSWER})
        self.assertEqual(sorted(d["work"][0]["bullets"][0]["skills"]), ["Kafka", "Kotlin"])

    def test_a_strange_answer_is_refused_or_cleaned(self):
        for answer in (None, [], {}, {"work": "x"}, {"work": [1, None]}):
            with self.subTest(answer=answer), self.assertRaises(JobInTheBagError):
                setupedit.draft({"text": TEXT, "answer": answer})
        d = setupedit.draft({"text": TEXT, "answer": {"name": 5, "work": [{"company": ["x"], "bullets": [None, 3, "a\x00b"], "start": "soon"}],
                                                      "skills": [{"name": None}, "x", {"name": "Go", "companies": [3]}]}})
        self.assertEqual((d["name"], d["work"][0]["start"], d["work"][0]["bullets"][0]["text"]), ("", "soon", "ab"))


class ResumeTest(SetupTest):
    def setUp(self):
        super().setUp()
        self.save(create=PREFS)

    def test_save_writes_files_the_engine_accepts(self):
        line = self.save(resume=self.confirmed(Angular="working", Kafka="strong"))
        self.assertIn("2 jobs, 3 bullets, 4 skills", line)
        self.assertEqual([m for level, m in validate_profile_data(self.home) if level == "FAIL"], [])
        bank = model.load_bullets(self.home / "bullets.toml")
        self.assertEqual([b.id for b in bank], ["examplecorp-1", "examplecorp-2", "testco-1"])
        self.assertEqual(sorted(bank[0].skills), ["Kafka", "Kotlin"])
        track = model.load_track(self.home / "tracks" / "main.json")
        self.assertEqual(track["work"][0]["highlights"], [b.text for b in bank[:2]])
        self.assertEqual(load_profile(self.home).candidate.name, "Alex Sample")
        self.assertEqual(load_profile(self.home).tracks[0].label, "Senior Developer")
        self.assertIn("Alex Sample", (self.home / "tracks" / "main.txt").read_text(encoding="utf-8"))
        self.assertTrue(setupedit.done(self.home)["resume"])

    def test_a_working_skill_in_a_bullet_is_reported(self):
        self.assertRegex(self.save(resume=self.confirmed(Angular="working")), r"\nwarning: 1 of your bullets names")

    def test_a_bullet_with_two_such_skills_is_counted_once(self):
        line = self.save(resume=self.confirmed(Kafka="working", Kotlin="working"))
        self.assertRegex(line, r"\nwarning: 1 of your bullets names")

    def test_not_true_goes_to_never_claim(self):
        d = self.confirmed(Kafka="no")
        self.refused("marked Kafka as not true, but your resume says", resume=d)
        d["work"][0]["bullets"][0] = {"text": "Cut order processing time by 40%.", "ok": True}
        self.save(resume=d)
        facts = model.load_facts(self.home / "facts.toml")
        self.assertEqual(facts.never_claim, ["Kafka"])
        self.assertNotIn("Kafka", facts.skills)

    def test_an_unconfirmed_number_is_refused(self):
        d = self.confirmed()
        d["numbers"].remove("40%")
        self.refused("did not confirm the number 40%", resume=d | {"refused": ["40%"]})

    def test_a_number_from_a_removed_bullet_is_not_confirmed(self):
        d = self.confirmed()
        del d["work"][0]["bullets"][1]   # the only one with 14
        self.save(resume=d)
        self.assertEqual(sorted(model.load_facts(self.home / "facts.toml").numbers_allowed), ["40%", "9"])

    def test_text_not_in_the_resume_needs_a_yes(self):
        d = self.confirmed()
        d["work"][0]["bullets"][0] = {"text": "Led a team of 12 engineers.", "sure": True}
        self.refused("not word for word", resume=d)
        d["work"][0]["bullets"][0]["ok"] = True
        self.save(resume=d)

    def test_unconfirmed_project_is_refused(self):
        self.refused("not in your resume as written", resume=self.confirmed() | {"projects": [{"name": "Moon rocket", "description": "", "bullets": []}]})

    def test_other_sections_and_own_projects_reach_the_resume(self):
        d = self.confirmed() | {"authorization": "Citizen of Exampleland", "ok": {"authorization": True},
                                "sections": [{"name": "Languages", "lines": ["English", " "], "ok": True}],
                                "projects": [{"name": "Tool", "description": "A planner", "bullets": ["Used by 30 people."], "ok": True}]}
        self.save(resume=d)
        track = model.load_track(self.home / "tracks" / "main.json")
        self.assertEqual(track["basics"]["rightToWork"], "Citizen of Exampleland")
        self.assertEqual(track["sections"], [{"name": "Languages", "lines": ["English"]}])
        self.assertEqual(track["projects"], [{"name": "Tool", "description": "A planner", "highlights": ["Used by 30 people."]}])
        self.assertIn("30", model.load_facts(self.home / "facts.toml").numbers_allowed)   # the user's own words

    def test_other_sections_need_a_yes_too(self):
        self.refused("your right to work is not in your resume as written", resume=self.confirmed() | {"authorization": "Citizen of Mars"})
        self.refused("Languages is not in your resume as written", resume=self.confirmed() | {"sections": [{"name": "Languages", "lines": ["Klingon"]}]})
        d = self.confirmed() | {"sections": [{"name": "Certifications", "lines": ["Rust Developer"], "ok": True}]}
        d["skills"].append({"name": "Rust", "depth": "no"})
        self.refused("marked Rust as not true", resume=d)

    def test_progress_is_kept_until_the_resume_is_saved(self):
        page = {"v": setupedit.KEPT, "text": TEXT, "pictures": 0, "at": "skills", "draft": self.confirmed()}
        setupedit.keep(self.home, page)
        self.assertEqual(setupedit.current(self.home)["kept"], page)
        setupedit.keep(self.home, page | {"at": "numbers"})
        self.assertEqual(setupedit.current(self.home)["kept"]["at"], "numbers")
        self.save(resume=self.confirmed())
        self.assertFalse((self.home / "setup-draft.json").exists())
        self.assertIsNone(setupedit.current(self.home)["kept"])
        setupedit.keep(self.home, page)   # a late message
        self.assertFalse((self.home / "setup-draft.json").exists())

    def test_kept_progress_that_cannot_be_used_is_ignored(self):
        path = self.home / "setup-draft.json"
        for bad in ("{", "[]", '{"v": 0}', '{"v": 1, "text": "x", "at": "about", "pictures": 0, "draft": {"work": []}}', "\xff"):
            path.write_bytes(bad.encode("latin-1"))
            self.assertIsNone(setupedit.current(self.home)["kept"], bad)
        for bad in (None, [], {"v": setupedit.KEPT}, {"v": setupedit.KEPT, "text": "x" * 3_000_000, "at": "", "pictures": 0, "draft": self.confirmed()}):
            with self.assertRaises(JobInTheBagError):
                setupedit.keep(self.home, bad)

    def test_what_was_confirmed_is_counted(self):
        self.save(resume=self.confirmed())
        self.assertEqual(setupedit.current(self.home)["counts"], {"jobs": 2, "bullets": 3, "skills": 4})

    def test_a_date_that_cannot_be_read_is_never_current(self):
        for end, want in (("Dec 2022", "2022-12"), ("2022/12", "2022-12"), ("Present", ""), ("Winter 2022", "Winter 2022")):
            answer = copy.deepcopy(ANSWER)
            answer["work"][1]["end"] = answer["education"][0]["end"] = end
            d = setupedit.draft({"text": TEXT, "answer": answer})
            self.assertEqual((d["work"][1]["end"], d["education"][0]["end"]), (want, want))
            self.assertIn("end", d["work"][1]["unsure"], end)   # the resume says 2021
        d["work"][1]["ok"] = {"end": True}
        self.refused("write the dates of Testco", resume=self.confirmed() | {"work": d["work"]})

    def test_a_missing_end_must_be_confirmed(self):
        d = self.confirmed()
        d["work"][1]["end"] = ""
        self.refused("add when you left Testco, or confirm", resume=d)
        d["education"][0]["start"] = "2016"
        for w in d["work"]:
            w["ok"] = {"end": True}
        self.refused("University of Exampleshire is not in your resume as written", resume=d)

    def test_every_field_is_checked_again_at_the_save(self):
        for key, bad in (("headline", "Chief Architect"), ("summary", "20 years at Google."), ("name", "Al"), ("email", "x@example.com"),
                         ("phone", "123"), ("city", "Mars"), ("link", "example.org")):
            d = self.confirmed() | {key: bad, "unsure": []}
            with self.subTest(key=key):
                self.refused("not in your resume as written, so confirm it or change it", resume=d)
        for key, bad in (("company", "Google"), ("position", "CTO"), ("start", "2005-03"), ("end", "2020"), ("location", "Mars")):
            d = self.confirmed()
            d["work"][0] |= {key: bad, "unsure": []}
            with self.subTest(key=key):
                self.refused("for .* is not in your resume as written", resume=d)
        d["work"][0]["ok"] = {"location": True}
        self.save(resume=d)

    def test_not_true_covers_projects_titles_and_education(self):
        for kind, item in (("projects", {"name": "Tool", "description": "a Rust tool"}), ("education", {"institution": "X", "subject": "Rust"})):
            d = self.confirmed()
            d["skills"].append({"name": "Rust", "depth": "no"})
            d[kind] = [item | {"ok": True}]
            self.refused("marked Rust as not true", resume=d)
        d = self.confirmed() | {"projects": [{"name": "Tool", "description": "handles 900 events", "ok": True}], "refused": ["900"]}
        self.refused("did not confirm the number 900", resume=d)

    def test_project_numbers_are_offered(self):
        d = setupedit.draft({"text": TEXT, "answer": ANSWER | {"projects": [{"name": "Tool", "description": "handles 900 events"}]}})
        self.assertIn("900", {n["number"] for n in d["numbers"]})

    def test_a_version_is_not_a_refused_number(self):
        d = self.confirmed()
        d["work"][0]["bullets"].append({"text": "Rebuilt it with Kotlin 8.", "ok": True})
        self.save(resume=d | {"refused": ["8"]})

    def test_a_skill_need_not_belong_to_one_job(self):
        d = self.confirmed()
        d["skills"][0]["roles"] = ["*"]
        self.save(resume=d)
        self.assertEqual(model.load_facts(self.home / "facts.toml").skills["Kotlin"].roles, ["*"])

    def test_two_jobs_whose_names_are_changed_keep_their_own_skills(self):
        d = self.confirmed()
        d["work"][0] |= {"company": "Foo \u2013 Bar", "ok": {"company": True}}
        d["work"][1] |= {"company": "Examplecorp", "ok": {"company": True}}
        self.save(resume=d)
        skills = model.load_facts(self.home / "facts.toml").skills
        self.assertEqual((skills["Kotlin"].roles, skills["Angular"].roles), (["Foo - Bar"], ["Examplecorp"]))

    def test_a_half_set_up_profile_is_known_before_the_review(self):
        (self.home / "facts.toml").write_text("", encoding="utf-8")
        self.assertEqual(setupedit.current(self.home)["have"], ["facts.toml"])
        self.refused("already have facts.toml.*/jobinthebag:setup", resume=self.confirmed())

    def test_the_save_waits_for_a_scout_run(self):
        with mock.patch.object(setupedit.fileedit, "check_no_open_step", side_effect=JobInTheBagError("a run is open")):
            self.refused("a run is open", resume=self.confirmed())

    def test_word_lists_get_a_bullet_mark(self):
        w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        body = "".join(f"<w:p><w:pPr>{ppr}</w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>" for ppr, t in (
            ("", "Examplecorp"), ("<w:numPr><w:numId w:val='1'/></w:numPr>", "led the team"), ("<w:pStyle w:val='ListBullet'/>", "cut cost")))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", f"<w:document xmlns:w='{w}'><w:body>{body}</w:body></w:document>")
        self.assertEqual(setupedit.docx_text(buf.getvalue()), "Examplecorp\n\u2022 led the team\n\u2022 cut cost")

    def test_a_file_that_cannot_be_written_says_so(self):
        with mock.patch("builtins.open", side_effect=PermissionError("denied")), self.assertRaisesRegex(JobInTheBagError, "could not write"):
            setupedit._create_file(self.home / "x.toml", b"")

    def test_a_failed_save_leaves_everything_as_it_was(self):
        main = self.home / "tracks" / "main.txt"
        for text in ("My old resume\n", None):
            main.write_text(text, encoding="utf-8") if text else main.unlink()
            with mock.patch.object(setupedit.fileedit, "replace", side_effect=JobInTheBagError("disk full")), \
                    self.assertRaisesRegex(JobInTheBagError, "disk full"):
                self.save(resume=self.confirmed())
            self.assertEqual(main.read_text(encoding="utf-8") if main.exists() else None, text)
            self.assertFalse(any((self.home / n).exists() for n in ("facts.toml", "bullets.toml", "tracks/main.json")))

    def test_a_file_made_meanwhile_is_neither_replaced_nor_deleted(self):
        facts, real = self.home / "facts.toml", setupedit._checked

        def meanwhile(*args):
            facts.write_text("theirs", encoding="utf-8")
            return real(*args)
        with mock.patch.object(setupedit, "_checked", meanwhile), self.assertRaisesRegex(JobInTheBagError, "nothing was saved"):
            self.save(resume=self.confirmed())
        self.assertEqual(facts.read_text(encoding="utf-8"), "theirs")
        self.assertFalse((self.home / "bullets.toml").exists())

    def test_half_characters_from_a_pdf(self):
        self.save(resume=self.confirmed() | {"text": TEXT + "\ud835"})

    def test_every_skill_needs_a_choice_and_a_job(self):
        self.refused("choose strong, working knowledge or not true for Kotlin", resume=self.confirmed(Kotlin=""))
        d = self.confirmed()
        d["skills"][0]["roles"] = []
        self.refused("choose the job where you used Kotlin", resume=d)

    def test_every_job_and_not_at_a_job(self):
        d = self.confirmed()
        d["skills"][0]["roles"], d["skills"][1]["roles"] = ["*"], ["-"]
        first, second = d["skills"][0]["name"], d["skills"][1]["name"]
        self.save(resume=d)
        skills = model.load_facts(self.home / "facts.toml").skills
        self.assertEqual((skills[first].roles, skills[first].placement), (["*"], []))
        self.assertEqual((skills[second].roles, skills[second].placement), (["*"], ["skills"]))   # the skills line only
        track = model.load_track(self.home / "tracks" / "main.json")
        self.assertFalse(any(second in w.get("techStack", []) for w in track["work"]))
        self.assertEqual([m for level, m in validate_profile_data(self.home) if level == "FAIL"], [])

    def test_a_bullet_that_names_a_skill_from_outside_a_job_is_reported(self):
        d = self.confirmed()
        next(s for s in d["skills"] if s["name"] == "Angular")["roles"] = ["-"]
        self.assertRegex(self.save(resume=d), r"\nwarning: 1 of your bullets names")

    def test_missing_parts_are_named(self):
        for change, why in (({"name": ""}, "your name"), ({"headline": ""}, "headline"), ({"summary": " "}, "summary"), ({"work": []}, "confirm at least|one job|choose the job")):
            with self.subTest(change=change):
                self.refused(why, resume=self.confirmed() | change)
        d = self.confirmed()
        d["work"][0]["start"] = "Spring 2021"
        d["work"][0]["ok"] = {"start": True, "end": True}
        self.refused("2022-03", resume=d)
        d["work"][0]["start"] = ""
        self.refused("start date", resume=d)

    def test_existing_files_are_never_replaced(self):
        self.save(resume=self.confirmed())
        self.refused("already have", resume=self.confirmed())

    def test_a_resume_already_in_the_text_file_is_kept(self):
        (self.home / "tracks" / "main.txt").write_text("My old resume\n", encoding="utf-8")
        self.save(resume=self.confirmed())
        self.assertEqual([p.read_text(encoding="utf-8").strip() for p in (self.home / "backups").glob("main-*.txt")], ["My old resume"])

    def test_hostile_text_stays_text(self):
        d = self.confirmed()
        d["work"][0]["company"] = 'Ex"]\n[never_claim]'
        d["work"][0]["ok"] = {"company": True}
        d["skills"][0]["name"] = 'Kot"lin\\'
        self.save(resume=d)
        self.assertIn('Kot"lin\\', model.load_facts(self.home / "facts.toml").skills)


class LimitsTest(SetupTest):
    def setUp(self):
        super().setUp()
        self.save(create=PREFS)
        self.save(resume=self.confirmed())
        self.bank = self.home / "bullets.toml"

    def test_what_fits_is_offered_once(self):
        got = setupedit.current(self.home)["limits"]["companies"]
        self.assertEqual(got, [{"name": "Examplecorp", "fits": 6, "have": 2}, {"name": "Testco", "fits": 5, "have": 1}])
        self.save(limits={"Examplecorp": 2, "Testco": None})
        self.assertEqual(model.load_most(self.bank), {"main": {"Examplecorp": 2}})
        self.assertEqual([m for level, m in validate_profile_data(self.home) if level == "FAIL"], [])
        self.assertIsNone(setupedit.current(self.home)["limits"])
        self.refused("set already", limits={"Examplecorp": 1})

    def test_no_limit_at_all_is_an_answer(self):
        self.save(limits={"Examplecorp": None, "Testco": None})
        self.assertEqual(model.load_most(self.bank), {"main": {}})
        self.assertIsNone(setupedit.current(self.home)["limits"])

    def test_refusals(self):
        for bad in (None, [], {}, {"Nobody": 2}, {"Examplecorp": 0}, {"Examplecorp": "2"}, {"Examplecorp": 99}):
            with self.subTest(bad=bad):
                self.refused(".", limits=bad)

    def test_not_asked_again_when_setup_is_finished(self):
        self.save(sources={"email": True, "senders": ["jobs@example.com"], "boards": []})
        self.assertIsNone(setupedit.current(self.home)["limits"])


class SourcesTest(SetupTest):
    def setUp(self):
        super().setUp()
        self.save(create=PREFS)

    def test_board_links(self):
        for link, want in (("https://boards.greenhouse.io/examplecorp/jobs/123", ("greenhouse", "examplecorp")),
                           ("job-boards.greenhouse.io/examplecorp", ("greenhouse", "examplecorp")),
                           ("https://boards.greenhouse.io/embed/job_board?for=examplecorp", ("greenhouse", "examplecorp")),
                           ("https://jobs.lever.co/testco/abc", ("lever", "testco")),
                           ("https://jobs.ashbyhq.com/Sample.soft", ("ashby", "Sample.soft"))):
            self.assertEqual(setupedit.board(link), want)
        for link in ("https://example.com/careers", "https://jobs.lever.co/", "https://boards.greenhouse.io.example.com/x",
                     "https://jobs.lever.co/a%2Fb", "javascript:alert(1)", ""):
            with self.subTest(link=link), self.assertRaises(JobInTheBagError):
                setupedit.board(link)

    def test_save(self):
        self.save(sources={"email": True, "senders": ["jobs@example.com"], "boards": ["https://jobs.lever.co/testco"]})
        got = load_profile(self.home).sources
        self.assertEqual((got["email_alerts"]["enabled"], got["email_alerts"]["senders"], got["lever"]["boards"]),
                         (True, ["jobs@example.com"], ["testco"]))
        self.assertTrue(setupedit.done(self.home)["sources"])

    def test_a_kind_of_board_that_a_new_profile_does_not_name(self):
        self.save(sources={"email": False, "boards": ["https://apply.workable.com/sampleworks/j/A1/", "https://testco.recruitee.com/"]})
        got = load_profile(self.home).sources
        self.assertEqual((got["workable"]["boards"], got["recruitee"]["boards"]), (["sampleworks"], ["testco"]))

    def test_choices_that_would_find_nothing(self):
        self.refused("at least one place", sources={"email": False, "boards": []})
        self.refused("job alerts come from", sources={"email": True, "senders": [], "boards": []})
        self.refused("not an email address", sources={"email": True, "senders": ["LinkedIn"], "boards": []})

    def test_one_known_step_at_a_time(self):
        self.refused("one setup step", create=PREFS, sources={})
        self.refused("one setup step", other={})


if __name__ == "__main__":
    unittest.main()
