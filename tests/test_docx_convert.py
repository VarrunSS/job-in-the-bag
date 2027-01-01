"""DOCX to PDF converters: choice, fallback, command lines and the Word safety rules. Subprocesses are mocked;
the two real conversions run only where the program is installed."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from jobinthebag.resume import docx_convert as dc
from jobinthebag.resume import render
from tests.resume_fixtures import EXAMPLE_DOCX, tiny_pdf


class FakeRun:
    """Stands in for subprocess.run. `script` maps a program-name fragment to a function(cmd) -> CompletedProcess."""

    def __init__(self, pages=1, soffice_ok=True, word_ok=True, word_timeout=False, running=None):
        self.calls: list[list[str]] = []
        self.pages, self.soffice_ok, self.word_ok, self.word_timeout = pages, soffice_ok, word_ok, word_timeout
        self.running = running

    def __call__(self, cmd, **kw):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        exe = os.path.basename(cmd[0]).lower()
        if exe.startswith("soffice") or exe.startswith("libreoffice"):
            if self.soffice_ok:
                out = Path(cmd[cmd.index("--outdir") + 1])
                (out / (Path(cmd[-1]).stem + ".pdf")).write_bytes(tiny_pdf(self.pages))
            return subprocess.CompletedProcess(cmd, 0 if self.soffice_ok else 1, "", "")
        if exe.startswith("powershell"):
            if self.word_timeout:
                pidfile = Path(cmd[cmd.index("-PidFile") + 1])
                pidfile.write_text("4242", encoding="utf-8")
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 0))
            if self.word_ok:
                Path(cmd[cmd.index("-OutPath") + 1]).write_bytes(tiny_pdf(self.pages))
            return subprocess.CompletedProcess(cmd, 0 if self.word_ok else 1, "", "boom" if not self.word_ok else "")
        if exe.startswith("tasklist"):
            return subprocess.CompletedProcess(cmd, 0, '"WINWORD.EXE","4242","Console","1","100 K"\n', "")
        return subprocess.CompletedProcess(cmd, 0, "", "")


def which_only(*names):
    return lambda n: f"/usr/bin/{n}" if n in names else None


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name).resolve()
        self.docx = self.dir / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, self.docx)
        self.pdf = self.dir / "r.pdf"

    def tearDown(self):
        self.tmp.cleanup()

    def convert(self, mode="auto", run=None, which=None, platform="win32", word=True, exists=None):
        run = run or FakeRun()
        res = dc.convert(self.docx, self.pdf, mode, runner=run, which=which or (lambda n: None),
                         exists=exists or (lambda p: False), env={}, platform=platform, word_probe=lambda: word)
        return res, run

    def test_libreoffice_is_tried_before_word(self):
        res, run = self.convert(which=which_only("soffice", "powershell"))
        self.assertEqual(res.converter, "libreoffice")
        self.assertTrue(self.pdf.is_file())
        self.assertFalse(any("powershell" in c[0] for c in run.calls))

    def test_the_libreoffice_command_line_uses_a_private_profile_and_the_output_folder(self):
        res, run = self.convert(which=which_only("soffice"))
        cmd = run.calls[0]
        self.assertEqual(cmd[1:3], ["--headless", "--norestore"])
        env = [c for c in cmd if c.startswith("-env:UserInstallation=file:///")]
        self.assertEqual(len(env), 1)
        self.assertIn("--convert-to", cmd)
        self.assertEqual(cmd[cmd.index("--convert-to") + 1], "pdf")
        self.assertEqual(cmd[cmd.index("--outdir") + 1], str(self.dir))
        self.assertNotIn(str(self.docx), cmd)   # a copy of it
        self.assertEqual(sorted(p.name for p in self.dir.glob("*.pdf")), ["r.pdf"])

    def test_libreoffice_is_found_in_the_standard_folders(self):
        env = {"ProgramFiles": r"C:\Program Files"}
        found = dc.find_libreoffice(lambda n: None, lambda p: p == r"C:\Program Files\LibreOffice\program\soffice.exe",
                                    env, "win32")
        self.assertEqual(found, r"C:\Program Files\LibreOffice\program\soffice.exe")
        mac = dc.find_libreoffice(lambda n: None, lambda p: p == "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                                  {}, "darwin")
        self.assertEqual(mac, "/Applications/LibreOffice.app/Contents/MacOS/soffice")
        linux = dc.find_libreoffice(lambda n: None, lambda p: p == "/usr/bin/libreoffice", {}, "linux")
        self.assertEqual(linux, "/usr/bin/libreoffice")
        self.assertIsNone(dc.find_libreoffice(lambda n: None, lambda p: False, {}, "linux"))

    def test_word_is_used_when_libreoffice_is_missing(self):
        res, run = self.convert(which=which_only("powershell"))
        self.assertEqual(res.converter, "word")
        self.assertTrue(self.pdf.is_file())

    def test_word_is_not_offered_off_windows_or_without_word(self):
        res, _ = self.convert(which=which_only("powershell"), platform="darwin")
        self.assertEqual(res.converter, "none")
        res, _ = self.convert(which=which_only("powershell"), word=False)
        self.assertEqual(res.converter, "none")
        res, _ = self.convert(which=lambda n: None)
        self.assertEqual(res.converter, "none")
        self.assertIsNone(res.pdf)
        self.assertTrue(res.note)

    def test_none_never_runs_anything(self):
        res, run = self.convert("none", which=which_only("soffice", "powershell"))
        self.assertEqual((res.converter, run.calls), ("none", []))

    def test_a_named_converter_is_the_only_one_tried(self):
        res, run = self.convert("word", which=which_only("soffice", "powershell"))
        self.assertEqual(res.converter, "word")
        self.assertFalse(any("soffice" in c[0] for c in run.calls))
        res, run = self.convert("libreoffice", which=which_only("powershell"))
        self.assertEqual(res.converter, "none")
        self.assertIn("LibreOffice", res.note)

    def test_auto_falls_back_to_word_when_libreoffice_fails(self):
        res, run = self.convert(run=FakeRun(soffice_ok=False), which=which_only("soffice", "powershell"))
        self.assertEqual(res.converter, "word")
        self.assertTrue(any("libreoffice" in t for t in res.tried))

    def test_every_converter_failing_gives_none_and_says_why(self):
        res, _ = self.convert(run=FakeRun(soffice_ok=False, word_ok=False), which=which_only("soffice", "powershell"))
        self.assertEqual(res.converter, "none")
        self.assertEqual(len(res.tried), 2)
        self.assertFalse(self.pdf.exists())

    def test_page_count_of_the_produced_pdf(self):
        res, _ = self.convert(run=FakeRun(pages=2), which=which_only("soffice"))
        self.assertEqual(render.count_pdf_pages(res.pdf), 2)


class WordSafetyTests(unittest.TestCase):
    """The PowerShell script is the part that touches the user's Word, so its rules are asserted in its text."""

    def test_the_script_opens_read_only_without_recent_files_and_closes_only_its_document(self):
        s = dc.WORD_SCRIPT
        self.assertIn("Get-Process -Name WINWORD", s)
        self.assertRegex(s, r"Documents\.Open\(\$InPath, \$false, \$true, \$false")
        self.assertIn("ExportAsFixedFormat($OutPath, 17, $false, 0, 0, 1, 1, 0, $true)", s)
        self.assertIn("$doc.Close([ref]0)", s)
        self.assertIn("$word.DisplayAlerts = 0", s)
        self.assertIn("try", s)
        self.assertIn("finally", s)

    def test_quit_only_a_word_this_run_started_and_only_with_no_documents_open(self):
        s = dc.WORD_SCRIPT
        i = s.index("$word.Quit(")
        guard = s[max(0, i - 220):i]
        self.assertIn("$weStarted", guard)
        self.assertIn("$word.Documents.Count -eq 0", guard)
        self.assertEqual(s.count("Quit("), 1)
        self.assertIn("$word.Quit([ref]0)", s)     # a bare 0 is refused by PowerShell COM and would leave Word running

    def test_paths_are_parameters_never_part_of_the_script_text(self):
        s = dc.WORD_SCRIPT
        self.assertIn("param(", s)
        self.assertIn("[string]$InPath", s)
        self.assertNotIn("{path}", s)
        self.assertNotIn("%s", s)

    def test_no_kill_by_name_anywhere(self):
        self.assertNotRegex(dc.WORD_SCRIPT, r"Stop-Process\s+-Name|taskkill\s+/IM|Get-Process[^|\n]*\|\s*Stop-Process")

    def test_paths_with_quotes_and_spaces_are_separate_arguments(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name).resolve() / "my docs 'x' & y"      # the temp folder is behind another name on macOS and some Windows
        d.mkdir()
        docx = d / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, docx)
        run = FakeRun()
        res = dc.convert(docx, d / "r.pdf", "word", runner=run, which=which_only("powershell"), exists=lambda p: False,
                         env={}, platform="win32", word_probe=lambda: True)
        self.assertEqual(res.converter, "word")
        cmd = run.calls[0]
        self.assertRegex(cmd[cmd.index("-InPath") + 1], r"resume-\d+-[0-9a-f]+\.docx$")   # a copy of it
        self.assertEqual(cmd[cmd.index("-OutPath") + 1], str(d / "r.pdf"))
        self.assertIn("-NonInteractive", cmd)
        script = Path(cmd[cmd.index("-File") + 1])
        self.assertNotIn(str(d), dc.WORD_SCRIPT)
        self.assertNotIn("my docs", script.name)

    def test_a_timeout_kills_only_the_word_this_run_started_and_by_pid(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        docx = Path(tmp.name).resolve() / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, docx)
        run = FakeRun(word_timeout=True)
        res = dc.convert(docx, Path(tmp.name).resolve() / "r.pdf", "word", runner=run, which=which_only("powershell"),
                         exists=lambda p: False, env={}, platform="win32", word_probe=lambda: True)
        self.assertEqual(res.converter, "none")
        self.assertIn("timed out", " ".join(res.tried))
        kills = [c for c in run.calls if os.path.basename(c[0]).lower().startswith("taskkill")]
        self.assertEqual(len(kills), 1)
        self.assertEqual(kills[0][1:], ["/PID", "4242", "/F"])
        self.assertNotIn("/IM", kills[0])

    def test_a_timeout_with_no_word_started_kills_nothing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        docx = Path(tmp.name).resolve() / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, docx)

        class Hang(FakeRun):
            def __call__(self, cmd, **kw):
                self.calls.append([str(c) for c in cmd])
                if os.path.basename(str(cmd[0])).lower().startswith("powershell"):
                    raise subprocess.TimeoutExpired(cmd, 1)
                return subprocess.CompletedProcess(cmd, 0, "", "")

        run = Hang()
        dc.convert(docx, Path(tmp.name).resolve() / "r.pdf", "word", runner=run, which=which_only("powershell"),
                   exists=lambda p: False, env={}, platform="win32", word_probe=lambda: True)
        self.assertFalse(any(os.path.basename(c[0]).lower().startswith("taskkill") for c in run.calls))


class FontTests(unittest.TestCase):
    def test_font_matching(self):
        installed = {"calibri", "georgia", "times new roman bold", "dejavu sans"}
        self.assertTrue(dc.font_installed("Calibri", installed))
        self.assertTrue(dc.font_installed("Times New Roman", installed))
        self.assertTrue(dc.font_installed("DejaVu Sans", installed))
        self.assertFalse(dc.font_installed("Gill Sans", installed))

    def test_missing_fonts_skip_embedded_ones(self):
        self.assertEqual(dc.missing_fonts(["Calibri", "Gill Sans", "Noto Sans Symbols"], {"Noto Sans Symbols"},
                                          {"calibri"}), ["Gill Sans"])

    def test_windows_registry_names_are_read(self):
        names = dc.parse_registry_font_names(["Calibri (TrueType)", "Georgia Bold (TrueType)", "Segoe UI Semibold (TrueType)"])
        self.assertEqual(names, {"calibri", "georgia bold", "segoe ui semibold"})


@unittest.skipUnless(sys.platform == "win32" and dc.word_installed(), "Word is not installed here")
class RealWordTests(unittest.TestCase):
    def none_left(self, before):
        """No Word of ours is left running. It takes a moment to close."""
        end = time.monotonic() + 15
        while dc.word_pids() - before and time.monotonic() < end:
            time.sleep(0.3)
        self.assertEqual(dc.word_pids() - before, set())

    def test_two_at_once_leave_no_word_behind(self):
        before = dc.word_pids()
        with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(3) as pool:
            for n in range(3):
                shutil.copyfile(EXAMPLE_DOCX, Path(t) / f"{n}.docx")
            done = list(pool.map(lambda n: dc.convert(Path(t) / f"{n}.docx", Path(t) / f"{n}.pdf", "word"), range(3)))
        self.assertEqual([r.converter for r in done], ["word"] * 3, [r.tried for r in done])
        self.none_left(before)

    def test_a_word_the_user_opens_in_the_same_second_is_theirs(self):
        """Stands in for it with a second process of the same name in the list, which was not started for automation."""
        before = dc.word_pids()
        with tempfile.TemporaryDirectory() as t:
            shutil.copyfile(EXAMPLE_DOCX, Path(t) / "r.docx")
            theirs = "$now = @($now) + $PID\n    $mine = @($now |"      # this PowerShell: new, and not /Automation
            script = dc.WORD_SCRIPT.replace("$mine = @($now |", theirs, 1)
            self.assertNotEqual(script, dc.WORD_SCRIPT)
            with mock.patch.object(dc, "WORD_SCRIPT", script):
                self.assertEqual(dc.convert(Path(t) / "r.docx", Path(t) / "r.pdf", "word").converter, "word")
        self.none_left(before)

    def test_word_converts_the_example(self):
        before = dc.word_pids()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        docx = Path(tmp.name).resolve() / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, docx)
        res = dc.convert(docx, Path(tmp.name).resolve() / "r.pdf", "word")
        self.assertEqual(res.converter, "word", res.tried)
        self.assertGreaterEqual(render.count_pdf_pages(res.pdf), 1)
        self.assertTrue(res.pdf.read_bytes().startswith(b"%PDF"))
        self.none_left(before)


@unittest.skipUnless(dc.find_libreoffice(), "LibreOffice is not installed here")
class RealLibreOfficeTests(unittest.TestCase):
    def test_libreoffice_converts_the_example(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        docx = Path(tmp.name).resolve() / "r.docx"
        shutil.copyfile(EXAMPLE_DOCX, docx)
        res = dc.convert(docx, Path(tmp.name).resolve() / "r.pdf", "libreoffice")
        self.assertEqual(res.converter, "libreoffice", res.tried)
        self.assertGreaterEqual(render.count_pdf_pages(res.pdf), 1)


if __name__ == "__main__":
    unittest.main()
