"""The tracer's two DOCX checks: template-text (fixed template lines) and docx-text (the filled file, read back)."""
import copy
import tempfile
import unittest
from pathlib import Path

from jobinthebag.resume import build, tracer
from jobinthebag.resume import docx_template as dt
from tests.resume_fixtures import EXAMPLE_DOCX, base_plan, edit_docx, load_example


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.track, self.bullets, self.facts, self.plan, _ = load_example()

    def tearDown(self):
        self.tmp.cleanup()

    def template(self, src=EXAMPLE_DOCX):
        dest = self.dir / "tracks" / "a.docx"
        a = dt.import_template(src, dest, self.track, self.bullets, "a")
        self.assertEqual(a.errors, [], a.errors)
        return dt.load_template(dest)

    def check(self, tpl):
        return tracer.run_checks(self.track, self.plan, self.bullets, self.facts, template_lines=tpl.fixed_lines())

    def result(self, rep, name):
        found = [r for r in rep.results if r.name == name]
        self.assertEqual(len(found), 1, f"{name} in {[r.name for r in rep.results]}")
        return found[0]


class TemplateTextTests(Base):
    def test_no_template_means_no_check(self):
        rep = tracer.run_checks(self.track, self.plan, self.bullets, self.facts)
        self.assertNotIn("template-text", [r.name for r in rep.results])

    def test_the_example_template_passes(self):
        r = self.result(self.check(self.template()), "template-text")
        self.assertEqual(r.level, "PASS", r.detail)

    def edited(self, old, new):
        return self.template(edit_docx(EXAMPLE_DOCX, self.dir / "e.docx", [(old, new)]))

    def test_a_never_claim_term_in_a_fixed_line_fails(self):
        r = self.result(self.check(self.edited("no sponsorship needed", "no sponsorship needed, Kubernetes expert")),
                        "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("never-claim", r.detail)
        self.assertIn("Kubernetes", r.detail)

    def test_a_banned_word_in_a_fixed_line_fails(self):
        r = self.result(self.check(self.edited("Client: a national retailer.", "Passionate client: a national retailer.")),
                        "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("banned-wording", r.detail)

    def test_a_number_the_track_does_not_have_fails(self):
        r = self.result(self.check(self.edited("Mar 2022 - Present | London", "Mar 2022 - Present | London | 50 engineers")),
                        "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("50", r.detail)

    def test_numbers_the_track_has_pass(self):
        r = self.result(self.check(self.edited("Team of six engineers", "Team of six engineers in 2022")), "template-text")
        self.assertEqual(r.level, "PASS", r.detail)

    def test_an_invisible_character_fails(self):
        r = self.result(self.check(self.edited("Sam Example</w:t>", "Sam\u200bExample</w:t>")), "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("characters", r.detail)

    def test_an_em_dash_in_a_fixed_line_fails(self):
        r = self.result(self.check(self.edited("Software Engineer | Testco", "Software Engineer \u2014 Testco")), "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("dashes", r.detail)

    def test_placeholder_text_in_a_fixed_line_fails(self):
        r = self.result(self.check(self.edited("Education &amp; Training", "Education {{degrees}}")), "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("placeholder", r.detail)

    def test_header_and_footer_text_is_checked_too(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "f.docx", [("Sam Example, resume", "Sam Example, Kubernetes resume")],
                        part="word/footer1.xml")
        r = self.result(self.check(self.template(src)), "template-text")
        self.assertEqual(r.level, "FAIL")
        self.assertIn("footer1.xml", r.detail)

    def test_the_tailored_text_is_not_judged_as_fixed_text(self):
        # The template's own bullets are replaced, so a bad word in one of them is the plan's business (and the
        # tracer checks the plan), not template-text's.
        src = edit_docx(EXAMPLE_DOCX, self.dir / "t.docx", [("Mentored three engineers", "Passionately mentored three engineers")])
        tpl = self.template(src)
        r = self.result(self.check(tpl), "template-text")
        self.assertEqual(r.level, "PASS", r.detail)


class DocxTextTests(Base):
    def filled(self):
        tpl = self.template()
        resume = build.build_resume(self.track, base_plan(self.track, self.bullets), self.bullets)
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        return tpl, resume, out

    def test_a_clean_fill_passes(self):
        tpl, resume, out = self.filled()
        r = tracer.docx_text_result(out, tpl, resume)
        self.assertEqual((r.name, r.level), ("docx-text", "PASS"), r.detail)

    def test_a_sentence_added_to_the_file_fails(self):
        tpl, resume, out = self.filled()
        edited = edit_docx(out, self.dir / "x.docx", [("Mentored three engineers through code reviews and pairing; two were promoted within a year.",
                                                        "Mentored three engineers through code reviews and pairing; two were promoted within a year. Holds a PhD.")])
        r = tracer.docx_text_result(edited, tpl, resume)
        self.assertEqual((r.name, r.level), ("docx-text", "FAIL"))
        self.assertIn("PhD", r.detail)

    def test_a_changed_footer_fails(self):
        tpl, resume, out = self.filled()
        edited = edit_docx(out, self.dir / "x.docx", [("resume</w:t>", "resume, security cleared</w:t>")], part="word/footer1.xml")
        self.assertEqual(tracer.docx_text_result(edited, tpl, resume).level, "FAIL")

    def test_the_text_must_come_from_the_resume_given(self):
        tpl, resume, out = self.filled()
        other = copy.deepcopy(resume)
        other["basics"]["summary"] = "A different summary."
        self.assertEqual(tracer.docx_text_result(out, tpl, other).level, "FAIL")

    def test_a_file_that_is_not_a_docx_fails_cleanly(self):
        tpl, resume, _ = self.filled()
        bad = self.dir / "bad.docx"
        bad.write_bytes(b"nope")
        self.assertEqual(tracer.docx_text_result(bad, tpl, resume).level, "FAIL")


if __name__ == "__main__":
    unittest.main()
