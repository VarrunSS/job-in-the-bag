"""The main resume as the app shows and changes it."""
import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from jobinthebag import bulletedit, cli, config, factsedit, fileedit, resumeedit
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import base, model, render
from jobinthebag.skillask import NeedsSkill
from tests.test_tailoring_workflow import NOW, TailorCase

ALL = ("tracks/a.json", "bullets.toml", "facts.toml", "profile.toml")


class ResumeEditCase(TailorCase):
    def setUp(self):
        super().setUp()
        self.file = self.home / "tracks" / "a.json"
        (self.home / "tracks" / "a.docx").unlink()

    def track(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def write(self, change):
        data = self.track()
        change(data)
        self.file.write_text(json.dumps(data), encoding="utf-8")

    def now(self):
        return resumeedit.current(self.home)

    def save(self, changes, base_=None):
        return resumeedit.save(self.home, base_ or self.now()["base"], changes, NOW)

    def text(self):
        return render.render_text(base.fill(model.load_track(self.file), model.load_bullets(self.home / "bullets.toml")))

    def files(self):
        return {n: (self.home / n).read_bytes() for n in ALL}

    def undone(self, before):
        self.assertTrue(self.now()["can_undo"])
        self.assertTrue(self.now()["last_save"])
        resumeedit.undo(self.home, NOW)
        self.assertEqual(self.files(), before)
        self.assertFalse(self.now()["can_undo"])

    def refused(self, changes, pattern):
        before = self.files()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            self.save(changes)
        self.assertEqual(self.files(), before)
        self.assertNotIn("\n", str(e.exception))
        return e.exception

    def job(self, company="Examplecorp", **values):
        j = next(j for j in self.now()["jobs"] if j["company"] == company)
        return {**{k: v for k, v in j.items() if k != "bullets"}, **values}

    def contact(self, **values):
        return {"contact": {**self.now()["contact"], **values}}


class TextParts(ResumeEditCase):
    def test_what_the_page_gets(self):
        s = self.now()
        self.assertEqual(s["contact"], {"name": "Sam Example", "email": "sam@example.com", "phone": "+44 20 7946 0000", "place": "London, GB",
                                        "links": ["https://example.com/sam", "https://example.com/sam/code"],
                                        "authorization": "Authorised to work in the UK, no sponsorship needed."})
        self.assertEqual([j["company"] for j in s["jobs"]], ["Examplecorp", "Testco", "Samplesoft"])
        self.assertEqual(s["jobs"][1]["context"][0], "Client: a regional travel company.")
        self.assertEqual(s["jobs"][0]["bullets"][0]["id"], "ex-1")
        self.assertEqual(s["order"][:3], ["summary", "skills", "experience"])
        self.assertEqual((s["hidden"], s["can_undo"], s["more_tracks"], s["word"]), ([], False, False, None))
        self.assertGreater(s["pages"], 0.5)
        self.assertEqual({b["role"] for b in s["bank"]}, {"Examplecorp", "Testco", "Samplesoft"})
        json.dumps(s)

    def test_contact(self):
        before = self.files()
        self.save(self.contact(phone="+44 20 7946 0999", place="Leeds, UK", links=["https://example.com/sam/code"], authorization=""))
        for want in ("+44 20 7946 0999", "Leeds, UK"):
            self.assertIn(want, self.text())
        for gone in ("7946 0000", "London, GB", "Authorised"):
            self.assertNotIn(gone, self.text())
        self.assertEqual(self.now()["contact"]["links"], ["https://example.com/sam/code"])
        self.assertEqual(self.files()["profile.toml"], before["profile.toml"])
        self.undone(before)

    def test_what_contact_does_not_show_stays(self):
        self.write(lambda d: d["basics"].update(image="me.png"))
        self.save(self.contact(phone="1"))
        b = self.track()["basics"]
        self.assertEqual((b["image"], b["location"]["countryCode"], b["profiles"][0]["network"]), ("me.png", "GB", "GitHub"))

    def test_a_name_changes_the_profile_too(self):
        before = self.files()
        self.save(self.contact(name="Sam Sample"))
        self.assertEqual(config.load_profile(self.home).candidate.name, "Sam Sample")
        self.assertIn("SAM SAMPLE", self.text())
        self.undone(before)

    def test_headline_and_summary(self):
        before = self.files()
        self.save({"headline": "Lead Software Engineer | .NET"})
        self.save({"summary": "Lead engineer who builds\n .NET systems."})
        self.assertIn("Lead Software Engineer | .NET", self.text())
        self.assertIn("Lead engineer who builds .NET systems.", self.text())
        resumeedit.undo(self.home, NOW)
        self.assertNotIn("Lead engineer who builds", self.text())
        self.assertNotEqual(self.files(), before)
        self.refused({"summary": " "}, "summary")

    def test_skills(self):
        self.write(lambda d: d["skills"][0].update(level="high"))
        was = self.now()["skills"]
        self.save({"skills": [{"was": 1, "name": was[1]["name"], "keywords": was[1]["keywords"]},
                              {"was": 0, "name": "Server side", "keywords": ["Redis", *was[0]["keywords"]]}]})
        got = self.track()["skills"]
        self.assertEqual([s["name"] for s in got], [was[1]["name"], "Server side"])
        self.assertEqual((got[1]["level"], got[1]["keywords"][0]), ("high", "Redis"))

    def test_a_skill_not_in_facts_is_refused(self):
        one = self.now()["skills"][0]
        self.refused({"skills": [{"was": 0, "name": one["name"], "keywords": ["Haskell"]}]}, "Haskell")
        facts = self.home / "facts.toml"
        facts.write_text(facts.read_text(encoding="utf-8").replace("[skills.jQuery]\n", '[skills.jQuery]\nplacement = ["tech_stack"]\n'), encoding="utf-8")
        self.refused({"skills": [{"was": 0, "name": one["name"], "keywords": [*one["keywords"], "jQuery"]}]}, "jQuery")
        self.refused({"skills": []}, "at least one")

    def test_projects(self):
        self.write(lambda d: d.update(projects=[{"name": "Planner", "url": "https://example.com/p", "highlights": ["One."]}, {"name": "Second"}]))
        before = self.files()
        self.save({"projects": [{"was": None, "name": "New one", "description": "A tool.", "lines": ["Did it."]},
                                {"was": 0, "name": "Planner 2", "description": "", "lines": ["Two."]}]})
        self.assertEqual(self.track()["projects"], [{"name": "New one", "description": "A tool.", "highlights": ["Did it."]},
                                                    {"name": "Planner 2", "url": "https://example.com/p", "highlights": ["Two."]}])
        self.assertIn("New one: A tool.", self.text())
        self.undone(before)
        self.save({"projects": []})
        self.assertNotIn("projects", self.track())
        self.assertNotIn("projects", self.now()["order"])

    def test_education(self):
        self.write(lambda d: d.update(education=[{"institution": "Example University", "score": "First", "startDate": "2010", "endDate": "2013"}]))
        self.save({"education": [{"was": None, "institution": "Sample College", "subject": "Computing", "degree": "MSc", "start": "2014-09", "end": ""},
                                 {"was": 0, "institution": "Example University", "subject": "Maths", "degree": "BSc", "start": "2010", "end": "2013"}]})
        got = self.track()["education"]
        self.assertEqual(got[1], {"institution": "Example University", "score": "First", "startDate": "2010", "endDate": "2013",
                                  "area": "Maths", "studyType": "BSc"})
        self.assertIn("MSc Computing, Sample College", self.text())
        self.refused({"education": [{"was": 0, "institution": "X", "subject": "", "degree": "", "start": "May 2010", "end": ""}]}, "2022-03")

    def sections(self):
        self.write(lambda d: d.update(sections=[{"name": "Languages", "lines": ["French"]}, {"name": "Awards", "lines": ["One"]}]))

    def test_sections(self):
        self.sections()
        self.save({"section": {"was": None, "name": "Talks", "lines": ["A talk.", " "]}})
        self.save({"section": {"was": 0, "name": "Languages", "lines": ["French", "Dutch"]}})
        self.assertIn("LANGUAGES\nFrench\nDutch\n\nAWARDS\nOne\n\nTALKS\nA talk.", self.text())
        self.save({"remove_section": 1})
        self.assertNotIn("AWARDS", self.text())
        self.refused({"section": {"was": None, "name": "Empty", "lines": []}}, "line")

    def test_a_renamed_section_stays_hidden_and_in_place(self):
        self.sections()
        order = self.now()["order"]
        self.save({"arrange": {"order": ["section:Awards", *[k for k in order if k != "section:Awards"]], "hidden": ["section:Awards"]}})
        self.save({"section": {"was": 1, "name": "Prizes", "lines": ["One"]}})
        s = self.now()
        self.assertEqual((s["order"][0], s["hidden"]), ("section:Prizes", ["section:Prizes"]))
        self.assertNotIn("PRIZES", self.text())
        self.save({"remove_section": 1})
        self.assertEqual(self.now()["hidden"], [])

    def test_a_second_section_with_that_name_is_refused(self):
        self.sections()
        self.refused({"section": {"was": None, "name": "awards", "lines": ["x"]}}, "already")
        self.write(lambda d: d["sections"].append({"name": "Awards", "lines": ["Three"]}))   # two from a file made by hand
        self.save({"section": {"was": 2, "name": "Awards", "lines": ["Four"]}})
        self.assertIn("AWARDS\nFour", self.text())
        self.assertIn("AWARDS\nOne", self.text())

    def test_arranging(self):
        self.sections()
        before = self.files()
        order = self.now()["order"]
        new = ["summary", "experience", *[k for k in order if k not in ("summary", "experience", "skills")], "skills"]
        self.save({"arrange": {"order": new, "hidden": ["section:Languages"]}})
        s = self.now()
        self.assertEqual((s["order"], s["hidden"]), (new, ["section:Languages"]))
        self.assertLess(self.text().index("EXPERIENCE"), self.text().index("SKILLS"))
        self.assertNotIn("LANGUAGES", self.text())
        self.undone(before)
        self.save({"arrange": {"order": new, "hidden": []}})
        self.save({"arrange": {"order": order, "hidden": []}})
        self.assertNotIn("order", self.track().get("meta", {}))

    def test_summary_cannot_be_hidden(self):
        order = self.now()["order"]
        self.refused({"arrange": {"order": order, "hidden": ["summary"]}}, "cannot be hidden")
        self.refused({"arrange": {"order": order[1:], "hidden": []}}, "Refresh")
        self.refused({"arrange": {"order": order, "hidden": ["section:gone"]}}, "Refresh")

    def test_never_claim_is_refused_everywhere(self):
        self.sections()
        bad = "Kubernetes"
        for changes in (self.contact(place=bad), {"headline": f"Engineer | {bad}"}, {"summary": f"Runs {bad}."},
                        {"skills": [{"was": 0, "name": bad, "keywords": ["C#"]}]},
                        {"projects": [{"was": None, "name": "P", "description": "", "lines": [f"On {bad}."]}]},
                        {"education": [{"was": None, "institution": "U", "subject": bad, "degree": "", "start": "", "end": ""}]},
                        {"section": {"was": 0, "name": "Languages", "lines": [bad]}}, {"job": self.job(position=f"{bad} Engineer")},
                        {"job": self.job(context=[bad])}, {"add_job": {**self.job(), "company": "Newco", "stack": [], "context": ["K8s"]}}):
            with self.subTest(changes=changes):
                self.refused(changes, "Kubernetes")

    def test_hidden_and_broken_characters_are_refused(self):
        for text in ("Sam\u200b Example", "Sam \ud800"):
            self.refused(self.contact(name=text), "character")
        self.refused({"headline": 3}, "text")
        self.refused({"headline": "x" * 5000}, "at most")

    def test_an_unknown_word_in_the_summary_is_asked_about(self):
        before = self.files()
        text = "Engineer who runs GraphQL gateways."
        e = self.refused({"summary": text}, "GraphQL")
        self.assertIsInstance(e, NeedsSkill)
        [ask] = e.ask
        self.assertEqual((ask["name"], ask["role"], ask["roles"], ask["kind"]), ("GraphQL", "", ["Examplecorp", "Testco", "Samplesoft"], "new"))
        self.refused({"summary": text, "learn": [{"word": "GraphQL", "name": "GraphQL", "roles": []}]}, "where you used")
        said = self.save({"summary": text, "learn": [{"word": "GraphQL", "name": "GraphQL", "roles": ["Testco"]}]})
        self.assertIn("GraphQL", said)
        self.assertEqual(model.load_facts(self.home / "facts.toml").skills["GraphQL"].roles, ["Testco"])
        self.assertIn(text, self.text())
        self.undone(before)

    def test_a_skill_that_is_only_working_knowledge_is_asked_about(self):
        facts = self.home / "facts.toml"
        facts.write_text(facts.read_text(encoding="utf-8") + '\n[skills.GraphQL]\ndepth = "working"\nroles = ["Testco"]\n', encoding="utf-8")
        text = "Engineer who runs GraphQL gateways."
        [ask] = self.refused({"summary": text}, "working knowledge").ask
        self.assertEqual((ask["kind"], ask["at"]), ("depth", ["Testco"]))
        self.save({"summary": text, "learn": [{"word": "GraphQL", "name": "GraphQL", "roles": ["Testco"]}]})
        self.assertEqual(model.load_facts(facts).skills["GraphQL"].depth_in("Testco"), "strong")

    def test_a_word_that_is_not_a_skill(self):
        text = "Engineer trusted by the ZQX board."
        [ask] = self.refused({"summary": text}, "ZQX").ask
        self.assertTrue(ask["can_skip"])
        self.save({"summary": text, "learn": [{"word": "ZQX", "skill": False}]})
        self.assertIn("ZQX", model.load_facts(self.home / "facts.toml").not_skills)
        self.assertIn(text, self.text())

    def test_an_old_problem_only_warns(self):
        self.write(lambda d: d["basics"].update(summary="Engineer who runs GraphQL gateways."))
        self.save(self.contact(phone="1"))
        self.assertIn("warning", self.save({"summary": "An engineer who runs GraphQL gateways."}))

    def test_nothing_to_save(self):
        before = self.files()
        self.assertEqual(self.save(self.contact()), "no changes to save")
        self.assertEqual(self.files(), before)

    def test_changes_that_cannot_be_read(self):
        for changes in (None, {}, {"headline": "a", "summary": "b"}, {"nope": 1}, {"projects": 3}, {"projects": [{"name": "x"}]},
                        {"section": {"was": 9, "name": "x", "lines": ["y"]}}, {"remove_section": "0"}, {"remove_job": 1}, {"bullets": []},
                        {"job": {}}, {"arrange": {}}, {"contact": {"name": "x"}}, {"skills": [{"was": True, "name": "x", "keywords": ["C#"]}]}):
            with self.subTest(changes=changes):
                self.refused(changes, ".")

    def test_a_failure_half_way_changes_nothing(self):
        before, real, n = self.files(), fileedit._write, []

        def write(path, data):
            if path in (self.file, self.home / "profile.toml"):
                n.append(path)
                if len(n) == 2:
                    raise JobInTheBagError("the disk is full")
            real(path, data)
        changes, at = self.contact(name="Sam Sample"), self.now()["base"]
        with mock.patch.object(fileedit, "_write", write), self.assertRaisesRegex(JobInTheBagError, "disk"):
            self.save(changes, at)
        self.assertEqual(self.files(), before)
        self.assertFalse(self.now()["can_undo"])

    def test_a_stale_page_is_refused(self):
        old = self.now()["base"]
        self.save({"headline": "Engineer"})
        with self.assertRaisesRegex(JobInTheBagError, "changed after this page loaded"):
            self.save({"headline": "Another"}, old)

    def test_a_save_waits_for_a_run(self):
        self.add_job()
        self.nxt()
        self.refused({"headline": "Engineer"}, "scout run")

    def test_a_save_waits_for_scoring(self):
        self.save({"headline": "Engineer"})
        self.add_job(status="fetched")
        self.assertEqual(self.nxt()["action"], "score")
        self.refused({"headline": "Developer"}, "scout run")
        with self.assertRaisesRegex(JobInTheBagError, "scout run"):
            resumeedit.undo(self.home, NOW)

    def test_undo_takes_back_only_the_last_save_here(self):
        self.save({"summary": "Runs GraphQL.", "learn": [{"word": "GraphQL", "name": "GraphQL", "roles": ["Testco"]}]})
        self.save({"headline": "Engineer"})
        resumeedit.undo(self.home, NOW)   # the headline alone, and not the older skill with it
        self.assertIn("GraphQL", model.load_facts(self.home / "facts.toml").skills)
        self.assertFalse(self.now()["can_undo"])

    def test_undo_never_loses_a_later_change(self):
        self.save({"summary": "Runs GraphQL.", "learn": [{"word": "GraphQL", "name": "GraphQL", "roles": ["Testco"]}]})
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"add_never": {"name": "Cobol", "aliases": []}}, NOW)
        self.assertFalse(self.now()["can_undo"])
        with self.assertRaisesRegex(JobInTheBagError, "changed after"):
            resumeedit.undo(self.home, NOW)

    def test_a_track_named_like_another_file_keeps_its_own_undo(self):
        profile = self.home / "profile.toml"
        profile.write_text(profile.read_text(encoding="utf-8").replace("tracks/a.json", "tracks/facts.json"), encoding="utf-8")
        self.file.rename(self.home / "tracks" / "facts.json")
        self.file = self.home / "tracks" / "facts.json"
        old = self.file.read_bytes()
        factsedit.save(self.home, factsedit.current(self.home)["base"], {"add_never": {"name": "Cobol", "aliases": []}}, NOW)
        self.save({"headline": "Engineer"})
        self.assertTrue(factsedit.current(self.home)["can_undo"])
        resumeedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), old)
        self.assertTrue(factsedit.current(self.home)["can_undo"])


class Jobs(ResumeEditCase):
    def ids(self, company="Examplecorp"):
        return [b["id"] for b in next(j for j in self.now()["jobs"] if j["company"] == company)["bullets"]]

    def put(self, *entries, company="Examplecorp"):
        return self.save({"bullets": {"company": company, "list": list(entries)}})

    def test_switching_leaves_the_bank_alone(self):
        before, ids = self.files(), self.ids()
        self.assertNotIn("ex-6", ids)
        self.put(ids[0], "ex-6", *ids[2:])
        self.assertEqual(self.ids(), [ids[0], "ex-6", *ids[2:]])
        self.assertEqual(self.files()["bullets.toml"], before["bullets.toml"])
        self.assertIn("Added a contract test suite", self.text())
        self.undone(before)

    def test_an_edited_bullet_shows_its_new_text(self):
        self.put("ex-6")
        b = next(b for b in bulletedit.current(self.home)["bullets"] if b["id"] == "ex-6")
        bulletedit.save(self.home, bulletedit.current(self.home)["base"],
                        {"edit": {**{k: b[k] for k in ("id", "skills", "tags", "tracks")}, "text": "Added a contract test suite."}}, NOW)
        self.assertIn("- Added a contract test suite.\n", self.text())
        self.assertTrue(self.now()["can_undo"])

    def test_bullets_that_cannot_be_used(self):
        self.refused({"bullets": {"company": "Examplecorp", "list": ["te-1"]}}, "Examplecorp")
        self.refused({"bullets": {"company": "Examplecorp", "list": ["gone"]}}, "Refresh")
        self.refused({"bullets": {"company": "Examplecorp", "list": ["ex-1", "ex-1"]}}, "twice")
        self.refused({"bullets": {"company": "Examplecorp", "list": [{"text": "Something new."}]}}, "Bullets")
        self.refused({"bullets": {"company": "Nowhere", "list": []}}, "Nowhere")

    def test_the_first_save_writes_ids_for_every_job(self):
        self.write(lambda d: d["work"][1]["highlights"].insert(1, "Ran the help desk."))
        before = self.text()
        self.save(self.contact())      # nothing changed, so nothing is written
        self.assertNotIn("bullets", self.track()["work"][0])
        self.save({"headline": self.now()["headline"] + "!"})
        w = self.track()["work"]
        self.assertTrue(all("bullets" in x and "highlights" not in x for x in w))
        self.assertEqual(w[1]["bullets"][1], {"text": "Ran the help desk."})
        self.assertEqual(self.text(), before.replace("| Angular\n", "| Angular!\n"))
        self.assertEqual(self.now()["jobs"][1]["bullets"][1], {"id": "", "text": "Ran the help desk."})
        self.put({"text": "Ran the help desk."}, "te-1", company="Testco")
        self.assertEqual(self.ids("Testco"), ["", "te-1"])

    def test_a_deleted_bullet_comes_back_in_its_place(self):
        self.put("ex-1", "ex-6", "ex-2")
        bulletedit.save(self.home, bulletedit.current(self.home)["base"], {"delete": "ex-6"}, NOW)
        self.assertEqual(self.ids(), ["ex-1", "ex-2"])
        self.save({"headline": "Engineer"})
        bulletedit.undo(self.home, NOW)
        self.assertEqual(self.ids(), ["ex-1", "ex-6", "ex-2"])

    def test_a_job(self):
        before = self.files()
        self.save({"job": self.job("Testco", position="Lead Engineer", location="", start="2019-01", end="2022-01", context=["One line."],
                                   stack=["Docker", "C#"])})
        w = self.track()["work"][1]
        self.assertEqual((w["position"], w["startDate"], w["endDate"], w["summary"], w["techStack"]),
                         ("Lead Engineer", "2019-01", "2022-01", "One line.", ["Docker", "C#"]))
        self.assertNotIn("location", w)
        self.assertIn("Lead Engineer, Testco (Jan 2019 to Jan 2022)", self.text())
        self.undone(before)

    def test_a_job_that_cannot_be_right(self):
        self.refused({"job": self.job(position="")}, "job title")
        self.refused({"job": self.job(start="")}, "start date")
        self.refused({"job": self.job(start="2024-13")}, "2022-03")
        self.refused({"job": self.job(start="2024-05", end="2023")}, "ends before")
        self.refused({"job": {**self.job(), "company": "Renamed"}}, "Renamed")

    def test_a_stack_item_must_be_confirmed_for_the_company(self):
        self.refused({"job": self.job(stack=[*self.job()["stack"], "RabbitMQ"])}, "RabbitMQ.*Examplecorp")
        self.refused({"job": self.job(stack=["Haskell"])}, "Haskell")

    def test_a_new_job_goes_in_by_date(self):
        new = {"company": "Newco", "position": "Engineer", "location": "", "start": "2020-01", "end": "2020-06", "context": [], "stack": []}
        self.save({"add_job": new})
        self.assertEqual([j["company"] for j in self.now()["jobs"]], ["Examplecorp", "Newco", "Testco", "Samplesoft"])
        self.assertEqual(self.ids("Newco"), [])
        self.assertIn("Engineer, Newco (Jan 2020 to Jun 2020)", self.text())
        self.save({"job": self.job("Newco", start="2010", end="2011")})
        self.assertEqual([j["company"] for j in self.now()["jobs"]][-1], "Newco")
        self.refused({"add_job": {**new, "company": "newco"}}, "already")

    def test_removing_a_job_takes_its_bullets(self):
        with open(self.home / "bullets.toml", "a", encoding="utf-8") as f:
            f.write("\n[most.A]\nTestco = 3\nExamplecorp = 4\n")
        before = self.files()
        self.assertIn("5 bullets", self.save({"remove_job": "Testco"}))
        self.assertEqual([j["company"] for j in self.now()["jobs"]], ["Examplecorp", "Samplesoft"])
        self.assertFalse([b for b in model.load_bullets(self.home / "bullets.toml") if b.role == "Testco"])
        self.assertEqual(model.load_most(self.home / "bullets.toml"), {"A": {"Examplecorp": 4}})
        self.assertEqual(self.files()["facts.toml"], before["facts.toml"])
        self.assertIn("Testco", self.now()["last_save"])
        self.undone(before)

    def test_removing_a_job_another_track_has_keeps_the_bullets(self):
        profile = self.home / "profile.toml"
        text = profile.read_text(encoding="utf-8")
        profile.write_text(text + '\n[[tracks]]\nname = "B"\nlabel = "Other"\nresume = "tracks/b.json"\n', encoding="utf-8")
        (self.home / "tracks" / "b.json").write_bytes(self.file.read_bytes())
        self.assertTrue(self.now()["more_tracks"])
        self.save({"remove_job": "Testco"})
        self.assertTrue([b for b in model.load_bullets(self.home / "bullets.toml") if b.role == "Testco"])

    def test_the_last_job_stays(self):
        self.write(lambda d: d.update(work=d["work"][:1]))
        self.refused({"remove_job": "Examplecorp"}, "at least one job")

    def test_the_only_company_with_bullets_stays(self):
        new = {"company": "Newco", "position": "Engineer", "location": "", "start": "2025-01", "end": "", "context": [], "stack": []}
        self.save({"add_job": new})
        self.save({"remove_job": "Testco"})
        self.save({"remove_job": "Samplesoft"})
        self.refused({"remove_job": "Examplecorp"}, "bullet")


class Commands(ResumeEditCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["resume", *args])
        return code, out.getvalue(), err.getvalue()

    def test_show_set_and_undo(self):
        base_ = json.loads(self.run_cli("show")[1])["base"]
        code, out, err = self.run_cli("set", "--json", json.dumps({"base": base_, "changes": {"headline": "Engineer"}}))
        self.assertEqual((code, out.strip(), err), (0, "saved the headline", ""))
        self.assertEqual(self.track()["basics"]["label"], "Engineer")
        self.assertEqual(self.run_cli("undo")[0], 0)
        self.assertNotEqual(self.track()["basics"]["label"], "Engineer")
        code, _, err = self.run_cli("undo")
        self.assertEqual((code, err.strip()), (1, "error: there is nothing to undo"))


class WordFile(TailorCase):
    save, now, track, contact, job, file = (ResumeEditCase.save, ResumeEditCase.now, ResumeEditCase.track, ResumeEditCase.contact,
                                            ResumeEditCase.job, property(lambda self: self.home / "tracks" / "a.json"))

    def test_the_word_file_is_out_of_step(self):
        self.assertIsNone(self.now()["word"])      # a DOCX that was never imported is not in use
        (self.home / "tracks" / "a.docx.map.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.now()["word"], [])
        self.save({"headline": "Engineer"})
        self.save({"bullets": {"company": "Examplecorp", "list": ["ex-1"]}})
        self.save({"job": self.job(stack=["C#"])})
        self.assertEqual(self.now()["word"], [])
        self.save(self.contact(phone="1"))
        self.save({"job": self.job(position="Lead Engineer")})
        self.save({"section": {"was": None, "name": "Talks", "lines": ["One"]}})
        order = self.now()["order"]
        self.save({"arrange": {"order": order[::-1], "hidden": []}})
        self.assertEqual(self.now()["word"], ["contact", "jobs", "sections", "order"])
        docx = self.home / "tracks" / "a.docx"
        docx.write_bytes(docx.read_bytes() + b"x")
        self.assertEqual(self.now()["word"], [])
        self.save({"education": []})
        self.assertEqual(self.now()["word"], ["education"])


if __name__ == "__main__":
    unittest.main()
