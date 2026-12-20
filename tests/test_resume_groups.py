"""Grouped items in skills lines and tech stack lines: "Azure (Functions, SQL)" and "a / b".

One resolver (tracer.resolve_item) reads every item. The group is printed as written; every item inside it is
checked as a flat item would be."""
import copy
import tempfile
import unittest
from pathlib import Path

from jobinthebag.resume import build, model, render, tracer
from jobinthebag.resume import docx_template as dt
from jobinthebag.resume.validate import validate_profile_data
from tests.resume_fixtures import EXAMPLE_DOCX, base_plan, copy_home, edit_docx, load_example

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tracer_bypasses"


def facts_for_groups() -> model.Facts:
    f = model.Facts()

    def add(name, aliases=(), roles=("*",), **kw):
        f.skills[name] = model.Skill(name, "strong", list(roles), list(aliases), **kw)
    add("Azure", ["Microsoft Azure"])
    for child in ("Functions", "SQL", "App Services", "Storage", "Key Vault"):
        add(f"Azure {child}")
    add("AWS")
    for child in ("DynamoDB", "S3", "IAM"):
        add(child)
    add("concurrency")
    add("threads")
    add("async/await")
    add(".NET", [".NET Core"])
    add("C#", ["C# and .NET (8+ years)"])
    add("Node.js", ["Node.js (Express)"])
    add("Redis", roles=("Examplecorp",))
    add("GitHub", placement=["tech_stack"])
    add("SQL")                        # a skill that is also the as-is reading of "SQL" under Azure
    return f


class Resolver(unittest.TestCase):
    def setUp(self):
        self.facts = facts_for_groups()
        self.lookup = tracer.skill_lookup(self.facts)

    def resolve(self, item):
        terms, problems = tracer.resolve_item(item, self.lookup)
        return sorted(t.text for t in terms), problems

    def test_a_whole_item_alias_wins_over_group_parsing(self):
        for item in ("C# and .NET (8+ years)", "Node.js (Express)"):
            self.assertEqual(self.resolve(item), ([item], []))

    def test_without_that_alias_the_same_text_is_a_group_and_fails_on_its_children(self):
        del self.facts.skills["Node.js"].aliases[:]
        terms, problems = tracer.resolve_item("Node.js (Express)", tracer.skill_lookup(self.facts))
        self.assertTrue(problems and "'Express'" in problems[0], problems)

    def test_a_flat_item_and_a_version_still_work(self):
        self.assertEqual(self.resolve("Azure"), (["Azure"], []))
        self.assertEqual(self.resolve(".NET 8"), ([".NET 8"], []))
        self.assertEqual(self.resolve("microsoft azure"), (["microsoft azure"], []))

    def test_children_resolve_as_parent_child(self):
        got, problems = self.resolve("Azure (Functions, Storage, App Services, Key Vault)")
        self.assertEqual(problems, [])
        self.assertEqual(got, sorted(["Azure", "Azure App Services", "Azure Functions", "Azure Storage",
                                      "Azure Key Vault"]))

    def test_children_resolve_as_written(self):
        got, problems = self.resolve("AWS (DynamoDB, S3, IAM)")
        self.assertEqual((got, problems), (sorted(["AWS", "DynamoDB", "S3", "IAM"]), []))

    def test_a_child_that_reads_both_ways_is_checked_both_ways(self):
        # "SQL" is a skill, and "Azure SQL" is a skill: both are claimed, so both are checked.
        self.assertEqual(self.resolve("Azure (SQL)")[0], sorted(["Azure", "Azure SQL", "SQL"]))

    def test_children_with_slashes_inside_a_name_are_not_split(self):
        got, problems = self.resolve("concurrency (threads, async/await)")
        self.assertEqual((got, problems), (sorted(["concurrency", "threads", "async/await"]), []))

    def test_alternatives(self):
        self.assertEqual(self.resolve(".NET 8 / .NET Core"), ([".NET 8", ".NET Core"], []))
        self.assertEqual(self.resolve("async/await"), (["async/await"], []))       # one item, not two

    def test_alternatives_inside_a_group_and_groups_inside_alternatives(self):
        got, problems = self.resolve("Azure (Functions / App Services)")
        self.assertEqual((got, problems), (sorted(["Azure", "Azure Functions", "Azure App Services"]), []))
        got, problems = self.resolve("Azure (Functions) / AWS (S3)")
        self.assertEqual((got, problems), (sorted(["Azure", "Azure Functions", "AWS", "S3"]), []))

    def test_an_unknown_child_names_the_item_and_the_group(self):
        got, problems = self.resolve("Azure (Functions, Haskell)")
        self.assertEqual(len(problems), 1)
        self.assertIn("'Haskell'", problems[0])
        self.assertIn("Azure (Functions, Haskell)", problems[0])
        self.assertIn("'Azure Haskell'", problems[0])

    def test_an_unknown_parent_fails(self):
        _, problems = self.resolve("Haskell (Functions)")
        self.assertEqual(len(problems), 1)
        self.assertIn("parent 'Haskell'", problems[0])

    def test_nesting_unbalanced_brackets_and_empty_children_fail(self):
        for item, part in (("Azure (Functions (v4))", "nested"), ("Azure (Functions", "unbalanced"),
                           ("Azure Functions)", "unbalanced"), ("Azure (Functions, )", "empty item"),
                           ("Azure ()", "empty item"), ("Azure (, Functions)", "empty item"),
                           ("Azure (Functions) , AWS", "text after"), ("Azure (Functions) (SQL)", "text after"),
                           ("(Functions)", "no parent"), (".NET 8 / / .NET Core", "empty alternative"),
                           ("Azure (Functions / / SQL)", "empty alternative")):
            terms, problems = tracer.resolve_item(item, self.lookup)
            self.assertTrue(any(part in p for p in problems), (item, problems))

    def test_an_unknown_alternative_fails(self):
        _, problems = self.resolve(".NET 8 / Haskell")
        self.assertTrue(problems and "'Haskell'" in problems[0], problems)

    def test_a_flat_unknown_item_keeps_its_message(self):
        self.assertEqual(self.resolve("Haskell"), ([], [tracer.NOT_A_TERM]))

    def test_look_alike_letters_in_a_child_are_read_as_latin(self):
        got, problems = self.resolve("Azure (Functіons)")        # Cyrillic i
        self.assertEqual(problems, [])
        self.assertIn("Azure Functions", got)


class InTheTracer(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, self.bad = load_example()
        self.facts.skills["Azure SQL"] = model.Skill("Azure SQL", "strong", ["Examplecorp"])

    def plan_with(self, skills=None, stack=None, keywords=None):
        plan = copy.deepcopy(self.plan)
        for cat, kws in (skills or {}).items():
            plan["skills"][cat] = kws
        if stack is not None:
            plan["tech_stack"] = stack
        if keywords is not None:
            plan["keywords"] = keywords
        return plan

    def run_plan(self, plan, facts=None):
        return tracer.run_checks(self.track, plan, self.bullets, facts or self.facts)

    def fail(self, rep, name):
        found = [r for r in rep.results if r.name == name]
        self.assertEqual(found[0].level, "FAIL", rep.lines())
        return found[0].detail

    def test_groups_and_alternatives_pass_when_every_item_is_a_facts_term(self):
        plan = self.plan_with({"Backend": ["C#", ".NET 8 / .NET Core", "ASP.NET Core"],
                               "Cloud and tooling": ["Azure (Functions, SQL)", "Docker", "CI/CD"]},
                              {"Examplecorp": ["C#", "Azure (Functions, SQL)", "Redis"]})
        rep = self.run_plan(plan)
        self.assertTrue(rep.passed, rep.lines())

    def test_an_unknown_child_fails_skills_known(self):
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (Functions, Haskell)"]}))
        detail = self.fail(rep, "skills-known")
        self.assertIn("'Haskell'", detail)
        self.assertIn("Azure (Functions, Haskell)", detail)

    def test_an_unknown_parent_nesting_and_brackets_fail(self):
        for item in ("Haskell (Functions)", "Azure (Functions (v4))", "Azure (Functions", "Azure (Functions, )"):
            rep = self.run_plan(self.plan_with({"Cloud and tooling": [item]}))
            self.fail(rep, "skills-known")

    def test_a_group_child_not_allowed_in_the_role_fails(self):
        # Azure SQL is confirmed for Examplecorp only; Testco's tech stack may not carry it, in a group or alone.
        for item in ("Azure (SQL)", "Azure SQL"):
            plan = self.plan_with(stack={"Testco": ["C#", item]})
            self.assertIn("not confirmed for Testco", self.fail(self.run_plan(plan), "skills-by-role"))

    def test_a_never_claim_child_fails(self):
        self.facts.skills["Kafka"] = model.Skill("Kafka", "strong", ["Examplecorp"])     # a hostile facts mix-up
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (Functions, Kafka)"]}))
        self.assertIn("Kafka", self.fail(rep, "never-claim"))

    def test_a_placement_rule_applies_to_a_child(self):
        # GitHub is limited to tech stack lines.
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Docker (GitHub)"]}))
        self.assertIn("GitHub", self.fail(rep, "placement"))
        rep = self.run_plan(self.plan_with(stack={"Examplecorp": ["C#", "Docker (GitHub)"]}))
        self.assertEqual([r for r in rep.results if r.name == "placement"][0].level, "PASS", rep.lines())

    def test_a_number_inside_a_group_that_is_not_allowed_fails(self):
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (Functions, 99 regions)"]}))
        self.assertIn("99", self.fail(rep, "numbers"))
        self.fail(rep, "skills-known")

    def test_a_working_skill_child_is_allowed_on_a_skills_line_and_not_in_a_bullet(self):
        self.facts.skills["Azure SQL"].depth = "working"
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (SQL)"]}))
        self.assertEqual([r for r in rep.results if r.name == "working-skills"][0].level, "PASS", rep.lines())

    def test_a_dash_inside_a_group_fails(self):
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (Functions – SQL)"]}))
        self.fail(rep, "dashes")

    def test_a_hidden_character_inside_a_group_fails(self):
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (Func\u200btions)"]}))
        self.fail(rep, "characters")

    def test_keyword_coverage_counts_the_children(self):
        keywords = [{"phrase": "Azure SQL", "home": "skills"}]
        flat = self.plan_with({"Cloud and tooling": ["Azure", "Docker"]}, keywords=keywords)
        rep = self.run_plan(flat)
        self.assertEqual(rep.keywords["exact"], 0)
        grouped = self.plan_with({"Cloud and tooling": ["Azure (SQL)", "Docker"]}, keywords=keywords)
        rep = self.run_plan(grouped)
        self.assertEqual((rep.keywords["exact"], rep.keywords["missing"]), (1, []))

    def test_a_gap_keyword_hidden_in_a_group_is_still_a_gap_hit(self):
        keywords = [{"phrase": "Azure SQL", "home": "gap"}]
        rep = self.run_plan(self.plan_with({"Cloud and tooling": ["Azure (SQL)"]}, keywords=keywords))
        self.assertIn("keywords-gaps", [r.name for r in rep.warns])

    def test_the_example_plan_and_the_bad_plan_behave(self):
        self.assertTrue(self.run_plan(self.plan).passed)
        self.assertFalse(self.run_plan(self.bad).passed)


class Bypass(unittest.TestCase):
    def test_b7_hides_forbidden_skills_in_groups_and_alternatives(self):
        track, bullets, facts, plan, _ = load_example()
        hostile = model.read_json(FIXTURES / "b7_groups.json")
        rep = tracer.run_checks(track, hostile, bullets, facts)
        self.assertFalse(rep.passed)
        failed = {r.name: r.detail for r in rep.fails}
        self.assertIn("skills-known", failed)
        for term in ("'Kubernetes'", "'Kafka'", "'Haskell'", "'Go'"):
            self.assertIn(term, failed["skills-known"])
        self.assertIn("never-claim", failed)


class Rendering(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, _ = load_example()
        self.plan = base_plan(self.track, self.bullets)
        self.plan["skills"]["Cloud and tooling"] = ["Azure (Functions)", "Docker", "CI/CD"]
        self.plan["skills"]["Backend"][1] = ".NET 8 / .NET Core"
        self.plan["tech_stack"]["Examplecorp"][3] = "Azure (Functions)"
        self.resume = build.build_resume(self.track, self.plan, self.bullets)

    def test_the_plan_passes_the_tracer(self):
        rep = tracer.run_checks(self.track, self.plan, self.bullets, self.facts)
        self.assertTrue(rep.passed, rep.lines())

    def test_html_text_and_typst_print_the_items_verbatim(self):
        for out in (render.render_html(self.resume), render.render_text(self.resume), render.render_typst(self.resume)):
            self.assertIn("Azure (Functions)", out)
            self.assertIn(".NET 8 / .NET Core", out)

    def test_the_docx_fill_prints_the_items_verbatim_and_reads_back_clean(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "tracks" / "a.docx"
            a = dt.import_template(EXAMPLE_DOCX, dest, self.track, self.bullets, "a")
            self.assertEqual(a.errors, [])
            tpl = dt.load_template(dest)
            out = Path(d) / "out.docx"
            dt.fill(tpl.path, tpl.map, self.resume, out)
            pkg = dt.Package(out)
            texts = [t for k in pkg.kids for t in dt.child_texts(k)]
            self.assertTrue(any("Azure (Functions), Docker, CI/CD" in t for t in texts), texts)
            self.assertTrue(any(".NET 8 / .NET Core" in t for t in texts), texts)
            self.assertTrue(any(t.startswith("Tech stack:") and "Azure (Functions)" in t for t in texts), texts)
            self.assertEqual(dt.verify_filled(out, tpl, self.resume), [])
            self.assertEqual(tracer.docx_text_result(out, tpl, self.resume).level, "PASS")


class ImportMatching(unittest.TestCase):
    def test_a_track_that_uses_the_same_grouping_as_the_docx_has_no_mismatch(self):
        track, bullets, _, _, _ = load_example()
        a = dt.analyze(EXAMPLE_DOCX, track, bullets, "a")
        self.assertEqual(a.errors, [])
        self.assertEqual([i for i in a.infos if i.startswith(("skills line", "role"))], [], a.infos)

    def test_a_closing_line_break_on_the_last_skills_line_is_not_a_mismatch(self):
        track, bullets, _, _, _ = load_example()
        with tempfile.TemporaryDirectory() as d:
            src = edit_docx(EXAMPLE_DOCX, Path(d) / "br.docx",
                            [("CI/CD.</w:t></w:r>", 'CI/CD.</w:t><w:br w:type="textWrapping"/></w:r>')])
            a = dt.analyze(src, track, bullets, "a")
        self.assertEqual([i for i in a.infos if i.startswith("skills line")], [], a.infos)

    def test_a_flat_track_against_a_grouped_docx_is_information(self):
        track, bullets, _, _, _ = load_example()
        track = copy.deepcopy(track)
        for s in track["skills"]:
            s["keywords"] = [k.replace(" / ", ", ").replace("Azure (Functions)", "Azure Functions") for k in s["keywords"]]
        a = dt.analyze(EXAMPLE_DOCX, track, bullets, "a")
        self.assertTrue(any(i.startswith("skills line") for i in a.infos), a.infos)


class ValidateProfileData(unittest.TestCase):
    def home(self, d):
        return copy_home(Path(d))

    def test_the_example_is_clean_and_a_bad_group_in_a_track_is_a_warning(self):
        with tempfile.TemporaryDirectory() as d:
            home = self.home(d)
            self.assertEqual([m for lvl, m in validate_profile_data(home) if lvl != "ok"], [])
            path = home / "tracks" / "a.json"
            data = model.read_json(path)
            data["work"][0]["techStack"][5] = "Redis (Haskell)"
            data["skills"][0]["keywords"].append("Azure (Functions, Go)")
            build.write_json(path, data)
            msgs = [m for lvl, m in validate_profile_data(home) if lvl == "warn"]
            self.assertTrue(any("tech stack item 'Redis (Haskell)'" in m and "'Haskell'" in m for m in msgs), msgs)
            self.assertTrue(any("skills line 'Backend'" in m and "'Go'" in m for m in msgs), msgs)

    def test_a_group_child_not_confirmed_for_the_role_is_a_warning(self):
        with tempfile.TemporaryDirectory() as d:
            home = self.home(d)
            path = home / "tracks" / "a.json"
            data = model.read_json(path)
            data["work"][1]["techStack"].append("Azure (Functions)")        # Testco has no Azure
            build.write_json(path, data)
            msgs = [m for lvl, m in validate_profile_data(home) if lvl == "warn"]
            self.assertTrue(any("Testco tech stack names Azure" in m for m in msgs), msgs)


if __name__ == "__main__":
    unittest.main()
