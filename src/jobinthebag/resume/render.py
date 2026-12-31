"""Render a resume.json to HTML, to a text version for the critic, and to PDF with a local program.

PDF order: a Chromium-based browser in headless mode (Chrome, Edge, Chromium), then typst, then HTML only.
The browser is only ever pointed at the local HTML file (a file:// URL); it never opens a network address.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any

from jobinthebag.resume.base import SECTION
from jobinthebag.resume.look import DEFAULT, Look, right_to_work

TEMPLATES = Path(__file__).resolve().parent.parent / "data" / "templates"
SECTION_LABELS = {"summary": "Summary", "skills": "Skills", "experience": "Experience",
                  "projects": "Projects", "education": "Education"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
CHROMIUM_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome",
                  "msedge", "microsoft-edge")
RENDER_TIMEOUT = 120


# ---------------------------------------------------------------- small helpers

def fmt_date(value: str | None) -> str:
    """2022-03 -> Mar 2022, 2022 -> 2022, empty -> empty."""
    if not value:
        return ""
    parts = value.split("-")
    if len(parts) >= 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= 12:
        return f"{MONTHS[int(parts[1]) - 1]} {parts[0]}"
    return parts[0]


def date_range(item: dict[str, Any], current_word: str = "Present") -> str:
    start = fmt_date(item.get("startDate"))
    end = fmt_date(item.get("endDate")) or (current_word if start else "")
    return f"{start} to {end}" if start and end else (start or end)


def contact_items(basics: dict[str, Any]) -> list[tuple[str, str]]:
    """(text, link) pairs; link is empty when the item is not a link."""
    out: list[tuple[str, str]] = []
    loc = basics.get("location") or {}
    place = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("countryCode")) if x)
    if place:
        out.append((place, ""))
    if basics.get("email"):
        out.append((basics["email"], "mailto:" + basics["email"]))
    if basics.get("phone"):
        out.append((basics["phone"], ""))
    if basics.get("url"):
        out.append((basics["url"], basics["url"]))
    for p in basics.get("profiles", []):
        if p.get("url"):
            out.append((p["url"], p["url"]))
    return out


def section_label(resume: dict[str, Any], key: str) -> str:
    """The heading of a section: meta.labels[key] from the track, else the default."""
    labels = (resume.get("meta") or {}).get("labels") or {}
    value = labels.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else SECTION_LABELS[key]


def _place(resume: dict[str, Any]) -> Callable[[str], int]:
    """Where a section goes: its place in meta.order, and after all of those when the order does not name it."""
    order = (resume.get("meta") or {}).get("order") or []
    return lambda key: order.index(key) if key in order else len(order)


def _arranged(resume: dict[str, Any], pieces: list[tuple[str, Any]]) -> list[Any]:
    """The pieces of (section key, piece) in the user's order. Pieces the order does not name keep theirs."""
    place = _place(resume)
    return [piece for _, piece in sorted(pieces, key=lambda p: place(p[0]))]


def section_keys(resume: dict[str, Any]) -> list[str]:
    """The keys of the sections the resume has, in the order they print."""
    keys = ["summary", "skills", "experience", *(k for k in ("projects", "education") if resume.get(k)),
            *(SECTION + s["name"] for s in resume.get("sections", []))]
    return sorted(dict.fromkeys(keys), key=_place(resume))


def summary_lines(work: dict[str, Any]) -> list[str]:
    """work[].summary as lines: it is one string or a list of strings."""
    value = work.get("summary")
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [v for v in value or [] if isinstance(v, str) and v.strip()]


def tech_stack_text(work: dict[str, Any]) -> str:
    items = [t for t in work.get("techStack") or [] if isinstance(t, str) and t.strip()]
    return ", ".join(items)


def _safe_link(url: str) -> bool:
    return url.lower().startswith(("http://", "https://", "mailto:"))


def file_stem(resume: dict[str, Any], file_name: str = "") -> str:
    """The exported file name without extension. It never names the company or the role, so the file
    does not show it was tailored: `[export] file_name` when set, else `<Name>_Resume` (`SamExample_Resume`)."""
    custom = re.sub(r"\.(pdf|docx|html)$", "", (file_name or "").strip(), flags=re.I)
    custom = re.sub(r"[^A-Za-z0-9_-]+", "_", custom).strip("_-.")[:80].strip("_-")
    if custom:
        return custom
    name = re.sub(r"[^A-Za-z0-9]+", "", str(resume.get("basics", {}).get("name", "") or ""))[:40]
    return f"{name}_Resume" if name else "Resume"


# ---------------------------------------------------------------- HTML

def _e(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _ul(items: list[str]) -> str:
    return "<ul>\n" + "".join(f"<li>{_e(i)}</li>\n" for i in items) + "</ul>\n" if items else ""


def job_rows(resume: dict[str, Any]) -> list[tuple[str, str]]:
    """(title, dates and place) of every job."""
    return [(f"{w['position']} | {w['name']}", " | ".join(x for x in (date_range(w), w.get("location", "")) if x)) for w in resume.get("work", [])]


def study_rows(resume: dict[str, Any]) -> list[tuple[str, str]]:
    return [(", ".join(x for x in (" ".join(y for y in (ed.get("studyType"), ed.get("area")) if y), ed["institution"]) if x),
             date_range(ed, current_word="")) for ed in resume.get("education", [])]


def _head(row: tuple[str, str], beside: bool) -> str:
    """The title of a job or a degree, with its dates on the right or on a line below."""
    title, dates = row
    if beside:
        return f'<h3 class="row"><span>{_e(title)}</span>\t<span class="when">{_e(dates)}</span></h3>\n' if dates else f"<h3>{_e(title)}</h3>\n"
    return f"<h3>{_e(title)}</h3>\n" + (f'<p class="meta">{_e(dates)}</p>\n' if dates else "")


def render_html(resume: dict[str, Any], paper: str = "A4", look: Look = DEFAULT, title: str = "") -> str:
    """The resume as one HTML page. Every value is escaped; the page links to nothing external."""
    b = resume.get("basics", {})
    contact = []
    for text, link in contact_items(b):
        contact.append(f'<a href="{_e(link)}">{_e(text)}</a>' if link and _safe_link(link) else _e(text))
    secs: list[tuple[str, str]] = []
    lab = lambda key: _e(section_label(resume, key))      # noqa: E731
    if b.get("summary"):
        secs.append(("summary", f"<section>\n<h2>{lab('summary')}</h2>\n<p>{_e(b['summary'])}</p>\n</section>\n"))
    if resume.get("skills"):
        rows = "<ul>\n" + "".join(f"<li><strong>{_e(s['name'])}:</strong> {_e(', '.join(s['keywords']))}</li>\n"
                                  for s in resume["skills"]) + "</ul>\n"
        secs.append(("skills", f'<section class="skills">\n<h2>{lab("skills")}</h2>\n{rows}</section>\n'))
    if resume.get("work"):
        arts, jobs = "", job_rows(resume)
        beside = look.beside(jobs, paper)
        for w, row in zip(resume["work"], jobs, strict=True):
            stack = tech_stack_text(w)
            arts += ("<article>\n" + _head(row, beside)
                     + "".join(f'<p class="role-summary">{_e(t)}</p>\n' for t in summary_lines(w))
                     + _ul(w.get("highlights", []))
                     + (f'<p class="techstack"><strong>Tech stack:</strong> {_e(stack)}</p>\n' if stack else "")
                     + "</article>\n")
        secs.append(("experience", f"<section>\n<h2>{lab('experience')}</h2>\n{arts}</section>\n"))
    if resume.get("projects"):
        arts = ""
        for p in resume["projects"]:
            arts += f"<article>\n<h3>{_e(p['name'])}</h3>\n"
            if p.get("description"):
                arts += f'<p class="desc">{_e(p["description"])}</p>\n'
            arts += _ul(p.get("highlights", [])) + "</article>\n"
        secs.append(("projects", f"<section>\n<h2>{lab('projects')}</h2>\n{arts}</section>\n"))
    if resume.get("education"):
        rows = study_rows(resume)
        arts = "".join(f"<article>\n{_head(row, look.beside(rows, paper))}</article>\n" for row in rows)
        secs.append(("education", f"<section>\n<h2>{lab('education')}</h2>\n{arts}</section>\n"))
    for s in resume.get("sections", []):   # certifications, languages and the like, printed as the user wrote them
        secs.append((SECTION + s["name"], f"<section>\n<h2>{_e(s['name'])}</h2>\n"
                     + "".join(f"<p>{_e(t)}</p>\n" for t in s["lines"]) + "</section>\n"))
    title = title or f"Resume {b.get('name', '')}".strip()
    right = "".join(f"<strong>{_e(t)}</strong>" if bold else _e(t) for t, bold in right_to_work(b.get("rightToWork") or ""))
    return Template((TEMPLATES / "resume.html").read_text(encoding="utf-8")).safe_substitute(
        title=_e(title), paper=_e(paper), margins=f"{look.sheet.top_mm:g}mm {look.sheet.side_mm:g}mm", look=look.css(), name=_e(b.get("name", "")),
        label=f'<p class="headline">{_e(b["label"])}</p>\n' if b.get("label") else "",
        contact=(f'<p class="contact">{" | ".join(contact)}</p>\n' if contact else "")
        + (f'<p class="rtw">{right}</p>\n' if b.get("rightToWork") else ""),
        sections="".join(_arranged(resume, secs)))


# ---------------------------------------------------------------- plain text for the critic

def render_text(resume: dict[str, Any]) -> str:
    """The resume as plain text: what a reader or an applicant tracking system would see."""
    b = resume.get("basics", {})
    out = [b.get("name", "").upper(), b.get("label", ""), " | ".join(t for t, _ in contact_items(b))]
    if b.get("rightToWork"):
        out.append(b["rightToWork"])
    up = lambda key: section_label(resume, key).upper()      # noqa: E731
    secs = [("summary", [up("summary"), b.get("summary", ""), ""]),
            ("skills", [up("skills"), *(f"{s['name']}: {', '.join(s['keywords'])}" for s in resume.get("skills", [])), ""])]
    jobs = [up("experience")]
    for w in resume.get("work", []):
        jobs.append(f"{w['position']}, {w['name']} ({date_range(w)})")
        jobs += summary_lines(w)
        jobs += [f"- {h}" for h in w.get("highlights", [])]
        if tech_stack_text(w):
            jobs.append("Tech stack: " + tech_stack_text(w))
        jobs.append("")
    secs.append(("experience", jobs))
    if resume.get("projects"):
        lines = [up("projects")]
        for p in resume["projects"]:
            lines.append(p["name"] + (": " + p["description"] if p.get("description") else ""))
            lines += [f"- {h}" for h in p.get("highlights", [])]
        secs.append(("projects", [*lines, ""]))
    if resume.get("education"):
        secs.append(("education", [up("education"), *(f"{ed.get('studyType', '')} {ed.get('area', '')}, {ed['institution']}".strip()
                                                      for ed in resume["education"]), ""]))
    secs += [(SECTION + s["name"], [s["name"].upper(), *s["lines"], ""]) for s in resume.get("sections", [])]
    out += ["", *(line for lines in _arranged(resume, secs) for line in lines)]
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- typst

def _ts(s: Any) -> str:
    """A Typst string shown as text (#"..."), so nothing in it is read as markup."""
    s = str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
    return f'"{s}"'


def render_typst(resume: dict[str, Any], paper: str = "A4", look: Look = DEFAULT, title: str = "") -> str:
    b = resume.get("basics", {})
    body = [f'#heading(level: 1)[#{_ts(b.get("name", ""))}]']
    if b.get("label"):
        body.append(f'#text(weight: "bold")[#{_ts(b["label"])}]')
    items = " | ".join(t for t, _ in contact_items(b))
    if items:
        body.append(f"#{_ts(items)}")
    if b.get("rightToWork"):
        body.append(f"#{_ts(b['rightToWork'])}")
    h2 = lambda key: f"#heading(level: 2)[#{_ts(section_label(resume, key))}]"      # noqa: E731
    secs: list[tuple[str, list[str]]] = []
    if b.get("summary"):
        secs.append(("summary", [h2("summary"), f"#{_ts(b['summary'])}"]))
    if resume.get("skills"):
        secs.append(("skills", part := [h2("skills")]))
        part += [f'#text(weight: "bold")[#{_ts(s["name"] + ":")}] #{_ts(", ".join(s["keywords"]))}\\'
                 for s in resume["skills"]]
    if resume.get("work"):
        secs.append(("experience", part := [h2("experience")]))
        for w in resume["work"]:
            part.append(f'#heading(level: 3)[#{_ts(w["position"] + " | " + w["name"])}]')
            meta = " | ".join(x for x in (date_range(w), w.get("location", "")) if x)
            if meta:
                part.append(f"#{_ts(meta)}")
            part += [f"#{_ts(t)}" for t in summary_lines(w)]
            part += [f"- #{_ts(h)}" for h in w.get("highlights", [])]
            if tech_stack_text(w):
                part.append(f'#text(weight: "bold")[#"Tech stack:"] #{_ts(tech_stack_text(w))}')
    if resume.get("projects"):
        secs.append(("projects", part := [h2("projects")]))
        for p in resume["projects"]:
            part.append(f'#heading(level: 3)[#{_ts(p["name"])}]')
            if p.get("description"):
                part.append(f"#{_ts(p['description'])}")
            part += [f"- #{_ts(h)}" for h in p.get("highlights", [])]
    if resume.get("education"):
        secs.append(("education", part := [h2("education")]))
        for ed in resume["education"]:
            title = ", ".join(x for x in (f"{ed.get('studyType', '')} {ed.get('area', '')}".strip(),
                                          ed["institution"]) if x)
            part.append(f'#heading(level: 3)[#{_ts(title)}]')
            rng = date_range(ed, current_word="")
            if rng:
                part.append(f"#{_ts(rng)}")
    for s in resume.get("sections", []):
        secs.append((SECTION + s["name"], [f"#heading(level: 2)[#{_ts(s['name'])}]", *(f"#{_ts(t)}" for t in s["lines"])]))
    body += [line for lines in _arranged(resume, secs) for line in lines]
    o = look.sheet
    # the built-in look has its own sizes here
    sizes = (o.name_size, o.section_size) if look.own else (20, 12.5)
    line = f'0.7pt + rgb("{o.section_color}")'

    def words(caps: bool) -> str:
        return "upper(it.body)" if caps else "it.body"
    return Template((TEMPLATES / "resume.typ").read_text(encoding="utf-8")).safe_substitute(
        accent=o.section_color, name_color=o.name_color, text_color=o.text_color, font=_ts(o.font), heading_font=_ts(o.heading_font or o.font), size=f"{o.size:g}",
        name_size=f"{sizes[0]:g}", section_size=f"{sizes[1]:g}", side=f"{o.side_mm:g}", top=f"{o.top_mm:g}", bullet=_ts(o.bullet),
        name_align=o.name_align, section_align=o.section_align, name_weight="bold" if o.name_bold else "regular",
        section_weight="bold" if o.section_bold else "regular", entry_weight="bold" if o.entry_bold else "regular", entry_color=o.entry_color,
        name_words=words(o.name_caps), section_words=words(o.section_caps), rule={"below": f"(bottom: {line})", "above": f"(top: {line})"}.get(o.rule, "none"),
        doc_title=_ts(title or f"Resume {b.get('name', '')}".strip()), doc_author=_ts(b.get("name", "")),
        paper="us-letter" if paper == "Letter" else "a4", body="\n\n".join(body))


# ---------------------------------------------------------------- finding programs

def find_chromium(which: Callable[[str], str | None] | None = None,
                  exists: Callable[[str], bool] | None = None,
                  env: dict[str, str] | None = None) -> str | None:
    """A Chromium-based browser: Chrome, Edge or Chromium. Looks on PATH, then in the usual install folders."""
    which = which or shutil.which
    exists = exists or os.path.isfile
    env = os.environ if env is None else env
    for name in CHROMIUM_NAMES:
        found = which(name)
        if found:
            return found
    cands: list[str] = []
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        root = env.get(var)
        if root:
            cands += [os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
                      os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(root, "Chromium", "Application", "chrome.exe")]
    cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
              "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium",
              "/usr/bin/chromium-browser", "/snap/bin/chromium", "/usr/bin/microsoft-edge",
              "/opt/google/chrome/chrome"]
    return next((c for c in cands if exists(c)), None)


def find_typst(which: Callable[[str], str | None] | None = None) -> str | None:
    return (which or shutil.which)("typst")


# ---------------------------------------------------------------- PDF page count

_PAGE_OBJ = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_OBJ_STREAM = re.compile(rb"<<[^<>]*?/Type\s*/ObjStm[^<>]*?>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)
_ROOT_COUNT = re.compile(rb"<<(?:(?!/Parent)[^<>])*?/Type\s*/Pages(?![A-Za-z])(?:(?!/Parent)[^<>])*?/Count\s+(\d+)", re.S)


def count_pdf_pages(source: bytes | str | Path) -> int:
    """Pages in a PDF: its page objects, plain or inside object streams (Word and LibreOffice use them). When
    none can be seen, the /Count of the root page tree, then any compressed stream. 0 if nothing is found."""
    data = source if isinstance(source, bytes) else Path(source).read_bytes()
    n = len(_PAGE_OBJ.findall(data))
    for m in _OBJ_STREAM.finditer(data):
        try:
            n += len(_PAGE_OBJ.findall(zlib.decompress(m.group(1))))
        except zlib.error:
            continue
    if n:
        return n
    root = _ROOT_COUNT.search(data)
    if root:
        return int(root.group(1))
    total = 0
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            total += len(_PAGE_OBJ.findall(zlib.decompress(m.group(1))))
        except zlib.error:
            continue
    return total


# ---------------------------------------------------------------- rendering to files

@dataclass
class RenderResult:
    renderer: str                       # "chromium", "typst" or "html"; "libreoffice" or "word" when made from the DOCX
    html_path: Path | None
    pdf_path: Path | None = None
    pages: int | None = None
    note: str = ""
    tried: list[str] = field(default_factory=list)
    docx_path: Path | None = None       # the Word file it was made from
    docx_checks: list[Any] = field(default_factory=list)    # tracer Results of the DOCX read-back checks
    says: list[str] = field(default_factory=list)           # "note: ..." and "warning: ..." lines for the user


def _usable(pdf: Path) -> bool:
    return pdf.is_file() and pdf.stat().st_size > 0


def _chromium_pdf(exe: str, html_path: Path, pdf: Path, runner: Callable[..., Any]) -> str:
    """Print the local HTML file to PDF. Returns "" on success, else why not."""
    url = html_path.resolve().as_uri()
    if not url.startswith("file://"):
        return "not a local file"
    with tempfile.TemporaryDirectory(prefix="jobinthebag-browser-", ignore_cleanup_errors=True) as profile:
        cmd = [exe, "--headless", "--disable-gpu", "--no-pdf-header-footer", "--no-first-run",
               "--no-default-browser-check", "--disable-extensions", f"--user-data-dir={profile}",
               f"--print-to-pdf={pdf}", url]
        try:
            proc = runner(cmd, capture_output=True, text=True, timeout=RENDER_TIMEOUT)
        except subprocess.TimeoutExpired:
            return "" if _usable(pdf) else "the browser timed out"
        except OSError as e:
            return f"could not start the browser: {e}"
    if _usable(pdf):
        return ""
    return f"the browser exited with code {getattr(proc, 'returncode', '?')} and wrote no PDF"


def _typst_pdf(exe: str, typ: Path, pdf: Path, runner: Callable[..., Any]) -> str:
    try:
        proc = runner([exe, "compile", str(typ), str(pdf)], capture_output=True, text=True,
                      timeout=RENDER_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError) as e:
        return f"typst failed: {e}"
    if _usable(pdf):
        return ""
    return f"typst exited with code {getattr(proc, 'returncode', '?')} and wrote no PDF"


def render_files(resume: dict[str, Any], out_dir: Path, pdf_name: str, paper: str = "A4",
                 renderer: str = "auto", runner: Callable[..., Any] | None = None,
                 which: Callable[[str], str | None] | None = None,
                 exists: Callable[[str], bool] | None = None,
                 env: dict[str, str] | None = None, look: Look = DEFAULT) -> RenderResult:
    """Write resume.html, then make a PDF with the first renderer that works. `runner` replaces subprocess.run."""
    runner = runner or subprocess.run
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "resume.html"
    html_path.write_text(render_html(resume, paper, look, Path(pdf_name).stem), encoding="utf-8")
    pdf = out_dir / (pdf_name if pdf_name.lower().endswith(".pdf") else pdf_name + ".pdf")
    if pdf.exists():
        pdf.unlink()
    res = RenderResult("html", html_path)
    order = {"auto": ["chromium", "typst"], "chromium": ["chromium"], "typst": ["typst"]}.get(renderer, [])
    for name in order:
        if name == "chromium":
            exe = find_chromium(which, exists, env)
            why = "no Chrome, Edge or Chromium found" if not exe else _chromium_pdf(exe, html_path, pdf, runner)
        else:
            exe = find_typst(which)
            if exe:
                typ = out_dir / "resume.typ"
                typ.write_text(render_typst(resume, paper, look, Path(pdf_name).stem), encoding="utf-8")
                why = _typst_pdf(exe, typ, pdf, runner)
            else:
                why = "typst not found"
        if not why:
            res.renderer, res.pdf_path = name, pdf
            res.pages = count_pdf_pages(pdf) or None
            break
        res.tried.append(f"{name}: {why}")
    if res.pdf_path is None:
        res.note = ("No PDF was made (" + "; ".join(res.tried) + "). " if res.tried else "") + \
            f"Open {html_path} in a browser and print it to PDF (choose Save as PDF, turn headers and footers off)."
    return res
