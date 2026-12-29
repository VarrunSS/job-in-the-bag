"""Fixed context lines (rightToWork, work summary, section labels), tech stack lines, and per-role depth."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from jobinthebag.errors import ResumeError
from jobinthebag.resume import build, model, render, tracer
from tests.resume_fixtures import EXAMPLE, load_example


class ContextCase(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, self.bad = load_example()

    def run_plan(self, plan=None, track=None, facts=None):
        return tracer.run_checks(track or self.track, plan or self.plan, self.bullets, facts or self.facts)

    def level(self, rep, name):
        return next(r.level for r in rep.results if r.name == name)

    def detail(self, rep, name):
        return next(r.detail for r in rep.results if r.name == name)

    def assertFails(self, rep, name, part=""):
        self.assertEqual(self.level(rep, name), "FAIL", rep.lines())
        self.assertIn(part, self.detail(rep, name))

    def facts_with(self, name, **changes):
        facts = copy.deepcopy(self.facts)
        for k, v in changes.items():
            setattr(facts.skills[name], k, v)
        return facts

    def resume(self, plan=None, track=None):
        return build.build_resume(track or self.track, plan or self.plan, self.bullets)


# ---------------------------------------------------------------- 1. fixed context lines

class FixedContextRender(ContextCase):
    def test_example_has_the_three_fields(self):
        self.assertTrue(self.track["basics"]["rightToWork"])
        self.assertTrue(self.track["work"][0]["summary"])
        self.assertTrue(self.track["work"][0]["techStack"])
        self.assertIn("labels", self.track["meta"])

    def test_right_to_work_is_its_own_line_after_contact(self):
        h = render.render_html(self.resume())
        rtw = self.track["basics"]["rightToWork"]
        self.assertIn(f'<p class="rtw">{rtw}</p>', h)
        self.assertLess(h.index('class="contact"'), h.index('class="rtw"'))
        self.assertLess(h.index('class="rtw"'), h.index("<main>"))

    def test_work_summary_string_and_list_before_bullets(self):
        r = self.resume()
        r["work"][0]["summary"] = "Client: a retailer. Team of six."
        r["work"][1]["summary"] = ["Client: a bank.", "Context: a platform rebuild."]
        h = render.render_html(r)
        self.assertIn("Client: a retailer. Team of six.", h)
        self.assertIn("Client: a bank.", h)
        self.assertIn("Context: a platform rebuild.", h)
        self.assertEqual(h.count('class="role-summary"'), 3)    # one string, two list items
        i = h.index("Client: a retailer.")
        self.assertLess(h.index('class="when"'), i)
        self.assertLess(i, h.index("<li>", i))

    def test_work_summary_in_text_and_typst(self):
        r = self.resume()
        r["work"][1]["summary"] = ["Client: a bank.", "Context: a platform rebuild."]
        txt = render.render_text(r)
        self.assertIn("Client: a bank.", txt)
        self.assertIn(self.track["basics"]["rightToWork"], txt)
        typ = render.render_typst(r)
        self.assertIn("Context: a platform rebuild.", typ)
        self.assertIn(self.track["basics"]["rightToWork"], typ)

    def test_summary_and_right_to_work_are_escaped(self):
        r = self.resume()
        r["basics"]["rightToWork"] = "<b>x</b> & y"
        r["work"][0]["summary"] = "<script>1</script>"
        h = render.render_html(r)
        self.assertNotIn("<b>x</b>", h)
        self.assertNotIn("<script>1", h)
        self.assertIn("&lt;b&gt;x&lt;/b&gt; &amp; y", h)

    def test_labels_rename_sections_in_both_templates(self):
        r = self.resume()
        r["meta"] = {"labels": {"education": "Education & Training", "skills": "Core Skills",
                                "experience": "Work History", "projects": "Selected Projects",
                                "summary": "Profile"}}
        h = render.render_html(r)
        for label in ("Education &amp; Training", "Core Skills", "Work History", "Selected Projects", "Profile"):
            self.assertIn(f"<h2>{label}</h2>", h)
        for default in ("Summary", "Skills", "Experience", "Projects", "Education"):
            self.assertNotIn(f"<h2>{default}</h2>", h)
        typ = render.render_typst(r)
        for label in ("Education & Training", "Core Skills", "Work History", "Selected Projects", "Profile"):
            self.assertIn(f'#heading(level: 2)[#"{label}"]', typ)

    def test_default_labels_without_meta(self):
        r = self.resume()
        r.pop("meta", None)
        h = render.render_html(r)
        for default in ("Summary", "Skills", "Experience", "Projects", "Education"):
            self.assertIn(f"<h2>{default}</h2>", h)

    def test_partial_labels_keep_other_defaults(self):
        r = self.resume()
        r["meta"] = {"labels": {"skills": "Core Skills"}}
        h = render.render_html(r)
        self.assertIn("<h2>Core Skills</h2>", h)
        self.assertIn("<h2>Experience</h2>", h)


class FixedContextModel(ContextCase):
    def assertTrackProblem(self, track, part):
        problems = model.track_problems(track)
        self.assertTrue(any(part in p for p in problems), problems)

    def test_example_track_is_valid(self):
        self.assertEqual(model.track_problems(self.track), [])

    def test_right_to_work_must_be_text(self):
        t = copy.deepcopy(self.track)
        t["basics"]["rightToWork"] = 5
        self.assertTrackProblem(t, "basics.rightToWork")

    def test_work_summary_string_or_list_of_text(self):
        for good in ("one line", ["a", "b"]):
            t = copy.deepcopy(self.track)
            t["work"][0]["summary"] = good
            self.assertEqual(model.track_problems(t), [])
        for bad in (5, ["a", 3], ""):
            t = copy.deepcopy(self.track)
            t["work"][0]["summary"] = bad
            self.assertTrackProblem(t, "work[0].summary")

    def test_tech_stack_is_list_of_text(self):
        t = copy.deepcopy(self.track)
        t["work"][0]["techStack"] = "C#, .NET"
        self.assertTrackProblem(t, "work[0].techStack")

    def test_labels_validated(self):
        t = copy.deepcopy(self.track)
        t["meta"] = {"labels": {"skills": 3}}
        self.assertTrackProblem(t, "meta.labels.skills")
        t["meta"] = {"labels": {"skils": "Core Skills"}}
        self.assertTrackProblem(t, "skils")
        t["meta"] = {"labels": "x"}
        self.assertTrackProblem(t, "meta.labels")


class FixedContextTracer(ContextCase):
    def test_example_plan_still_passes(self):
        rep = self.run_plan()
        self.assertTrue(rep.passed, rep.lines())
        self.assertEqual(rep.result_line(), "RESULT: PASS (0 fail, 0 warn)")

    def test_plan_cannot_change_fixed_fields(self):
        plan = copy.deepcopy(self.plan)
        plan.update(rightToWork="Anywhere", labels={"skills": "x"}, work_summary="x", meta={"labels": {}})
        r = self.resume(plan)
        self.assertEqual(r["basics"]["rightToWork"], self.track["basics"]["rightToWork"])
        self.assertEqual(r["meta"], self.track["meta"])
        self.assertEqual(self.level(self.run_plan(plan), "fixed-fields"), "PASS")

    def test_fixed_fields_catches_a_changed_resume(self):
        for edit in (lambda r: r["basics"].__setitem__("rightToWork", "Can work anywhere"),
                     lambda r: r["work"][0].__setitem__("summary", "Invented client"),
                     lambda r: r["meta"]["labels"].__setitem__("skills", "Superpowers")):
            r = self.resume()
            edit(r)
            rep = tracer.run_checks(self.track, self.plan, self.bullets, self.facts, resume=r)
            self.assertFails(rep, "fixed-fields")

    def test_build_keeps_the_track_values(self):
        r = self.resume()
        self.assertEqual(r["basics"]["rightToWork"], self.track["basics"]["rightToWork"])
        self.assertEqual(r["work"][0]["summary"], self.track["work"][0]["summary"])
        self.assertEqual(r["meta"], self.track["meta"])


# ---------------------------------------------------------------- 2. tech stack lines

class TechStack(ContextCase):
    def with_stack(self, role, items):
        plan = copy.deepcopy(self.plan)
        plan.setdefault("tech_stack", {})[role] = items
        return plan

    def no_stack_plan(self):
        plan = copy.deepcopy(self.plan)
        plan.pop("tech_stack")
        return plan

    def test_the_example_plan_replaces_one_line(self):
        self.assertIn("tech_stack", self.plan)
        r = self.resume()
        self.assertNotEqual(r["work"][0]["techStack"], self.track["work"][0]["techStack"])

    def test_rendered_after_the_bullets(self):
        h = render.render_html(self.resume(self.no_stack_plan()))
        stack = ", ".join(self.track["work"][0]["techStack"])
        self.assertIn(f'<p class="techstack"><strong>Tech stack:</strong> {stack}</p>', h)
        article = h[h.index("Senior Software Engineer | Examplecorp"):]
        self.assertLess(article.index("</ul>"), article.index('class="techstack"'))
        self.assertIn(f"Tech stack: {stack}", render.render_text(self.resume(self.no_stack_plan())))
        self.assertIn('"Tech stack:"', render.render_typst(self.resume(self.no_stack_plan())))

    def test_plan_replaces_a_roles_line(self):
        plan = self.with_stack("Examplecorp", ["C#", ".NET 8", "Azure Functions"])
        r = self.resume(plan)
        self.assertEqual(r["work"][0]["techStack"], ["C#", ".NET 8", "Azure Functions"])
        self.assertEqual(r["work"][1]["techStack"], self.track["work"][1]["techStack"])
        self.assertTrue(self.run_plan(plan).passed)

    def test_omitted_keeps_the_base(self):
        r = self.resume(self.no_stack_plan())
        self.assertEqual(r["work"][0]["techStack"], self.track["work"][0]["techStack"])

    def test_plan_shape_problems(self):
        for bad in ({"Examplecorp": "C#"}, {"Examplecorp": []}, {"Examplecorp": ["C#", ""]}, ["C#"]):
            plan = copy.deepcopy(self.plan)
            plan["tech_stack"] = bad
            self.assertTrue(any("tech_stack" in p for p in build.plan_problems(plan)), bad)

    def test_unknown_role_fails_the_build(self):
        plan = self.with_stack("Nowhere Ltd", ["C#"])
        with self.assertRaises(ResumeError) as cm:
            build.build_resume(self.track, plan, self.bullets)
        self.assertIn("Nowhere Ltd", str(cm.exception))

    def test_item_must_be_a_facts_term_or_version(self):
        rep = self.run_plan(self.with_stack("Examplecorp", ["C#", "Angular 17", "Terraform"]))
        self.assertNotIn("skills-known", [r.name for r in rep.fails], rep.lines())
        rep = self.run_plan(self.with_stack("Examplecorp", ["C# and friends"]))
        self.assertFails(rep, "skills-known", "tech stack")
        rep = self.run_plan(self.with_stack("Examplecorp", ["Haskell"]))
        self.assertFails(rep, "skills-known", "Haskell")

    def test_alias_is_a_facts_term(self):
        rep = self.run_plan(self.with_stack("Examplecorp", ["dotnet"]))
        self.assertTrue(rep.passed, rep.lines())

    def test_skill_must_be_allowed_for_the_role(self):
        # RabbitMQ is only confirmed for Testco
        rep = self.run_plan(self.with_stack("Examplecorp", ["C#", "RabbitMQ"]))
        self.assertFails(rep, "skills-by-role", "RabbitMQ")
        rep = self.run_plan(self.with_stack("Testco", ["C#", "RabbitMQ"]))
        self.assertTrue(rep.passed, rep.lines())

    def test_working_skill_is_allowed_on_a_tech_stack_line(self):
        rep = self.run_plan(self.with_stack("Testco", ["C#", "Terraform"]))
        self.assertTrue(rep.passed, rep.lines())

    def test_working_skill_still_fails_in_a_bullet(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"]["Testco"][0]["text"] = ("Built a RabbitMQ-based messaging layer in C# with Terraform "
                                               "that let the booking and invoicing services scale independently.")
        self.assertFails(self.run_plan(plan), "working-skills", "Terraform")

    def test_base_tech_stack_is_checked_too(self):
        track = copy.deepcopy(self.track)
        track["work"][2]["techStack"] = ["C#", "Kafka"]       # a never_claim item and not in facts
        rep = self.run_plan(track=track)
        self.assertFalse(rep.passed)
        self.assertFails(rep, "never-claim", "Kafka")

    def test_dashes_numbers_and_characters_are_checked(self):
        rep = self.run_plan(self.with_stack("Examplecorp", ["C#", "Redis 55%"]))
        self.assertFails(rep, "numbers", "55%")
        rep = self.run_plan(self.with_stack("Examplecorp", ["C#\u2013Azure"]))
        self.assertFalse(rep.passed)
        rep = self.run_plan(self.with_stack("Examplecorp", ["C#", "Azur\u200be"]))
        self.assertFails(rep, "characters", "tech stack")

    def test_tech_stack_counts_toward_keywords(self):
        plan = copy.deepcopy(self.plan)
        plan["keywords"] = plan["keywords"] + [{"phrase": "jQuery", "home": "skills"}]
        self.assertEqual(self.level(self.run_plan(plan), "keywords"), "WARN")
        plan["tech_stack"] = {"Samplesoft": ["C#", "jQuery"]}
        rep = self.run_plan(plan)
        self.assertEqual(self.level(rep, "keywords"), "PASS", rep.lines())

    def test_plan_cannot_use_tech_stack_to_change_other_fixed_fields(self):
        plan = self.with_stack("Examplecorp", ["C#"])
        r = self.resume(plan)
        self.assertEqual(r["work"][0]["position"], self.track["work"][0]["position"])
        rep = self.run_plan(plan)
        self.assertEqual(self.level(rep, "fixed-fields"), "PASS")


class Placement(ContextCase):
    def facts_github(self, placement):
        facts = copy.deepcopy(self.facts)
        facts.skills["GitHub"] = model.Skill(name="GitHub", depth="strong", roles=["Examplecorp"],
                                             placement=placement)
        return facts

    def plan_with(self, tech=None, skills=None, bullet=None, summary=None):
        plan = copy.deepcopy(self.plan)
        if tech:
            plan["tech_stack"] = {"Examplecorp": tech}
        if skills:
            plan["skills"]["Cloud and tooling"] = skills
        if bullet:
            plan["roles"]["Examplecorp"][3]["text"] = bullet
        if summary:
            plan["summary"] = summary
        return plan

    def test_no_placement_follows_the_existing_rules(self):
        facts = self.facts_github([])
        rep = self.run_plan(self.plan_with(tech=["C#", "GitHub"], skills=["Azure", "GitHub"]), facts=facts)
        self.assertTrue(rep.passed, rep.lines())

    def test_tech_stack_only_passes_on_a_tech_stack_line(self):
        rep = self.run_plan(self.plan_with(tech=["C#", "GitHub"]), facts=self.facts_github(["tech_stack"]))
        self.assertTrue(rep.passed, rep.lines())

    def test_tech_stack_only_fails_in_a_skills_line(self):
        rep = self.run_plan(self.plan_with(skills=["Azure", "GitHub"]), facts=self.facts_github(["tech_stack"]))
        self.assertFails(rep, "placement", "GitHub")

    def test_tech_stack_only_fails_in_a_bullet_summary_and_headline(self):
        facts = self.facts_github(["tech_stack"])
        rep = self.run_plan(self.plan_with(bullet="Designed an Angular and TypeScript component library "
                                                  "on GitHub used by four product teams."), facts=facts)
        self.assertFails(rep, "placement", "GitHub")
        plan = self.plan_with()
        plan["summary"] += " Uses GitHub daily."
        self.assertFails(self.run_plan(plan, facts=facts), "placement", "GitHub")
        plan = self.plan_with()
        plan["headline"] += " | GitHub"
        self.assertFails(self.run_plan(plan, facts=facts), "placement", "GitHub")

    def test_both_placements_allow_both_lines_but_nothing_else(self):
        facts = self.facts_github(["tech_stack", "skills"])
        rep = self.run_plan(self.plan_with(tech=["C#", "GitHub"], skills=["Azure", "GitHub"]), facts=facts)
        self.assertTrue(rep.passed, rep.lines())
        plan = self.plan_with()
        plan["summary"] += " Uses GitHub daily."
        self.assertFails(self.run_plan(plan, facts=facts), "placement", "GitHub")

    def test_skills_only_fails_on_a_tech_stack_line(self):
        rep = self.run_plan(self.plan_with(tech=["C#", "GitHub"]), facts=self.facts_github(["skills"]))
        self.assertFails(rep, "placement", "GitHub")

    def test_loaded_from_facts_toml(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "facts.toml"
            p.write_text('[skills.GitHub]\ndepth = "strong"\nroles = ["Examplecorp"]\n'
                         'placement = ["tech_stack", "skills"]\n', encoding="utf-8")
            self.assertEqual(model.load_facts(p).skills["GitHub"].placement, ["tech_stack", "skills"])
            p.write_text('[skills.GitHub]\ndepth = "strong"\nroles = ["Examplecorp"]\n'
                         'placement = ["bullets"]\n', encoding="utf-8")
            with self.assertRaises(ResumeError) as cm:
                model.load_facts(p)
            self.assertIn("placement", str(cm.exception))


# ---------------------------------------------------------------- 3. per-role depth

class DepthByRole(ContextCase):
    def facts_python(self, **kw):
        facts = copy.deepcopy(self.facts)
        facts.skills["Python"] = model.Skill(name="Python", roles=["Examplecorp", "Testco", "Samplesoft"],
                                             **{"depth": "working", **kw})
        return facts

    def bullet(self, role, i, text):
        plan = copy.deepcopy(self.plan)
        plan["roles"][role][i]["text"] = text
        return plan

    EX = "Cut the pricing API's median response time from 12s to 4s with Python scripts, caching tariff lookups in Redis and moving report generation to background jobs."
    TE = ("Built a RabbitMQ-based messaging layer in C# with Python tooling that let the booking "
          "and invoicing services scale independently.")

    def test_depth_in_uses_the_override(self):
        s = model.Skill(name="X", depth="working", roles=["A", "B"], depth_by_role={"A": "strong"})
        self.assertEqual(s.depth_in("A"), "strong")
        self.assertEqual(s.depth_in("B"), "working")
        self.assertEqual(s.depth_in("elsewhere"), "working")
        self.assertTrue(s.strong_somewhere)
        self.assertFalse(model.Skill(name="Y", depth="working", roles=["A"]).strong_somewhere)
        self.assertTrue(model.Skill(name="Z", depth="strong", roles=["A"],
                                    depth_by_role={"A": "working"}).strong_somewhere)

    def test_strong_in_one_role_allows_that_roles_bullets_only(self):
        facts = self.facts_python(depth_by_role={"Examplecorp": "strong", "Testco": "working"})
        rep = self.run_plan(self.bullet("Examplecorp", 2, self.EX), facts=facts)
        self.assertNotIn("working-skills", [r.name for r in rep.fails], rep.lines())
        rep = self.run_plan(self.bullet("Testco", 0, self.TE), facts=facts)
        self.assertFails(rep, "working-skills", "Python")
        self.assertIn("Testco", self.detail(rep, "working-skills"))

    def test_global_strong_with_a_working_role(self):
        facts = self.facts_python(depth="strong", depth_by_role={"Testco": "working"})
        rep = self.run_plan(self.bullet("Testco", 0, self.TE), facts=facts)
        self.assertFails(rep, "working-skills", "Python")
        rep = self.run_plan(self.bullet("Examplecorp", 2, self.EX), facts=facts)
        self.assertNotIn("working-skills", [r.name for r in rep.fails], rep.lines())

    def test_working_in_a_role_is_fine_in_skills_and_tech_stack(self):
        facts = self.facts_python(depth_by_role={"Examplecorp": "strong", "Testco": "working"})
        plan = copy.deepcopy(self.plan)
        plan["tech_stack"] = {"Testco": ["C#", "Python"]}
        plan["skills"]["Working knowledge"] = ["Terraform", "Python"]
        self.assertTrue(self.run_plan(plan, facts=facts).passed)

    def test_headline_and_summary_need_strong_somewhere(self):
        plan = copy.deepcopy(self.plan)
        plan["summary"] += " Writes Python tooling."
        rep = self.run_plan(plan, facts=self.facts_python())
        self.assertFails(rep, "working-skills", "Python")
        facts = self.facts_python(depth_by_role={"Examplecorp": "strong", "Testco": "working"})
        rep = self.run_plan(plan, facts=facts)
        self.assertNotIn("working-skills", [r.name for r in rep.fails], rep.lines())
        facts = self.facts_python(depth="strong")
        self.assertNotIn("working-skills", [r.name for r in self.run_plan(plan, facts=facts).fails])

    def test_all_working_roles_still_fail_in_the_summary(self):
        facts = self.facts_python(depth_by_role={"Examplecorp": "working", "Testco": "working"})
        plan = copy.deepcopy(self.plan)
        plan["headline"] += " | Python"
        self.assertFails(self.run_plan(plan, facts=facts), "working-skills", "Python")

    def test_loaded_from_facts_toml(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "facts.toml"
            head = '[skills.FastAPI]\ndepth = "working"\nroles = ["Examplecorp", "Testco"]\n'
            p.write_text(head + 'depth_by_role = {"Examplecorp" = "strong", "Testco" = "working"}\n',
                         encoding="utf-8")
            s = model.load_facts(p).skills["FastAPI"]
            self.assertEqual(s.depth_by_role, {"Examplecorp": "strong", "Testco": "working"})
            for bad in ('{"Examplecorp" = "expert"}', '{"Nowhere" = "strong"}', '["Examplecorp"]'):
                p.write_text(head + f"depth_by_role = {bad}\n", encoding="utf-8")
                with self.assertRaises(ResumeError) as cm:
                    model.load_facts(p)
                self.assertIn("depth_by_role", str(cm.exception))


class ExampleFiles(ContextCase):
    def test_example_facts_show_both_features(self):
        self.assertEqual(self.facts.skills["GitHub"].placement, ["tech_stack"])
        self.assertEqual(self.facts.skills["PowerShell"].depth_by_role,
                         {"Examplecorp": "strong", "Testco": "working"})
        plain = [n for n, s in self.facts.skills.items() if n not in ("GitHub", "PowerShell")]
        for name in plain:
            self.assertEqual((self.facts.skills[name].placement, self.facts.skills[name].depth_by_role),
                             ([], {}), name)

    def test_bad_plan_and_fixed_plan_still_behave(self):
        self.assertFalse(self.run_plan(self.bad).passed)
        self.assertTrue(self.run_plan().passed)

    def test_bypass_fixtures_still_fail(self):
        folder = EXAMPLE.parent.parent / "tests" / "fixtures" / "tracer_bypasses"
        files = sorted(folder.glob("*.json"))
        self.assertGreaterEqual(len(files), 7)
        for f in files:
            rep = self.run_plan(json.loads(f.read_text(encoding="utf-8")))
            self.assertFalse(rep.passed, f.name)


class ValidateProfileData(unittest.TestCase):
    def test_example_is_clean_and_problems_are_named(self):
        from jobinthebag.resume.validate import validate_profile_data
        from tests.resume_fixtures import copy_home
        with tempfile.TemporaryDirectory() as d:
            home = copy_home(Path(d))
            lines = validate_profile_data(home)
            self.assertEqual([line for line in lines if line[0] != "ok"], [], lines)
            tp = home / "tracks" / "a.json"
            data = json.loads(tp.read_text(encoding="utf-8"))
            data["work"][0]["techStack"] += ["Haskell", "RabbitMQ"]      # unknown; not confirmed for Examplecorp
            data["work"][1]["techStack"] += ["GitHub"]                    # not confirmed for Testco
            tp.write_text(json.dumps(data), encoding="utf-8")
            text = "\n".join(m for _, m in validate_profile_data(home))
            self.assertIn("Haskell", text)
            self.assertIn("not confirmed for Examplecorp", text)
            self.assertIn("not confirmed for Testco", text)


if __name__ == "__main__":
    unittest.main()
