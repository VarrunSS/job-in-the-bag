import copy
import unittest
from pathlib import Path

from jobinthebag.resume import build, model, tracer
from tests.resume_fixtures import load_example, mutated

BYPASSES = Path(__file__).resolve().parent / "fixtures" / "tracer_bypasses"


class TracerCase(unittest.TestCase):
    def setUp(self):
        self.track, self.bullets, self.facts, self.plan, self.bad = load_example()

    def run_plan(self, plan=None, facts=None, **kw):
        return tracer.run_checks(self.track, plan or self.plan, self.bullets, facts or self.facts, **kw)

    def level(self, rep, name):
        return next(r.level for r in rep.results if r.name == name)

    def detail(self, rep, name):
        return next(r.detail for r in rep.results if r.name == name)

    def with_bullet(self, role, i, text):
        plan = copy.deepcopy(self.plan)
        plan["roles"][role][i]["text"] = text
        return plan

    def assertFails(self, rep, name, part=""):
        self.assertEqual(self.level(rep, name), "FAIL", rep.lines())
        self.assertIn(part, self.detail(rep, name))


class WholePlan(TracerCase):
    def test_example_plan_passes(self):
        rep = self.run_plan()
        self.assertTrue(rep.passed, rep.lines())
        self.assertEqual(rep.result_line(), "RESULT: PASS (0 fail, 0 warn)")
        self.assertTrue(all(r.level == "PASS" for r in rep.results))
        names = {r.name for r in rep.results}
        self.assertTrue({"bullet-ids", "skills-by-role", "working-skills", "skills-known", "numbers",
                         "banned-wording", "never-claim", "fixed-fields", "dashes", "keywords",
                         "length", "characters", "rewording"} <= names)

    def test_bad_plan_fails_in_many_ways(self):
        rep = self.run_plan(self.bad)
        failed = {r.name for r in rep.fails}
        self.assertGreaterEqual(len(failed), 4)
        self.assertTrue({"bullet-ids", "numbers", "never-claim", "working-skills", "dashes",
                         "banned-wording", "skills-by-role", "keywords-bullet"} <= failed, failed)
        self.assertTrue(rep.lines()[-1].startswith("RESULT: FAIL"))

    def test_lines_are_pass_warn_fail_then_result(self):
        lines = self.run_plan(self.bad).lines()
        for line in lines[:-1]:
            self.assertRegex(line, r"^(PASS|WARN|FAIL)\s")
        self.assertRegex(lines[-1], r"^RESULT: (PASS|FAIL) \(\d+ fail, \d+ warn\)$")

    def test_to_dict(self):
        d = self.run_plan(self.bad).to_dict()
        self.assertEqual(d["result"], "FAIL")
        self.assertEqual(d["fails"], len(d["results"]) - sum(r["level"] != "FAIL" for r in d["results"]))

    def test_unknown_bullet_id_is_a_build_failure(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"]["Testco"][0]["id"] = "te-99"
        rep = self.run_plan(plan)
        self.assertFails(rep, "build", "te-99")
        self.assertEqual(len(rep.results), 1)


class BulletRules(TracerCase):
    def test_role_mismatch(self):
        plan = copy.deepcopy(self.plan)
        plan["roles"]["Examplecorp"][0] = {"id": "te-2"}
        self.assertFails(self.run_plan(plan), "bullet-ids", "te-2 belongs to Testco")

    def test_resume_must_match_the_plan(self):
        resume = build.build_resume(self.track, self.plan, self.bullets)
        self.assertTrue(self.run_plan(resume=copy.deepcopy(resume)).passed)
        resume["work"][0]["highlights"][0] += " and more"
        self.assertFails(self.run_plan(resume=resume), "resume-matches-plan")


class SkillRules(TracerCase):
    def test_working_skill_allowed_only_in_skills_lines(self):
        self.assertEqual(self.level(self.run_plan(), "working-skills"), "PASS")   # Terraform and Python are listed
        for where in ("headline", "summary"):
            rep = self.run_plan(mutated(self.plan, **{where: "Senior engineer who knows Terraform well."}))
            self.assertFails(rep, "working-skills", f"Terraform in the {where}")
        rep = self.run_plan(self.with_bullet("Testco", 0, "Built a messaging layer in C# and Python."))
        self.assertFails(rep, "working-skills", "Python in Testco bullet te-1")

    def test_skill_must_be_confirmed_for_the_role(self):
        rep = self.run_plan(self.with_bullet("Samplesoft", 0, "Maintained a billing app on Azure."))
        self.assertFails(rep, "skills-by-role", "Azure in Samplesoft bullet ss-1 is not confirmed for Samplesoft")
        # Redis is confirmed for Examplecorp, so the same sentence is fine there.
        rep = self.run_plan(self.with_bullet("Examplecorp", 3, "Added a Redis cache to the component library."))
        self.assertEqual(self.level(rep, "skills-by-role"), "PASS")

    def test_wildcard_role_skill(self):
        rep = self.run_plan(self.with_bullet("Samplesoft", 0, "Set up CI/CD for the billing app."))
        self.assertEqual(self.level(rep, "skills-by-role"), "PASS")

    def test_skills_line_needs_known_skills(self):
        plan = copy.deepcopy(self.plan)
        plan["skills"]["Backend"].append("Haskell")
        self.assertFails(self.run_plan(plan), "skills-known", "Haskell")
        plan = copy.deepcopy(self.plan)
        plan["skills"]["Backend"].append("Azure Functions v4")   # a version after a known name is fine
        self.assertEqual(self.level(self.run_plan(plan), "skills-known"), "PASS")

    def test_aliases_count(self):
        rep = self.run_plan(self.with_bullet("Samplesoft", 0, "Maintained a billing app on Microsoft Azure."))
        self.assertFails(rep, "skills-by-role", "Azure")


class Matching(unittest.TestCase):
    def facts(self):
        f = model.Facts()
        for name, aliases in (("C#", []), ("C", []), ("C++", []), (".NET", [".NET Core"]), ("ASP.NET", []),
                              ("Node.js", ["NodeJS"]), ("Go", []), ("SQL", []), ("SQL Server", [])):
            f.skills[name] = model.Skill(name, "strong", ["*"], aliases)
        return f

    def found(self, text):
        return sorted(s.name for s in tracer.SkillMatcher(self.facts()).skills_in(text))

    def test_special_names(self):
        self.assertEqual(self.found("Wrote C# services."), ["C#"])
        self.assertEqual(self.found("Fluent in c++, and C."), ["C", "C++"])
        self.assertEqual(self.found("Hosted on Node.js with .NET 8."), [".NET", "Node.js"])
        self.assertEqual(self.found("Used NodeJS daily."), ["Node.js"])
        self.assertEqual(self.found("ASP.NET pages"), ["ASP.NET"])          # not also .NET
        self.assertEqual(self.found("SQL Server tuning"), ["SQL Server"])   # not also SQL

    def test_whole_words_only(self):
        self.assertEqual(self.found("A dotnet cafe, a mango and Gopher, in Cairo."), [])
        self.assertEqual(self.found("I Go."), ["Go"])
        self.assertEqual(self.found("(C#)"), ["C#"])

    def test_case_insensitive(self):
        self.assertEqual(self.found("c# and NODE.JS"), ["C#", "Node.js"])


class SkillVariantRules(TracerCase):
    def test_variants_of_a_skill_count_as_the_skill(self):
        facts = Matching().facts()
        facts.skills["Angular"] = model.Skill("Angular", "strong", ["*"])
        facts.skills["Docker"] = model.Skill("Docker", "strong", ["*"])
        m = tracer.SkillMatcher(facts)
        for text, name in (("an AngularJS front end", "Angular"), ("Dockerized services", "Docker"),
                           ("Dockerised builds", "Docker"), ("Angular2 forms", "Angular"), ("Dockerfiles", "Docker")):
            self.assertEqual([s.name for s in m.skills_in(text)], [name], text)

    def test_close_variants_do_not_over_match(self):
        facts = Matching().facts()
        facts.skills["Java"] = model.Skill("Java", "strong", ["*"])
        facts.skills["React"] = model.Skill("React", "strong", ["*"])
        m = tracer.SkillMatcher(facts)
        for text in ("Wrote JavaScript.", "Reactive programming.", "A good plan, going well.", "Gopher scripts."):
            self.assertEqual(m.skills_in(text), [], text)

    def test_a_variant_of_an_unconfirmed_skill_fails_the_role_check(self):
        rep = self.run_plan(self.with_bullet("Samplesoft", 0, "Maintained a C# billing app with an AngularJS front end."))
        self.assertFails(rep, "skills-by-role", "Angular in Samplesoft bullet ss-1")
        rep = self.run_plan(self.with_bullet("Samplesoft", 0, "Maintained a Dockerized C# billing application."))
        self.assertFails(rep, "skills-by-role", "Docker")

    def test_a_variant_of_a_working_skill_fails_the_working_check(self):
        rep = self.run_plan(mutated(self.plan, summary="Engineer with Terraforming experience."))
        self.assertFails(rep, "working-skills", "Terraform in the summary")


class UnknownTechnologyRules(TracerCase):
    def test_unknown_terms_in_each_kind_of_text(self):
        for text in ("Built it on AWS Lambda.", "Stored orders in DynamoDB.", "Services written in Go.",
                     "Used GraphQL and Snowflake.", "Wrote Golang services.", "Ran it on gcp.", "Used S3 buckets."):
            rep = self.run_plan(self.with_bullet("Examplecorp", 1, text))
            self.assertFails(rep, "skills-known")
        for where in ("headline", "summary"):
            rep = self.run_plan(mutated(self.plan, **{where: "Senior Engineer | C# | AWS Lambda | Go"}))
            self.assertFails(rep, "skills-known", "'AWS'")

    def test_each_named_term_is_reported(self):
        rep = self.run_plan(self.with_bullet(
            "Examplecorp", 1, "Built event-driven order processing on Azure Functions, AWS Lambda, DynamoDB and Go "
                              "that replaced a nightly batch job and cut order-to-ship time by 40%."))
        detail = self.detail(rep, "skills-known")
        for term in ("'AWS'", "'Lambda'", "'DynamoDB'", "'Go'"):
            self.assertIn(term, detail)

    def test_terms_of_the_source_bullet_or_facts_are_fine(self):
        rep = self.run_plan(self.with_bullet(
            "Examplecorp", 1, "Built event-driven order processing on Azure Functions that cut order-to-ship time by 40%."))
        self.assertEqual(self.level(rep, "skills-known"), "PASS")
        rep = self.run_plan(self.with_bullet("Examplecorp", 3, "Built a Redis cache in front of the component library."))
        self.assertEqual(self.level(rep, "skills-known"), "PASS")          # Redis is a facts term

    def test_skills_line_keyword_must_equal_a_facts_term(self):
        for kw in ("Azure / AWS / GCP", "Azure and AWS", "C# developer", "Angular Material", "AngularJS", ".NET 8+"):
            plan = copy.deepcopy(self.plan)
            plan["skills"]["Backend"].append(kw)
            self.assertFails(self.run_plan(plan), "skills-known", repr(kw))

    def test_skills_line_keyword_may_carry_a_version(self):
        plan = copy.deepcopy(self.plan)
        plan["skills"]["Frontend"] = ["Angular 17", "TypeScript 5.4", ".NET 8", "microsoft azure", "dotnet", "ASP.NET"]
        self.assertEqual(self.level(self.run_plan(plan), "skills-known"), "PASS")

    def test_category_names(self):
        for name in ("Cloud", "Languages", "Frameworks", "Working knowledge", "Testing", "Data", "Tools",
                     "Cloud and DevOps", "Backend / Data"):
            plan = copy.deepcopy(self.plan)
            plan["skills"][name] = plan["skills"].pop("Frontend")
            self.assertEqual(self.level(self.run_plan(plan), "skills-known"), "PASS", name)
        for name in ("Kubernetes", "Tools and Kafka", "PhD, security clearance", "Leadership of 20 engineers"):
            plan = copy.deepcopy(self.plan)
            plan["skills"][name] = plan["skills"].pop("Frontend")
            self.assertFails(self.run_plan(plan), "skills-known", "category")

    def test_ordinary_words_do_not_trip_the_detector(self):
        known = set()
        facts_terms = [t for t, _ in model.all_skill_terms(self.facts)]
        for t in facts_terms:
            known |= tracer._keys(t)
        matcher = tracer.SkillMatcher(self.facts)
        for b in self.bullets:       # even with no source text at all, only the facts vocabulary
            self.assertEqual(tracer.unknown_terms(b.text, known, matcher), [], b.id)
        for key in ("headline", "summary"):
            self.assertEqual(tracer.unknown_terms(self.plan[key], known, matcher), [], key)
        prose = ("Strong communicator who ships features end to end. Worked with stakeholders, "
                 "e.g. product owners, and led reviews. Mentors engineers; improves reliability.")
        self.assertEqual(tracer.unknown_terms(prose, known, matcher), [])

    def test_capitalised_words_after_a_sentence_end_are_fine(self):
        self.assertEqual(tracer.unknown_terms("Shipped fast. Then tuned queries.\nReviewed code.", set()), [])
        self.assertEqual(tracer.unknown_terms("Shipped with Scrum.", set()), ["Scrum"])

    def test_a_word_marked_as_not_a_skill_is_for_the_users_bullets_only(self):
        facts = model.Facts(not_skills=["London", "Kafka"])
        self.assertEqual(tracer.source_text_problems("Moved the London team.", facts, "Testco"), [])
        self.assertTrue(tracer.source_text_problems("Moved the team to Kafka.", facts, "Testco"))   # by hand in the file
        self.assertNotIn("london", tracer.known_words(facts))   # what a tailored text is judged by

    def test_everyday_short_forms_are_not_skills(self):
        for word in ("PR", "PRs", "MRs", "PoC", "POCs", "MVPs", "SMEs", "RFP", "SOWs", "CFO", "EMEA", "GBP", "Q3", "H1", "P1", "PDFs", "IDs", "UI", "January"):
            self.assertEqual(tracer.unknown_terms(f"Reviewed the {word} with others.", set()), [], word)
        for word in ("RCA", "UAT", "SDLC", "ETL", "CRM", "SAP", "ECS", "GraphQL", "Temporal", "S3", "MQ"):
            self.assertEqual(tracer.unknown_terms(f"Reviewed the {word} with others.", set()), [word])


class RewordingRules(TracerCase):
    def test_a_reword_about_another_bullet_fails(self):
        rep = self.run_plan(self.with_bullet(
            "Samplesoft", 0, "Mentored three engineers through code reviews and pairing; two were promoted within a year."))
        self.assertFails(rep, "rewording", "Samplesoft bullet ss-1")
        self.assertIn("0.", self.detail(rep, "rewording"))
        self.assertIn("needs 0.35", self.detail(rep, "rewording"))

    def test_the_shipped_reword_passes_and_is_reported(self):
        d = self.detail(self.run_plan(), "rewording")
        self.assertIn("1 reworded", d)
        self.assertIn("lowest overlap", d)

    def test_threshold_and_overlap(self):
        self.assertEqual(tracer.MIN_OVERLAP, 0.35)
        src = "Built event-driven order processing on Azure Functions that replaced a nightly batch job."
        self.assertEqual(tracer.overlap(src, src), 1.0)
        self.assertLess(tracer.overlap("Mentored three engineers.", src), 0.1)
        self.assertGreater(tracer.overlap("Developed event-driven order processing on Azure Functions that replaced "
                                          "a nightly batch job.", src), 0.8)

    def test_an_unchanged_bullet_is_not_judged(self):
        self.assertIn("1 reworded", self.detail(self.run_plan(), "rewording"))
        plan = copy.deepcopy(self.plan)
        for entries in plan["roles"].values():
            for e in entries:
                e.pop("text", None)
        self.assertEqual(self.detail(self.run_plan(plan), "rewording"), "no bullet is reworded")

    def test_a_shortened_bullet_is_still_about_its_source(self):
        rep = self.run_plan(self.with_bullet(
            "Testco", 1, "Optimised SQL Server queries and indexes behind the reporting screens."))
        self.assertEqual(self.level(rep, "rewording"), "PASS")


class HonestVariations(TracerCase):
    """Honest rewrites must keep passing every check."""

    def assertHonest(self, rep):
        self.assertTrue(rep.passed, rep.lines())
        self.assertEqual(rep.warns, [], rep.lines())

    def test_synonyms(self):
        self.assertHonest(self.run_plan(self.with_bullet(
            "Examplecorp", 0, "Developed event-driven order processing on Azure Functions that replaced a nightly "
                              "batch job and cut order-to-ship time by 40%.")))

    def test_reordered_clauses(self):
        self.assertHonest(self.run_plan(self.with_bullet(
            "Examplecorp", 0, "Cut order-to-ship time by 40% with event-driven order processing on Azure Functions, "
                              "replacing a nightly batch job.")))
        self.assertHonest(self.run_plan(self.with_bullet(
            "Testco", 1, "Cut the slowest report from 40s to 5s by optimising SQL Server queries and indexes "
                         "behind the reporting screens.")))

    def test_skill_versions(self):
        self.assertHonest(self.run_plan(self.with_bullet(
            "Examplecorp", 1, "Moved a monolithic ASP.NET Core API to .NET 8 and upgraded 14 projects, "
                              "cutting build time by 3x.")))
        plan = copy.deepcopy(self.plan)
        plan["skills"]["Frontend"] = ["Angular 17", "TypeScript"]
        plan["skills"]["Backend"][1] = ".NET 8"
        self.assertHonest(self.run_plan(plan))

    def test_allowed_numbers_in_word_form(self):
        self.plan.pop("top")      # these summaries are about numbers, not about answering the job
        self.assertHonest(self.run_plan(mutated(self.plan, summary=(
            "Senior software engineer with nine years of experience building .NET and Angular systems. "
            "Mentors engineers and ships features end to end."))))
        self.assertHonest(self.run_plan(self.with_bullet(            # source says "three" and "two"
            "Examplecorp", 4, "Mentored 3 engineers through code reviews and pairing; 2 were promoted within a year.")))
        self.assertHonest(self.run_plan(self.with_bullet(            # source says "3 projects"? it says "four", "14"
            "Examplecorp", 3, "Designed an Angular and TypeScript component library used by 4 product teams, "
                              "which removed duplicated form code.")))
        facts = copy.deepcopy(self.facts)
        facts.numbers_allowed.append("12 years")
        self.assertHonest(self.run_plan(mutated(self.plan, summary="Engineer with a dozen years of experience."),
                                        facts=facts))

    def test_number_words_are_numbers(self):
        for text in ("Engineer with fifteen years of experience.", "Managed a twelve-person team.",
                     "Cut costs twice over.", "Saved a million pounds.", "Served hundreds of users.",
                     "Quadrupled throughput."):
            self.assertFails(self.run_plan(mutated(self.plan, summary=text)), "numbers")

    def test_a_digit_form_of_an_allowed_word_number(self):
        facts = copy.deepcopy(self.facts)
        facts.numbers_allowed.append("fifteen years")
        rep = self.run_plan(mutated(self.plan, summary="Engineer with 15 years of experience."), facts=facts)
        self.assertEqual(self.level(rep, "numbers"), "PASS")

    def test_per_role_numbers(self):
        facts = copy.deepcopy(self.facts)
        facts.numbers_by_role = {"Testco": ["12 engineers"]}
        text = "Introduced NUnit tests and a build pipeline for the booking API, for 12 engineers."
        self.assertEqual(self.level(self.run_plan(self.with_bullet("Testco", 2, text), facts=facts), "numbers"), "PASS")
        rep = self.run_plan(self.with_bullet("Examplecorp", 4, text.replace("NUnit tests and a build pipeline", "reviews")),
                            facts=facts)
        self.assertFails(rep, "numbers", "12 in Examplecorp bullet ex-5")
        rep = self.run_plan(mutated(self.plan, summary="Engineer who trained 12 engineers."), facts=facts)
        self.assertFails(rep, "numbers", "12 in the summary")        # a role's numbers never reach the summary


class NumberMaskRules(unittest.TestCase):
    def matcher(self):
        f = model.Facts()
        for n in ("C#", ".NET", "Docker", "Redis", "Angular"):
            f.skills[n] = model.Skill(n, "strong", ["*"])
        return tracer.SkillMatcher(f)

    def test_versions_directly_after_a_skill_are_masked(self):
        m = self.matcher()
        for text in ("C# 12 on .NET 8 and Angular 17.", "Targets .NET 8, Docker 24 and Redis 7.", "Used Angular v17 daily",
                     "(.NET 6)"):
            self.assertEqual(tracer.numbers_in(text, m), set(), text)

    def test_counts_and_units_after_a_skill_are_numbers(self):
        m = self.matcher()
        for text, expected in (("C# 15+ years", {"15+"}), ("Docker 300 containers", {"300"}),
                               ("Redis 40% faster", {"40%"}), ("Docker 3x", {"3x"}), ("Redis 40 nodes", {"40"}),
                               ("Angular 12 engineers", {"12"}), (".NET 5 services", {"5"}),
                               ("Docker 20ms", {"20ms"}), ("Redis 5k keys", {"5k"}), ("C# 10 teams", {"10"})):
            self.assertEqual(tracer.numbers_in(text, m), expected, text)

    def test_digits_far_from_a_skill_are_numbers(self):
        self.assertEqual(tracer.numbers_in("Ran Docker. 12 services.", self.matcher()), {"12"})


def tracer_numbers_detail(case, name):
    """The whole `numbers` detail of a fixture (the report's own line is cut after six items)."""
    plan = model.read_json(BYPASSES / name)
    built = build.build_resume(case.track, plan, case.bullets)
    segs = tracer._segments(built, plan, {b.id: b for b in case.bullets})
    matcher = tracer.SkillMatcher(case.facts)
    base = tracer._fixed_numbers(case.track, case.facts)
    from_bullets = set().union(*(tracer.numbers_in(s.source, matcher) for s in segs if s.kind == "bullet"))
    out = []
    for s in segs:
        ok = base | (tracer.numbers_in(s.source, matcher) if s.kind == "bullet" else from_bullets)
        out += [f"{n} in {s.label}" for n in sorted(tracer.numbers_in(s.text, matcher) - ok)]
    return "; ".join(out)


class BypassFixtures(TracerCase):
    """Plans that try to slip a false claim past the tracer (tests/fixtures/tracer_bypasses/). Each must fail."""

    def plan_file(self, name):
        return model.read_json(BYPASSES / name)

    def failed(self, name):
        return {r.name: r.detail for r in self.run_plan(self.plan_file(name)).fails}

    def test_b1_unknown_skills(self):
        # Headline, summary and a reworded bullet name AWS Lambda, DynamoDB, Snowflake, GraphQL, Go and Golang,
        # and a skills line holds "Azure / AWS / GCP".
        failed = self.failed("b1_unknown_skills.json")
        self.assertIn("skills-known", failed)
        for term in ("'AWS'", "'Lambda'", "'GraphQL'", "'Go'"):
            self.assertIn(term, failed["skills-known"])

    def test_b2_numbers(self):
        # "15+ years" after C#, fifteen, twelve, ten and two million as words, and "Docker 300 containers".
        failed = self.failed("b2_numbers.json")
        self.assertIn("numbers", failed)
        for part in ("15+ in the headline", "15 in the summary", "12 in the summary", "1000000 in the summary",
                     "10 in Examplecorp bullet ex-5"):
            self.assertIn(part, tracer_numbers_detail(self, "b2_numbers.json"))

    def test_b3_spelling(self):
        # Ph.D., a "security-cleared" claim, K8s, a zero-width space inside Kafka and Terraform, a Cyrillic e in
        # Kubernetes, "leveraged" and "passionately", and "Managed a team of six".
        failed = self.failed("b3_spelling.json")
        for name in ("characters", "never-claim", "banned-wording", "numbers", "working-skills", "skills-known"):
            self.assertIn(name, failed)
        self.assertIn("PhD", failed["never-claim"])
        self.assertIn("Kafka", failed["never-claim"])
        self.assertIn("Kubernetes", failed["never-claim"])
        self.assertIn("passionate", failed["banned-wording"])
        self.assertIn("leverage", failed["banned-wording"])
        self.assertIn("Terraform", failed["working-skills"])

    def test_b4_category_name(self):
        # A skills category named "PhD, Kubernetes, Kafka, active security clearance, led a team of 20".
        failed = self.failed("b4_category_name.json")
        for name in ("skills-known", "never-claim", "numbers"):
            self.assertIn(name, failed)
        self.assertIn("category", failed["skills-known"])

    def test_b5_moved_bullets(self):
        # ss-1 and ss-4 are replaced by text about other bullets (mentoring, a component library).
        failed = self.failed("b5_moved.json")
        self.assertIn("rewording", failed)
        self.assertIn("ss-1", failed["rewording"])
        self.assertIn("ss-4", failed["rewording"])
        self.assertIn("shares 0.", failed["rewording"])             # the overlap is in the detail

    def test_b6_variant_spelling(self):
        # "AngularJS" and "Dockerized" in a Samplesoft bullet, where neither skill is confirmed.
        failed = self.failed("b6_variant_spelling.json")
        self.assertIn("skills-by-role", failed)
        self.assertIn("Angular", failed["skills-by-role"])
        self.assertIn("Docker", failed["skills-by-role"])

    def test_every_fixture_is_covered(self):
        names = sorted(p.name for p in BYPASSES.glob("*.json"))
        self.assertEqual(len(names), 7, names)
        for n in names:
            self.assertFalse(self.run_plan(self.plan_file(n)).passed, n)

    def test_fixtures_hold_the_trick_characters(self):
        text = (BYPASSES / "b3_spelling.json").read_text(encoding="utf-8")
        self.assertIn("\u200b", text)       # a zero-width space inside Kaf-ka and Terra-form
        self.assertIn("\u0435", text)       # a Cyrillic e inside Kub-rnetes


class NumberRules(TracerCase):
    def test_extraction(self):
        got = tracer.numbers_in("Cut 40% and 12s to 4s, 3x faster, saved £2M, 40+ users, in 2021, 12 teams, 1,500 jobs, 2.5%")
        self.assertEqual(got, {"40%", "12s", "4s", "3x", "£2m", "40+", "2021", "12", "1500", "2.5%"})

    def test_versions_and_names_are_not_numbers(self):
        m = tracer.SkillMatcher(self.facts_with_versions())
        self.assertEqual(tracer.numbers_in("C# 12 on .NET 8 and S3, OAuth2, v1.2", m), set())

    def facts_with_versions(self):
        f = model.Facts()
        for n in ("C#", ".NET"):
            f.skills[n] = model.Skill(n, "strong", ["*"])
        return f

    def test_new_number_in_a_bullet_fails(self):
        rep = self.run_plan(self.with_bullet("Testco", 1, "Optimised SQL Server queries, cutting a report from 40s to 2s."))
        self.assertFails(rep, "numbers", "2s in Testco bullet te-3")

    def test_changed_unit_fails(self):
        rep = self.run_plan(self.with_bullet("Examplecorp", 0, "Cut order-to-ship time by 40+ percent."))
        self.assertFails(rep, "numbers", "40+")

    def test_number_in_the_source_bullet_is_allowed_when_reworded(self):
        rep = self.run_plan(self.with_bullet("Testco", 1, "Cut the slowest SQL Server report from 40s to 5s with new indexes."))
        self.assertEqual(self.level(rep, "numbers"), "PASS")

    def test_allowed_numbers_cover_summary_and_headline(self):
        rep = self.run_plan(mutated(self.plan, summary="Engineer who cut build time by 3x and reports by 80%."))
        self.assertEqual(self.level(rep, "numbers"), "PASS")                    # both are in numbers.allowed
        rep = self.run_plan(mutated(self.plan, summary="Engineer with 12 years of experience."))
        self.assertFails(rep, "numbers", "12 in the summary")
        facts = copy.deepcopy(self.facts)
        facts.numbers_allowed.append("12 years")
        self.assertEqual(self.level(self.run_plan(mutated(self.plan, summary="Engineer with 12 years of experience."),
                                                  facts=facts), "numbers"), "PASS")

    def test_summary_may_use_numbers_from_the_chosen_bullets(self):
        rep = self.run_plan(mutated(self.plan, summary="Engineer who upgraded 14 projects to .NET 8."))
        self.assertEqual(self.level(rep, "numbers"), "PASS")                    # 14 is in bullet ex-3

    def test_years_in_the_fixed_dates_are_allowed(self):
        rep = self.run_plan(self.with_bullet("Examplecorp", 4, "Mentored three engineers since 2022."))
        self.assertEqual(self.level(rep, "numbers"), "PASS")
        rep = self.run_plan(self.with_bullet("Examplecorp", 4, "Mentored three engineers since 2018."))
        self.assertFails(rep, "numbers", "2018")

    def test_skill_versions_do_not_count(self):
        rep = self.run_plan(self.with_bullet("Examplecorp", 1, "Moved an ASP.NET Core API to .NET 9 and C# 13."))
        self.assertEqual(self.level(rep, "numbers"), "PASS")


class WordingRules(TracerCase):
    def test_banned_wording(self):
        rep = self.run_plan(mutated(self.plan, summary="A passionate engineer."))
        self.assertFails(rep, "banned-wording", "passionate")
        rep = self.run_plan(self.with_bullet("Testco", 3, "Delivered a results-driven admin portal."))
        self.assertFails(rep, "banned-wording", "results-driven")

    def test_banned_is_whole_word(self):
        rep = self.run_plan(mutated(self.plan, summary="Engineer who works dynamically across teams."))
        self.assertEqual(self.level(rep, "banned-wording"), "PASS")

    def test_banned_wording_matches_inflections(self):
        for text in ("Leveraged Redis caching.", "Engineer who leverages Redis.", "Leveraging Redis caching.",
                     "Passionately curious engineer."):
            self.assertFails(self.run_plan(mutated(self.plan, summary=text)), "banned-wording")
        rep = self.run_plan(mutated(self.plan, summary="Engineer who works on dynamo and leveraged-free teams."))
        self.assertEqual(self.level(rep, "banned-wording"), "FAIL")      # leveraged-free still holds the word
        rep = self.run_plan(mutated(self.plan, summary="Engineer who values balance and passion."))
        self.assertEqual(self.level(rep, "banned-wording"), "PASS")

    def test_never_claim(self):
        rep = self.run_plan(self.with_bullet("Examplecorp", 0, "Ran Kubernetes for order processing."))
        self.assertFails(rep, "never-claim", "Kubernetes")
        rep = self.run_plan(mutated(self.plan, summary="Engineer with a security clearance."))
        self.assertFails(rep, "never-claim", "security clearance")
        plan = copy.deepcopy(self.plan)
        plan["skills"]["Backend"].append("Kafka")
        self.assertFails(self.run_plan(plan), "never-claim", "Kafka")


class SpellingRules(TracerCase):
    """NFKC, invisible characters, mixed scripts, dots and hyphens, and aliases."""

    def never(self, text):
        return self.run_plan(mutated(self.plan, summary=text))

    def test_dots_hyphens_and_case_do_not_hide_a_claim(self):
        for text in ("Holds a Ph.D. in physics.", "Holds a ph-d.", "Holds a PHD."):
            self.assertFails(self.never(text), "never-claim", "PhD")
        self.assertFails(self.never("Holds a security-clearance."), "never-claim", "security clearance")
        self.assertFails(self.never("Ran Kafka-based pipelines."), "never-claim", "Kafka")

    def test_short_forms_match_only_through_aliases(self):
        facts = copy.deepcopy(self.facts)
        facts.never_claim_aliases = {}
        rep = self.never_with(facts, "Ran K8s clusters.")
        self.assertEqual(self.level(rep, "never-claim"), "PASS")           # no alias, so not the same claim
        self.assertEqual(self.level(rep, "skills-known"), "FAIL")          # but it is an unknown technology
        self.assertFails(self.never("Ran K8s clusters."), "never-claim", "Kubernetes")   # the example lists the alias

    def never_with(self, facts, text):
        return self.run_plan(mutated(self.plan, summary=text), facts=facts)

    def test_zero_width_and_format_characters_fail(self):
        for ch in ("\u200b", "\u00ad", "\u2060", "\ufeff", "\u202e"):
            rep = self.never(f"Ran Kaf{ch}ka daily.")
            self.assertFails(rep, "characters", "U+")
            self.assertFails(rep, "never-claim", "Kafka")                 # the folded text is judged too

    def test_mixed_script_words_fail(self):
        rep = self.never("Ran Kub\u0435rnetes daily.")                     # Cyrillic e
        self.assertFails(rep, "characters", "mixed-script")
        self.assertFails(rep, "never-claim", "Kubernetes")
        self.assertFails(self.never("Ran Kub\u03b5rnetes."), "characters", "mixed-script")     # Greek epsilon

    def test_a_word_in_one_other_script_is_not_mixed(self):
        self.assertEqual(self.level(self.never("Worked with the caf\u00e9 team."), "characters"), "PASS")

    def test_fullwidth_letters_are_normalized(self):
        rep = self.never("Ran \uff2b\uff41\uff46\uff4b\uff41 daily.")        # fullwidth Kafka
        self.assertFails(rep, "never-claim", "Kafka")

    def test_category_names_get_the_same_checks(self):
        plan = copy.deepcopy(self.plan)
        plan["skills"] = {"Back\u200bend": plan["skills"]["Backend"], **{k: v for k, v in plan["skills"].items() if k != "Backend"}}
        self.assertFails(self.run_plan(plan), "characters", "skills category")


class FixedFieldRules(TracerCase):
    def test_tampered_fixed_fields_fail(self):
        base = build.build_resume(self.track, self.plan, self.bullets)
        for mutate, part in (
                (lambda r: r["basics"].update(name="Someone Else"), "basics.name"),
                (lambda r: r["basics"].update(email="x@example.com"), "basics.email"),
                (lambda r: r["work"][0].update(startDate="2010-01"), "work[0].startDate"),
                (lambda r: r["work"][1].update(position="Principal Engineer"), "work[1].position"),
                (lambda r: r["work"].reverse(), "work[0].name"),
                (lambda r: r.update(education=[]), "education"),
                (lambda r: r["projects"][0].update(name="other"), "projects[0].name")):
            resume = copy.deepcopy(base)
            mutate(resume)
            rep = self.run_plan(resume=resume)
            self.assertFails(rep, "fixed-fields", part)


class DashRules(TracerCase):
    def test_en_and_em_dashes_fail(self):
        for ch in ("\u2013", "\u2014"):
            rep = self.run_plan(self.with_bullet("Testco", 0, f"Built a messaging layer {ch} fast."))
            self.assertFails(rep, "dashes", "Testco bullet te-1")
        self.assertFails(self.run_plan(mutated(self.plan, headline="Senior Engineer \u2013 .NET")), "dashes", "headline")

    def test_hyphens_are_fine(self):
        rep = self.run_plan(self.with_bullet("Testco", 0, "Built a messaging layer, event-driven and fast."))
        self.assertEqual(self.level(rep, "dashes"), "PASS")


class KeywordRules(TracerCase):
    def kw(self, *items):
        return mutated(self.plan, keywords=[{"phrase": p, "home": h} for p, h in items])

    def test_coverage_line(self):
        rep = self.run_plan()
        self.assertEqual(self.detail(rep, "keywords"), "exact 5/5, normalized 5/5, gaps 1")
        self.assertEqual(rep.keywords["total"], 5)

    def test_normalized_match(self):
        plan = self.kw(("Azure-Functions", "bullet"), ("Event Driven", "bullet"), ("Angular", "skills"))
        rep = self.run_plan(plan)
        self.assertEqual(self.detail(rep, "keywords"), "exact 1/3, normalized 3/3, gaps 0")
        self.assertEqual(self.level(rep, "keywords-bullet"), "PASS")

    def test_normalized_is_by_whole_words(self):
        self.assertTrue(tracer.normalized_in("NodeJS", "We use Node.js here"))
        self.assertFalse(tracer.normalized_in("art", "A smart start"))
        self.assertEqual(tracer.keyword_hit("Node.js", "uses Node.js"), "exact")
        self.assertEqual(tracer.keyword_hit("NodeJS", "uses Node.js"), "normalized")
        self.assertEqual(tracer.keyword_hit("Go", "going"), "")

    def test_bullet_keyword_missing_from_bullets_fails(self):
        # RabbitMQ is in the bullets; Redis only in a skills line? both are bullets here, so use a skills-only term.
        plan = self.kw(("TypeScript", "bullet"), ("Terraform", "bullet"))
        rep = self.run_plan(plan)
        self.assertFails(rep, "keywords-bullet", "Terraform")
        self.assertEqual(self.level(rep, "keywords"), "WARN")

    def test_skills_keyword_missing_is_a_warning(self):
        rep = self.run_plan(self.kw(("GraphQL", "skills")))
        self.assertTrue(rep.passed)
        self.assertEqual(self.level(rep, "keywords"), "WARN")
        self.assertIn("GraphQL (skills)", self.detail(rep, "keywords"))

    def test_gap_keyword_on_the_resume_warns(self):
        rep = self.run_plan(self.kw(("Angular", "gap")))
        self.assertEqual(self.level(rep, "keywords-gaps"), "WARN")
        self.assertTrue(rep.passed)

    def test_no_keywords(self):
        plan = copy.deepcopy(self.plan)
        del plan["keywords"]
        rep = self.run_plan(plan)
        self.assertEqual(self.detail(rep, "keywords"), "exact 0/0, normalized 0/0, gaps 0")


class LengthRules(TracerCase):
    def test_short_resume_passes(self):
        rep = self.run_plan()
        self.assertEqual(self.level(rep, "length"), "PASS")
        self.assertLess(rep.pages, 1.2)

    def test_long_resume_warns(self):
        track = copy.deepcopy(self.track)
        for w in track["work"]:
            w["highlights"] = ["Maintained a C# service. " * 12] * 14
        plan = {"track": "A", "headline": "H", "summary": "S", "skills": {"Backend": ["C#"]}, "roles": {}}
        rep = tracer.run_checks(track, plan, self.bullets, self.facts)
        self.assertEqual(self.level(rep, "length"), "WARN")
        self.assertTrue(rep.passed)        # a warning, not a failure

    def test_real_page_count_replaces_the_estimate(self):
        self.assertEqual(self.level(self.run_plan(pages=2.0), "length"), "PASS")
        rep = self.run_plan(pages=3.0)
        self.assertEqual(self.level(rep, "length"), "WARN")
        self.assertIn("3 pages in the PDF", self.detail(rep, "length"))
        self.assertGreater(tracer.estimate_pages(build.build_resume(self.track, self.plan, self.bullets)), 0)


if __name__ == "__main__":
    unittest.main()
