import copy
import re
import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from jobinthebag.resume import build, look, render, tracer
from tests.resume_fixtures import FakeRunner, browser_found, load_example, long_resume, nothing_found, tiny_pdf


class RenderCase(unittest.TestCase):
    def setUp(self):
        track, bullets, self.facts, plan, _ = load_example()
        self.resume = build.build_resume(track, plan, bullets)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def files(self, runner, which=browser_found, renderer="auto", **kw):
        return render.render_files(self.resume, self.dir / "out", "Resume_Test.pdf", renderer=renderer,
                                   runner=runner, which=which, exists=lambda p: False, env={}, **kw)


class HtmlTests(RenderCase):
    def test_template_output_is_ats_friendly(self):
        h = render.render_html(self.resume)
        self.assertTrue(h.startswith("<!DOCTYPE html>"))
        self.assertIn("<h1>Sam Example</h1>", h)
        for heading in ("Summary", "Core Skills", "Experience", "Projects", "Education &amp; Training"):
            self.assertIn(f"<h2>{heading}</h2>", h)      # the example track sets meta.labels
        self.assertEqual(h.count("<h1>"), 1)
        self.assertNotIn("<table", h)
        self.assertNotIn("<img", h)
        self.assertNotIn("http-equiv", h)
        self.assertRegex(h, r"@page \{ size: A4;")
        self.assertIn("Senior Software Engineer | Examplecorp", h)
        self.assertIn("Mar 2022 to Present | London", h)
        self.assertIn("<li>Built event-driven order processing", h)
        self.assertNotIn("$", re.sub(r"[£$]\d", "", h))      # no unfilled template placeholder
        self.assertNotIn("\u2013", h)
        self.assertNotIn("\u2014", h)

    def test_letter_paper(self):
        self.assertIn("size: Letter;", render.render_html(self.resume, "Letter"))

    def test_every_value_is_escaped(self):
        r = copy.deepcopy(self.resume)
        evil = '<script>alert("x")</script> & <b>bold</b>'
        r["basics"]["name"] = evil
        r["basics"]["label"] = evil
        r["basics"]["summary"] = evil
        r["basics"]["url"] = 'javascript:alert(1)" onmouseover="x'
        r["skills"][0]["name"] = evil
        r["skills"][0]["keywords"] = [evil]
        r["work"][0]["position"] = evil
        r["work"][0]["name"] = evil
        r["work"][0]["highlights"] = [evil]
        r["projects"][0]["name"] = evil
        r["education"][0]["institution"] = evil
        h = render.render_html(r)
        self.assertNotIn("<script", h)
        self.assertNotIn("<b>", h)
        self.assertNotIn('onmouseover="x', h)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &lt;b&gt;bold&lt;/b&gt;", h)
        self.assertNotIn('href="javascript', h)       # unsafe links are shown as text, not linked

    def test_safe_links_are_linked(self):
        h = render.render_html(self.resume)
        self.assertIn('<a href="mailto:sam@example.com">sam@example.com</a>', h)
        self.assertIn('<a href="https://example.com/sam">https://example.com/sam</a>', h)

    def test_optional_sections_can_be_missing(self):
        r = copy.deepcopy(self.resume)
        for k in ("projects", "education", "skills"):
            r.pop(k)
        r["basics"].pop("phone")
        h = render.render_html(r)
        self.assertNotIn("<h2>Projects</h2>", h)
        self.assertNotIn("<h2>Skills</h2>", h)
        self.assertIn("<h2>Experience</h2>", h)

    def test_dates(self):
        self.assertEqual(render.fmt_date("2022-03"), "Mar 2022")
        self.assertEqual(render.fmt_date("2019"), "2019")
        self.assertEqual(render.fmt_date(""), "")
        self.assertEqual(render.date_range({"startDate": "2022-03"}), "Mar 2022 to Present")
        self.assertEqual(render.date_range({"startDate": "2019-06", "endDate": "2022-02"}), "Jun 2019 to Feb 2022")
        self.assertEqual(render.date_range({"startDate": "2012", "endDate": "2016"}, current_word=""), "2012 to 2016")

    def test_text_version(self):
        t = render.render_text(self.resume)
        self.assertTrue(t.startswith("SAM EXAMPLE\n"))
        self.assertIn("EXPERIENCE\nSenior Software Engineer, Examplecorp (Mar 2022 to Present)\nClient: a national retailer.", t)
        self.assertIn("Backend: C#, .NET 8", t)
        self.assertNotIn("\u2014", t)

    def test_other_sections_print_last_in_every_format(self):
        track, bullets, _, plan, _ = load_example()
        track["sections"] = [{"name": "Awards & more", "lines": ["Best <b>tool</b>", "Second"]}]
        r = build.build_resume(track, plan, bullets)
        self.assertRegex(render.render_html(r), r"(?s)<h2>Education.*<h2>Awards &amp; more</h2>\n<p>Best &lt;b&gt;tool&lt;/b&gt;</p>\n<p>Second</p>")
        self.assertTrue(render.render_text(r).endswith("\n\nAWARDS & MORE\nBest <b>tool</b>\nSecond\n"))
        self.assertIn('#"Awards & more"', render.render_typst(r))
        self.assertIn('#"Best <b>tool</b>"', render.render_typst(r))
        self.assertGreater(tracer.estimate_pages(r), tracer.estimate_pages(self.resume))
        changed = copy.deepcopy(r)
        changed["sections"][0]["lines"].pop()
        self.assertNotEqual(tracer.fixed_parts(changed), tracer.fixed_parts(track))   # a plan cannot change them

    def headings(self, resume):
        """The section headings of each of the three outputs, in order."""
        page = re.findall(r"<h2>(.*?)</h2>", render.render_html(resume))
        typst = re.findall(r'#heading\(level: 2\)\[#"(.*?)"\]', render.render_typst(resume))
        lines = render.render_text(resume).split("\n")
        return page, typst, [n for line in lines for n in page if line == n.upper()]

    def test_the_order_is_the_same_in_all_three(self):
        r = {**self.resume, "education": [{"institution": "Example University"}], "projects": [{"name": "Planner"}],
             "sections": [{"name": "Languages", "lines": ["French"]}, {"name": "Awards", "lines": ["One"]}],
             "meta": {"order": ["summary", "section:Awards", "experience", "gone", "projects", "skills"]}}
        want = ["Summary", "Awards", "Experience", "Projects", "Skills", "Education", "Languages"]
        for got in self.headings(r):
            self.assertEqual(got, want)
        self.assertEqual(render.section_keys(r), ["summary", "section:Awards", "experience", "projects", "skills", "education",
                                                  "section:Languages"])

    def test_naming_the_usual_order_changes_nothing(self):
        r = {**self.resume, "sections": [{"name": "Languages", "lines": ["French"]}]}
        named = {**r, "meta": {**r.get("meta", {}), "order": render.section_keys(r)}}
        for f in (render.render_html, render.render_text, render.render_typst):
            self.assertEqual(f(r), f(named))

    def test_two_sections_with_one_name_both_print(self):
        r = {**self.resume, "sections": [{"name": "Awards", "lines": ["One"]}, {"name": "Languages", "lines": ["French"]},
                                        {"name": "Awards", "lines": ["Two"]}], "meta": {"order": ["section:Awards"]}}
        for got in self.headings(r):
            self.assertEqual((got[:2], got[-1]), (["Awards", "Awards"], "Languages"))

    def test_file_stem_is_name_resume_without_company_or_role(self):
        self.assertEqual(render.file_stem(self.resume), "SamExample_Resume")
        self.assertEqual(render.file_stem({"basics": {"name": "Jane Q Doe"}}), "JaneQDoe_Resume")
        self.assertEqual(render.file_stem({"basics": {"name": "Ana-Lu O'Neil"}}), "AnaLuONeil_Resume")
        self.assertEqual(render.file_stem({"basics": {}}), "Resume")

    def test_file_stem_override(self):
        self.assertEqual(render.file_stem(self.resume, "JaneQDoe_Resume"), "JaneQDoe_Resume")
        self.assertEqual(render.file_stem(self.resume, "My CV 2026.pdf"), "My_CV_2026")
        self.assertEqual(render.file_stem(self.resume, "../../etc/x"), "etc_x")
        self.assertEqual(render.file_stem(self.resume, "  ...  "), "SamExample_Resume")

    def test_typst_source_escapes_text(self):
        r = copy.deepcopy(self.resume)
        r["basics"]["summary"] = 'Uses #raw and "quotes" and \\ and $math$ and *stars*'
        src = render.render_typst(r, "Letter")
        self.assertIn('paper: "us-letter"', src)
        self.assertIn('#"Uses #raw and \\"quotes\\" and \\\\ and $math$ and *stars*"', src)
        self.assertIn("- #\"Built event-driven", src)
        self.assertNotIn("$body", src)


class PageCountTests(unittest.TestCase):
    def test_tiny_pdf(self):
        for n in (1, 2, 5):
            self.assertEqual(render.count_pdf_pages(tiny_pdf(n)), n)

    def test_pages_object_is_not_a_page(self):
        self.assertEqual(render.count_pdf_pages(b"<< /Type /Pages /Count 9 >> << /Type/Page >>"), 1)

    def test_page_in_a_compressed_stream(self):
        inner = b"<< /Type /Page >> << /Type /Page >> << /Type /Pages >>"
        data = b"%PDF-1.5\nstream\n" + zlib.compress(inner) + b"\nendstream\n%%EOF"
        self.assertEqual(render.count_pdf_pages(data), 2)

    def test_pages_in_an_object_stream_are_added_to_the_plain_ones(self):
        inner = b"<< /Type /Page /Parent 2 0 R >> << /Type /Page /Parent 2 0 R >>"
        data = (b"%PDF-1.7\n1 0 obj\n<< /Type /Page /Parent 2 0 R >>\nendobj\n"
                b"5 0 obj\n<</Type/ObjStm/N 2/First 10/Filter/FlateDecode/Length 99>>\nstream\n"
                + zlib.compress(inner) + b"\nendstream\nendobj\n%%EOF")
        self.assertEqual(render.count_pdf_pages(data), 3)

    def test_content_streams_that_mention_page_are_not_counted_when_pages_are_visible(self):
        decoy = zlib.compress(b"(/Type /Page) Tj (/Type /Page) Tj")
        data = tiny_pdf(2) + b"7 0 obj\n<</Length 9>>\nstream\n" + decoy + b"\nendstream\nendobj\n"
        self.assertEqual(render.count_pdf_pages(data), 2)

    def test_the_root_page_tree_count_is_the_fallback(self):
        self.assertEqual(render.count_pdf_pages(b"<< /Type /Pages /Kids [3 0 R] /Count 4 >>"), 4)
        self.assertEqual(render.count_pdf_pages(b"<< /Type /Pages /Parent 2 0 R /Count 4 >>"), 0)

    def test_not_a_pdf(self):
        self.assertEqual(render.count_pdf_pages(b"hello"), 0)

    def test_reads_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.pdf"
            p.write_bytes(tiny_pdf(3))
            self.assertEqual(render.count_pdf_pages(p), 3)
            self.assertEqual(render.count_pdf_pages(str(p)), 3)


class FindTests(unittest.TestCase):
    def test_which_wins(self):
        self.assertEqual(render.find_chromium(which=lambda n: "/x/chrome" if n == "google-chrome" else None,
                                              exists=lambda p: False, env={}), "/x/chrome")

    def test_windows_install_paths(self):
        env = {"ProgramFiles(x86)": r"C:\Program Files (x86)", "LocalAppData": r"D:\Apps"}
        edge = str(Path(r"C:\Program Files (x86)") / "Microsoft" / "Edge" / "Application" / "msedge.exe")
        got = render.find_chromium(which=nothing_found, exists=lambda p: p == edge, env=env)
        self.assertEqual(got, edge)

    def test_linux_and_mac_paths(self):
        self.assertEqual(render.find_chromium(nothing_found, lambda p: p == "/snap/bin/chromium", {}),
                         "/snap/bin/chromium")
        mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        self.assertEqual(render.find_chromium(nothing_found, lambda p: p == mac, {}), mac)

    def test_none(self):
        self.assertIsNone(render.find_chromium(nothing_found, lambda p: False, {}))
        self.assertIsNone(render.find_typst(nothing_found))


class RendererSelection(RenderCase):
    def test_chromium_first_with_safe_flags(self):
        runner = FakeRunner(pages=2)
        res = self.files(runner)
        self.assertEqual((res.renderer, res.pages), ("chromium", 2))
        self.assertEqual(res.pdf_path, self.dir / "out" / "Resume_Test.pdf")
        self.assertTrue(res.html_path.is_file())
        cmd = runner.calls[0]
        self.assertEqual(cmd[0], "/usr/bin/chromium")
        for flag in ("--headless", "--disable-gpu", "--no-pdf-header-footer"):
            self.assertIn(flag, cmd)
        self.assertTrue(any(a.startswith("--user-data-dir=") for a in cmd))
        self.assertTrue(any(a == f"--print-to-pdf={res.pdf_path}" for a in cmd))
        url = cmd[-1]
        self.assertTrue(url.startswith("file://"))
        self.assertTrue(url.endswith("resume.html"))
        self.assertFalse(any("http://" in a or "https://" in a for a in cmd))
        self.assertEqual(len(runner.calls), 1)

    def test_temporary_profile_is_not_the_users(self):
        runner = FakeRunner()
        self.files(runner)
        udd = next(a for a in runner.calls[0] if a.startswith("--user-data-dir=")).split("=", 1)[1]
        self.assertIn("jobinthebag-browser-", udd)
        self.assertFalse(Path(udd).exists())          # removed afterwards

    def test_typst_when_no_browser(self):
        runner = FakeRunner()
        res = self.files(runner, which=lambda n: "/usr/bin/typst" if n == "typst" else None)
        self.assertEqual(res.renderer, "typst")
        self.assertEqual(runner.calls[0][:2], ["/usr/bin/typst", "compile"])
        self.assertTrue((self.dir / "out" / "resume.typ").is_file())
        self.assertIn("chromium: no Chrome", res.tried[0])

    def test_typst_when_the_browser_fails(self):
        class Flaky(FakeRunner):
            def __call__(self, cmd, **kw):
                if cmd[0].endswith("chromium"):
                    self.calls.append(list(cmd))
                    return subprocess.CompletedProcess(cmd, 1, "", "boom")
                return super().__call__(cmd, **kw)
        runner = Flaky()
        res = self.files(runner, which=lambda n: "/usr/bin/" + n if n in ("chromium", "typst") else None)
        self.assertEqual(res.renderer, "typst")
        self.assertIn("exited with code 1", res.tried[0])

    def test_html_only_when_nothing_is_found(self):
        runner = FakeRunner()
        res = self.files(runner, which=nothing_found)
        self.assertEqual(res.renderer, "html")
        self.assertIsNone(res.pdf_path)
        self.assertEqual(runner.calls, [])
        self.assertIn("print it to PDF", res.note)
        self.assertTrue(res.html_path.is_file())

    def test_forced_renderers(self):
        runner = FakeRunner()
        res = self.files(runner, renderer="html")
        self.assertEqual((res.renderer, runner.calls), ("html", []))
        res = self.files(runner, which=lambda n: "/usr/bin/typst" if n == "typst" else None, renderer="chromium")
        self.assertEqual(res.renderer, "html")        # forced chromium does not fall back to typst
        self.assertEqual(runner.calls, [])
        res = self.files(runner, renderer="typst", which=lambda n: "/usr/bin/typst" if n == "typst" else None)
        self.assertEqual(res.renderer, "typst")

    def test_a_program_that_writes_no_pdf_is_a_failure(self):
        res = self.files(FakeRunner(write=False))
        self.assertEqual(res.renderer, "html")
        self.assertIn("wrote no PDF", res.note)

    def test_timeout_with_a_pdf_written_counts_as_success(self):
        class Slow(FakeRunner):
            def __call__(self, cmd, **kw):
                super().__call__(cmd, **kw)
                raise subprocess.TimeoutExpired(cmd, 1)
        self.assertEqual(self.files(Slow()).renderer, "chromium")

    def test_timeout_without_a_pdf_is_a_failure(self):
        class Hang(FakeRunner):
            def __call__(self, cmd, **kw):
                raise subprocess.TimeoutExpired(cmd, 1)
        res = self.files(Hang())
        self.assertEqual(res.renderer, "html")
        self.assertIn("timed out", res.note)

    def test_stale_pdf_is_removed_before_rendering(self):
        out = self.dir / "out"
        out.mkdir()
        (out / "Resume_Test.pdf").write_bytes(tiny_pdf(9))
        res = self.files(FakeRunner(write=False))
        self.assertIsNone(res.pdf_path)
        self.assertFalse((out / "Resume_Test.pdf").exists())


class PageBreakTests(unittest.TestCase):
    """A 2-page resume must break cleanly: no heading, dates or summary line left alone at a page end."""

    def css(self):
        return render.render_html(long_resume())

    def rule(self, h, selector):
        """The declarations of every CSS rule whose selector list includes `selector`, joined."""
        css = h[h.index("<style>"):h.index("</style>")]
        found = [body for sels, body in re.findall(r"([^{}]+)\{([^}]*)\}", css)
                 if selector in [x.strip() for x in sels.split(",")]]
        self.assertTrue(found, f"no CSS rule for {selector}")
        return " ".join(found)

    def test_headings_and_the_lines_under_them_keep_with_next(self):
        h = self.css()
        for sel in ("h2", "h3", ".meta", ".role-summary", ".desc"):
            self.assertIn("break-after: avoid", self.rule(h, sel), sel)

    def test_each_bullet_stays_whole_and_the_tech_stack_stays_with_them(self):
        h = self.css()
        self.assertIn("break-inside: avoid", self.rule(h, "li"))
        self.assertIn("break-before: avoid", self.rule(h, ".techstack"))
        self.assertIn("orphans: 2", self.rule(h, "p"))

    def test_the_old_prefixes_are_there_too(self):
        h = self.css()
        self.assertIn("page-break-after: avoid", self.rule(h, "h3"))
        self.assertIn("page-break-inside: avoid", self.rule(h, "li"))

    def test_fixture_has_about_24_bullets(self):
        r = long_resume()
        self.assertEqual(sum(len(w["highlights"]) for w in r["work"]), 24)

    def test_estimate_grows_with_the_new_lines(self):
        r = long_resume()
        r["basics"].pop("rightToWork")
        for w in r["work"]:
            w.pop("summary", None)
            w.pop("techStack", None)
        base = tracer.estimate_pages(r)
        r["basics"]["rightToWork"] = "Authorised to work in the UK without sponsorship."
        r["work"][0]["summary"] = ["Client: a retailer.", "Team of six engineers on a platform rebuild."]
        r["work"][0]["techStack"] = ["C#", ".NET 8", "Angular", "SQL Server", "Azure", "Docker"]
        self.assertGreater(tracer.estimate_pages(r), base)


@unittest.skipUnless(render.find_chromium(), "needs Chrome, Edge or Chromium on this machine")
class RealRendererTests(unittest.TestCase):
    """Real browser output against the estimate. The browser gives whole pages and the estimate a fraction,
    so the estimate is checked where the browser changes from N to N+1 pages: it must be within 0.5 of N."""

    def pdf(self, resume, folder):
        res = render.render_files(resume, Path(folder), "r.pdf", renderer="chromium")
        self.assertEqual(res.renderer, "chromium", res.note)
        return res

    def pages(self, resume):
        with tempfile.TemporaryDirectory() as d:
            return self.pdf(resume, d).pages

    def test_example_resume_is_one_page(self):
        track, bullets, facts, plan, _ = load_example()
        r = build.build_resume(track, plan, bullets)
        with tempfile.TemporaryDirectory() as d:
            res = render.render_files(r, Path(d), "r.pdf", renderer="chromium", look=tracer.settled(r, "A4", look.DEFAULT))
        self.assertEqual(res.pages, 1)
        self.assertLessEqual(tracer.estimate_pages(r), 1.5)

    def test_about_24_bullets_makes_two_pages(self):
        r = long_resume()
        self.assertEqual(self.pages(r), 2)
        est = tracer.estimate_pages(r)
        self.assertTrue(1.0 < est <= 2.0, est)

    def test_boundaries_match_the_estimate_within_half_a_page(self):
        for n in (1, 2):
            flip = None
            for per_role in range(2, 30):
                r = long_resume(bullets_per_role=per_role)
                if self.pages(r) > n:
                    flip = tracer.estimate_pages(r)
                    break
            self.assertIsNotNone(flip)
            self.assertLessEqual(abs(flip - n), 0.5, f"browser goes from {n} to {n + 1} pages at estimate {flip:.2f}")


@unittest.skipUnless(render.find_chromium() and shutil.which("pdftotext"),
                     "needs Chrome, Edge or Chromium and pdftotext on this machine")
class PdfBreakTests(unittest.TestCase):
    """Read the real PDF: no page may end on a role heading, its dates, its summary lines or a project intro."""

    def last_lines(self, resume):
        with tempfile.TemporaryDirectory() as d:
            res = render.render_files(resume, Path(d), "r.pdf", renderer="chromium")
            self.assertEqual(res.renderer, "chromium", res.note)
            out = subprocess.run(["pdftotext", "-layout", str(res.pdf_path), "-"], capture_output=True,
                                 text=True, encoding="utf-8").stdout
        pages = [p for p in out.split("\f") if p.strip()]
        return [[ln.strip() for ln in p.splitlines() if ln.strip()][-1] for p in pages]

    def never_last(self, resume):
        out = []
        for w in resume["work"]:
            out += [f"{w['position']}, {w['name']}", render.date_range(w), *render.summary_lines(w)]
        for p in resume.get("projects", []):
            out += [p["name"], p.get("description", "")]
        return [x[:30] for x in out if x]

    def test_no_page_ends_on_a_heading_or_the_lines_that_belong_to_it(self):
        for per_role in (3, 5, 7, 9, 11, 13):
            r = long_resume(bullets_per_role=per_role)
            bad = self.never_last(r)
            for last in self.last_lines(r)[:-1]:
                self.assertFalse(any(last.startswith(b) for b in bad), f"{per_role} bullets per role: {last!r}")


if __name__ == "__main__":
    unittest.main()
