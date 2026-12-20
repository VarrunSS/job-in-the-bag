"""The headline and summary checks: year counts, the plan's `top` field and headline tags."""
import copy
import tempfile
import unittest
from pathlib import Path

from jobinthebag.errors import ResumeError
from jobinthebag.resume import build, model, tracer
from tests.resume_fixtures import load_example


class TopCase(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, _ = load_example()

    def check(self, name, require_top=True, **changes):
        plan = copy.deepcopy(self.plan)
        plan.update(changes)
        rep = tracer.run_checks(self.track, plan, self.bullets, self.facts, require_top=require_top)
        return next((r for r in rep.results if r.name == name), None)

    def assertFail(self, res, part):
        self.assertIsNotNone(res)
        self.assertEqual(res.level, "FAIL", res.line())
        self.assertIn(part, res.detail)

    def assertPass(self, res):
        self.assertIsNotNone(res)
        self.assertEqual(res.level, "PASS", res.line())


class Years(TopCase):
    def setUp(self):
        super().setUp()
        for s in self.facts.skills.values():
            s.years = None
        for name, n in (("C#", 9), (".NET", 9), ("Angular", 6), ("TypeScript", 6)):
            self.facts.skills[name].years = n
        self.facts.numbers_allowed += ["6+ years", "9+ years", "8+ years"]

    def years(self, text):
        return self.check("years", summary=text)

    def test_supported_counts_pass(self):
        for text in ("Engineer with 9 years in C#/.NET, 6+ in Angular and TypeScript.",
                     "Engineer with 9+ years in C# and .NET, with recent Docker work on Azure.",
                     "Engineer with 9+ years in platform work, most recently on Azure.",
                     "Senior .NET engineer with 9+ years of experience. Built Docker tooling.",
                     "Engineer with 9+ years in C# and 6+ in Angular, plus Docker and Azure work.",
                     "Engineer who cut a report from 40s to 5s on Azure."):
            with self.subTest(text):
                self.assertPass(self.years(text))

    def test_a_count_may_not_stretch_over_a_list(self):
        res = self.years("Engineer with 9+ years in C#/.NET, Angular and TypeScript on Azure.")
        self.assertFail(res, "Angular (facts: 6)")
        self.assertIn("TypeScript (facts: 6)", res.detail)
        self.assertIn("Azure (no years in facts.toml)", res.detail)
        self.assertNotIn("C#", res.detail.split("covers")[1])

    def test_second_count_without_the_word_years(self):
        self.assertFail(self.years("Engineer with 9+ years in C#, 9+ in Angular."), "Angular (facts: 6)")

    def test_count_after_the_skill(self):
        self.assertFail(self.years("Angular engineer with 9+ years of experience."), "Angular (facts: 6)")
        self.assertFail(self.years("Builds in C# and Angular (9+ years)."), "Angular (facts: 6)")

    def test_number_words_and_decades(self):
        self.assertFail(self.years("Engineer with nine years of Angular."), "Angular (facts: 6)")
        self.assertFail(self.years("Engineer with over a decade of C# work."), "C# (facts: 9)")
        self.assertFail(self.years("Engineer with a dozen years of C# work."), "C# (facts: 9)")

    def test_headline_and_skills_lines_are_checked(self):
        self.assertFail(self.check("years", headline="Engineer | Angular (9+ years)"), "the headline")
        skills = copy.deepcopy(self.plan["skills"])
        self.facts.skills["Angular"].aliases.append("Angular (9+ years)")
        skills["Frontend"] = ["Angular (9+ years)"]
        self.assertFail(self.check("years", skills=skills), "Angular (facts: 6)")

    def test_no_years_in_facts_is_a_warning(self):
        for s in self.facts.skills.values():
            s.years = None
        res = self.years("Engineer with 9+ years in C#.")
        self.assertEqual(res.level, "WARN")
        self.assertIn("years = 9", res.detail)


class Top(TopCase):
    def top(self, *entries, **kw):
        return self.check("top", top=list(entries), **kw)

    OK = {"need": "Event-driven services", "bullet": "ex-2", "shown": "event-driven processing on Azure Functions"}
    MENTOR = {"need": "Mentor engineers", "bullet": "ex-5", "shown": "Mentors engineers"}
    GAP = {"need": "Kafka", "gap": True}

    def test_example_plan_passes(self):
        self.assertPass(self.check("top"))
        self.assertPass(self.check("headline-tags"))

    def test_required_only_for_new_plans(self):
        plan = {k: v for k, v in self.plan.items() if k != "top"}
        new = tracer.run_checks(self.track, plan, self.bullets, self.facts, require_top=True)
        old = tracer.run_checks(self.track, plan, self.bullets, self.facts)
        self.assertIn("top", [r.name for r in new.fails])
        self.assertTrue(old.passed, old.lines())
        self.assertFalse({"top", "headline-tags"} & {r.name for r in old.results})

    def test_bullet_must_be_picked(self):
        self.assertFail(self.top({**self.OK, "bullet": "te-2"}, self.GAP), "te-2 is not a bullet this plan picks")

    def test_shown_must_be_in_the_headline_or_summary(self):
        self.assertFail(self.top({**self.OK, "shown": "message queues"}, self.GAP), "'message queues'")

    def test_shown_with_no_word_of_the_bullet_is_a_warning(self):
        res = self.top({**self.OK, "shown": "ASP.NET Core API design"}, self.GAP)      # it may still mean the same
        self.assertEqual(res.level, "WARN", res.line())
        self.assertIn("shares no word with bullet ex-2", res.detail)

    def test_first_answer_comes_early(self):
        self.assertFail(self.top(self.MENTOR, self.OK), "first two sentences")
        self.assertPass(self.top(self.OK, self.MENTOR))
        self.assertPass(self.top(self.GAP, self.OK, self.MENTOR))

    def test_at_least_one_need_is_answered(self):
        self.assertFail(self.top(self.GAP, {"need": "Go", "gap": True}), "answers none")

    def test_three_sentences_at_most(self):
        res = self.check("top", summary=self.plan["summary"] + " Based in London.")
        self.assertFail(res, "4 sentences")

    def test_dotted_names_do_not_end_a_sentence(self):
        self.assertEqual(len(tracer.sentences("Builds ASP.NET Core and Node.js APIs. Uses .NET 8. Ships.")), 3)

    def test_shape_problems(self):
        for bad, part in (("x", "top must be a list"), ([self.OK], "2 to 4"), ([self.OK] * 5, "2 to 4"),
                          ([self.OK, {"need": "x"}], "top[1]"), ([self.OK, {"bullet": "ex-2", "shown": "x"}], "need"),
                          ([self.OK, {"need": "x", "gap": False}], "top[1]")):
            with self.subTest(part):
                self.assertTrue(any(part in p for p in build.plan_problems({**self.plan, "top": bad})))


class HeadlineTags(TopCase):
    def test_tag_needs_a_role_behind_it(self):
        self.facts.skills["MCP"] = model.Skill("MCP", "strong")
        self.assertFail(self.check("headline-tags", headline="Senior Engineer | C# | MCP"), "MCP")

    def test_three_tags_at_most(self):
        res = self.check("headline-tags", headline="Senior Engineer | C# | Angular | Redis | SQL Server")
        self.assertFail(res, "4 tags")

    def test_title_is_not_a_tag(self):
        self.assertPass(self.check("headline-tags", headline="Senior .NET Engineer | Angular"))


class FactsYears(unittest.TestCase):
    def load(self, value):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "facts.toml"
            p.write_text(f'[skills."C#"]\ndepth = "strong"\nroles = ["*"]\nyears = {value}\n', encoding="utf-8")
            return model.load_facts(p)

    def test_years_is_read(self):
        self.assertEqual(self.load("9").skills["C#"].years, 9)

    def test_bad_years(self):
        for v in ('"9"', "0", "true", "-1", "9.5"):
            with self.subTest(v), self.assertRaisesRegex(ResumeError, "years"):
                self.load(v)


if __name__ == "__main__":
    unittest.main()
