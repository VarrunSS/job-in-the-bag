"""DOCX templates in the workflow: render and export with a template, the PDF page count, fallbacks, the
template hash at `ready`, the config settings and the CLI."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import cli, config, resumeedit, workflow
from jobinthebag.config import job_out_dir, job_work_dir
from jobinthebag.errors import ProfileError, WorkflowError
from jobinthebag.resume import docx_template as dt
from jobinthebag.resume import model, word
from tests.resume_fixtures import EXAMPLE, EXAMPLE_DOCX, FakeRunner, edit_docx, render_kw
from tests.test_docx_convert import FakeRun, which_only
from tests.test_tailoring_workflow import NOW, TailorCase

STEM = "SamExample_Resume"


def docx_kw(run=None, which=None, chromium=True, **extra):
    """render_kw for a test: a fake browser for the built-in fallback and a fake LibreOffice for the DOCX."""
    kw = render_kw(FakeRunner(pages=1), which=(lambda n: "/usr/bin/chromium" if n == "chromium" else None) if chromium
                   else (lambda n: None))
    kw.update(docx_runner=run or FakeRun(pages=2), docx_which=which or which_only("soffice"),
              docx_exists=lambda p: False, docx_env={}, docx_platform="linux", docx_word_probe=lambda: False, **extra)
    return kw


class TemplateCase(TailorCase):
    renderer = "auto"

    def setUp(self):
        super().setUp()
        self.import_template()

    def import_template(self, src=None):
        track = model.load_track(self.home / "tracks" / "a.json")
        bullets = model.load_bullets(self.home / "bullets.toml")
        a = dt.import_template(src or EXAMPLE_DOCX, self.home / "tracks" / "a.docx", track, bullets, "A")
        self.assertEqual(a.errors, [])

    def out(self, key, suffix):
        return sorted(job_out_dir(self.home, key).glob("*" + suffix))


class RenderWithTemplate(TemplateCase):
    def test_check_runs_template_text(self):
        key = self.to_ready()
        rep = workflow.check_job(self.home, key)
        names = {r.name: r.level for r in rep.results}
        self.assertEqual(names["template-text"], "PASS")
        self.assertTrue(rep.passed)

    def test_export_writes_the_docx_and_the_pdf_made_from_it(self):
        key = self.to_ready()
        run = FakeRun(pages=2)
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw(run))
        self.assertEqual(self.job(key)["status"], "exported")
        self.assertEqual([p.name for p in self.out(key, ".docx")], [STEM + ".docx"])
        self.assertEqual([p.name for p in self.out(key, ".pdf")], [STEM + ".pdf"])
        self.assertFalse((job_out_dir(self.home, key) / "resume.html").exists())
        self.assertIn("libreoffice", msg)
        self.assertIn("2 page(s)", msg)
        self.assertIn(STEM + ".docx", msg)
        self.assertEqual(os.path.basename(run.calls[0][0]), "soffice")

    def test_the_docx_text_is_the_template_plus_the_built_resume(self):
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        out = self.out(key, ".docx")[0]
        resume = json.loads((job_work_dir(self.home, key) / "resume.json").read_text(encoding="utf-8"))
        tpl = dt.load_template(self.home / "tracks" / "a.docx")
        pkg = dt.Package(out)
        self.assertEqual([t for k in pkg.kids for t in dt.child_texts(k)], tpl.expected(resume))
        check = json.loads((job_work_dir(self.home, key) / "check.json").read_text(encoding="utf-8"))
        levels = {r["name"]: r["level"] for r in check["results"]}
        self.assertEqual((levels["docx-text"], levels["template-text"]), ("PASS", "PASS"))

    def test_the_real_page_count_replaces_the_estimate(self):
        key = self.to_ready()
        res, rep = workflow.render_job(self.home, key, render_kw=docx_kw(FakeRun(pages=3)))
        self.assertEqual(res.pages, 3)
        length = [r for r in rep.results if r.name == "length"][0]
        self.assertEqual(length.level, "WARN")
        self.assertIn("3 pages in the PDF", length.detail)

    def test_an_unreadable_pdf_falls_back_to_the_estimate(self):
        class Junk(FakeRun):
            def __call__(self, cmd, **kw):
                super().__call__(cmd, **kw)
                out = Path(cmd[cmd.index("--outdir") + 1]) / (Path(cmd[-1]).stem + ".pdf")
                out.write_bytes(b"%PDF-1.4 no pages here")
                return subprocess.CompletedProcess(cmd, 0, "", "")
        key = self.to_ready()
        res, rep = workflow.render_job(self.home, key, render_kw=docx_kw(Junk()))
        self.assertIsNone(res.pages)
        self.assertIn("estimated", [r for r in rep.results if r.name == "length"][0].detail)

    def test_render_reports_docx_text(self):
        key = self.to_ready()
        res, rep = workflow.render_job(self.home, key, render_kw=docx_kw())
        self.assertTrue(res.docx_path.is_file())
        self.assertEqual([r.level for r in rep.results if r.name == "docx-text"], ["PASS"])

    def test_no_converter_keeps_the_docx_and_renders_the_built_in_resume(self):
        key = self.to_ready()
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw(which=lambda n: None))
        self.assertEqual(self.job(key)["status"], "exported")
        self.assertEqual(len(self.out(key, ".docx")), 1)
        self.assertFalse((job_out_dir(self.home, key) / "resume.html").exists())   # only the way to the PDF
        self.assertEqual(len(self.out(key, ".pdf")), 1)
        self.assertIn("DOCX", msg)
        self.assertIn("built-in", msg)

    def test_a_failing_converter_falls_back_too(self):
        key = self.to_ready()
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw(FakeRun(soffice_ok=False)))
        self.assertIn("built-in", msg)
        self.assertFalse((job_out_dir(self.home, key) / "resume.html").exists())   # only the way to the PDF

    def test_the_built_in_look_is_used_when_the_setting_says_so(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8") + '\n[render]\ntemplate = "builtin"\n', encoding="utf-8")
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertIn("SUMMARY", "".join(word.read(self.out(key, ".docx")[0])).upper())
        self.assertNotEqual(word.read(self.out(key, ".docx")[0]), word.read(self.home / "tracks" / "a.docx"))
        self.assertNotIn("template-text", [r.name for r in workflow.check_job(self.home, key).results])

    def test_docx_converter_none_keeps_the_docx_without_running_a_converter(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8") + '\n[render]\ndocx_converter = "none"\n', encoding="utf-8")
        key = self.to_ready()
        run = FakeRun()
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw(run))
        self.assertEqual(run.calls, [])
        self.assertEqual(len(self.out(key, ".docx")), 1)
        self.assertIn("built-in", msg)

    def test_a_track_without_a_map_uses_the_built_in_look(self):
        (self.home / "tracks" / "a.docx.map.json").unlink()
        key = self.to_ready()
        workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertIn("Sam Example", word.read(self.out(key, ".docx")[0]))

    def test_a_docx_that_fails_its_read_back_blocks_the_export(self):
        key = self.to_ready()
        self.out(key, ".docx")[0].unlink()      # so that it is made again
        real = dt.fill

        def tampered(template, tmap, resume, out):
            real(template, tmap, resume, out)
            edit_docx(Path(out), Path(out).with_name("t.docx"), [("Mentored three engineers", "Mentored a thousand engineers")])
            shutil.move(Path(out).with_name("t.docx"), out)
            return out

        with mock.patch.object(dt, "fill", tampered):
            with self.assertRaises(WorkflowError) as cm:
                workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertIn("docx-text", str(cm.exception))
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertEqual(self.out(key, ".pdf"), [])


class TemplateChanges(TemplateCase):
    def change_template(self):
        dest = self.home / "tracks" / "a.docx"
        edit_docx(dest, dest.with_name("n.docx"), [("Authorised to work in the UK", "Authorised to work in the EU")])
        shutil.move(dest.with_name("n.docx"), dest)

    def test_a_changed_template_file_without_a_reimport_fails_the_check(self):
        key = self.to_ready()
        self.change_template()
        rep = workflow.check_job(self.home, key)
        self.assertFalse(rep.passed)
        r = [x for x in rep.results if x.name == "template"][0]
        self.assertIn("import", r.detail)

    def test_export_refuses_after_the_template_changes(self):
        key = self.to_ready()
        self.change_template()
        with self.assertRaises(WorkflowError) as cm:
            workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertEqual(self.job(key)["status"], "ready")
        self.assertIn("template", str(cm.exception))
        with self.assertRaises(WorkflowError):
            workflow.export_job(self.home, key, force=True, now=NOW, render_kw=docx_kw())

    def test_export_still_refuses_after_a_reimport_until_the_job_is_reviewed_again(self):
        key = self.to_ready()
        self.change_template()
        self.import_template(self.home / "tracks" / "a.docx")          # re-imported: the map matches the new file
        with self.assertRaises(WorkflowError) as cm:
            workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertIn("changed since the critic approved", str(cm.exception))

    def test_the_ready_event_records_the_template_hash(self):
        from jobinthebag import db
        key = self.to_ready()
        conn = db.connect(config.db_path(self.home))
        try:
            ev = workflow._approval(conn, key)
        finally:
            conn.close()
        self.assertEqual(ev["template"], dt.sha256_file(self.home / "tracks" / "a.docx"))


class EditedInTheApp(TemplateCase):
    """The contact details are printed in the Word file itself, so an edit in the app does not reach it."""
    def new_phone(self):
        now = resumeedit.current(self.home)
        resumeedit.save(self.home, now["base"], {"contact": now["contact"] | {"phone": "+44 20 7946 0999"}}, NOW)

    def test_a_new_phone_number_gives_the_built_in_layout(self):
        self.new_phone()
        key = self.to_ready()
        self.assertTrue(workflow.check_job(self.home, key).passed)
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertIn("7946 0999", " ".join(word.read(self.out(key, ".docx")[0])))
        self.assertIn("contact details", msg)
        self.assertIn("built-in layout", msg)

    def test_importing_again_brings_the_word_file_back(self):
        self.new_phone()
        docx = self.home / "tracks" / "a.docx"
        edit_docx(EXAMPLE_DOCX, docx, [("7946 0000", "7946 0999")])
        self.import_template(docx)
        key = self.to_ready()
        self.assertEqual(resumeedit.current(self.home)["word"], [])
        msg = workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertEqual(len(self.out(key, ".docx")), 1)
        self.assertNotIn("built-in layout", msg)

    def test_a_resume_approved_before_the_edit_still_uses_the_word_file(self):
        key = self.to_ready()
        self.new_phone()
        workflow.export_job(self.home, key, now=NOW, render_kw=docx_kw())
        self.assertEqual(len(self.out(key, ".docx")), 1)


class ConfigTests(unittest.TestCase):
    def test_defaults_and_values(self):
        p = config.parse_profile({})
        self.assertEqual((p.render.template, p.render.docx_converter), ("auto", "auto"))
        p = config.parse_profile({"render": {"template": "builtin", "docx_converter": "word"}})
        self.assertEqual((p.render.template, p.render.docx_converter), ("builtin", "word"))

    def test_bad_values_are_refused(self):
        for bad in ({"docx_converter": "pandoc"}, {"template": "mine"}, {"docx_converter": 3}):
            with self.assertRaises(ProfileError):
                config.parse_profile({"render": bad})

    def test_example_profile_states_the_settings(self):
        root = Path(__file__).resolve().parent.parent
        a = (root / "src" / "jobinthebag" / "data" / "profile.example.toml").read_text(encoding="utf-8")
        self.assertRegex(a, r'(?m)^\[render\]')
        self.assertRegex(a, r'(?m)^template = "auto"')
        self.assertRegex(a, r'(?m)^docx_converter = "auto"')
        p = config.parse_profile(__import__("tomllib").loads(a))
        self.assertEqual(p.render.docx_converter, "auto")

    def test_the_docx_lives_next_to_the_track_json(self):
        t = config.Track("A", "x", "tracks/a.txt")
        self.assertEqual(config.track_docx_path(Path("/h"), t), Path("/h/tracks/a.docx"))


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        shutil.copytree(EXAMPLE, self.home)
        (self.home / "tracks" / "a.docx").unlink()
        self.src = Path(self.tmp.name) / "mine.docx"
        shutil.copyfile(EXAMPLE_DOCX, self.src)
        patcher = mock.patch.dict(os.environ, {"JOBINTHEBAG_HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_importing_the_same_file_again_ends_out_of_step(self):
        self.assertEqual(self.run_cli("template", "import", str(self.src), "--track", "a")[0], 0)
        now = datetime(2026, 1, 5, tzinfo=UTC)
        for hidden in (["projects"], []):
            page = resumeedit.current(self.home)
            resumeedit.save(self.home, page["base"], {"arrange": {"order": page["order"], "hidden": hidden}}, now)
        self.assertEqual(resumeedit.current(self.home)["word"], ["order"])
        track = (self.home / "tracks" / "a.json").read_bytes()
        code, out, err = self.run_cli("template", "import", str(self.src), "--track", "a")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(resumeedit.current(self.home)["word"], [])
        self.assertEqual((self.home / "tracks" / "a.json").read_bytes(), track)      # so an open step stays good

    def test_import_prints_the_report_and_writes_the_template_and_map(self):
        before = dt.sha256_file(self.src)
        code, out, err = self.run_cli("template", "import", str(self.src), "--track", "a")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("classification", out)
        self.assertIn("skills_line", out)
        self.assertIn("fixed template text", out)
        self.assertIn("no warnings, no errors", out)
        self.assertTrue((self.home / "tracks" / "a.docx").is_file())
        self.assertTrue((self.home / "tracks" / "a.docx.map.json").is_file())
        self.assertEqual(dt.sha256_file(self.src), before)

    def test_a_track_whose_resume_setting_is_the_text_file_still_uses_its_json(self):
        p = self.home / "profile.toml"
        p.write_text(p.read_text(encoding="utf-8").replace('resume = "tracks/a.json"', 'resume = "tracks/a.txt"'),
                     encoding="utf-8")
        (self.home / "tracks" / "a.txt").write_text("Sam Example, plain text resume", encoding="utf-8")
        code, out, err = self.run_cli("template", "import", str(self.src), "--track", "A")
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue((self.home / "tracks" / "a.docx.map.json").is_file())

    def test_a_resume_edited_in_the_app_imports_the_same(self):
        _, plain, _ = self.run_cli("template", "import", str(self.src), "--track", "a")
        file = self.home / "tracks" / "a.json"
        track = json.loads(file.read_text(encoding="utf-8"))
        for w in track["work"]:
            w["bullets"] = [{"text": t} for t in w.pop("highlights")]
        track["meta"] = {**track.get("meta", {}), "hidden": ["projects", "education"]}
        file.write_text(json.dumps(track), encoding="utf-8")
        code, out, err = self.run_cli("template", "import", str(self.src), "--track", "a", "--yes")
        self.assertEqual((code, err, out), (0, "", plain))

    def test_a_second_import_of_a_different_file_needs_yes(self):
        self.run_cli("template", "import", str(self.src), "--track", "a")
        other = edit_docx(self.src, Path(self.tmp.name) / "other.docx", [("Sam Example", "Sam Exemplar")])
        code, out, _ = self.run_cli("template", "import", str(other), "--track", "a")
        self.assertEqual(code, 1)
        self.assertIn("--yes", out)
        self.assertEqual(self.run_cli("template", "import", str(other), "--track", "a", "--yes")[0], 0)

    def test_an_error_writes_no_map_and_exits_1(self):
        bad = edit_docx(self.src, Path(self.tmp.name) / "bad.docx", [("Software Engineer | Testco", "Software Engineer | Otherco")])
        code, out, _ = self.run_cli("template", "import", str(bad), "--track", "a", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("errors", out)
        self.assertIn("no map was written", out)
        self.assertFalse((self.home / "tracks" / "a.docx.map.json").exists())
        self.assertFalse((self.home / "tracks" / "a.docx").exists())

    def test_unknown_track_and_missing_file_are_one_line_errors(self):
        code, _, err = self.run_cli("template", "import", str(self.src), "--track", "zzz")
        self.assertEqual(code, 1)
        self.assertIn("no track", err)
        code, _, err = self.run_cli("template", "import", str(self.src.with_name("nope.docx")), "--track", "a")
        self.assertEqual(code, 1)

    def test_doctor_reports_the_converter_and_fonts(self):
        self.run_cli("template", "import", str(self.src), "--track", "a")
        with mock.patch("jobinthebag.resume.docx_convert.find_libreoffice", return_value=None), \
                mock.patch("jobinthebag.resume.docx_convert.find_word", return_value=None):
            code, out, _ = self.run_cli("doctor")
        self.assertIn("DOCX converter: none found", out)
        self.assertIn("template track A", out)

    def test_doctor_warns_about_a_missing_font_by_name(self):
        self.run_cli("template", "import", str(self.src), "--track", "a")
        with mock.patch("jobinthebag.resume.docx_template.docx_fonts", return_value=(["Gill Sans MT", "Calibri"], set())), \
                mock.patch("jobinthebag.resume.docx_convert.installed_fonts", return_value={"calibri"}):
            code, out, _ = self.run_cli("doctor")
        self.assertIn("warn", out)
        self.assertIn("Gill Sans MT", out)
        self.assertNotIn("Calibri is not installed", out)


if __name__ == "__main__":
    unittest.main()
