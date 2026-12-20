import importlib.util
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

_spec = importlib.util.spec_from_file_location(
    "pii_scan", Path(__file__).resolve().parent.parent / "tools" / "pii_scan.py")
pii_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pii_scan)


class PiiScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.deny = self.dir / "deny.txt"
        self.deny.write_text("# comment\nJane Q Private\n", encoding="utf-8")
        self.old = os.environ.get("JOBINTHEBAG_DENYLIST")
        os.environ["JOBINTHEBAG_DENYLIST"] = str(self.deny)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("JOBINTHEBAG_DENYLIST", None)
        else:
            os.environ["JOBINTHEBAG_DENYLIST"] = self.old
        self.tmp.cleanup()

    def scan_text(self, text):
        f = self.dir / "sample.md"
        f.write_text(text, encoding="utf-8")
        return pii_scan.scan([f])

    def test_clean_text_passes(self):
        self.assertEqual(self.scan_text("Sam Example <sam@example.com> at Examplecorp\n"), [])

    def test_alert_sender_allowed(self):
        self.assertEqual(self.scan_text("from: jobalerts-noreply@linkedin.com\n"), [])

    def test_real_email_found(self):
        self.assertTrue(self.scan_text("contact: someone" + "@" + "gmail.com\n"))

    def test_only_the_allowed_domains_and_their_subdomains_pass(self):
        self.assertEqual(self.scan_text("jobs@mail.example.com\n"), [])
        self.assertTrue(self.scan_text("someone" + "@" + "myexample.com\n"))
        self.assertTrue(self.scan_text("someone" + "@" + "notlinkedin.com\n"))

    def docx(self, **parts):
        f = self.dir / "resume.docx"
        with zipfile.ZipFile(f, "w") as z:
            for name, xml in parts.items():
                z.writestr(name.replace("__", "/") + (".rels" if name.endswith("rels") else ".xml"), xml)
        return pii_scan.scan([f])

    def test_word_text_is_read_across_runs(self):
        runs = "<w:document><w:p><w:r><w:t>Jane Q Pri</w:t></w:r><w:r><w:t>vate</w:t></w:r></w:p></w:document>"
        self.assertEqual(self.docx(word__document=runs), [f"{self.dir / 'resume.docx'}!word/document.xml:1: denylisted text"])

    def test_word_paragraphs_are_kept_apart(self):
        text = "<w:p><w:r><w:t>Jane Q</w:t></w:r></w:p><w:p><w:r><w:t> Private</w:t></w:r></w:p>"
        self.assertEqual(self.docx(word__document=text), [])

    def test_word_author_and_links_are_read(self):
        self.assertTrue(self.docx(docProps__core="<cp:p><dc:creator>Jane Q Private</dc:creator></cp:p>"))
        link = '<Relationship Id="rId1" Target="mailto:someone' + "@" + 'gmail.com"/>'
        self.assertTrue(self.docx(word___rels_rels=link))

    def test_a_word_file_that_cannot_be_read_is_reported(self):
        f = self.dir / "broken.docx"
        f.write_bytes(b"not a zip file")
        self.assertTrue(pii_scan.scan([f]))

    def test_google_file_id_found(self):
        self.assertTrue(self.scan_text("sheet 1" + "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde\n"))

    def test_personal_windows_path_found(self):
        self.assertTrue(self.scan_text("C:" + "\\" + "Users" + "\\someone\\Documents\\resume.pdf\n"))

    def test_public_windows_path_allowed(self):
        self.assertEqual(self.scan_text(r"C:\Users\Public\x.txt" + "\n"), [])

    def test_phone_found(self):
        self.assertTrue(self.scan_text("call +44 " + "7700 900123\n"))

    def test_denylist_found_case_insensitive(self):
        self.assertTrue(self.scan_text("written by jane q private\n"))

    def test_the_projects_own_repository_link_is_allowed(self):
        self.deny.write_text("janeq\n", encoding="utf-8")
        with mock.patch.object(pii_scan, "own_repository", return_value="janeq/some-tool"):
            self.assertEqual(self.scan_text("https://github.com/JaneQ/some-tool/issues\n"), [])
            self.assertTrue(self.scan_text("https://github.com/janeq/other\n"))
            self.assertTrue(self.scan_text("janeq/some-tool by janeq\n"))

    def test_own_repository_comes_from_the_manifest(self):
        self.assertRegex(pii_scan.own_repository(), r"^[^/\s]+/job-in-the-bag$")


if __name__ == "__main__":
    unittest.main()
