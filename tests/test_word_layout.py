"""The built-in Word layout: the same words as the HTML one, in a DOCX that Word and an ATS can read."""
import html
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from jobinthebag.resume import build, render, word
from tests.resume_fixtures import load_example


def example():
    track, bullets, _facts, plan, _ = load_example()
    return build.build_resume(track, plan, bullets)


class WordLayout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "r.docx"

    def made(self, resume, paper="A4"):
        word.write(resume, self.out, paper)
        return word.read(self.out)

    def test_it_says_what_the_html_says(self):
        resume = example()
        resume["sections"] = [{"name": "Certifications", "lines": ["Example Cloud Associate, 2024"]}]
        body = render.render_html(resume).split("<body>")[1]
        want = [html.unescape(re.sub(r"<[^>]+>", "", m)) for m in re.findall(r"<(?:h1|h2|h3|p|li)\b[^>]*>(.*?)</(?:h1|h2|h3|p|li)>", body, re.S)]
        self.assertEqual(self.made(resume), want)

    def test_every_part_is_valid_xml_and_nothing_names_the_job(self):
        self.made(example())
        with zipfile.ZipFile(self.out) as z:
            self.assertIsNone(z.testzip())
            for name in z.namelist():
                ET.fromstring(z.read(name))
            self.assertIn("[Content_Types].xml", z.namelist())

    def test_odd_text_is_only_text(self):
        resume = example()
        resume["basics"]["summary"] = "A <b>bold</b> & \"quoted\" claim\x0bwith ]]> and \u00e9"
        self.assertIn("A <b>bold</b> & \"quoted\" claim with ]]> and \u00e9", self.made(resume))

    def test_only_web_and_mail_links_are_links(self):
        resume = example()
        resume["basics"].update(url="javascript:alert(1)", email="sam@example.com")
        self.made(resume)
        with zipfile.ZipFile(self.out) as z:
            rels = z.read("word/_rels/document.xml.rels").decode()
        self.assertIn("mailto:sam@example.com", rels)
        self.assertNotIn("javascript", rels)

    def test_the_order_of_sections_and_the_paper(self):
        resume = example()
        resume["meta"] = {**resume.get("meta", {}), "order": ["experience", "summary", "skills"]}
        texts = self.made(resume, "Letter")
        self.assertLess(texts.index("Experience"), texts.index("Summary"))
        with zipfile.ZipFile(self.out) as z:
            self.assertIn('w:w="12240" w:h="15840"', z.read("word/document.xml").decode())

    def test_the_same_resume_gives_the_same_file(self):
        self.made(example())
        first = self.out.read_bytes()
        self.made(example())
        self.assertEqual(self.out.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
