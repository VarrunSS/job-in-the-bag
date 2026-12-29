"""The look of the built-in layout: the choices in [render], what each one changes, and the title of the PDF."""
import dataclasses
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from jobinthebag import wordfile
from jobinthebag.config import parse_profile
from jobinthebag.errors import ProfileError
from jobinthebag.resume import docx_convert, look, render, tracer, word
from tests.resume_fixtures import long_resume


def part(path, name):
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8")


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)


class ChoicesTest(Folder):
    def test_only_known_choices(self):
        base = {"search": {}, "tracks": []}
        for key, bad in (("color", "pink"), ("font", "comic"), ("spacing", "huge")):
            with self.subTest(key=key), self.assertRaisesRegex(ProfileError, f"render.{key} must be one of"):
                parse_profile({**base, "render": {key: bad}})

    def test_each_choice_is_in_the_word_file_and_the_page(self):
        mine = look.Look("green", "arial", "roomy")
        styles = part(word.write(long_resume(2), self.dir / "r.docx", "A4", mine), "word/styles.xml")
        page = render.render_html(long_resume(2), "A4", mine)
        for made, wanted in ((styles, '"0F6E56"'), (styles, '"Arial"'), (page, "--accent: #0F6E56"), (page, "--font: Arial")):
            self.assertIn(wanted, made)
        self.assertNotIn("1155CC", styles + page)

    def test_spacing_changes_the_room_and_the_estimate(self):
        looks = [look.Look(spacing=s) for s in look.SPACINGS]
        for of in (lambda x: x.space("section_before"), lambda x: x.line, lambda x: tracer.estimate_pages(long_resume(6), "A4", x)):
            values = [of(x) for x in looks]
            self.assertEqual(values, sorted(set(values)))

    def test_headings_are_as_the_resume_names_them(self):
        texts = word.read(word.write(long_resume(2), self.dir / "r.docx"))
        self.assertIn("Core Skills", texts)
        self.assertIn("Senior Software Engineer | Examplecorp\tMar 2022 to Present | London", texts)


class DatesTest(unittest.TestCase):
    def test_beside_the_title_only_when_all_rows_fit(self):
        short, long = ("Engineer | Testco", "Jun 2019 to Feb 2022 | London"), ("Principal Engineer " * 5, "Jun 2019 to Feb 2022 | London")
        self.assertTrue(look.DEFAULT.beside([short, short]))
        self.assertFalse(look.DEFAULT.beside([short, long]))
        self.assertFalse(look.DEFAULT.beside([("Engineer | Testco", "")]))

    def test_a_long_title_puts_the_dates_on_their_own_line(self):
        resume = long_resume(2)
        resume["work"][0]["position"] = "Principal Engineer and Technical Lead for the Payments and Pricing Platform"
        page = render.render_html(resume)
        self.assertNotIn('class="when">Mar', page)
        self.assertIn('<p class="meta">Mar 2022 to Present | London</p>', page)
        texts = [html for html in re.findall(r'<p class="meta">(.*?)</p>', page)]
        with tempfile.TemporaryDirectory() as d:
            made = word.read(word.write(resume, Path(d) / "r.docx"))
        self.assertTrue(set(texts) <= set(made))


class RightToWorkTest(unittest.TestCase):
    def test_it_is_named_and_the_part_that_matters_is_bold(self):
        self.assertEqual(look.right_to_work("Example Visa (no sponsorship needed)"),
                         [("Work authorization: ", False), ("Example Visa (", False), ("no sponsorship needed", True), (")", False)])
        self.assertEqual(look.right_to_work("Settled status"), [("Work authorization: ", False), ("Settled status", True)])

    def test_a_line_that_names_itself_is_left_alone(self):
        for text in ("Authorised to work in the UK.", "Right to work: citizen", "Work authorization: citizen"):
            self.assertEqual(look.right_to_work(text), [(text, False)])


class SettledTest(unittest.TestCase):
    def test_tighter_only_when_that_saves_a_page(self):
        def pages(resume, spacing):
            return tracer.estimate_pages(resume, "A4", look.Look(spacing=spacing))
        roomy, seen = look.Look(spacing="roomy"), set()
        for n in range(1, 20):
            resume = long_resume(n)
            got = tracer.settled(resume, "A4", roomy).spacing
            seen.add(got)
            if got == "roomy":
                self.assertTrue(pages(resume, "roomy") <= 1.93 or pages(resume, "compact") > 1.93, n)
            else:
                self.assertLessEqual(pages(resume, got), 1.93)
        self.assertEqual(seen, set(look.SPACINGS))

    def test_never_looser_than_chosen(self):
        self.assertEqual(tracer.settled(long_resume(1), "A4", look.Look(spacing="compact")).spacing, "compact")


class RemadeTest(Folder):
    def ensure(self, mine, fresh=False):
        return wordfile.ensure(self.dir / "out", self.dir / "work", "Sam_Resume", long_resume(2), None, "A4", fresh, "", mine)

    def test_a_new_look_makes_an_untouched_file_again(self):
        (self.dir / "work").mkdir()
        (self.dir / "work" / "plan.json").write_text("{}", encoding="utf-8")
        path = self.ensure(look.DEFAULT).path
        self.ensure(dataclasses.replace(look.DEFAULT, color="navy"))
        self.assertIn("1F3A5F", part(path, "word/styles.xml"))

    def test_a_file_changed_in_word_is_kept(self):
        (self.dir / "work").mkdir()
        (self.dir / "work" / "plan.json").write_text("{}", encoding="utf-8")
        path = self.ensure(look.DEFAULT).path
        with zipfile.ZipFile(path, "a") as z:
            z.writestr("mine.txt", "x")
        mine = path.read_bytes()
        self.ensure(dataclasses.replace(look.DEFAULT, color="navy"))
        self.assertEqual(path.read_bytes(), mine)


class TitleTest(Folder):
    def titled(self, core):
        old, new = self.dir / "a.docx", self.dir / "b.docx"
        with zipfile.ZipFile(old, "w") as z:
            z.writestr("word/document.xml", "<body/>")
            if core:
                z.writestr("docProps/core.xml", core)
        docx_convert._titled(old, new, "Sam & Co_Resume")
        return new

    def test_the_copy_is_titled_without_pdf(self):
        head = '<cp:coreProperties xmlns:cp="c" xmlns:dc="d">'
        for inside in ("", "<dc:title/>", "<dc:title>Old name</dc:title>", '<dc:title xml:lang="en">Old\nname</dc:title><dc:creator>Sam</dc:creator>'):
            with self.subTest(inside=inside):
                core = part(self.titled(f"{head}{inside}</cp:coreProperties>"), "docProps/core.xml")
                self.assertEqual(re.findall(r"<dc:title[^>]*>([^<]*)", core), ["Sam &amp; Co_Resume"])
                self.assertEqual("<dc:creator>Sam" in core, "creator" in inside)

    def test_a_file_without_properties_or_that_is_no_zip_still_converts(self):
        self.assertEqual(part(self.titled(""), "word/document.xml"), "<body/>")
        (self.dir / "c.docx").write_bytes(b"not a zip")
        docx_convert._titled(self.dir / "c.docx", self.dir / "d.docx", "x")
        self.assertEqual((self.dir / "d.docx").read_bytes(), b"not a zip")

    def test_the_page_has_the_file_name_as_its_title(self):
        res = render.render_files(long_resume(1), self.dir, "Sam_Resume.pdf", renderer="html")
        self.assertIn("<title>Sam_Resume</title>", res.html_path.read_text(encoding="utf-8"))

    def test_our_word_file_has_properties_to_title(self):
        with zipfile.ZipFile(io.BytesIO(word.write(long_resume(1), self.dir / "r.docx").read_bytes())) as z:
            self.assertIn("docProps/core.xml", z.namelist())
