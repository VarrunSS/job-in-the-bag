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
from jobinthebag.resume.render import (
    _arranged,
    _safe_link,
    contact_items,
    date_range,
    section_label,
    summary_lines,
    tech_stack_text,
)

LAYOUT = 1      # raise it when the look changes: files the user did not touch are then made again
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


@dataclass
class Para:
    style: str
    runs: list[Run]
    last: bool = False      # the last bullet of a list: more room below it, and it stays with a tech stack line
    joined: bool = False


def _clean(text: Any) -> str:
    """Text as XML 1.0 can hold it, on one line."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]+", " ", str(text))


def _bullets(items: list[str], stack: bool = False) -> list[Para]:
    n = len(items) - 1
    return [Para("ListBullet", [Run(t)], i == n, i == n and stack) for i, t in enumerate(items)]


def paragraphs(resume: dict[str, Any]) -> list[Para]:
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
        out.append(Para("Contact", [Run(b["rightToWork"])]))

    def head(key: str) -> list[Para]:
        return [Para("Heading1", [Run(section_label(resume, key))])]
    secs: list[tuple[str, list[Para]]] = []
    if b.get("summary"):
        secs.append(("summary", [*head("summary"), Para("Normal", [Run(b["summary"])])]))
    if resume.get("skills"):
        secs.append(("skills", head("skills") + [Para("Skills", [Run(s["name"] + ":", True), Run(" " + ", ".join(s["keywords"]))])
                                                  for s in resume["skills"]]))
    if resume.get("work"):
        jobs = head("experience")
        for w in resume["work"]:
            meta, stack = " | ".join(x for x in (date_range(w), w.get("location", "")) if x), tech_stack_text(w)
            jobs.append(Para("Heading2", [Run(f"{w['position']}, {w['name']}")]))
            jobs += [Para("Dates", [Run(meta)])] if meta else []
            jobs += [Para("RoleSummary", [Run(t)]) for t in summary_lines(w)]
            jobs += _bullets(w.get("highlights", []), bool(stack))
            jobs += [Para("Normal", [Run("Tech stack:", True), Run(" " + stack)])] if stack else []
        secs.append(("experience", jobs))
    if resume.get("projects"):
        items = head("projects")
        for p in resume["projects"]:
            items.append(Para("Heading2", [Run(p["name"])]))
            items += [Para("RoleSummary", [Run(p["description"])])] if p.get("description") else []
            items += _bullets(p.get("highlights", []))
        secs.append(("projects", items))
    if resume.get("education"):
        items = head("education")
        for ed in resume["education"]:
            title = ", ".join(x for x in (" ".join(y for y in (ed.get("studyType"), ed.get("area")) if y), ed["institution"]) if x)
            items.append(Para("Heading2", [Run(title)]))
            items += [Para("Dates", [Run(rng)])] if (rng := date_range(ed, current_word="")) else []
        secs.append(("education", items))
    for s in resume.get("sections", []):
        secs.append((SECTION + s["name"], [Para("Heading1", [Run(s["name"])]), *(Para("Normal", [Run(t)]) for t in s["lines"])]))
    return out + [p for sec in _arranged(resume, secs) for p in sec]


# ---------------------------------------------------------------- the parts of the file

def _style(sid: str, name: str, ppr: str = "", rpr: str = "", based: str = "Normal", extra: str = "") -> str:
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"{extra}><w:name w:val="{name}"/>'
            + (f'<w:basedOn w:val="{based}"/>' if sid != "Normal" else "") + '<w:qFormat/>'
            f'<w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>')


def _size(half_points: int, bold: bool = False, color: str = "", caps: bool = False) -> str:
    return (("<w:b/>" if bold else "") + ("<w:caps/>" if caps else "") + (f'<w:color w:val="{color}"/>' if color else "")
            + ('<w:spacing w:val="8"/>' if caps else "") + f'<w:sz w:val="{half_points}"/><w:szCs w:val="{half_points}"/>')


# Spacing is in twentieths of a point. Word adds the space after a paragraph to the space before the next one, where a
# browser takes the larger, so the numbers here are smaller than the ones in resume.html.
_STYLES = (_HEAD + f'<w:styles {_NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" '
           'w:eastAsia="Arial" w:cs="Arial"/><w:color w:val="111111"/><w:sz w:val="19"/><w:szCs w:val="19"/></w:rPr></w:rPrDefault>'
           '<w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="60" w:line="272" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
           + _style("Normal", "Normal", "<w:widowControl/>", extra=' w:default="1"')
           + _style("Title", "Title", '<w:spacing w:after="40" w:line="240" w:lineRule="auto"/>', _size(40, True))
           + _style("Headline", "Headline", '<w:spacing w:after="40"/>', _size(21, True))
           + _style("Contact", "Contact", "", '<w:color w:val="333333"/>')
           + _style("Heading1", "heading 1", '<w:keepNext/><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="444444"/></w:pBdr>'
                    '<w:spacing w:before="170" w:after="90"/><w:outlineLvl w:val="0"/>', _size(21, True, caps=True))
           + _style("Heading2", "heading 2", '<w:keepNext/><w:spacing w:before="70" w:after="0"/><w:outlineLvl w:val="1"/>', _size(20, True))
           + _style("Dates", "Dates", '<w:keepNext/><w:spacing w:after="30"/>', '<w:color w:val="333333"/>')
           + _style("RoleSummary", "Role Summary", "<w:keepNext/>", '<w:color w:val="333333"/>')
           + _style("Skills", "Skills", '<w:spacing w:after="30"/>')
           + _style("ListBullet", "List Bullet", '<w:keepLines/><w:numPr><w:numId w:val="1"/></w:numPr><w:spacing w:after="32"/>'
                    '<w:ind w:left="280" w:hanging="200"/>')
           + "</w:styles>")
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


def _paragraph(p: Para, link_id: dict[str, str]) -> str:
    runs = ""
    for r in p.runs:
        run = f'<w:r>{"<w:rPr><w:b/></w:rPr>" if r.bold else ""}<w:t xml:space="preserve">{escape(_clean(r.text))}</w:t></w:r>'
        runs += f'<w:hyperlink r:id="{link_id[r.link]}">{run}</w:hyperlink>' if r.link else run
    own = ("<w:keepNext/>" if p.joined else "") + ('<w:spacing w:after="80"/>' if p.last else "")
    return f'<w:p><w:pPr><w:pStyle w:val="{p.style}"/>{own}</w:pPr>{runs}</w:p>'


def write(resume: dict[str, Any], out: Path | str, paper: str = "A4") -> Path:
    """Write the resume as a DOCX."""
    paras = paragraphs(resume)
    links = list(dict.fromkeys(r.link for p in paras for r in p.runs if r.link))
    ids = {link: f"rId{n}" for n, link in enumerate(links, 10)}
    wide, high = PAPER.get(paper, PAPER["A4"])
    up, side = round(13 * MM), round(15 * MM)
    body = "".join(_paragraph(p, ids) for p in paras)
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
             "word/styles.xml": _STYLES, "word/numbering.xml": _NUMBERING, "word/settings.xml": _SETTINGS,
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


def problems(path: Path | str, resume: dict[str, Any]) -> list[str]:
    """What the file says differently from the resume it was made from: nothing, unless something went wrong."""
    want = ["".join(_clean(r.text) for r in p.runs) for p in paragraphs(resume)]
    try:
        have = read(path)
    except ResumeError as e:
        return [str(e)]
    if want == have:
        return []
    at = next((i for i, (a, b) in enumerate(zip(want, have, strict=False)) if a != b), min(len(want), len(have)))
    return [f"paragraph {at} differs from the resume"]
