"""The look of a Word file: read from any resume, and used by every way a resume is made."""
import dataclasses
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from jobinthebag import wordfile
from jobinthebag.config import parse_profile
from jobinthebag.errors import JobInTheBagError, ProfileError
from jobinthebag.resume import look, lookfile, render, tracer, word
from tests.resume_fixtures import long_resume

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"')


def fmt(size=None, bold=False, color="", font="", caps=False):
    return ((f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}"/>' if font else "") + ("<w:b/>" if bold else "") + ("<w:caps/>" if caps else "")
            + (f'<w:color w:val="{color}"/>' if color else "") + (f'<w:sz w:val="{round(size * 2)}"/>' if size else ""))


def run(text, **kw):
    inner = "".join("<w:tab/>" if t == "\t" else f'<w:t xml:space="preserve">{t}</w:t>' for t in re.split("(\t)", text) if t)
    return f"<w:r><w:rPr>{fmt(**kw)}</w:rPr>{inner}</w:r>"


def par(*runs, ppr=""):
    return f"<w:p><w:pPr>{ppr}</w:pPr>{''.join(runs)}</w:p>"


def docx(body, styles="", margins=(1134, 850), cols=1, **parts):
    """A Word file as bytes. `margins` are the side and the top, in twentieths of a point."""
    side, top = margins
    sect = f'<w:sectPr><w:pgMar w:left="{side}" w:right="{side}" w:top="{top}" w:bottom="{top}"/><w:cols w:num="{cols}"/></w:sectPr>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {NS}><w:body>{body}{sect}</w:body></w:document>")
        z.writestr("word/styles.xml", f"<w:styles {NS}>{styles}</w:styles>")
        for name, text in parts.items():
            z.writestr(f"word/{name}.xml", text)
    return out.getvalue()


BULLET = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
NUMBERING = (f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="\uf0a7"/>'
             '<w:rPr><w:rFonts w:ascii="Wingdings"/></w:rPr></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
LINE = '<w:pBdr><w:bottom w:val="single" w:sz="6" w:color="1F5A41"/></w:pBdr>'


def classic(size=10.5, name_color="1F5A41", section_color="1F5A41", text_color="", font="Georgia"):
    """A resume of a made-up person with every line formatted by hand, as Google Docs writes them."""
    def head(text):
        return par(run(text, size=13, bold=True, color=section_color, font=font, caps=True), ppr=LINE + '<w:spacing w:before="200" w:after="80"/>')

    def plain(text, ppr=""):
        return par(run(text, size=size, font=font, color=text_color), ppr=ppr)
    job = par(run("Head Baker", size=11, bold=True, font=font), run("\tMarch 2020 - Present", size=9, color="666666", font=font),
              ppr='<w:tabs><w:tab w:val="right" w:pos="9000"/></w:tabs><w:spacing w:before="120"/>')
    item = BULLET + '<w:spacing w:after="40" w:line="264" w:lineRule="auto"/>'
    return "".join([
        par(run("Robin Sample", size=24, color=name_color, font=font), ppr='<w:jc w:val="center"/>'),
        par(run("Baker and teacher", size=12, font=font), ppr='<w:jc w:val="center"/>'),
        plain("robin@example.com | 01632 960000"),
        head("Profile"), plain("Bakes bread for a small town and teaches others how to do it well, every week."),
        head("Employment History"), job,
        plain("Baked four hundred loaves a day for shops all over the county.", item), plain("Taught a class of twelve every weekend for three years.", item),
        job.replace("March 2020 - Present", "2015 - 2019"), plain("Ran the night shift, with a team of five people.", item),
        head("Education"), plain("College of Baking"),
    ])


def read(body, **kw):
    return lookfile.read(docx(body, numbering=NUMBERING, **kw), "Classic.docx")


class ReadTest(unittest.TestCase):
    def test_a_file_formatted_line_by_line(self):
        found = read(classic())
        own = found.own
        want = {"file": "Classic.docx", "font": "Georgia", "size": 10.5, "name_size": 24, "label_size": 12, "section_size": 13, "dates_size": 9,
                "name_color": "1F5A41", "section_color": "1F5A41", "dates_color": "666666", "name_align": "center", "section_align": "left",
                "name_bold": False, "section_bold": True, "section_caps": True, "entry_bold": True, "rule": "below", "dates": "right", "bullet": "\u25aa",
                "side_mm": 20, "top_mm": 15, "line": 1.1, "bullet_after": 2, "section_after": 4}
        self.assertEqual({k: getattr(own, k) for k in want}, want)
        self.assertEqual(found.says, [])

    def test_a_file_with_word_styles_and_theme_fonts(self):
        theme = (f'<a:theme {NS}><a:themeElements><a:fontScheme name="x"><a:majorFont><a:latin typeface="Verdana"/></a:majorFont>'
                 '<a:minorFont><a:latin typeface="Tahoma"/></a:minorFont></a:fontScheme></a:themeElements></a:theme>')
        styles = ('<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/><w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults>'
                  '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Base"><w:name w:val="Base"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:asciiTheme="majorHAnsi"/><w:color w:val="7A2E3A"/></w:rPr></w:style>'
                  '<w:style w:type="paragraph" w:styleId="H"><w:name w:val="heading 1"/><w:basedOn w:val="Base"/><w:pPr><w:spacing w:before="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>')
        body = "".join(["<w:p><w:r><w:rPr><w:sz w:val='40'/></w:rPr><w:t>Robin Sample</w:t></w:r></w:p>",
                        par("<w:r><w:t>Experience</w:t></w:r>", ppr='<w:pStyle w:val="H"/>'), par("<w:r><w:t>Baker at a very small bakery in a quiet town by the sea, for years</w:t></w:r>"),
                        par("<w:r><w:t>Education</w:t></w:r>", ppr='<w:pStyle w:val="H"/>')])
        with zipfile.ZipFile(io.BytesIO(docx(body, styles)), "r") as z:
            parts = {n: z.read(n) for n in z.namelist()}
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for n, data in {**parts, "word/theme/theme1.xml": theme.encode()}.items():
                z.writestr(n, data)
        own = lookfile.read(out.getvalue(), "x.docx").own
        self.assertEqual((own.font, own.heading_font, own.size, own.section_size, own.section_color, own.section_bold, own.rule), ("Tahoma", "Verdana", 10, 14, "7A2E3A", True, "none"))

    def test_dates_on_a_line_of_their_own(self):
        body = classic().replace("Head Baker</w:t></w:r>", "Head Baker</w:t></w:r></w:p><w:p>").replace("<w:tab/>", "")
        self.assertEqual(read(body).own.dates, "below")

    def test_pale_text_gets_darker_and_keeps_its_hue(self):
        found = read(classic(name_color="FFFFFF", section_color="8FD3B0"))
        self.assertEqual(found.own.name_color, look.TEXT)
        r, g, b = (int(found.own.section_color[i:i + 2], 16) for i in (0, 2, 4))
        self.assertGreaterEqual(lookfile.contrast(found.own.section_color), 4.5)
        self.assertTrue(g > r and g > b)
        self.assertRegex(" ".join(found.says), "too pale")

    def test_sizes_and_margins_are_brought_into_range(self):
        found = read(classic(size=6), margins=(100, 4000))
        self.assertEqual((found.own.size, found.own.side_mm, found.own.top_mm), (9, 10, 30))
        self.assertRegex(" ".join(found.says), "readable")

    def test_headings_that_are_not_found_keep_the_built_in_look(self):
        body = "".join(par(run(t, size=11, font="Georgia")) for t in ("Robin Sample", "Bakes bread for a small town and teaches others how to do it well."))
        found = read(body)
        self.assertEqual((found.own.font, found.own.section_size, found.own.section_color), ("Georgia", 13, "1155CC"))
        self.assertRegex(" ".join(found.says), "No section headings were found")

    def test_columns_tables_and_pictures_are_named(self):
        self.assertRegex(" ".join(read(classic(), cols=2).says), "one column")
        cells = "".join(f"<w:tc>{par(run(t, size=10, font='Georgia'))}</w:tc>" for t in ("Phone and address", "Everything else about the work"))
        says = " ".join(read(f"<w:tbl><w:tr>{cells}</w:tr></w:tbl>" + classic() + "<w:p><w:r><w:drawing><a:blip/></w:drawing></w:r></w:p>").says)
        self.assertRegex(says, "one column")
        self.assertRegex(says, "[Pp]icture")

    def test_the_name_in_the_page_header(self):
        name, rest = classic().split("</w:p>", 1)
        self.assertEqual(read(rest, header1=f"<w:hdr {NS}>{name}</w:p></w:hdr>").own.name_size, 24)

    def test_text_in_a_box_is_read_once(self):
        box = f"<w:txbxContent>{classic()}</w:txbxContent>"
        body = f"<w:p><w:r><mc:AlternateContent><mc:Choice>{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r></w:p>"
        self.assertEqual(read(body).own.name_size, 24)
        self.assertEqual(sum(x.text == "Robin Sample" for x in lookfile.lines_of(docx(body))), 1)

    def test_a_job_title_is_not_a_heading(self):
        body = classic().replace("Head Baker", "Project Manager")
        self.assertEqual(read(body).own.section_size, 13)

    def test_files_it_refuses(self):
        for data, why in ((b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"x" * 50, "old .doc file, or it has a password"), (b"%PDF-1.7", "not a Word file"),
                          (b"PK\x03\x04junk", "not a Word file"), (docx("<w:p/>"), "no text"), (docx("<w:p>"), "not a Word file"), (b"x" * 10_000_001, "larger than 10 MB")):
            with self.subTest(why=why), self.assertRaisesRegex(JobInTheBagError, re.escape(why)):
                lookfile.read(data, "x.docx")

    def test_a_hostile_font_or_colour_is_not_taken(self):
        own = read(classic(font="x&quot;;}&lt;/style&gt;", section_color="red;}")).own
        self.assertEqual((own.font, own.section_color), ("Calibri", look.TEXT))

    def test_every_look_it_finds_is_a_valid_one(self):
        for body in (classic(), classic(size=30, font="Papyrus"), par(run("x"))):
            self.assertEqual(look.own_problems(dataclasses.asdict(read(body).own)), [])

    def test_its_own_resumes_come_back_as_they_went_in(self):
        mine = read(classic()).own
        with tempfile.TemporaryDirectory() as d:
            path = word.write(long_resume(3), Path(d) / "r.docx", "A4", look.Look(own=mine))
            again = lookfile.read(path.read_bytes(), "Classic.docx").own
        same = [f.name for f in dataclasses.fields(mine) if f.name not in ("section_before", "entry_before", "text_color", "entry_color")]
        self.assertEqual({k: getattr(again, k) for k in same}, {k: getattr(mine, k) for k in same})


OWN = look.Own(file="Classic.docx", font="Georgia", heading_font="Verdana", size=10, name_size=26, section_color="7A2E3A", name_color="0F6E56", link_color="7A2E3A", name_align="center",
               section_caps=True, rule="above", dates="below", bullet="-", side_mm=22, top_mm=18)


class TemplateTest(unittest.TestCase):
    def test_a_template_with_places_to_type_in(self):
        """The templates of Word ask for the dates in brackets."""
        rows = [par(run("[Your Name]", size=22)), par(run("Skills &amp; Abilities", bold=True, size=13)), par(run("[Type list of skills]")),
                par(run("Experience", bold=True, size=13)), par(run("[Job title]", bold=True)), par(run("[Dates From - To]", color="666666", size=9)),
                par(run("[Type the responsibilities]"))]
        found = lookfile.read(docx("".join(rows)), "t.dotx")
        self.assertEqual((found.own.dates, found.own.dates_color, found.own.entry_bold, found.own.section_size), ("below", "666666", True, 13))
        self.assertEqual(found.says, [])


class UseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.look = look.Look(own=OWN)

    def parts(self, mine):
        with zipfile.ZipFile(word.write(long_resume(2), self.dir / "r.docx", "A4", mine)) as z:
            return {n: z.read(n).decode("utf-8") for n in z.namelist()}

    def test_the_word_file_has_it(self):
        parts = self.parts(self.look)
        styles = parts["word/styles.xml"]
        for wanted in ('w:ascii="Georgia"', 'w:ascii="Verdana"', "7A2E3A", "0F6E56", '<w:jc w:val="center"/>', "<w:caps/>", "<w:top ", '<w:sz w:val="52"/>'):
            self.assertIn(wanted, styles)
        self.assertNotIn("1155CC", styles)
        self.assertIn('<w:lvlText w:val="-"/>', parts["word/numbering.xml"])
        self.assertIn(f'w:left="{round(22 * word.MM)}"', parts["word/document.xml"])
        self.assertEqual(word.problems(self.dir / "r.docx", long_resume(2), "A4", self.look), [])
        self.assertIn("Mar 2022 to Present | London", word.read(self.dir / "r.docx"))

    def test_the_web_page_and_typst_have_it(self):
        page = render.render_html(long_resume(2), "A4", self.look)
        for wanted in ('--font: "Georgia"', '--heading-font: "Verdana"', "--accent: #7A2E3A", "--name-align: center", "--section-caps: uppercase", "margin: 18mm 22mm", '<p class="meta">Mar 2022'):
            self.assertIn(wanted, page)
        typst = render.render_typst(long_resume(2), "A4", self.look)
        for wanted in ('"Georgia"', '"Verdana"', "7A2E3A", "0F6E56", "x: 22mm, y: 18mm", "26pt"):
            self.assertIn(wanted, typst)

    def test_without_one_nothing_changes(self):
        """The hash of an untouched file must stay the same, or every ready resume would be made again."""
        self.assertEqual(str(look.DEFAULT), "Look(color='blue', font='calibri', spacing='normal')")
        self.assertNotEqual(wordfile._source({}, None, "A4", self.look), wordfile._source({}, None, "A4", look.DEFAULT))

    def test_the_estimate_knows_the_font_the_sizes_and_the_margins(self):
        def pages(**kw):
            return tracer.estimate_pages(long_resume(8), "A4", look.Look(own=dataclasses.replace(look.DEFAULT.sheet, file="x", **kw)))
        usual = tracer.estimate_pages(long_resume(8), "A4", look.DEFAULT)
        self.assertAlmostEqual(pages(), usual, delta=usual * 0.03)
        for more in ({"font": "Verdana"}, {"size": 12}, {"side_mm": 30}, {"top_mm": 30}, {"line": 1.4}):
            self.assertGreater(pages(**more), usual * 1.04, more)

    def test_tighter_when_that_saves_a_page(self):
        seen = {tracer.settled(long_resume(n), "A4", look.Look(own=OWN)).spacing for n in range(1, 16)}
        self.assertEqual(seen, {"normal", "compact"})
        loose, tight = look.Look(own=OWN), look.Look(spacing="compact", own=OWN)
        self.assertLess(tight.space("section_before"), loose.space("section_before"))
        self.assertEqual(tight.sheet.size, loose.sheet.size)


class ProfileTest(unittest.TestCase):
    BASE = {"search": {}, "tracks": [{"name": "A", "resume": "tracks/a.txt"}]}

    def test_the_profile_says_which_look(self):
        values = dataclasses.asdict(OWN)
        mine = parse_profile({**self.BASE, "render": {"look": "file"}, "look": values})
        self.assertEqual(look.chosen(mine.render).own, OWN)
        self.assertEqual(mine.warnings, [])
        self.assertIsNone(look.chosen(parse_profile({**self.BASE, "look": values}).render).own)
        self.assertIsNone(look.chosen(parse_profile({**self.BASE, "render": {"look": "file"}}).render).own)

    def test_bad_values_are_refused(self):
        for bad in ({"font": 'x"; }'}, {"section_color": "red"}, {"size": 40}, {"size": "10"}, {"size": True}, {"rule": "left"}, {"bullet": "<"}, {"name_bold": 1},
                    {"file": "a\nb"}, {"line": float("nan")}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ProfileError, f"look.{next(iter(bad))} "):
                parse_profile({**self.BASE, "look": bad})
        with self.assertRaisesRegex(ProfileError, "render.look must be one of"):
            parse_profile({**self.BASE, "render": {"look": "mine"}})


if __name__ == "__main__":
    unittest.main()
