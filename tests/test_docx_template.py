"""DOCX templates: import (classification, map, warnings, errors), fill (round trip, edits, escaping) and read-back."""
import copy
import json
import re
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from jobinthebag.resume import build
from jobinthebag.resume import docx_template as dt
from tests.resume_fixtures import EXAMPLE_DOCX, base_plan, edit_docx, load_example

W = dt.W


def doc_texts(path) -> list[str]:
    pkg = dt.Package(path)
    return [t for k in pkg.kids for t in dt.child_texts(k)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.track, self.bullets, self.facts, self.plan, _ = load_example()

    def tearDown(self):
        self.tmp.cleanup()

    def importer(self, src=EXAMPLE_DOCX, track=None, name="a"):
        dest = self.dir / "tracks" / f"{name}.docx"
        analysis = dt.import_template(src, dest, track or self.track, self.bullets, name)
        return analysis, dest

    def template(self):
        analysis, dest = self.importer()
        self.assertEqual(analysis.errors, [])
        return dt.load_template(dest)

    def resume(self, plan=None):
        return build.build_resume(self.track, plan or base_plan(self.track, self.bullets), self.bullets)


class ImportTests(Base):
    def test_classification_of_the_example(self):
        a = dt.analyze(EXAMPLE_DOCX, self.track, self.bullets, "a")
        self.assertEqual(a.errors, [])
        counts: dict[str, int] = {}
        for _, classes, _ in a.rows:
            for c in classes:
                counts[c] = counts.get(c, 0) + 1
        self.assertEqual({k: counts[k] for k in ("name", "headline", "contact", "right_to_work", "summary", "skills_line",
                                                 "role_heading", "role_dates", "bullet", "techstack", "project",
                                                 "education", "heading")},
                         {"name": 1, "headline": 1, "contact": 1, "right_to_work": 1, "summary": 1, "skills_line": 3,
                          "role_heading": 3, "role_dates": 3, "bullet": 14, "techstack": 3, "project": 1,
                          "education": 1, "heading": 4})
        self.assertEqual(a.warnings, [])

    def test_the_headline_is_found_inside_the_contact_paragraph(self):
        a = dt.analyze(EXAMPLE_DOCX, self.track, self.bullets, "a")
        h = a.tmap["headline"]
        self.assertEqual((h["kind"], h["paragraph"], h["trailing"]), ("inline", 1, " "))
        classes = {i: c for i, c, _ in a.rows}
        self.assertEqual(classes[1], ["headline", "contact"])

    def test_map_regions(self):
        a = dt.analyze(EXAMPLE_DOCX, self.track, self.bullets, "a")
        m = a.tmap
        self.assertEqual((m["skills"]["start"], m["skills"]["end"], m["skills"]["proto"]), (6, 9, 6))
        self.assertTrue(m["skills"]["format"]["labelled"])
        self.assertEqual(m["skills"]["format"]["body_suffix"], ".")
        self.assertEqual([r["name"] for r in m["roles"]], ["Examplecorp", "Testco", "Samplesoft"])
        r = m["roles"][0]
        self.assertEqual((r["start"], r["end"], r["bullet_proto"], r["techstack"]), (13, 19, 13, 18))
        self.assertEqual(m["techstack"]["format"]["prefix"], "Tech stack: ")
        self.assertEqual(m["techstack"]["format"]["body_suffix"], ".")

    def test_import_writes_the_copy_and_the_map_and_never_touches_the_source(self):
        src = self.dir / "mine.docx"
        shutil.copyfile(EXAMPLE_DOCX, src)
        before = dt.sha256_file(src)
        analysis, dest = self.importer(src)
        self.assertEqual(dt.sha256_file(src), before)
        self.assertTrue(dest.is_file() and dt.map_path(dest).is_file())
        self.assertEqual(dt.map_path(dest).name, "a.docx.map.json")
        tmap = json.loads(dt.map_path(dest).read_text(encoding="utf-8"))
        self.assertEqual(tmap["sha256"], dt.sha256_file(dest))
        self.assertEqual(tmap["track"], "a")
        self.assertNotIn("Sam Example", dt.map_path(dest).read_text(encoding="utf-8"))   # no resume text in the map

    def test_a_changed_template_forces_a_reimport(self):
        analysis, dest = self.importer()
        self.assertIsNotNone(dt.load_template(dest))
        edit_docx(dest, dest.with_name("x.docx"), [("Sam Example", "Sam Exemplar")])
        shutil.copyfile(dest.with_name("x.docx"), dest)
        with self.assertRaises(dt.TemplateError) as cm:
            dt.load_template(dest)
        self.assertIn("import", str(cm.exception))

    def test_no_map_means_no_template(self):
        self.assertIsNone(dt.load_template(self.dir / "none.docx"))

    def test_a_bullet_not_in_the_bank_is_a_warning_with_both_texts(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "b.docx", [("Mentored three engineers", "Mentored four engineers")])
        a = dt.analyze(src, self.track, self.bullets, "a")
        self.assertEqual(a.errors, [])
        w = [x for x in a.warnings if "not in bullets.toml" in x]
        self.assertEqual(len(w), 1)
        self.assertIn("Mentored four engineers", w[0])
        self.assertIn("closest bank bullet", w[0])
        self.assertIn("Mentored three engineers", w[0])

    def test_a_fixed_line_that_differs_from_the_track_is_a_warning_with_both_texts(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "r.docx", [("no sponsorship needed", "needs sponsorship")])
        a = dt.analyze(src, self.track, self.bullets, "a")
        self.assertEqual(a.errors, [])
        w = [x for x in a.warnings if x.startswith("right to work")]
        self.assertEqual(len(w), 1)
        self.assertIn("needs sponsorship", w[0])
        self.assertIn("no sponsorship needed", w[0])

    def test_a_role_in_the_docx_with_no_track_role_is_an_error_and_no_map_is_written(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "e.docx",
                        [("Software Engineer | Testco", "Software Engineer | Otherco")])
        analysis, dest = self.importer(src)
        self.assertTrue(any("Testco" in e for e in analysis.errors))
        self.assertFalse(dest.exists() or dt.map_path(dest).exists())

    def test_an_extra_role_in_the_docx_is_an_error(self):
        track = copy.deepcopy(self.track)
        track["work"] = [w for w in track["work"] if w["name"] != "Testco"]
        a = dt.analyze(EXAMPLE_DOCX, track, self.bullets, "a")
        self.assertTrue(any("not a role in the track" in e for e in a.errors), a.errors)

    def test_roles_in_another_order_are_an_error(self):
        track = copy.deepcopy(self.track)
        track["work"].reverse()
        a = dt.analyze(EXAMPLE_DOCX, track, self.bullets, "a")
        self.assertTrue(a.errors)
        self.assertIsNone(a.tmap)

    def test_a_non_docx_file_is_refused(self):
        bad = self.dir / "x.docx"
        bad.write_bytes(b"not a zip")
        with self.assertRaises(dt.TemplateError):
            dt.analyze(bad, self.track, self.bullets, "a")
        with self.assertRaises(dt.TemplateError):
            dt.import_template(self.dir / "cv.pdf", self.dir / "y.docx", self.track, self.bullets, "a")

    def test_whitespace_differences_do_not_matter_but_the_template_text_is_kept(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "w.docx", [("Software Engineer | Testco", "Software Engineer  |  Testco")])
        a = dt.analyze(src, self.track, self.bullets, "a")
        self.assertEqual(a.errors, [])
        self.assertIn("Software Engineer  |  Testco", doc_texts(src))

    def test_placeholder_text_in_a_fixed_line_is_a_warning(self):
        src = edit_docx(EXAMPLE_DOCX, self.dir / "p.docx", [("Education &amp; Training", "Education [[your degrees here]]")])
        a = dt.analyze(src, self.track, self.bullets, "a")
        self.assertTrue(any("placeholder" in w for w in a.warnings))

    def test_a_tailored_line_that_differs_from_the_track_is_information_not_a_warning(self):
        track = copy.deepcopy(self.track)
        track["basics"]["summary"] = "A different base summary about platform work and mentoring teams of engineers."
        a = dt.analyze(EXAMPLE_DOCX, track, self.bullets, "a")
        self.assertEqual(a.errors, [])
        self.assertTrue(any(i.startswith("summary:") for i in a.infos))


class FillTests(Base):
    def test_round_trip_with_the_base_plan_reproduces_the_template_text_exactly(self):
        tpl = self.template()
        out = tpl.path.with_name("out.docx")
        dt.fill(tpl.path, tpl.map, self.resume(), out)
        self.assertEqual(doc_texts(out), doc_texts(tpl.path))
        self.assertEqual(doc_texts(out), tpl.expected(self.resume()))
        self.assertEqual(dt.verify_filled(out, tpl, self.resume()), [])

    def test_a_closing_line_break_stays_on_the_last_line_of_its_region_only(self):
        # Google Docs ends a section's last paragraph with a line break, which leaves the gap after it.
        br = '<w:br w:type="textWrapping"/>'
        src = edit_docx(EXAMPLE_DOCX, self.dir / "br.docx", [("NUnit, Python.</w:t></w:r>", "NUnit, Python.</w:t>" + br + "</w:r>"),
                                                            ("Terraform, PowerShell.</w:t></w:r>", "Terraform, PowerShell.</w:t>" + br + "</w:r>")])
        analysis, dest = self.importer(src)
        self.assertEqual(analysis.errors, [])
        tpl = dt.load_template(dest)
        self.assertEqual(len(tpl.map["trail_br"]), 2)
        resume = self.resume()
        out = self.dir / "br-out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        self.assertEqual(doc_texts(out), doc_texts(tpl.path))            # the same text, "\n" included
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])
        xml = zipfile.ZipFile(out).read("word/document.xml").decode()
        self.assertEqual(xml.count("<w:br"), 3)                           # the headline's own break, and the two closing ones
        self.assertEqual(sum(t.endswith("\n") for t in doc_texts(out)), 2)
        # a role that drops its tech stack line ends on a bullet, which must not get the break
        resume2 = copy.deepcopy(resume)
        resume2["work"][-1]["techStack"] = []
        out2 = self.dir / "br-out2.docx"
        dt.fill(tpl.path, tpl.map, resume2, out2)
        self.assertEqual(dt.verify_filled(out2, tpl, resume2), [])
        self.assertEqual(zipfile.ZipFile(out2).read("word/document.xml").decode().count("<w:br"), 2)

    def test_the_output_keeps_every_part_and_the_xml_parses(self):
        tpl = self.template()
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, self.resume(), out)
        with zipfile.ZipFile(tpl.path) as a, zipfile.ZipFile(out) as b:
            self.assertEqual([i.filename for i in a.infolist()], [i.filename for i in b.infolist()])
            for n in a.namelist():
                if n != "word/document.xml":
                    self.assertEqual(a.read(n), b.read(n), n)
            xml = b.read("word/document.xml").decode("utf-8")
        ET.fromstring(xml)

    def test_unused_namespaces_named_by_ignorable_survive(self):
        tpl = self.template()
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, self.resume(), out)
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        head = xml[:xml.index("<w:body")]
        self.assertIn('mc:Ignorable="w14 w15"', head)
        self.assertIn('xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"', head)
        self.assertTrue(xml.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'))

    def test_different_bullets_in_a_different_order(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["roles"]["Examplecorp"] = [{"id": "ex-3"}, {"id": "ex-1"}]
        out = self.dir / "out.docx"
        resume = self.resume(plan)
        dt.fill(tpl.path, tpl.map, resume, out)
        texts = doc_texts(out)
        i = texts.index(self.bullets[2].text)
        self.assertEqual(texts[i + 1], self.bullets[0].text)
        self.assertTrue(texts[i + 2].startswith("Tech stack: "))
        self.assertNotIn("Mentored three engineers", " ".join(texts))
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])

    def test_fewer_and_more_bullets_than_the_template_had(self):
        tpl = self.template()
        ids = {b.id: b for b in self.bullets}
        for chosen in (["ex-1"], ["ex-1", "ex-2", "ex-3", "ex-4", "ex-5", "ex-6"]):
            plan = base_plan(self.track, self.bullets)
            plan["roles"]["Examplecorp"] = [{"id": i} for i in chosen]
            resume = self.resume(plan)
            out = self.dir / f"out{len(chosen)}.docx"
            dt.fill(tpl.path, tpl.map, resume, out)
            texts = doc_texts(out)
            first = texts.index(ids[chosen[0]].text)
            self.assertEqual(texts[first:first + len(chosen)], [ids[i].text for i in chosen])
            self.assertTrue(texts[first + len(chosen)].startswith("Tech stack: "))
            self.assertEqual(dt.verify_filled(out, tpl, resume), [])
            pkg = dt.Package(out)
            bullets = [k for k in pkg.kids if k.tag == W + "p" and dt.para_text(k) in {b.text for b in self.bullets}]
            self.assertTrue(all(b.find(W + "pPr").find(W + "numPr") is not None for b in bullets))

    def test_a_skills_label_keeps_its_bold_run_and_its_colon(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["skills"] = {"Backend": ["C#", ".NET 8"], "Data": ["SQL Server"]}
        resume = self.resume(plan)
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        pkg = dt.Package(out)
        lines = [k for k in pkg.kids if dt.para_text(k).startswith(("Backend:", "Data:"))]
        self.assertEqual([dt.para_text(k) for k in lines], ["Backend: C#, .NET 8.", "Data: SQL Server."])
        for k in lines:
            runs = dt.text_runs(k)
            self.assertEqual(len(runs), 2)
            self.assertIsNotNone(runs[0].find(W + "rPr").find(W + "b"))
            self.assertIsNone(runs[1].find(W + "rPr").find(W + "b"))
            self.assertIsNotNone(k.find(W + "pPr").find(W + "numPr"))
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])

    def test_xml_special_characters_are_escaped(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["summary"] = 'Built C# & .NET services for R&D <teams>; "quoted" and \'single\' text.'
        plan["skills"] = {"Backend": ["C#", "A&B <x>"]}
        resume = self.resume(plan)
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        texts = doc_texts(out)
        self.assertIn(plan["summary"], texts)
        self.assertIn("Backend: C#, A&B <x>.", texts)
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        ET.fromstring(xml)
        self.assertNotIn("<teams>", xml)
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])

    def test_control_characters_and_line_breaks_cannot_break_the_xml(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["summary"] = "Line one\nline two\x0b with a control character."
        resume = self.resume(plan)
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        self.assertIn("Line one line two with a control character.", doc_texts(out))
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])

    def test_the_headline_is_replaced_inside_its_run_and_the_contact_text_stays(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["headline"] = "Staff Engineer | C# .NET 8"
        resume = self.resume(plan)
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        contact = doc_texts(out)[1]
        self.assertTrue(contact.startswith("Staff Engineer | C# .NET 8 \nLondon, GB | +44 20 7946 0000 | sam@example.com"))
        pkg = dt.Package(out)
        self.assertEqual([t for t, _ in dt.child_links(pkg.kids[1], pkg.rels)],
                         ["sam@example.com", "example.com/sam", "example.com/sam/code"])

    def test_cloned_paragraphs_have_no_duplicate_ids_and_keep_their_properties(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["roles"]["Examplecorp"] = [{"id": f"ex-{i}"} for i in range(1, 7)]
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, self.resume(plan), out)
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
        ids = re.findall(r'w14:paraId="([0-9A-F]+)"', xml)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn('<w:ind w:left="720" w:hanging="360"', xml)

    def test_nothing_of_the_original_tailored_text_is_left_over(self):
        tpl = self.template()
        plan = base_plan(self.track, self.bullets)
        plan["summary"] = "A completely different summary of about twelve words in total here."
        plan["roles"]["Samplesoft"] = [{"id": "ss-1"}]
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, self.resume(plan), out)
        text = " ".join(doc_texts(out))
        self.assertNotIn(self.track["basics"]["summary"], text)
        self.assertNotIn("Rewrote the customer search screens", text)
        self.assertNotRegex(text, r"\{\{|\[\[|lorem")

    def test_the_resume_dropping_a_techstack_removes_the_line(self):
        tpl = self.template()
        resume = self.resume()
        resume["work"][2]["techStack"] = []
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        self.assertEqual(len([t for t in doc_texts(out) if t.startswith("Tech stack:")]), 2)
        self.assertEqual(dt.verify_filled(out, tpl, resume), [])

    def test_a_template_that_no_longer_fits_its_map_is_refused(self):
        tpl = self.template()
        tmap = dict(tpl.map, children=3)
        with self.assertRaises(dt.TemplateError):
            dt.fill(tpl.path, tmap, self.resume(), self.dir / "o.docx")


class ReadBackTests(Base):
    def filled(self):
        tpl = self.template()
        resume = self.resume()
        out = self.dir / "out.docx"
        dt.fill(tpl.path, tpl.map, resume, out)
        return tpl, resume, out

    def test_an_added_sentence_is_found(self):
        tpl, resume, out = self.filled()
        edited = edit_docx(out, self.dir / "edited.docx",
                           [("Mentored three engineers", "Won an award and mentored three engineers")])
        problems = dt.verify_filled(edited, tpl, resume)
        self.assertTrue(problems and "Won an award" in problems[0])

    def test_an_extra_paragraph_and_a_missing_paragraph_are_found(self):
        tpl, resume, out = self.filled()
        extra = edit_docx(out, self.dir / "extra.docx", [("<w:sectPr>", "<w:p><w:r><w:t>Extra claim</w:t></w:r></w:p><w:sectPr>")])
        self.assertTrue(any("extra" in p for p in dt.verify_filled(extra, tpl, resume)))
        xml = zipfile.ZipFile(out).read("word/document.xml").decode()
        frontend = re.search(r"<w:p(?:\s[^>]*)?>(?:(?!</w:p>).)*Frontend:.*?</w:p>", xml, re.S).group(0)
        short = edit_docx(out, self.dir / "short.docx", [(frontend, "")])
        self.assertTrue(dt.verify_filled(short, tpl, resume))

    def test_footer_text_is_checked(self):
        tpl, resume, out = self.filled()
        edited = edit_docx(out, self.dir / "footer.docx", [("Sam Example, resume", "Sam Example, a big claim")],
                           part="word/footer1.xml")
        problems = dt.verify_filled(edited, tpl, resume)
        self.assertTrue(any("footer1.xml" in p for p in problems), problems)

    def test_hyperlink_text_and_target_are_checked(self):
        tpl, resume, out = self.filled()
        text = edit_docx(out, self.dir / "ltext.docx", [(">example.com/sam/code<", ">example.com/evil<")])
        self.assertTrue(any("hyperlinks differ" in p for p in dt.verify_filled(text, tpl, resume)))
        target = edit_docx(out, self.dir / "ltarget.docx", [("https://example.com/sam/code", "https://evil.example.org")],
                           part="word/_rels/document.xml.rels")
        self.assertTrue(any("hyperlinks differ" in p for p in dt.verify_filled(target, tpl, resume)))

    def test_fixed_text_changed_in_the_output_is_found(self):
        tpl, resume, out = self.filled()
        edited = edit_docx(out, self.dir / "fixed.docx", [("Senior Software Engineer | Examplecorp", "Chief Executive | Examplecorp")])
        self.assertTrue(dt.verify_filled(edited, tpl, resume))

    def test_template_fixed_lines_exclude_the_tailored_text_and_include_the_footer(self):
        tpl = self.template()
        lines = tpl.fixed_lines()
        text = "\n".join(t for _, t in lines)
        self.assertIn("Sam Example", text)
        self.assertIn("Authorised to work in the UK", text)
        self.assertIn("London, GB | +44 20 7946 0000", text)
        self.assertNotIn("Senior Software Engineer | .NET | Azure | Angular", text)      # the headline run
        self.assertNotIn("Cut the pricing API", text)
        self.assertNotIn("Backend:", text)
        self.assertTrue(any(label == "template footer1.xml" for label, _ in lines))


class FontTests(Base):
    def test_fonts_are_read_from_the_font_table(self):
        src = self.dir / "f.docx"
        with zipfile.ZipFile(EXAMPLE_DOCX) as zin, zipfile.ZipFile(src, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info, zin.read(info.filename))
            zout.writestr("word/fontTable.xml",
                          f'<w:fonts xmlns:w="{dt.W_NS}" xmlns:r="{dt.R_NS}"><w:font w:name="Calibri"/><w:font w:name="Noto Sans Symbols">'
                          '<w:embedRegular r:id="rId1"/></w:font></w:fonts>')
        names, embedded = dt.docx_fonts(src)
        self.assertEqual(names, ["Calibri", "Noto Sans Symbols"])
        self.assertEqual(embedded, {"Noto Sans Symbols"})
        self.assertEqual(dt.docx_fonts(EXAMPLE_DOCX), ([], set()))


if __name__ == "__main__":
    unittest.main()
