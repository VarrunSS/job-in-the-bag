"""DOCX resume templates: the user's own Word or Google Docs resume becomes the look of every tailored resume.

Import turns a DOCX into a template: each paragraph is classified against the track JSON and the bullet bank, and
a map records where the tailored regions are (headline, summary, skills lines, each role's bullets and tech stack
line, projects). Fill clones the prototype paragraphs of those regions with the text of the built resume, keeping
every style, and leaves every other paragraph (the fixed template text) as it was. Check reads the filled DOCX
back and compares every paragraph with what the template and the built resume allow.

Standard library only: zipfile and xml.etree.ElementTree. Nothing here calls a program or a model.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import re
import secrets
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jobinthebag.errors import ResumeError

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"
MAP_VERSION = 1
DOCUMENT = "word/document.xml"
RELS = "word/_rels/document.xml.rels"
XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


class TemplateError(ResumeError):
    """The template file, its map or an import is not usable."""


# ---------------------------------------------------------------- reading and writing the XML part

def parse_xml(data: bytes) -> ET.Element:
    """Parse a part and register every namespace prefix it declares, so it is written back with the same prefixes."""
    it = ET.iterparse(io.BytesIO(data), events=("start-ns", "start"))
    root = None
    try:
        for event, value in it:
            if event == "start-ns":
                prefix, uri = value
                if prefix:
                    ET.register_namespace(prefix, uri)
            elif root is None:
                root = value
    except ET.ParseError as e:
        raise TemplateError(f"the DOCX has XML that cannot be read: {e}") from e
    if root is None:
        raise TemplateError("the DOCX has an empty XML part")
    return root


_ROOT_TAG = re.compile(r"<(?![?!])[^>]*>")
_XMLNS = re.compile(r'\sxmlns:[A-Za-z_][\w.-]*="[^"]*"')


def serialize_xml(root: ET.Element, original: bytes) -> bytes:
    """The part as bytes. ElementTree drops namespace declarations nothing uses, but `mc:Ignorable` may name
    them (w14, w15, ...), so the original root tag is kept, plus any declaration the writer had to add."""
    text = ET.tostring(root, encoding="unicode")
    orig = original.decode("utf-8-sig")
    new_tag, old_tag = _ROOT_TAG.search(text), _ROOT_TAG.search(orig)
    if not new_tag or not old_tag:
        raise TemplateError("cannot find the root element of the DOCX part")
    tag = old_tag.group(0)
    extra = [d for d in _XMLNS.findall(new_tag.group(0)) if d.split("=")[0].strip() not in tag]
    if extra:
        tag = tag[:-1] + "".join(extra) + ">"
    text = text[:new_tag.start()] + tag + text[new_tag.end():]
    return (XML_DECL + "\r\n" + text).encode("utf-8")


# ---------------------------------------------------------------- the package

class Package:
    """A DOCX opened for reading: its parts, the body of word/document.xml and the relationships."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        try:
            with zipfile.ZipFile(self.path) as z:
                self.infos = z.infolist()
                self.parts = {i.filename: z.read(i.filename) for i in self.infos}
        except zipfile.BadZipFile as e:
            raise TemplateError(f"{self.path.name} is not a DOCX file (not a zip archive)") from e
        except OSError as e:
            raise TemplateError(f"cannot read {self.path}: {e.strerror or e}") from e
        if DOCUMENT not in self.parts:
            raise TemplateError(f"{self.path.name} is not a Word document (no {DOCUMENT})")
        self.root = parse_xml(self.parts[DOCUMENT])
        body = self.root.find(W + "body")
        if body is None:
            raise TemplateError(f"{self.path.name} has no document body")
        self.body = body
        self.kids = list(body)
        self.rels = _load_rels(self.parts.get(RELS))

    @property
    def sha256(self) -> str:
        return sha256_file(self.path)


def sha256_file(path: Path | str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _load_rels(data: bytes | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not data:
        return out
    try:
        for rel in ET.fromstring(data):
            if rel.get("Id"):
                out[rel.get("Id")] = rel.get("Target", "")
    except ET.ParseError:
        pass
    return out


# ---------------------------------------------------------------- text of paragraphs

def pieces(el: ET.Element) -> Iterator[tuple[ET.Element, str]]:
    """(element, text) for every part of a paragraph that shows text, in reading order."""
    for ch in el:
        tag = ch.tag
        if tag in (W + "pPr", W + "rPr"):
            continue
        if tag == W + "t":
            yield ch, ch.text or ""
        elif tag == W + "tab":
            yield ch, "\t"
        elif tag in (W + "br", W + "cr"):
            yield ch, "\n"
        elif tag == W + "noBreakHyphen":
            yield ch, "-"
        else:
            yield from pieces(ch)


def para_text(p: ET.Element) -> str:
    return "".join(t for _, t in pieces(p))


def child_paragraphs(kid: ET.Element) -> list[ET.Element]:
    return list(kid.iter(W + "p"))


def child_texts(kid: ET.Element) -> list[str]:
    return [para_text(p) for p in child_paragraphs(kid)]


def child_links(kid: ET.Element, rels: dict[str, str]) -> list[tuple[str, str]]:
    """(text, target) of every hyperlink under a body child."""
    out = []
    for h in kid.iter(W + "hyperlink"):
        rid, anchor = h.get(R + "id"), h.get(W + "anchor")
        target = rels.get(rid, "") if rid else ("#" + anchor if anchor else "")
        out.append(("".join(t for _, t in pieces(h)), target))
    return out


def norm(s: str) -> str:
    """Text as compared for matching: NFKC, plain quotes and hyphens, one space between words."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace(" ", " ")
    return " ".join(s.split())


def key(s: str) -> str:
    return norm(s).casefold()


def words(s: str) -> set[str]:
    return {w.strip(".") for w in re.findall(r"[a-z0-9#+.]+", key(s)) if w.strip(".")}


def jaccard(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x | y else 0.0


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def clean_line(s: Any) -> str:
    """One line of resume text as it is written into a paragraph: no line breaks, no characters XML cannot hold."""
    return " ".join(_BAD_XML.sub("", str(s)).replace("\r", " ").replace("\n", " ").split())


def preview(s: str, n: int = 78) -> str:
    s = s.replace("\n", " / ").replace("\t", " ")
    return s if len(s) <= n else s[:n - 3] + "..."


# ---------------------------------------------------------------- run and paragraph helpers

def run_text(r: ET.Element) -> str:
    return "".join(t for _, t in pieces(r))


def text_runs(p: ET.Element) -> list[ET.Element]:
    return [r for r in p if r.tag == W + "r" and run_text(r) != ""]


def rpr_key(r: ET.Element) -> bytes:
    rp = r.find(W + "rPr")
    return ET.tostring(rp) if rp is not None else b""


def shape(p: ET.Element) -> tuple[ET.Element | None, ET.Element | None]:
    """(label run, body run) of a prototype line. A line is labelled when its first two text runs differ in
    formatting (a bold "Backend:" before plain text). A plain line has only a body run."""
    runs = text_runs(p)
    if not runs:
        return None, None
    if len(runs) >= 2 and rpr_key(runs[0]) != rpr_key(runs[1]):
        return runs[0], runs[1]
    return None, runs[0]


def is_listy(p: ET.Element) -> bool:
    ppr = p.find(W + "pPr")
    if ppr is None:
        return False
    if ppr.find(W + "numPr") is not None:
        return True
    st = ppr.find(W + "pStyle")
    return st is not None and "list" in (st.get(W + "val") or "").lower()


def style_of(p: ET.Element) -> str:
    ppr = p.find(W + "pPr")
    st = ppr.find(W + "pStyle") if ppr is not None else None
    return (st.get(W + "val") or "") if st is not None else ""


def _new_run(proto: ET.Element, text: str) -> ET.Element:
    r = copy.deepcopy(proto)
    for ch in list(r):
        if ch.tag != W + "rPr":
            r.remove(ch)
    t = ET.SubElement(r, W + "t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return r


def trailing_br(p: ET.Element) -> ET.Element | None:
    """The line break that ends a paragraph's last run (Google Docs puts one at the end of a section's last line,
    which is what leaves the gap after it), or None."""
    runs = [r for r in p if r.tag == W + "r"]
    if runs and len(runs[-1]) and runs[-1][-1].tag == W + "br":
        return runs[-1][-1]
    return None


def make_paragraph(proto: ET.Element, label: str | None, body: str, tail_br: bool = False) -> ET.Element:
    """A copy of the prototype paragraph (its pPr, numbering and indents kept) holding new text. A labelled
    prototype gets a label run in the label's format, then a body run in the body's format. `tail_br` keeps the
    prototype's closing line break, for the last line of a region."""
    p = copy.deepcopy(proto)
    br = trailing_br(p)
    for att in [a for a in p.attrib if a.endswith("}paraId") or a.endswith("}textId")]:
        del p.attrib[att]
    label_run, body_run = shape(p)
    ppr = p.find(W + "pPr")
    for ch in list(p):
        if ch is not ppr:
            p.remove(ch)
    if body_run is None:                       # the prototype showed no text: use a bare run
        body_run = ET.Element(W + "r")
    if label is not None and label_run is not None:
        p.append(_new_run(label_run, label))
        p.append(_new_run(body_run, body))
    else:
        p.append(_new_run(body_run, (label or "") + body))
    if tail_br and br is not None:
        p[-1].append(br)
    return p


# ---------------------------------------------------------------- line formats

@dataclass
class LineFormat:
    """How a labelled or prefixed line is written, as found in the template."""
    labelled: bool = False       # label and body are separate runs
    label_suffix: str = ":"      # added to a category or project name
    sep: str = " "               # whitespace between the label and the body
    sep_in: str = "body"         # the separator is at the start of the "body" run, or the end of the "label" run
    body_suffix: str = ""        # "." when the template's lines end with a period
    const_label: str = ""        # tech stack line: its label ("Tech stack:") when labelled
    prefix: str = ""             # tech stack line: its prefix ("Tech stack: ") when plain


def _with_suffix(body: str, suffix: str) -> str:
    return body + suffix if suffix and not body.endswith(suffix) else body


def compose_named(fmt: LineFormat, name: str, body: str) -> tuple[str | None, str]:
    """(label, body) of a skills line or project line. label is None for a plain one-run line."""
    label = clean_line(name) + fmt.label_suffix
    text = _with_suffix(clean_line(body), fmt.body_suffix)
    if fmt.labelled:
        return label + (fmt.sep if fmt.sep_in == "label" else ""), (fmt.sep if fmt.sep_in == "body" else "") + text
    return None, label + fmt.sep + text


def compose_stack(fmt: LineFormat, items: list[str]) -> tuple[str | None, str]:
    text = _with_suffix(", ".join(clean_line(i) for i in items), fmt.body_suffix)
    if fmt.labelled:
        return fmt.const_label + (fmt.sep if fmt.sep_in == "label" else ""), \
            (fmt.sep if fmt.sep_in == "body" else "") + text
    return None, fmt.prefix + text


STACK_RX = re.compile(r"^\s*(tech(?:nology|nical)?\s+stack|technologies|tools\s*&\s*technologies)\s*:\s*", re.I)


def _split_sep(label_text: str, body_text: str) -> tuple[str, str]:
    """(separator, where it is) between a label run and a body run."""
    lead = body_text[:len(body_text) - len(body_text.lstrip())]
    if lead:
        return lead, "body"
    trail = label_text[len(label_text.rstrip()):]
    return (trail, "label") if trail else (" ", "body")


def named_format(p: ET.Element, label_text: str) -> LineFormat:
    """The format of a skills or project line, read from its prototype paragraph."""
    full = para_text(p)
    label_run, body_run = shape(p)
    suffix = ":" if label_text.rstrip().endswith(":") or ":" in full[:len(label_text) + 3] else ""
    if label_run is not None and key(run_text(label_run)).rstrip(": ") == key(label_text).rstrip(": "):
        lt, bt = run_text(label_run), "".join(run_text(r) for r in text_runs(p)[1:])
        sep, where = _split_sep(lt, bt)
        return LineFormat(True, ":" if lt.rstrip().endswith(":") else "", sep, where,
                          "." if full.rstrip().endswith(".") else "")
    m = re.match(r"^\s*.*?:(\s*)", full)
    return LineFormat(False, suffix or ":", (m.group(1) if m else " ") or " ", "body",
                      "." if full.rstrip().endswith(".") else "")


def stack_format(p: ET.Element) -> LineFormat | None:
    full = para_text(p)
    m = STACK_RX.match(full)
    if not m:
        return None
    suffix = "." if full.rstrip().endswith(".") else ""
    label_run, _ = shape(p)
    if label_run is not None and STACK_RX.match(run_text(label_run) + " "):
        lt, bt = run_text(label_run), "".join(run_text(r) for r in text_runs(p)[1:])
        sep, where = _split_sep(lt, bt)
        return LineFormat(True, ":", sep, where, suffix, const_label=lt.rstrip())
    return LineFormat(False, ":", " ", "body", suffix, prefix=m.group(0))


# ---------------------------------------------------------------- layout: what each region becomes

@dataclass
class Line:
    label: str | None
    body: str
    proto: int                      # body child index of the paragraph to copy
    final_proto: int | None = None  # copied instead for the last line of its region, when the template had one
    tail: str = ""                  # "\n" when the line ends with the prototype's closing line break

    @property
    def text(self) -> str:
        return (self.label or "") + self.body + self.tail


@dataclass
class Op:
    start: int                      # body children [start, end) are replaced
    end: int
    lines: list[Line] = field(default_factory=list)
    inline: dict[str, Any] | None = None    # headline in a run of a paragraph that has more in it


def _by_name(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {w["name"]: w for w in items}


def layout(tmap: dict[str, Any], resume: dict[str, Any]) -> list[Op]:
    """The regions of the template with the text the built resume puts in them. Text only; no XML."""
    ops: list[Op] = []
    b = resume.get("basics", {})
    h = tmap.get("headline")
    if h and clean_line(b.get("label", "")):
        text = clean_line(b["label"])
        if h["kind"] == "inline":
            ops.append(Op(h["paragraph"], h["paragraph"] + 1,
                          inline={"offset": h["offset"], "length": h["length"], "text": h["prefix"] + text + h["trailing"],
                                  "t_index": h["t_index"]}))
        else:
            ops.append(Op(h["paragraph"], h["paragraph"] + 1, [Line(None, text, h["paragraph"])]))
    s = tmap.get("summary")
    if s:
        text = clean_line(b.get("summary", ""))
        ops.append(Op(s["paragraph"], s["paragraph"] + 1, [Line(None, text, s["paragraph"])] if text else []))
    sk = tmap.get("skills")
    if sk:
        fmt = LineFormat(**sk["format"])
        items = [s for s in resume.get("skills", []) if clean_line(s.get("name", ""))]
        lines = []
        for n, s in enumerate(items):
            label, body = compose_named(fmt, s["name"], ", ".join(clean_line(k) for k in s.get("keywords", [])))
            lines.append(Line(label, body, sk["proto"], sk.get("last_proto") if n == len(items) - 1 else None))
        ops.append(Op(sk["start"], sk["end"], lines))
    work = _by_name(resume.get("work", []))
    stack = tmap.get("techstack")
    stack_fmt = LineFormat(**stack["format"]) if stack else None
    for r in tmap.get("roles", []):
        w = work.get(r["name"])
        if w is None:
            raise TemplateError(f"the template has the role {r['name']!r}, which the resume does not")
        bullets = [clean_line(x) for x in w.get("highlights", []) if clean_line(x)]
        items = [clean_line(x) for x in w.get("techStack") or [] if clean_line(x)]
        ts_proto = r.get("techstack") if r.get("techstack") is not None else (stack or {}).get("proto")
        has_stack = bool(items and ts_proto is not None and stack_fmt)
        proto = r.get("bullet_proto") if r.get("bullet_proto") is not None else tmap.get("bullet_fallback")
        if bullets and proto is None:
            raise TemplateError("the template has no bullet paragraph to copy")
        lines = [Line(None, t, proto, r.get("last_bullet_proto") if (n == len(bullets) - 1 and not has_stack) else None)
                 for n, t in enumerate(bullets)]
        if has_stack:
            label, body = compose_stack(stack_fmt, items)
            lines.append(Line(label, body, ts_proto))
        ops.append(Op(r["start"], r["end"], lines))
    pj = tmap.get("projects")
    if pj:
        fmt = LineFormat(**pj["format"])
        items = [p for p in resume.get("projects", []) if clean_line(p.get("name", ""))]
        lines = []
        for n, p in enumerate(items):
            body = " ".join(clean_line(x) for x in [p.get("description", ""), *p.get("highlights", [])] if clean_line(x))
            label, text = compose_named(fmt, p["name"], body)
            lines.append(Line(label, text, pj["proto"], pj.get("last_proto") if n == len(items) - 1 else None))
        ops.append(Op(pj["start"], pj["end"], lines))
    trail = set(tmap.get("trail_br", []))
    for op in ops:
        if op.lines:
            last = op.lines[-1]
            if (last.final_proto if last.final_proto is not None else last.proto) in trail:
                last.tail = "\n"
    return sorted(ops, key=lambda o: (o.start, o.end))


def removed_indexes(tmap: dict[str, Any]) -> set[int]:
    """Body children whose text the template does not own: the tailored regions."""
    out: set[int] = set()
    h = tmap.get("headline")
    if h and h["kind"] != "inline":
        out.add(h["paragraph"])
    if tmap.get("summary"):
        out.add(tmap["summary"]["paragraph"])
    for region in (tmap.get("skills"), tmap.get("projects"), *tmap.get("roles", [])):
        if region:
            out.update(range(region["start"], region["end"]))
    return out


def expected_paragraphs(kid_texts: list[list[str]], tmap: dict[str, Any], resume: dict[str, Any]) -> list[str]:
    """Every paragraph text the filled DOCX must have: the template's fixed text with the regions replaced."""
    ops = layout(tmap, resume)
    inserts: dict[int, list[str]] = {}
    removed: set[int] = set()
    patched: dict[int, str] = {}
    for op in ops:
        if op.inline:
            t = kid_texts[op.start][0]
            patched[op.start] = t[:op.inline["offset"]] + op.inline["text"] + t[op.inline["offset"] + op.inline["length"]:]
            continue
        inserts.setdefault(op.start, []).extend(line.text for line in op.lines)
        removed.update(range(op.start, op.end))
    out: list[str] = []
    for i, texts in enumerate(kid_texts):
        out.extend(inserts.get(i, []))
        if i in removed:
            continue
        out.extend([patched[i], *texts[1:]] if i in patched else texts)
    out.extend(inserts.get(len(kid_texts), []))
    return out


# ---------------------------------------------------------------- fill

def _patch_inline(p: ET.Element, op: Op) -> None:
    ts = [el for el, _ in pieces(p) if el.tag == W + "t"]
    idx = op.inline["t_index"]
    if idx >= len(ts):
        raise TemplateError("the headline run is not where the template map says; import the template again")
    ts[idx].text = op.inline["text"]
    ts[idx].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def fill(template: Path | str, tmap: dict[str, Any], resume: dict[str, Any], out: Path | str) -> Path:
    """Write the tailored DOCX: the template with its regions replaced by clones holding the resume's text."""
    pkg = Package(template)
    if len(pkg.kids) != tmap["children"]:
        raise TemplateError("the template no longer matches its map; import it again")
    kids = pkg.kids
    ops = layout(tmap, resume)
    inserts: dict[int, list[ET.Element]] = {}
    removed: set[int] = set()
    for op in ops:
        if op.inline:
            _patch_inline(kids[op.start], op)
            continue
        elements = []
        for n, line in enumerate(op.lines):
            proto = kids[line.final_proto if line.final_proto is not None and n == len(op.lines) - 1 else line.proto]
            if line.final_proto is not None and n == len(op.lines) - 1 and (shape(proto)[0] is None) != (shape(kids[line.proto])[0] is None):
                proto = kids[line.proto]
            elements.append(make_paragraph(proto, line.label, line.body, bool(line.tail)))
        inserts.setdefault(op.start, []).extend(elements)
        removed.update(range(op.start, op.end))
    new: list[ET.Element] = []
    for i, kid in enumerate(kids):
        new.extend(inserts.get(i, []))
        if i not in removed:
            new.append(kid)
    new.extend(inserts.get(len(kids), []))
    pkg.body[:] = new
    data = serialize_xml(pkg.root, pkg.parts[DOCUMENT])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        for info in pkg.infos:
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = info.external_attr
            z.writestr(zi, data if info.filename == DOCUMENT else pkg.parts[info.filename])
    return out


# ---------------------------------------------------------------- the template and its map

def map_path(docx: Path | str) -> Path:
    docx = Path(docx)
    return docx.with_name(docx.name + ".map.json")


def import_id(docx: Path) -> str:
    """Another text for each import, also of the same file, and for a file changed since; "" when none was imported."""
    try:
        return sha256_file(docx) + str(json.loads(map_path(docx).read_text(encoding="utf-8")).get("imported", ""))
    except (OSError, ValueError, AttributeError):
        return ""


@dataclass
class Template:
    path: Path
    map: dict[str, Any]

    def package(self) -> Package:
        return Package(self.path)

    def fixed_lines(self) -> list[tuple[str, str]]:
        """(label, text) of every non-empty line the template owns: everything outside the tailored regions,
        plus the text of headers and footers."""
        pkg = self.package()
        removed = removed_indexes(self.map)
        inline = {h["paragraph"]: h for h in [self.map.get("headline")] if h and h["kind"] == "inline"}
        names = {c["i"]: ", ".join(c["class"]) for c in self.map.get("classes", [])}
        out: list[tuple[str, str]] = []
        for i, kid in enumerate(pkg.kids):
            if i in removed:
                continue
            for n, text in enumerate(child_texts(kid)):
                if i in inline and n == 0:
                    h = inline[i]
                    text = text[:h["offset"]] + text[h["offset"] + h["length"]:]
                if text.strip():
                    out.append((f"template line {i}" + (f" ({names[i]})" if names.get(i) else ""), text))
        for name, data in pkg.parts.items():
            if re.match(r"word/(header|footer)\d*\.xml$", name):
                for p in parse_xml(data).iter(W + "p"):
                    if para_text(p).strip():
                        out.append((f"template {name.split('/')[-1]}", para_text(p)))
        return out

    def expected(self, resume: dict[str, Any]) -> list[str]:
        pkg = self.package()
        return expected_paragraphs([child_texts(k) for k in pkg.kids], self.map, resume)


def load_template(docx: Path | str) -> Template | None:
    """The template of a track, or None when there is no map. Raises TemplateError when the file changed since import."""
    docx = Path(docx)
    mp = map_path(docx)
    if not mp.is_file():
        return None
    try:
        tmap = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise TemplateError(f"{mp.name} cannot be read: {e}; import the template again") from e
    if not isinstance(tmap, dict) or tmap.get("version") != MAP_VERSION:
        raise TemplateError(f"{mp.name} is from another version; import the template again")
    if not docx.is_file():
        raise TemplateError(f"{docx.name} is missing but {mp.name} exists; import the template again")
    if sha256_file(docx) != tmap.get("sha256"):
        raise TemplateError(f"{docx.name} changed since it was imported; run `jobinthebag template import` again")
    return Template(docx, tmap)


# ---------------------------------------------------------------- checking a filled DOCX

def verify_filled(out: Path | str, template: Template, resume: dict[str, Any]) -> list[str]:
    """Problems found when the filled DOCX is read back (empty when it is exactly what the template and the
    built resume allow). Compares every paragraph, every hyperlink and every other part of the package."""
    problems: list[str] = []
    try:
        got = Package(out)
    except TemplateError as e:
        return [str(e)]
    tpl = template.package()
    want = expected_paragraphs([child_texts(k) for k in tpl.kids], template.map, resume)
    have = [t for k in got.kids for t in child_texts(k)]
    shown = 0
    for n in range(max(len(want), len(have))):
        w, h = (want[n] if n < len(want) else None), (have[n] if n < len(have) else None)
        if w != h and shown < 4:
            shown += 1
            if h is None:
                problems.append(f"paragraph {n} is missing: expected {preview(w or '', 90)!r}")
            elif w is None:
                problems.append(f"paragraph {n} is extra: {preview(h, 90)!r}")
            else:
                at = next((i for i, (a, b) in enumerate(zip(w, h, strict=False)) if a != b), min(len(w), len(h)))
                lo = max(0, at - 25)
                problems.append(f"paragraph {n} differs at character {at}: expected ...{w[lo:at + 45]!r}, "
                                f"found ...{h[lo:at + 45]!r}")
    if want != have:
        diff = sum(1 for a, b in zip(want, have, strict=False) if a != b) + abs(len(want) - len(have))
        problems.append(f"{diff} paragraph(s) differ in all (expected {len(want)}, found {len(have)})")
    removed = removed_indexes(template.map)
    want_links = [lk for i, k in enumerate(tpl.kids) if i not in removed for lk in child_links(k, tpl.rels)]
    have_links = [lk for k in got.kids for lk in child_links(k, got.rels)]
    if want_links != have_links:
        problems.append(f"hyperlinks differ: expected {[t for t, _ in want_links]}, found {[t for t, _ in have_links]}")
    for name in sorted(set(tpl.parts) | set(got.parts)):
        if name == DOCUMENT:
            continue
        if name not in got.parts:
            problems.append(f"part {name} is missing")
        elif name not in tpl.parts:
            problems.append(f"part {name} was added")
        elif tpl.parts[name] != got.parts[name]:
            if re.match(r"word/(header|footer)\d*\.xml$", name):
                problems.append(f"the text of {name.split('/')[-1]} changed")
            else:
                problems.append(f"part {name} changed")
    return problems


# ---------------------------------------------------------------- fonts

def docx_fonts(path: Path | str) -> tuple[list[str], set[str]]:
    """(font names, names of the fonts embedded in the file) from word/fontTable.xml, in file order."""
    try:
        with zipfile.ZipFile(path) as z:
            data = z.read("word/fontTable.xml")
    except (OSError, KeyError, zipfile.BadZipFile):
        return [], set()
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return [], set()
    names, embedded = [], set()
    for f in root.findall(W + "font"):
        name = f.get(W + "name")
        if not name:
            continue
        names.append(name)
        if any(f.find(W + tag) is not None for tag in ("embedRegular", "embedBold", "embedItalic", "embedBoldItalic")):
            embedded.add(name)
    return names, embedded


# ---------------------------------------------------------------- import: classify the paragraphs

DATE_LINE = re.compile(
    r"^\s*(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d\d\s*(?:-|to)\s*"
    r"(?:(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d\d|present|current|now|date)",
    re.I)
PLACEHOLDER = re.compile(r"\{\{.*?\}\}|\[\[.*?\]\]|<<.*?>>|lorem ipsum|\b(?:your|insert|enter|add)\b[^.]{0,30}\bhere\b", re.I)
_SECTION_NAMES = {
    "summary": ("summary", "professional summary", "profile", "about", "about me", "objective", "career summary"),
    "skills": ("skills", "core skills", "key skills", "technical skills", "skills and tools", "skills & tools"),
    "experience": ("experience", "work experience", "professional experience", "employment", "employment history",
                   "work history", "career history"),
    "projects": ("projects", "personal projects", "selected projects", "key projects"),
    "education": ("education", "education & training", "education and training", "qualifications", "certifications",
                  "training"),
}
_SECTION_RX = (("skills", r"skill|competenc"), ("experience", r"experience|employment|work history|career"),
               ("projects", r"project"), ("education", r"educat|qualif|training|certif|course|academic"),
               ("summary", r"summary|profile|objective|about"))
KNOWN_KINDS = ("summary", "skills", "experience", "projects", "education")


@dataclass
class Analysis:
    track: str
    rows: list[tuple[int, list[str], str]] = field(default_factory=list)      # (child, classes, text preview)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    infos: list[str] = field(default_factory=list)
    tmap: dict[str, Any] | None = None

    @property
    def fixed_rows(self) -> list[tuple[int, list[str], str]]:
        return [r for r in self.rows if any(c in FIXED_CLASSES for c in r[1])]

    def lines(self) -> list[str]:
        out = [f"classification ({len(self.rows)} paragraphs/blocks):"]
        for i, classes, text in self.rows:
            out.append(f"  {i:>3}  {', '.join(classes) or 'fixed':<26} {text}")
        counts: dict[str, int] = {}
        for _, classes, _ in self.rows:
            for c in classes:
                counts[c] = counts.get(c, 0) + 1
        out.append("counts: " + ", ".join(f"{c} {n}" for c, n in sorted(counts.items())))
        fixed = self.fixed_rows
        out.append(f"fixed template text ({len(fixed)} lines, copied as written and checked on every render):")
        out += [f"  {i:>3}  {', '.join(c)}: {t}" for i, c, t in fixed]
        for title, items in (("info", self.infos), ("warnings", self.warnings), ("errors", self.errors)):
            if items:
                out.append(f"{title} ({len(items)}):")
                out += [f"  - {x}" for x in items]
        if not (self.infos or self.warnings or self.errors):
            out.append("no warnings, no errors")
        return out


FIXED_CLASSES = {"name", "contact", "right_to_work", "heading", "role_heading", "role_dates", "role_extra",
                 "education", "other"}


def _heading_kind(text: str, labels: dict[str, str]) -> str:
    k = key(text).rstrip(":").strip()
    for lk, lv in labels.items():
        if key(lv) == k and lk in KNOWN_KINDS:
            return lk
    for kind, names in _SECTION_NAMES.items():
        if k in names:
            return kind
    for kind, rx in _SECTION_RX:
        if re.search(rx, k):
            return kind
    return "other"


def _is_heading(p: ET.Element, text: str, labels: dict[str, str]) -> bool:
    t = norm(text)
    if not t or is_listy(p) or len(t.split()) > 6:
        return False
    if re.match(r"(?i)^(heading|title|subtitle)", style_of(p)):
        return True
    k = key(t).rstrip(":").strip()
    return k in {key(v) for v in labels.values()} or any(k in names for names in _SECTION_NAMES.values())


def _text_pieces(p: ET.Element) -> list[tuple[ET.Element, str, int]]:
    """(element, text, offset in the paragraph text) for each `w:t` outside a hyperlink."""
    out, pos = [], 0
    linked = {id(t) for h in p.iter(W + "hyperlink") for t, _ in pieces(h)}
    for el, text in pieces(p):
        if el.tag == W + "t" and id(el) not in linked:
            out.append((el, text, pos))
        pos += len(text)
    return out


def analyze(docx: Path | str, track: dict[str, Any], bullets: list[Any], track_name: str) -> Analysis:
    """Classify every paragraph of a DOCX against the track and the bullet bank. `tmap` is set only when there
    are no errors."""
    A = Analysis(track_name)
    pkg = Package(docx)
    kids = pkg.kids
    n = len(kids)
    texts = [para_text(k) if k.tag == W + "p" else " ".join(child_texts(k)) for k in kids]
    ps = [k if k.tag == W + "p" else None for k in kids]
    cls: list[list[str]] = [[] for _ in kids]
    basics = track.get("basics", {})
    labels = (track.get("meta") or {}).get("labels") or {}
    work = track.get("work", [])
    bank: dict[str, set[str]] = {}
    for b in bullets:
        bank.setdefault(b.role, set()).add(norm(b.text))
    if not any(p is not None for p in ps):
        A.errors.append("the DOCX has no paragraphs")
        return A
    for i, k in enumerate(kids):
        if ps[i] is None and k.tag != W + "sectPr":
            A.warnings.append(f"block {i} is a {k.tag.split('}')[-1]}, not a paragraph; it is kept as fixed text and "
                              "its contents are not tailored (use one column, no tables or text boxes)")
    for tag, what in ((W + "drawing", "an image or drawing"), (W + "pict", "a drawing"), (W + "txbxContent", "a text box")):
        if any(True for _ in pkg.body.iter(tag)):
            A.warnings.append(f"the template contains {what}; it is kept but ATS programs may not read it")

    def listy(i: int) -> bool:
        return ps[i] is not None and is_listy(ps[i])

    def blank(i: int) -> bool:
        return not texts[i].strip()

    # ---- the name
    name = basics.get("name", "")
    name_i = next((i for i in range(min(n, 12)) if ps[i] is not None and key(texts[i]) == key(name)), None)
    if name_i is not None:
        cls[name_i].append("name")
    else:
        A.warnings.append(f"the name {name!r} is not alone on a line of the template; no line was classified as the name")

    # ---- role headings, in the track's order
    role_at: list[int] = []
    pos = 0
    for w in work:
        found = None
        for strict in (True, False):
            for i in range(pos, n):
                if ps[i] is None or listy(i) or blank(i) or i == name_i:
                    continue
                t, pk, nk = key(texts[i]), key(w["position"]), key(w["name"])
                if nk in t and (t.startswith(pk) if strict else pk in t) and len(t) < 300:
                    found = i
                    break
            if found is not None:
                break
        if found is None:
            A.errors.append(f"the track's role {w['name']!r} ({w['position']}) has no heading line in the template"
                            + ("; roles must appear in the same order as in the track" if role_at else ""))
            continue
        role_at.append(found)
        pos = found + 1
    role_set = set(role_at)

    # ---- section headings
    heads: dict[int, str] = {}
    for i in range(n):
        if ps[i] is not None and i not in role_set and i != name_i and _is_heading(ps[i], texts[i], labels):
            heads[i] = _heading_kind(texts[i], labels)
            cls[i].append("heading")
    known_heads = sorted(i for i, kd in heads.items() if kd in KNOWN_KINDS)
    first_boundary = min([*known_heads, *role_at, n])
    top = [i for i in range(first_boundary) if ps[i] is not None and i != name_i]

    # ---- the top block: headline, contact, right to work, summary
    label = basics.get("label", "")
    headline = None
    for i in top:
        p = ps[i]
        if key(texts[i]) == key(label) and label:
            ts = _text_pieces(p)
            if len(ts) == 1:
                headline = ("inline", i, ts[0])
            else:
                headline = ("paragraph", i, None)
            break
    if headline is None and label:
        for i in top:
            for el, text, off in _text_pieces(ps[i]):
                if key(text) == key(label):
                    headline = ("inline", i, (el, text, off))
                    break
            if headline:
                break
    if headline is None and label:
        best = (0.0, None)
        for i in top:
            for el, text, off in _text_pieces(ps[i]):
                score = jaccard(text, label)
                if score > best[0] and "@" not in text:
                    best = (score, (i, (el, text, off)))
        if best[0] >= 0.35 and best[1]:
            headline = ("inline", best[1][0], best[1][1])
            A.infos.append(f"headline: the template shows {preview(headline[2][1].strip(), 90)!r}, the track's base is "
                           f"{preview(label, 90)!r}; the tailored headline replaces it")
    tmap_headline = None
    if headline:
        kind, i, piece = headline
        cls[i].append("headline")
        if kind == "inline":
            el, text, off = piece
            lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
            tmap_headline = {"kind": "inline", "paragraph": i, "offset": off, "length": len(text), "prefix": lead,
                             "trailing": trail, "t_index": [e for e, _ in pieces(ps[i]) if e.tag == W + "t"].index(el)}
        else:
            tmap_headline = {"kind": "paragraph", "paragraph": i}
    elif label:
        A.warnings.append("no headline line found; the tailored headline will not appear in the DOCX")

    email, phone = basics.get("email", ""), basics.get("phone", "")
    digits = re.sub(r"\D", "", phone)[-7:]
    contact_i = None
    for i in top:
        t = texts[i]
        if (email and email.casefold() in t.casefold()) or (digits and digits in re.sub(r"\D", "", t)) \
                or list(ps[i].iter(W + "hyperlink")):
            contact_i = i
            cls[i].append("contact")
            break
    if contact_i is None and (email or phone):
        A.warnings.append("no contact line found (an email address, phone number or link)")
    else:
        shown = texts[contact_i] if contact_i is not None else ""
        links = " ".join(t for _, t in child_links(kids[contact_i], pkg.rels)) + " " + \
            " ".join(tg for _, tg in child_links(kids[contact_i], pkg.rels)) if contact_i is not None else ""
        have = (shown + " " + links).casefold()
        missing = []
        for what, val in (("email", email), ("phone", phone), *[(p.get("network", "profile"), p.get("url", ""))
                                                              for p in basics.get("profiles", [])]):
            v = re.sub(r"^https?://(www\.)?", "", val).casefold().rstrip("/")
            if val and v not in have and re.sub(r"\D", "", val) not in re.sub(r"\D", "", have) if what == "phone" \
                    else (val and v not in have):
                missing.append(what)
        city = (basics.get("location") or {}).get("city", "")
        if city and city.casefold() not in have:
            missing.append("city")
        if missing and contact_i is not None:
            A.warnings.append(f"contact line does not show the track's {', '.join(missing)}: template "
                              f"{preview(shown, 100)!r}")

    rtw = basics.get("rightToWork", "")
    if rtw:
        rtw_i = next((i for i in top if key(texts[i]) == key(rtw)), None)
        if rtw_i is None:
            rtw_i = next((i for i in top if jaccard(texts[i], rtw) >= 0.6 and not cls[i]), None)
            if rtw_i is not None:
                A.warnings.append(f"right to work: template {preview(texts[rtw_i], 100)!r} differs from the track "
                                  f"{preview(rtw, 100)!r}")
        if rtw_i is not None:
            cls[rtw_i].append("right_to_work")
        else:
            A.warnings.append(f"the track's right to work text {preview(rtw, 100)!r} is not in the template")

    summary = basics.get("summary", "")
    sum_zone = [i for i in range(first_boundary if not known_heads or heads.get(known_heads[0]) != "summary" else
                                 (known_heads[1] if len(known_heads) > 1 else n))
                if ps[i] is not None and i != name_i and not cls[i] and not blank(i) and i not in heads]
    summary_i = next((i for i in sum_zone if key(texts[i]) == key(summary)), None)
    if summary_i is None and summary:
        best = max(((jaccard(texts[i], summary), i) for i in sum_zone), default=(0.0, None))
        if best[0] >= 0.35:
            summary_i = best[1]
        else:
            long_ones = [i for i in sum_zone if len(texts[i].split()) >= 20 and not listy(i)]
            summary_i = long_ones[0] if long_ones else None
        if summary_i is not None:
            A.infos.append(f"summary: the template shows {preview(texts[summary_i], 90)!r}, the track's base is "
                           f"{preview(summary, 90)!r}; the tailored summary replaces it")
    if summary_i is not None:
        cls[summary_i].append("summary")
    elif summary:
        A.warnings.append("no summary paragraph found; the tailored summary will not appear in the DOCX")

    # ---- sections
    def section_range(kind: str) -> list[int]:
        for h in known_heads:
            if heads[h] == kind:
                end = min([x for x in (*known_heads, *role_at) if x > h], default=n)
                if kind == "experience":
                    end = min([x for x in known_heads if x > h], default=n)
                return list(range(h + 1, end))
        return []

    tmap: dict[str, Any] = {"version": MAP_VERSION, "track": track_name, "children": n,
                            "trail_br": [i for i, p in enumerate(ps) if p is not None and trailing_br(p) is not None]}
    if tmap_headline:
        tmap["headline"] = tmap_headline
    if summary_i is not None:
        tmap["summary"] = {"paragraph": summary_i}

    # skills
    skill_names = [s["name"] for s in track.get("skills", [])]

    def label_of(i: int, names: list[str]) -> tuple[str, bool]:
        """(label, found in names) of a "Label: text" line."""
        t = norm(texts[i])
        for nm in sorted(names, key=len, reverse=True):
            if key(t).startswith(key(nm)) and re.match(r"\s*:", t[len(norm(nm)):] or ""):
                return norm(nm), True
        m = re.match(r"^(.{1,120}?)\s*:", t)
        return (m.group(1) if m else ""), False

    skill_zone = section_range("skills")
    s_lines = []
    for i in skill_zone:
        if ps[i] is None or blank(i):
            continue
        lab, known = label_of(i, skill_names)
        if lab:
            s_lines.append(i)
            cls[i].append("skills_line")
            if not known:
                A.warnings.append(f"skills line {preview(texts[i], 60)!r} has a label that is not a category of the track")
    if s_lines:
        run = [s_lines[0]]
        for i in s_lines[1:]:
            if i == run[-1] + 1:
                run.append(i)
            else:
                cls[i].remove("skills_line")
                A.warnings.append(f"skills line {i} comes after a gap and stays fixed text")
        first_label = label_of(run[0], skill_names)[0]
        fmt = named_format(ps[run[0]], first_label)
        tmap["skills"] = {"start": run[0], "end": run[-1] + 1, "proto": run[0], "format": asdict(fmt),
                          "last_proto": run[-1] if run[-1] != run[0] else None}
        for nm in skill_names:
            if not any(key(label_of(i, skill_names)[0]) == key(nm) for i in run):
                A.infos.append(f"track skills category {nm!r} has no line in the template (the plan's own categories are written)")
        for i in run:
            lab, known = label_of(i, skill_names)
            sk = next((s for s in track.get("skills", []) if key(s["name"]) == key(lab)), None)
            if sk and norm(texts[i].split(":", 1)[1]).rstrip(" .").casefold() != norm(", ".join(sk["keywords"])).rstrip(" .").casefold():
                A.infos.append(f"skills line {lab!r}: the template shows {preview(norm(texts[i].split(':', 1)[1]), 70)!r}, "
                               f"the track's base is {preview(', '.join(sk['keywords']), 70)!r}; the tailored line replaces it")
    elif skill_names:
        A.warnings.append("no skills lines found; the tailored skills will not appear in the DOCX")

    # projects
    project_names = [p["name"] for p in track.get("projects", [])]
    proj_zone = section_range("projects")
    p_lines = []
    for i in proj_zone:
        if ps[i] is None or blank(i):
            continue
        lab, known = label_of(i, project_names)
        if lab:
            p_lines.append(i)
            cls[i].append("project")
            if not known:
                A.warnings.append(f"project line {preview(texts[i], 60)!r} is not a project of the track")
    if p_lines:
        run = [p_lines[0]]
        for i in p_lines[1:]:
            if i == run[-1] + 1:
                run.append(i)
            else:
                cls[i].remove("project")
                A.warnings.append(f"project line {i} comes after a gap and stays fixed text")
        fmt = named_format(ps[run[0]], label_of(run[0], project_names)[0])
        tmap["projects"] = {"start": run[0], "end": run[-1] + 1, "proto": run[0], "format": asdict(fmt),
                            "last_proto": run[-1] if run[-1] != run[0] else None}
        for pj in track.get("projects", []):
            if not any(key(label_of(i, project_names)[0]) == key(pj["name"]) for i in run):
                A.warnings.append(f"the track's project {pj['name']!r} is not in the template")
            else:
                i = next(i for i in run if key(label_of(i, project_names)[0]) == key(pj["name"]))
                body = " ".join(x for x in [pj.get("description", ""), *pj.get("highlights", [])] if x)
                tail = norm(texts[i][len(norm(pj["name"])):]).lstrip(": ")
                if key(tail).rstrip(".") != key(body).rstrip("."):
                    A.infos.append(f"project {pj['name']!r}: the template shows {preview(tail, 70)!r}, the track says "
                                   f"{preview(body, 70)!r}; the track's text is written")
    elif project_names:
        A.warnings.append("no project lines found; the track's projects will not appear in the DOCX")

    # education
    edu_zone = [i for i in section_range("education") if ps[i] is not None and not blank(i)]
    for i in edu_zone:
        cls[i].append("education")
    for ed in track.get("education", []):
        inst = key(ed.get("institution", ""))
        yr = (ed.get("endDate") or ed.get("startDate") or "")[:4]
        hit = next((i for i in edu_zone if inst in key(texts[i])), None)
        if hit is None:
            A.warnings.append(f"the track's education {ed.get('institution')!r} is not in the template")
            continue
        miss = [x for x in (key(ed.get("area", "")), yr) if x and x not in key(texts[hit])]
        if miss:
            A.warnings.append(f"education line {preview(texts[hit], 90)!r} does not show {miss} from the track")
    for i in edu_zone:
        if not any(key(ed.get("institution", "")) in key(texts[i]) for ed in track.get("education", [])):
            A.warnings.append(f"education line {preview(texts[i], 90)!r} is not in the track's education")

    # ---- roles
    ends = []
    stops = sorted([*role_at, *known_heads])
    for h in role_at:
        ends.append(min([x for x in stops if x > h], default=n - (1 if kids[-1].tag == W + "sectPr" else 0)))
    bank_all = {t for ts in bank.values() for t in ts}
    roles_map = []
    stack_fmt = None
    stack_proto = None
    first_bullet = None
    for w, h, end in zip(work, role_at, ends, strict=False):
        cls[h].append("role_heading")
        j = h + 1
        dates_i = None
        if j < end and ps[j] is not None and not blank(j) and not listy(j) and j not in heads:
            dates_i = j
            cls[j].append("role_dates")
            if not DATE_LINE.match(texts[j]):
                A.warnings.append(f"role {w['name']!r}: the line under the heading, {preview(texts[j], 80)!r}, does not start with dates")
            j += 1
        else:
            A.warnings.append(f"role {w['name']!r}: no dates line under the heading")
        start_year = (w.get("startDate") or "")[:4]
        end_year = (w.get("endDate") or "")[:4]
        role_text = " | ".join(texts[x] for x in (h, dates_i) if x is not None)
        while j < end and ps[j] is not None and not blank(j) and not listy(j) and norm(texts[j]) not in bank.get(w["name"], set()) \
                and not STACK_RX.match(texts[j]) and j not in heads:
            cls[j].append("role_extra")
            role_text += " | " + texts[j]
            j += 1
        s = j
        bank_here = bank.get(w["name"], set())
        while j < end and ps[j] is not None and not blank(j) and not STACK_RX.match(texts[j]) \
                and (listy(j) or norm(texts[j]) in bank_here):
            cls[j].append("bullet")
            if norm(texts[j]) not in bank_here:
                near = max(((jaccard(texts[j], b), b) for b in bank_here), default=(0.0, ""))
                other = "" if near[0] < 0.4 else f"; the closest bank bullet is {preview(near[1], 90)!r}"
                where = " (it is in the bank under another role)" if norm(texts[j]) in bank_all else ""
                A.warnings.append(f"role {w['name']!r}: bullet {preview(texts[j], 90)!r} is not in bullets.toml{where}{other}")
            j += 1
        bullets_end = j
        ts_i = None
        if j < end and ps[j] is not None and STACK_RX.match(texts[j]):
            f = stack_format(ps[j])
            if f is not None:
                ts_i = j
                cls[j].append("techstack")
                if stack_fmt is None:
                    stack_fmt, stack_proto = f, j
                j += 1
        for x in range(j, end):
            if ps[x] is not None and not blank(x) and listy(x):
                A.warnings.append(f"role {w['name']!r}: list line {preview(texts[x], 80)!r} comes after the tech stack line or a "
                                  "gap and stays fixed text")
        # fixed lines of the role against the track
        if start_year and start_year not in role_text:
            A.warnings.append(f"role {w['name']!r}: the template lines {preview(role_text, 100)!r} do not show the track's start year {start_year}")
        elif end_year and end_year not in role_text:
            A.warnings.append(f"role {w['name']!r}: the template lines {preview(role_text, 100)!r} do not show the track's end year {end_year}")
        elif not end_year and not re.search(r"present|current|now", role_text, re.I):
            A.warnings.append(f"role {w['name']!r}: the track has no end date but the template lines {preview(role_text, 100)!r} "
                              "do not say present or current")
        loc = w.get("location", "")
        if loc and key(loc) not in key(role_text):
            A.warnings.append(f"role {w['name']!r}: the track's location {loc!r} is not in the template lines {preview(role_text, 100)!r}")
        for piece in _summary_pieces(w):
            if key(piece) not in key(role_text):
                A.warnings.append(f"role {w['name']!r}: the track says {piece!r} but the template lines read {preview(role_text, 140)!r}")
        if w.get("highlights") and s == bullets_end:
            A.warnings.append(f"role {w['name']!r}: no bullet paragraph in the template; bullets are copied from another role")
        region_end = j
        entry: dict[str, Any] = {"name": w["name"], "heading": h, "dates": dates_i, "start": s, "end": region_end,
                                 "bullet_proto": s if bullets_end > s else None, "techstack": ts_i}
        entry["last_bullet_proto"] = (bullets_end - 1) if (bullets_end - 1 > s and ts_i is None and region_end == bullets_end) else None
        roles_map.append(entry)
        if bullets_end > s and first_bullet is None:
            first_bullet = s
        # tailored text against the track's base (information only)
        base = [norm(x) for x in w.get("highlights", [])]
        shown_b = [norm(texts[x]) for x in range(s, bullets_end)]
        if base != shown_b:
            A.infos.append(f"role {w['name']!r}: the template has {len(shown_b)} bullet(s), the track's base has {len(base)}")
        if ts_i is not None and w.get("techStack"):
            want = ", ".join(w["techStack"])
            body = STACK_RX.sub("", norm(texts[ts_i])).rstrip(". ")
            if key(body) != key(want):
                A.infos.append(f"role {w['name']!r}: the tech stack line shows {preview(body, 70)!r}, the track's base is "
                               f"{preview(want, 70)!r}; the tailored line replaces it")
        elif ts_i is None and w.get("techStack"):
            A.warnings.append(f"role {w['name']!r}: the track has a tech stack but the template has no tech stack line there")
        elif ts_i is not None and not w.get("techStack"):
            A.infos.append(f"role {w['name']!r}: the template has a tech stack line, the track has none; the line is left out of the DOCX")
    tmap["roles"] = roles_map
    if stack_fmt is not None:
        tmap["techstack"] = {"proto": stack_proto, "format": asdict(stack_fmt)}
    elif any(w.get("techStack") for w in work):
        A.warnings.append("no tech stack line in the template; the tailored tech stack lines will not appear in the DOCX")
    if first_bullet is not None:
        tmap["bullet_fallback"] = first_bullet
    elif any(w.get("highlights") for w in work):
        A.errors.append("the template has no bullet paragraph in any role to copy for the tailored bullets")

    # ---- a role heading the track does not know
    for i in range(n - 1):
        if ps[i] is None or blank(i) or listy(i) or i in role_set or ps[i + 1] is None or i == name_i:
            continue
        if DATE_LINE.match(texts[i + 1]) and not DATE_LINE.match(texts[i]) and "role_dates" not in cls[i + 1]:
            A.errors.append(f"the template has a role line {preview(texts[i], 90)!r} (dates follow: {preview(texts[i + 1], 50)!r}) "
                            "that is not a role in the track; add it to the track or remove it from the template")

    # ---- everything else is fixed text
    for i in range(n):
        if kids[i].tag == W + "sectPr":
            continue
        if not cls[i]:
            cls[i].append("blank" if not texts[i].strip() else "other")
        if ps[i] is not None and texts[i].strip() and any(c in FIXED_CLASSES for c in cls[i]) \
                and PLACEHOLDER.search(texts[i]):
            A.warnings.append(f"line {i} looks like placeholder text: {preview(texts[i], 90)!r}")
    A.rows = [(i, cls[i], preview(texts[i])) for i in range(n) if kids[i].tag != W + "sectPr"]
    tmap["classes"] = [{"i": i, "class": cls[i]} for i in range(n) if kids[i].tag != W + "sectPr"]
    if not A.errors:
        A.tmap = tmap
    return A


def _summary_pieces(work: dict[str, Any]) -> list[str]:
    s = work.get("summary")
    lines = [s] if isinstance(s, str) else list(s or [])
    out = []
    for line in lines:
        out += [p.strip() for p in str(line).split(" | ") if p.strip()]
    return out


# ---------------------------------------------------------------- import: writing the files

def import_template(source: Path | str, dest: Path | str, track: dict[str, Any], bullets: list[Any],
                    track_name: str, write: bool = True) -> Analysis:
    """Analyse `source` and, unless there are errors, copy it to `dest` with a map next to it. The source file is
    only ever read."""
    source, dest = Path(source), Path(dest)
    if source.suffix.lower() != ".docx":
        raise TemplateError(f"{source.name} is not a .docx file (in Google Docs: File, Download, Microsoft Word)")
    analysis = analyze(source, track, bullets, track_name)
    if analysis.errors or not write:
        return analysis
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != dest.resolve():
        dest.write_bytes(source.read_bytes())
    analysis.tmap["template"] = dest.name
    analysis.tmap["sha256"] = sha256_file(dest)
    analysis.tmap["imported"] = secrets.token_hex(8)
    map_path(dest).write_text(json.dumps(analysis.tmap, indent=2) + "\n", encoding="utf-8")
    return analysis
