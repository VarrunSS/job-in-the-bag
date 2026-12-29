"""Tailoring makes the Word file, and exporting makes the PDF from it, with the changes the user made in Word."""
import contextlib
import io
import json
import os
import re
import unittest
import zipfile
from unittest import mock

from jobinthebag import cli, dashboard, wordfile, workflow
from jobinthebag.config import job_out_dir, job_work_dir, out_dir
from jobinthebag.errors import WorkflowError
from jobinthebag.resume import docx_convert, word
from tests.test_docx_convert import FakeRun
from tests.test_docx_workflow import docx_kw
from tests.test_tailoring_workflow import NOW, SEND, TailorCase


class Seen(FakeRun):
    """A LibreOffice that keeps the bytes of the DOCX it was given."""
    def __call__(self, cmd, **kw):
        if str(cmd[-1]).endswith(".docx"):
            with open(cmd[-1], "rb") as f:
                self.docx, self.path = f.read(), str(cmd[-1])
        return super().__call__(cmd, **kw)


class WordFirst(TailorCase):
    renderer = "auto"

    def folder(self, key):
        return job_out_dir(self.home, key)

    def docx(self, key):
        return self.folder(key) / "SamExample_Resume.docx"

    def pdf(self, key):
        return self.folder(key) / "SamExample_Resume.pdf"

    def edit(self, key, extra=b"edited"):
        """Another file in its place, as a save in Word leaves it."""
        path = self.docx(key)
        resume = json.loads((job_work_dir(self.home, key) / "resume.json").read_text(encoding="utf-8"))
        resume["basics"]["summary"] = "My own words " + extra.decode()
        word.write(resume, path, "A4")
        return path.read_bytes()

    def export(self, key, run=None, **kw):
        return workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw(run, **kw))

    def test_a_ready_job_has_its_word_file_and_no_pdf(self):
        key = self.to_ready()
        self.assertIn("Sam Example", word.read(self.docx(key)))
        self.assertFalse(self.pdf(key).exists())
        self.assertFalse((self.folder(key) / "resume.html").exists())

    def body(self, docx):
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            return z.read("word/document.xml")

    def test_export_makes_the_pdf_from_that_file(self):
        key, run = self.to_ready(), Seen(pages=2)
        before = self.docx(key).read_bytes()
        msg = self.export(key, run)
        self.assertEqual(self.body(run.docx), self.body(before))
        self.assertTrue(self.pdf(key).is_file())
        self.assertNotIn("made in Word", msg)

    def test_changes_made_in_word_are_in_the_pdf(self):
        key, run = self.to_ready(), Seen()
        mine = self.edit(key)
        msg = self.export(key, run)
        self.assertEqual((self.body(run.docx), self.docx(key).read_bytes()), (self.body(mine), mine))
        self.assertRegex(msg, r"(?m)^note: .*changes .*made in Word.*not checked")

    def test_with_no_converter_it_says_the_changes_are_missing(self):
        key = self.to_ready()
        mine = self.edit(key)
        msg = self.export(key, which=lambda n: None)
        self.assertTrue(self.pdf(key).is_file())
        self.assertRegex(msg, r"(?m)^warning: .*does not have the changes")
        self.assertEqual(self.docx(key).read_bytes(), mine)

    def test_a_failed_conversion_never_gives_a_pdf_without_the_changes(self):
        key = self.to_ready()
        self.edit(key)
        with self.assertRaisesRegex(WorkflowError, "could not be made into a PDF"):
            self.export(key, FakeRun(soffice_ok=False))
        self.assertFalse(self.pdf(key).exists())
        self.assertEqual(self.job(key)["status"], "ready")

    def test_unsaved_changes_are_mentioned(self):
        key = self.to_ready()
        (self.folder(key) / "~$mExample_Resume.docx").write_bytes(b"x")
        self.assertRegex(self.export(key), r"(?m)^warning: .*open in Word.*save")

    def test_tailored_again_keeps_what_the_user_changed(self):
        key = self.to_ready()
        self.export(key)
        mine = self.edit(key)
        rec = job_work_dir(self.home, key) / "word.json"
        rec.write_text(json.dumps({**json.loads(rec.read_text(encoding="utf-8")), "source": "another resume", "plan": "another plan"}), encoding="utf-8")
        with contextlib.closing(workflow.db.connect(workflow.db_path(self.home))) as conn:
            workflow._word_ready(conn, self.home, self.job(key), None)
        self.assertNotEqual(self.docx(key).read_bytes(), mine)
        kept = sorted((self.folder(key) / wordfile.EARLIER).iterdir())
        self.assertEqual([p.suffix for p in kept], [".docx", ".pdf"])
        self.assertEqual(kept[0].read_bytes(), mine)
        self.assertFalse(self.pdf(key).exists())   # it was of the resume before

    def test_a_locked_file_does_not_stop_the_run(self):
        with mock.patch.object(wordfile.os, "replace", side_effect=PermissionError("in use")):
            key = self.to_ready()
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertTrue(workflow.word_file(self.home, key)[1])   # made when it is asked for
        self.assertTrue(self.docx(key).is_file())

    def test_a_job_from_before_gets_its_file_when_opened(self):
        key = self.to_ready()
        self.docx(key).unlink()
        (job_work_dir(self.home, key) / "word.json").unlink()
        self.pdf(key).write_bytes(b"%PDF sent")
        self.assertEqual(workflow.word_file(self.home, key), (self.docx(key), True))
        self.assertEqual(self.pdf(key).read_bytes(), b"%PDF sent")   # the same resume: it stays
        self.assertEqual(workflow.word_file(self.home, key), (self.docx(key), False))
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)}), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["word", key, "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"path": self.docx(key).relative_to(out_dir(self.home)).as_posix(), "made": False})

    def test_opening_never_changes_the_file(self):
        key = self.to_ready()
        mine = self.edit(key)
        with mock.patch.object(workflow, "_evaluate", side_effect=AssertionError("built again")):
            self.assertEqual(workflow.word_file(self.home, key), (self.docx(key), False))
        self.assertEqual(self.docx(key).read_bytes(), mine)

    def test_a_bullet_changed_later_does_not_replace_the_users_file(self):
        key, run = self.to_ready(), Seen()
        mine = self.edit(key)
        with mock.patch.object(wordfile, "_source", return_value="other data"):
            self.export(key, run)
        self.assertEqual(self.body(run.docx), self.body(mine))

    def test_a_job_under_review_has_its_file_too(self):
        key = self.add_job()
        c = self.tailor_pass()
        self.submit(c, {**SEND, "verdict": "fix", "fixes": ["Shorten it"]})
        with contextlib.closing(workflow.db.connect(workflow.db_path(self.home))) as conn:
            workflow._needs_review(conn, self.home, key, None, NOW, ["Too long"], "the check fails")
            conn.commit()
        self.assertTrue(self.docx(key).is_file())
        row = self.row(key)
        self.assertIn("See issues", row)
        self.assertIn(f'data-read="{key}"', row)

    def test_no_web_page_is_left_beside_a_pdf(self):
        key = self.to_ready()
        self.export(key, which=lambda n: None)
        self.assertEqual(sorted(p.suffix for p in self.folder(key).iterdir() if p.stem == "SamExample_Resume"), [".docx", ".pdf"])
        self.assertFalse((self.folder(key) / "resume.html").exists())

    def test_no_plan_no_file(self):
        with self.assertRaisesRegex(WorkflowError, "no job"):
            workflow.word_file(self.home, "x:1")

    def row(self, key, **kw):
        page = dashboard.app_payload(self.home, NOW)["html"]
        return re.search(rf'<li class="job[^>]*data-key="{re.escape(key)}".*?</li>', page, re.S).group(0)

    def test_the_app_opens_the_resume_before_and_after_the_export(self):
        key = self.to_ready()
        row = self.row(key)
        self.assertIn(f'data-read="{key}"', row)
        self.assertIn(">Export</button>", row)
        self.export(key)
        self.assertIn(f'data-read="{key}"', self.row(key))
        self.assertNotIn(">Export</button>", self.row(key))

    def test_changed_after_the_export_it_can_be_exported_again(self):
        key = self.to_ready()
        self.export(key)
        later = self.pdf(key).stat().st_mtime + 60
        os.utime(self.docx(key), (later, later))
        self.assertNotIn(">Export</button>", self.row(key))   # only touched
        self.edit(key)
        os.utime(self.docx(key), (later, later))
        self.assertIn(">Export</button>", self.row(key))
        run = Seen()
        self.export(key, run)
        self.assertEqual(self.body(run.docx), self.body(self.docx(key).read_bytes()))
        self.assertNotIn(">Export</button>", self.row(key))


class ACopyIsConverted(unittest.TestCase):
    def test_word_never_gets_the_users_own_file(self):
        """Opened by its own path, a file the user has open in Word would be their window, and closing it loses their changes."""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            docx, seen = Path(t) / "SamExample_Resume.docx", []
            docx.write_bytes(b"docx")

            class Run(FakeRun):
                def __call__(self, cmd, **kw):
                    if "-InPath" in cmd:
                        path = Path(cmd[cmd.index("-InPath") + 1])
                        seen.append((path.name, path.parent != docx.parent, path.read_bytes()))
                    return super().__call__(cmd, **kw)
            res = docx_convert.convert(docx, Path(t) / "r.pdf", "word", runner=Run(), which=lambda n: "powershell" if n.startswith("powershell") else None,
                                       exists=lambda p: False, env={}, platform="win32", word_probe=lambda: True)
        self.assertEqual(res.converter, "word")
        self.assertTrue(seen[0][1])
        self.assertNotEqual(seen[0][0], docx.name)   # Word cannot have two documents of one name open
        self.assertEqual(seen[0][2], b"docx")


if __name__ == "__main__":
    unittest.main()
