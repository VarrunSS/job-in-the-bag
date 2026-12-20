#!/usr/bin/env python3
"""Build the fictional sample resume template examples/sam-example/tracks/a.docx with the standard library.

The text comes from tracks/a.json, so the document and the track always agree. The layout copies what a
Google Docs "Download as Word" export gives: one column, list paragraphs with numPr for bullets, a bold
label run before the text of a skills line, a Heading2 with a bottom border, hyperlinks on the contact
line (the headline is the first run of that paragraph, then a line break), and a footer.

Usage: python tools/make_sample_docx.py [OUTPUT.docx]
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
TRACK = ROOT / "examples" / "sam-example" / "tracks" / "a.json"
DEFAULT_OUT = ROOT / "examples" / "sam-example" / "tracks" / "a.docx"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
NS = ('xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" mc:Ignorable="w14 w15"')
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
BLUE = "1155cc"


def month_year(value: str | None) -> str:
    if not value:
        return ""
    y, _, m = value.partition("-")
    return f"{MONTHS[int(m) - 1]} {y}" if m else y


def run(text: str, bold: bool = False, color: str = "", size: int = 0, underline: bool = False) -> str:
    props = ("<w:b/><w:bCs/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") \
        + (f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>' if size else "") \
        + ('<w:u w:val="single"/>' if underline else "")
    return f'<w:r><w:rPr>{props}<w:rtl w:val="0"/></w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


class Doc:
    def __init__(self) -> None:
        self.paras: list[str] = []
        self.n = 0

    def para(self, content: str, ppr: str = "") -> None:
        self.n += 1
        self.paras.append(f'<w:p w14:paraId="{self.n:08X}"><w:pPr>{ppr}<w:spacing w:before="0" '
                          f'w:line="240" w:lineRule="auto"/></w:pPr>{content}</w:p>')

    def bullet(self, content: str, num: int = 1, last: bool = False) -> None:
        after = '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/>' if last else ""
        self.n += 1
        self.paras.append(f'<w:p w14:paraId="{self.n:08X}"><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num}"/>'
                          f'</w:numPr>{after}<w:ind w:left="720" w:hanging="360"/></w:pPr>{content}</w:p>')

    def heading(self, text: str) -> None:
        self.n += 1
        self.paras.append(
            f'<w:p w14:paraId="{self.n:08X}"><w:pPr><w:pStyle w:val="Heading2"/><w:keepNext w:val="1"/>'
            f'<w:pBdr><w:bottom w:color="{BLUE}" w:space="2" w:sz="8" w:val="single"/></w:pBdr></w:pPr>'
            f'<w:bookmarkStart w:id="{self.n}" w:name="h{self.n}"/><w:bookmarkEnd w:id="{self.n}"/>'
            f'{run(text, color=BLUE)}</w:p>')


def link(rid: str, text: str) -> str:
    return (f'<w:hyperlink r:id="{rid}"><w:r><w:rPr><w:color w:val="{BLUE}"/><w:u w:val="single"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:hyperlink>')


def build_document(track: dict) -> tuple[str, list[tuple[str, str]]]:
    b = track["basics"]
    labels = (track.get("meta") or {}).get("labels", {})
    d = Doc()
    d.para(run(b["name"], bold=True, color=BLUE, size=28))
    loc = b["location"]
    site = b["url"].replace("https://", "")
    github = b["profiles"][0]["url"].replace("https://", "")
    d.para(run(b["label"] + " ") + '<w:r><w:br/></w:r>' + run(f'{loc["city"]}, {loc["countryCode"]} | {b["phone"]} | ')
           + link("rId10", b["email"]) + run(" | ") + link("rId11", site) + run(" | ") + link("rId12", github))
    rtw = b["rightToWork"]
    head, _, tail = rtw.partition(",")
    d.para(run(head, bold=True) + run("," + tail), '<w:pBdr><w:bottom w:color="1155cc" w:space="2" w:sz="8" '
           'w:val="single"/></w:pBdr>')
    d.para("")
    d.para(run(b["summary"]))
    d.heading(labels.get("skills", "Skills"))
    skills = track["skills"]
    for i, s in enumerate(skills):
        d.bullet(run(s["name"] + ":", bold=True) + run(" " + ", ".join(s["keywords"]) + "."), 2, i == len(skills) - 1)
    d.heading(labels.get("experience", "Experience"))
    for w in track["work"]:
        d.para(run(f'{w["position"]} | {w["name"]}', bold=True, size=24))
        end = month_year(w.get("endDate")) or "Present"
        d.para(run(f'{month_year(w["startDate"])} - {end} | {w.get("location", "")}'))
        summary = w.get("summary") or []
        for line in [summary] if isinstance(summary, str) else summary:
            d.para(run(line))
        for h in w["highlights"]:
            d.bullet(run(h))
        if w.get("techStack"):
            d.bullet(run("Tech stack: " + ", ".join(w["techStack"]) + "."), 1, True)
    d.heading(labels.get("projects", "Projects"))
    projects = track.get("projects", [])
    for i, p in enumerate(projects):
        body = " ".join([p.get("description", ""), *p.get("highlights", [])]).strip()
        d.bullet(run(p["name"] + ":", bold=True) + run(" " + body), 3, i == len(projects) - 1)
    d.heading(labels.get("education", "Education"))
    for e in track.get("education", []):
        d.bullet(run(f'{e["studyType"]} in {e["area"]}', bold=True) + run(f' | {e["institution"]} | {e["endDate"][:4]}'), 3)
    sect = ('<w:sectPr><w:footerReference r:id="rId9" w:type="default"/><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="720" w:footer="360"/></w:sectPr>')
    xml = f'{XML}<w:document {NS}><w:body>{"".join(d.paras)}{sect}</w:body></w:document>'
    links = [("rId10", "mailto:" + b["email"]), ("rId11", b["url"]), ("rId12", b["profiles"][0]["url"])]
    return xml, links


def build(track: dict) -> dict[str, str]:
    document, links = build_document(track)
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rels = [f'<Relationship Id="rId9" Type="{rel}/footer" Target="footer1.xml"/>',
            f'<Relationship Id="rId1" Type="{rel}/styles" Target="styles.xml"/>',
            f'<Relationship Id="rId2" Type="{rel}/numbering" Target="numbering.xml"/>']
    rels += [f'<Relationship Id="{rid}" Type="{rel}/hyperlink" Target="{escape(t)}" TargetMode="External"/>'
             for rid, t in links]
    levels = "".join(f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="●"/>'
                     f'<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{720 * (i + 1)}" w:hanging="360"/></w:pPr></w:lvl>'
                     for i in range(3))
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return {
        "[Content_Types].xml": f'{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
            '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
            '</Types>',
        "_rels/.rels": f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": document,
        "word/_rels/document.xml.rels": f'{XML}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels) + "</Relationships>",
        "word/styles.xml": f'{XML}<w:styles {w}><w:docDefaults><w:rPrDefault><w:rPr>'
            '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri" w:eastAsia="Calibri"/>'
            '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
            f'<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
            f'<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="60"/></w:pPr>'
            f'<w:rPr><w:b/><w:color w:val="{BLUE}"/><w:sz w:val="25"/><w:szCs w:val="25"/></w:rPr></w:style></w:styles>',
        "word/numbering.xml": f'{XML}<w:numbering {w}>'
            f'<w:abstractNum w:abstractNumId="0">{levels}</w:abstractNum>'
            + "".join(f'<w:num w:numId="{n}"><w:abstractNumId w:val="0"/></w:num>' for n in (1, 2, 3))
            + "</w:numbering>",
        "word/footer1.xml": f'{XML}<w:ftr {w}><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            f'<w:r><w:t xml:space="preserve">{escape(track["basics"]["name"])}, resume</w:t></w:r></w:p></w:ftr>',
    }


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else DEFAULT_OUT
    track = json.loads(TRACK.read_text(encoding="utf-8"))
    parts = build(track)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))   # fixed time: the file is reproducible
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data.encode("utf-8"))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
