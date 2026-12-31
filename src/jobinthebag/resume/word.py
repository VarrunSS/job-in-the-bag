"""The built-in resume layout as a DOCX, for a track without a Word template of its own. It says and looks like
`data/templates/resume.html`: a change to one belongs in the other.

Real Word styles (Title, Heading 1, List Bullet and so on), one column and no tables, so that an ATS reads it and the
user can edit it. Standard library only, and the same resume always gives the same bytes."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from jobinthebag.errors import ResumeError
from jobinthebag.resume.base import SECTION
from jobinthebag.resume.docx_template import Package, child_texts
from jobinthebag.resume.look import DEFAULT, Look, right_to_work
from jobinthebag.resume.render import (
    _arranged,
    _safe_link,
    contact_items,
    job_rows,
    section_label,
    study_rows,
    summary_lines,
    tech_stack_text,
)

LAYOUT = 2      # raise it when the look changes: files the user did not touch are then made again
MM = 56.7       # twentieths of a point in a millimetre
PAPER = {"A4": (11906, 16838), "Letter": (12240, 15840)}

_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"


@dataclass
class Run:
    text: str
    bold: bool = False
    link: str = ""
    style: str = ""         # a character style


@dataclass
class Para:
    style: str
    runs: list[Run]
    after: str = ""         # the space below, when it is not the one of its style
    joined: bool = False    # stays on the page of the next one
    first: bool = False     # right under a section heading, which has room below it already


def _clean(text: Any) -> str:
    """Text as XML 1.0 can hold it, on one line."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]+", " ", str(text))


def _bullets(items: list[str], stack: bool = False) -> list[Para]:
    n = len(items) - 1
    return [Para("ListBullet", [Run(t)], "last" if i == n else "", i == n and stack) for i, t in enumerate(items)]


def _heads(rows: list[tuple[str, str]], beside: bool) -> list[list[Para]]:
    """The title of each job or degree, with its dates at a tab on the right or on a line below."""
    out = []
    for i, (title, dates) in enumerate(rows):
        runs = [Run(title), Run("\t"), Run(dates, style="When")] if beside and dates else [Run(title)]
        out.append([Para("Heading2", runs, first=not i)] + ([Para("Dates", [Run(dates)])] if dates and not beside else []))
    return out


def paragraphs(resume: dict[str, Any], paper: str = "A4", look: Look = DEFAULT) -> list[Para]:
    """The whole resume, in the order it prints."""
    b = resume.get("basics", {})
    out = [Para("Title", [Run(b.get("name", ""))])]
    if b.get("label"):
        out.append(Para("Headline", [Run(b["label"])]))
    contact: list[Run] = []
    for text, link in contact_items(b):
        contact += [Run(" | ")] * bool(contact) + [Run(text, link=link if _safe_link(link) else "")]
    if contact:
        out.append(Para("Contact", contact))
    if b.get("rightToWork"):
        out.append(Para("Contact", [Run(t, bold) for t, bold in right_to_work(b["rightToWork"])]))

    def head(key: str) -> list[Para]:
        return [Para("Heading1", [Run(section_label(resume, key))])]
    secs: list[tuple[str, list[Para]]] = []
    if b.get("summary"):
        secs.append(("summary", [*head("summary"), Para("Normal", [Run(b["summary"])])]))
    if resume.get("skills"):
        secs.append(("skills", head("skills") + [Para("Skills", [Run(s["name"] + ":", True), Run(" " + ", ".join(s["keywords"]))])
                                                  for s in resume["skills"]]))
    if resume.get("work"):
        jobs, rows = head("experience"), job_rows(resume)
        for w, top in zip(resume["work"], _heads(rows, look.beside(rows, paper)), strict=True):
            stack = tech_stack_text(w)
            jobs += top
            jobs += [Para("RoleSummary", [Run(t)]) for t in summary_lines(w)]
            jobs += _bullets(w.get("highlights", []), bool(stack))
            jobs += [Para("TechStack", [Run("Tech stack:", True), Run(" " + stack)])] if stack else []
        secs.append(("experience", jobs))
    if resume.get("projects"):
        items = head("projects")
        for i, p in enumerate(resume["projects"]):
            items.append(Para("Heading2", [Run(p["name"])], first=not i))
            items += [Para("RoleSummary", [Run(p["description"])])] if p.get("description") else []
            items += _bullets(p.get("highlights", []))
        secs.append(("projects", items))
    if resume.get("education"):
        rows = study_rows(resume)
        items = head("education") + [p for top in _heads(rows, look.beside(rows, paper)) for p in top]
        secs.append(("education", items))
    for s in resume.get("sections", []):
        secs.append((SECTION + s["name"], [Para("Heading1", [Run(s["name"])]), *(Para("Normal", [Run(t)]) for t in s["lines"])]))
    return out + [p for sec in _arranged(resume, secs) for p in sec]


# ---------------------------------------------------------------- the parts of the file

def _style(sid: str, name: str, ppr: str = "", rpr: str = "", based: str = "Normal", extra: str = "") -> str:
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"{extra}><w:name w:val="{name}"/>'
            + (f'<w:basedOn w:val="{based}"/>' if sid != "Normal" else "") + '<w:qFormat/>'
            f'<w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>')


def _size(points: float, bold: bool = False, color: str = "", caps: bool = False) -> str:
    half = round(points * 2)
    return (("<w:b/>" if bold else "") + ("<w:caps/>" if caps else "") + (f'<w:color w:val="{color}"/>' if color else "") + f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/>')


def _styles(look: Look, wide: int) -> str:
    """The styles. `wide` is the width of the text, for the dates on the right. Spacing is in twentieths of a point."""
    o = look.sheet

    def gap(after: str = "", before: str = "") -> str:
        return ("<w:spacing" + (f' w:before="{round(look.space(before) * 20)}"' if before else "")
                + (f' w:after="{round(look.space(after) * 20)}"' if after else "") + "/>")
    bullet = '<w:keepLines/><w:numPr><w:numId w:val="1"/></w:numPr>'
    ind = '<w:ind w:left="280" w:hanging="200"/>'

    def face(font: str) -> str:
        return "<w:rFonts" + "".join(f' w:{k}="{font}"' for k in ("ascii", "hAnsi", "eastAsia", "cs")) + "/>"
    title_face = face(o.heading_font) if o.heading_font else ""
    middle = '<w:jc w:val="center"/>'
    named = middle if o.name_align == "center" else ""
    entry = o.entry_color if o.entry_color != o.text_color else ""
    rule = {"below": "bottom", "above": "top"}.get(o.rule)
    border = f'<w:pBdr><w:{rule} w:val="single" w:sz="6" w:space="1" w:color="{o.section_color}"/></w:pBdr>' if rule else ""
    return (_HEAD + f'<w:styles {_NS}><w:docDefaults><w:rPrDefault><w:rPr>{face(o.font)}{_size(o.size, color=o.text_color)}</w:rPr></w:rPrDefault>'
            f'<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="{round(look.space("text_after") * 20)}" w:line="{round(240 * look.line)}" w:lineRule="auto"/>'
            '</w:pPr></w:pPrDefault></w:docDefaults>'
            + _style("Normal", "Normal", "<w:widowControl/>", extra=' w:default="1"')
            + _style("Title", "Title", f'<w:spacing w:after="{round(look.space("name") * 20)}" w:line="240" w:lineRule="auto"/>' + named,
                     title_face + _size(o.name_size, o.name_bold, o.name_color, o.name_caps))
            + _style("Headline", "Headline", gap("label") + named, _size(o.label_size))
            + _style("Contact", "Contact", gap("contact") + named)
            + _style("Heading1", "heading 1", "<w:keepNext/>" + border + gap("section_after", "section_before") + (middle if o.section_align == "center" else "")
                     + '<w:outlineLvl w:val="0"/>', title_face + _size(o.section_size, o.section_bold, o.section_color, o.section_caps))
            + _style("Heading2", "heading 2", f'<w:keepNext/><w:tabs><w:tab w:val="right" w:pos="{wide}"/></w:tabs>' + gap("entry_after", "entry_before")
                     + '<w:outlineLvl w:val="1"/>', _size(o.size, o.entry_bold, entry))
            + _style("Dates", "Dates", "<w:keepNext/>" + gap("entry_after"), _size(o.dates_size, color=o.dates_color))
            + _style("RoleSummary", "Role Summary", "<w:keepNext/>", f'<w:color w:val="{o.dates_color}"/>')
            + _style("TechStack", "Tech Stack", "", f'<w:color w:val="{o.dates_color}"/>')
            + _style("ListBullet", "List Bullet", bullet + gap("bullet") + ind)
            + _style("Skills", "Skills", gap("skill"), based="ListBullet")
            + '<w:style w:type="character" w:styleId="When"><w:name w:val="When"/><w:qFormat/><w:rPr>'
            + _size(o.dates_size, color=o.dates_color) + '</w:rPr></w:style><w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>'
            f'<w:rPr><w:color w:val="{o.link_color}"/><w:u w:val="single"/></w:rPr></w:style></w:styles>')


_NUMBERING = (_HEAD + f'<w:numbering {_NS}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>'
              '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:pStyle w:val="ListBullet"/><w:lvlText w:val="\u2022"/><w:lvlJc w:val="left"/>'
              '<w:pPr><w:ind w:left="280" w:hanging="200"/></w:pPr><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial" w:hint="default"/></w:rPr>'
              '</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
_SETTINGS = (_HEAD + f'<w:settings {_NS}><w:defaultTabStop w:val="720"/><w:compat><w:compatSetting w:name="compatibilityMode" '
             'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
_TYPES = (_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          f'<Override PartName="/word/document.xml" ContentType="{_TYPE}.document.main+xml"/>'
          f'<Override PartName="/word/styles.xml" ContentType="{_TYPE}.styles+xml"/>'
          f'<Override PartName="/word/numbering.xml" ContentType="{_TYPE}.numbering+xml"/>'
          f'<Override PartName="/word/settings.xml" ContentType="{_TYPE}.settings+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')


def _rels(items: list[tuple[str, str, str, bool]]) -> str:
    return (_HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="{i}" Type="{t}" Target={quoteattr(to)}{" TargetMode=" + chr(34) + "External" + chr(34) if out else ""}/>'
                      for i, t, to, out in items) + "</Relationships>")


def _paragraph(p: Para, link_id: dict[str, str], look: Look) -> str:
    runs = ""
    for r in p.runs:
        style = "Hyperlink" if r.link else r.style
        fmt = (f'<w:rStyle w:val="{style}"/>' if style else "") + ("<w:b/>" if r.bold else '<w:b w:val="0"/>' if r.style == "When" else "")
        text = "<w:tab/>" if r.text == "\t" else f'<w:t xml:space="preserve">{escape(_clean(r.text))}</w:t>'
        run = f'<w:r>{f"<w:rPr>{fmt}</w:rPr>" if fmt else ""}{text}</w:r>'
        runs += f'<w:hyperlink r:id="{link_id[r.link]}">{run}</w:hyperlink>' if r.link else run
    gap = (' w:before="0"' if p.first else "") + (f' w:after="{round(look.space(p.after) * 20)}"' if p.after else "")
    own = ("<w:keepNext/>" if p.joined else "") + (f"<w:spacing{gap}/>" if gap else "")
    return f'<w:p><w:pPr><w:pStyle w:val="{p.style}"/>{own}</w:pPr>{runs}</w:p>'


def write(resume: dict[str, Any], out: Path | str, paper: str = "A4", look: Look = DEFAULT) -> Path:
    """Write the resume as a DOCX."""
    paras = paragraphs(resume, paper, look)
    links = list(dict.fromkeys(r.link for p in paras for r in p.runs if r.link))
    ids = {link: f"rId{n}" for n, link in enumerate(links, 10)}
    wide, high = PAPER.get(paper, PAPER["A4"])
    up, side = round(look.sheet.top_mm * MM), round(look.sheet.side_mm * MM)
    body = "".join(_paragraph(p, ids, look) for p in paras)
    document = (_HEAD + f'<w:document {_NS}><w:body>{body}<w:sectPr><w:pgSz w:w="{wide}" w:h="{high}"/>'
                f'<w:pgMar w:top="{up}" w:right="{side}" w:bottom="{up}" w:left="{side}" w:header="400" w:footer="400" w:gutter="0"/>'
                "</w:sectPr></w:body></w:document>")
    name = _clean(resume.get("basics", {}).get("name", "")).strip()
    core = (_HEAD + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{escape(f"Resume {name}".strip())}</dc:title>'
            f"<dc:creator>{escape(name)}</dc:creator></cp:coreProperties>")
    parts = {"[Content_Types].xml": _TYPES,
             "_rels/.rels": _rels([("rId1", _REL + "/officeDocument", "word/document.xml", False),
                                   ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
                                    "docProps/core.xml", False)]),
             "word/document.xml": document,
             "word/_rels/document.xml.rels": _rels([(f"rId{n}", f"{_REL}/{part}", f"{part}.xml", False)
                                                    for n, part in enumerate(("styles", "numbering", "settings"), 1)]
                                                   + [(ids[to], _REL + "/hyperlink", to, True) for to in links]),
             "word/styles.xml": _styles(look, wide - 2 * side), "word/numbering.xml": _NUMBERING.replace("\u2022", look.sheet.bullet), "word/settings.xml": _SETTINGS,
             "docProps/core.xml": core}
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        for part, text in parts.items():
            info = zipfile.ZipInfo(part)      # with a fixed date
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, text.encode("utf-8"))
    return out


def read(path: Path | str) -> list[str]:
    """The text of every paragraph of a DOCX."""
    return [t for kid in Package(path).kids for t in child_texts(kid)]


def problems(path: Path | str, resume: dict[str, Any], paper: str = "A4", look: Look = DEFAULT) -> list[str]:
    """What the file says differently from the resume it was made from: nothing, unless something went wrong."""
    want = ["".join(r.text if r.text == "\t" else _clean(r.text) for r in p.runs) for p in paragraphs(resume, paper, look)]
    try:
        have = read(path)
    except ResumeError as e:
        return [str(e)]
    if want == have:
        return []
    at = next((i for i, (a, b) in enumerate(zip(want, have, strict=False)) if a != b), min(len(want), len(have)))
    return [f"paragraph {at} differs from the resume"]
