"""Read the look of a Word file: its fonts, sizes, colours, margins and spacing, and how it sets the name, the section
headings, the job titles with their dates, and the bullets. Any resume or template will do, whoever's it is: the words are
only used to tell the lines apart, and nothing of them is kept. Standard library only, so it needs no Word."""
from __future__ import annotations

import io
import re
import statistics
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume.docx_template import _SECTION_NAMES, _SECTION_RX, W, key
from jobinthebag.resume.look import DEFAULT, RANGES, TEXT, Own, own_problems

MAX_FILE, MAX_XML = 10_000_000, 30_000_000
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_NAMES = {n for names in _SECTION_NAMES.values() for n in names} | {
    "objective", "objectives", "skills & abilities", "skills and abilities", "languages", "interests", "hobbies", "references", "awards", "achievements", "publications", "volunteering", "contact", "contact details",
    "personal details", "courses", "strengths", "key achievements", "career objective", "personal statement", "tools", "expertise"}
_DATES = re.compile(r"(?:(?:[A-Za-z]{3,9}\.?\s+|\d\d?/)?(?:19|20)\d\d)\s*(?:[-\u2013\u2014]|to)\s*(?:(?:[A-Za-z]{3,9}\.?\s+|\d\d?/)?(?:19|20)\d\d|present|current|now|today|date)"
                    r"|\[[^\]]*(?:start date|dates? from)[^\]]*\]", re.I)      # the last is how templates ask for them
_MARKS = "\u2022\u25cf\u25aa\u25a0\u25e6\u25cb\u2023\u27a2\u2043\u00b7"
# What bullets are in the files of others -> the nearest of ours. The private letters are those of Symbol and Wingdings.
_BULLET = {"\u25aa": "\u25aa", "\u25a0": "\u25aa", "\uf0a7": "\u25aa", "\uf06e": "\u25aa", "\u25e6": "\u25e6", "\u25cb": "\u25e6", "o": "\u25e6", "-": "-",
           "\uf02d": "-", "\u2013": "-", "\u2014": "-", "\u2043": "-"}


@dataclass
class Line:
    """A paragraph as it looks."""
    text: str
    runs: list[tuple[str, dict[str, Any]]]
    para: dict[str, Any]
    cell: tuple[int, int] | None = None     # the row of a table it is in, and which cell of the row
    before: float = 0.0                     # all the room above it, in points


@dataclass
class Found:
    own: Own
    says: list[str] = field(default_factory=list)       # what was left out or changed, in words for the user


# ---------------------------------------------------------------- the file

def _open(data: bytes) -> dict[str, ET.Element]:
    """The parts of the file that say how it looks."""
    if len(data) > MAX_FILE:
        raise JobInTheBagError("that file is larger than 10 MB")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise JobInTheBagError("that is an old .doc file, or it has a password. In Word, save it as a .docx without a password, then add that")
    wanted = re.compile(r"word/(document|styles|numbering|header\d*|theme/theme\d*)\.xml")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = [i for i in z.infolist() if wanted.fullmatch(i.filename)]
            if sum(i.file_size for i in infos) > MAX_XML:
                raise JobInTheBagError("that Word file is too large to read")
            parts = {i.filename[5:-4]: ET.fromstring(z.read(i)) for i in infos}
        if "document" not in parts:
            raise KeyError("document")
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, ET.ParseError, LookupError, ValueError, OSError, EOFError) as e:
        raise JobInTheBagError("that is not a Word file (.docx), or it is damaged") from e
    return parts


def _val(el: ET.Element | None, name: str = "val") -> str:
    return (el.get(W + name) or "") if el is not None else ""


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _on(el: ET.Element) -> bool:
    return _val(el) not in ("0", "false", "off", "none")


class _Styles:
    """What a line looks like: the defaults of the document, its style and those below it, then its own formatting."""

    def __init__(self, parts: dict[str, ET.Element]):
        root = parts.get("styles", ET.Element("none"))
        self.by_id = {_val(s, "styleId"): s for s in root.iter(W + "style")}
        self.normal = next((_val(s, "styleId") for s in root.iter(W + "style") if _val(s, "type") == "paragraph" and _val(s, "default") in ("1", "true")), "")
        self.rpr, self.ppr = root.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr"), root.find(f"{W}docDefaults/{W}pPrDefault/{W}pPr")
        theme = next((t for n, t in sorted(parts.items()) if n.startswith("theme/")), None)
        self.theme = {}
        for kind in ("major", "minor") if theme is not None else ():
            latin = theme.find(f".//{_A}{kind}Font/{_A}latin")
            self.theme[kind] = latin.get("typeface", "") if latin is not None else ""
        self.bullets = self._bullets(parts.get("numbering"))

    @staticmethod
    def _bullets(root: ET.Element | None) -> dict[str, str]:
        """The bullet of each list, "" for a list with numbers."""
        if root is None:
            return {}
        kinds = {}
        for a in root.iter(W + "abstractNum"):
            level = a.find(W + "lvl")
            if level is not None:
                kinds[_val(a, "abstractNumId")] = _val(level.find(W + "lvlText")) if _val(level.find(W + "numFmt")) == "bullet" else ""
        return {_val(n, "numId"): kinds.get(_val(n.find(W + "abstractNumId")), "") for n in root.iter(W + "num")}

    def chain(self, style: str) -> list[ET.Element]:
        """The style and those it is based on, the lowest first."""
        out: list[ET.Element] = []
        while style in self.by_id and self.by_id[style] not in out:
            out.insert(0, self.by_id[style])
            style = _val(out[0].find(W + "basedOn"))
        return out

    def _face(self, fonts: ET.Element) -> str:
        for kind in ("ascii", "hAnsi"):
            theme = _val(fonts, kind + "Theme")
            if theme and (name := self.theme.get("major" if theme.startswith("major") else "minor")):
                return name
            if name := _val(fonts, kind):
                return name
        return ""

    def run(self, ppr_style: str, rpr: ET.Element | None) -> dict[str, Any]:
        layers = [self.rpr, *(s.find(W + "rPr") for s in self.chain(ppr_style or self.normal))]
        if rpr is not None:
            layers += [*(s.find(W + "rPr") for s in self.chain(_val(rpr.find(W + "rStyle")))), rpr]
        out: dict[str, Any] = {"font": "Times New Roman", "size": 10.0, "bold": False, "caps": False, "color": ""}
        for layer in layers:
            for el in layer if layer is not None else ():
                if el.tag == W + "rFonts":
                    out["font"] = self._face(el) or out["font"]
                elif el.tag == W + "sz":
                    out["size"] = (_number(_val(el)) or out["size"] * 2) / 2
                elif el.tag == W + "b":
                    out["bold"] = _on(el)
                elif el.tag == W + "caps":
                    out["caps"] = _on(el)
                elif el.tag == W + "color":
                    out["color"] = "" if _val(el) == "auto" else _val(el).upper()
        return out

    def para(self, ppr: ET.Element | None) -> dict[str, Any]:
        style = _val(ppr.find(W + "pStyle")) if ppr is not None else ""
        layers = [self.ppr, *(s.find(W + "pPr") for s in self.chain(style or self.normal)), ppr]
        out: dict[str, Any] = {"style": style, "align": "", "before": 0.0, "after": 0.0, "line": 240.0, "exact": False, "rule": "none", "list": None, "tight": False}
        for layer in layers:
            for el in layer if layer is not None else ():
                if el.tag == W + "jc":
                    out["align"] = _val(el)
                elif el.tag == W + "contextualSpacing":
                    out["tight"] = _on(el)
                elif el.tag == W + "numPr" and el.find(W + "numId") is not None:
                    out["list"] = self.bullets.get(_val(el.find(W + "numId")))      # numId 0 takes the list away
                elif el.tag == W + "pBdr":
                    for name, side in (("top", "above"), ("bottom", "below")):
                        edge = el.find(W + name)
                        if edge is not None:
                            drawn = _val(edge) not in ("", "none", "nil")
                            out["rule"] = side if drawn else "none" if out["rule"] == side else out["rule"]
                elif el.tag == W + "spacing":
                    for name in ("before", "after"):
                        n = _number(_val(el, name))
                        out[name] = n / 20 if n is not None else out[name]
                    n = _number(_val(el, "line"))
                    out["line"] = n or out["line"]
                    out["exact"] = _val(el, "lineRule") in ("exact", "atLeast") if n or _val(el, "lineRule") else out["exact"]
        if out["list"] is None and any(re.search("list bullet|bullet", _val(s.find(W + "name")), re.I) for s in self.chain(style)):
            out["list"] = "\u2022"
        return out


def _paragraphs(el: ET.Element, cell: tuple[int, int] | None = None, rows: list[int] | None = None) -> Iterator[tuple[ET.Element, Any]]:
    """Every paragraph in reading order, also those in tables and boxes, with its cell. A box is in the file twice, once for old programs."""
    rows = [0] if rows is None else rows
    for ch in el:
        if ch.tag == _MC + "Fallback":
            continue
        if ch.tag == W + "p":
            yield ch, cell
        if ch.tag == W + "tr":
            rows[0] += 1
            row = rows[0]
            for n, tc in enumerate(ch.iter(W + "tc")):
                yield from _paragraphs(tc, (row, n), rows)
            continue
        yield from _paragraphs(ch, cell, rows)


def _runs(el: ET.Element) -> Iterator[ET.Element]:
    """The runs of a paragraph, without those of a box in it and without deleted text."""
    for ch in el:
        if ch.tag == W + "r":
            yield ch
        elif ch.tag not in (W + "pPr", W + "del", W + "moveFrom", _MC + "Fallback"):
            yield from _runs(ch)


def _text(run: ET.Element) -> str:
    out = ""
    for ch in run:
        out += ch.text or "" if ch.tag == W + "t" else "\t" if ch.tag in (W + "tab", W + "ptab") else " " if ch.tag in (W + "br", W + "cr") else "-" if ch.tag == W + "noBreakHyphen" else ""
    return out


def _lines(parts: dict[str, ET.Element]) -> list[Line]:
    styles = _Styles(parts)
    out: list[Line] = []
    room = 0.0          # below the line before, and of empty lines
    for name in (*sorted(n for n in parts if n.startswith("header")), "document"):
        for p, cell in _paragraphs(parts[name]):
            ppr = p.find(W + "pPr")
            para = styles.para(ppr)
            runs = [(t, styles.run(para["style"], r.find(W + "rPr"))) for r in _runs(p) if (t := _text(r))]
            text = "".join(t for t, _ in runs)
            if text.strip():
                out.append(Line(text, runs, para, cell, room + para["before"]))
                room = para["after"]
            else:
                mark = styles.run(para["style"], ppr.find(W + "rPr") if ppr is not None else None)
                room += para["before"] + para["after"] + mark["size"] * 1.2
    return out


def lines_of(data: bytes) -> list[Line]:
    return _lines(_open(data))


# ---------------------------------------------------------------- which line is what

def _is_list(x: Line) -> bool:
    return x.para["list"] is not None or x.text.lstrip()[:1] in _MARKS


def _headings(lines: list[Line]) -> list[Line]:
    def plain(x: Line) -> str:
        return key(x.text).strip(" :.|-_")
    short = [x for x in lines if len(plain(x)) <= 40 and not _is_list(x) and not _DATES.search(x.text)]
    sure = [x for x in short if plain(x) in _NAMES]
    if len(sure) >= 2:
        return sure
    usual = _usual(lines)
    like = [x for x in short if len(plain(x).split()) <= 4 and any(re.search(rx, plain(x)) for _, rx in _SECTION_RX)
            and (x.runs[0][1]["size"] > usual or x.runs[0][1]["bold"] or x.runs[0][1]["caps"])]
    return like if len(like) >= 2 else sure


def _most(values: Iterable[tuple[Any, float]]) -> Any:
    """The value with the most weight, the first of equals."""
    count: Counter[Any] = Counter()
    for value, weight in values:
        count[value] += weight      # type: ignore[assignment]
    return count.most_common(1)[0][0]


def _usual(lines: list[Line]) -> float:
    return _most((f["size"], len(t.strip())) for x in lines for t, f in x.runs)


def _name(lines: list[Line], heads: list[Line], usual: float) -> Line | None:
    first = next((i for i, x in enumerate(lines) if x in heads), 8)
    top = [x for x in (lines[:first] if first else lines[:12]) if x not in heads and len(x.text.strip()) <= 60 and not re.search(r"[\d@]", x.text) and not _is_list(x)]
    best = max(top, key=lambda x: x.runs[0][1]["size"], default=None)
    return best if best and (best.runs[0][1]["size"] >= usual + 2 or best is lines[0] and len(best.text.split()) <= 5) else None


def _dated(lines: list[Line]) -> list[tuple[dict[str, Any], dict[str, Any], str, Line]]:
    """For each line with a period in it: the look of the title, that of the dates, where the dates are, and the line of the title."""
    out = []
    for i, x in enumerate(lines):
        m = _DATES.search(x.text)
        if not m or _is_list(x) or len(x.text) > 160:
            continue
        at = 0
        dates = x.runs[-1][1]
        for t, f in x.runs:
            if at <= m.start() < at + len(t):
                dates = f
                break
            at += len(t)
        row = [y for y in lines if x.cell and y.cell and y.cell[0] == x.cell[0] and y.cell[1] != x.cell[1]]
        if len(x.text[:m.start()].strip(" |,(\t")) >= 3:
            out.append((x.runs[0][1], dates, "right", x))
        elif row:
            out.append((row[0].runs[0][1], dates, "right", row[0]))
        else:
            near = [y for y in (*lines[max(0, i - 1):i], *lines[i + 1:i + 2]) if not _is_list(y) and len(y.text) <= 120]
            if near:
                out.append((near[0].runs[0][1], dates, "below", near[0]))
    return out


# ---------------------------------------------------------------- colours

def _light(color: str) -> float:
    def part(i: int) -> float:
        c = int(color[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * part(0) + 0.7152 * part(2) + 0.0722 * part(4)


def contrast(color: str) -> float:
    """Against white paper. Text needs 4.5."""
    return 1.05 / (_light(color) + 0.05)


def _on_paper(color: str) -> tuple[str, bool]:
    """The colour, or a darker shade of it that reads on white, and whether it had to change."""
    if not re.fullmatch("[0-9A-F]{6}", color):
        return TEXT, False
    if contrast(color) >= 4.5:
        return color, False
    rgb = [int(color[i:i + 2], 16) for i in (0, 2, 4)]
    if max(rgb) - min(rgb) < 24:        # white or a pale grey, which has no hue to keep
        return TEXT, True
    while contrast(color) < 4.5:
        rgb = [int(c * 0.94) for c in rgb]
        color = "".join(f"{c:02X}" for c in rgb)
    return color, True


# ---------------------------------------------------------------- the look

class _Taken:
    """The look as it comes together. It keeps the values in range, and knows when it had to."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = asdict(DEFAULT.sheet)
        self.pale = self.odd = False

    def number(self, name: str, value: float, digits: int = 1) -> None:
        low, high = RANGES[name]
        kept = min(max(value, low), high)
        self.odd = self.odd or name in ("size", "section_size", "name_size", "side_mm", "top_mm") and abs(kept - value) > 0.5
        self.values[name] = round(kept, digits)

    def color(self, name: str, value: str) -> None:
        self.values[name], pale = _on_paper(value)
        self.pale = self.pale or pale

    def font(self, name: str, value: str) -> None:
        if not own_problems({name: value}):
            self.values[name] = value


def _shape(root: ET.Element, lines: list[Line], says: list[str]) -> None:
    """What a resume here cannot have."""
    cells = Counter(x.cell[0] for x in lines if x.cell and not _DATES.fullmatch(x.text.strip()))
    beside = {x.cell[0] for x in lines if x.cell and x.cell[1] and len(x.text.strip()) > 20 and cells[x.cell[0]] > 1}
    columns = any((_number(_val(c, "num")) or 1) > 1 for c in root.iter(W + "cols"))
    boxed = any(True for _ in root.iter(W + "txbxContent"))
    if columns or beside or boxed:
        says.append("This file has text side by side or in boxes. Your resumes stay in one column, so that job sites can read them.")
    if any(el.tag in (_A + "blip", W + "pict") for el in root.iter()) and not (boxed and not any(el.tag == _A + "blip" for el in root.iter())):
        says.append("Pictures and icons are left out.")


def read(data: bytes, name: str) -> Found:
    """The look of a Word file. Raises JobInTheBagError, in words for the user, when there is none to read."""
    parts = _open(data)
    lines = _lines(parts)
    if not lines:
        raise JobInTheBagError("there is no text in that Word file to take a look from")
    got, says = _Taken(), []
    heads, usual = _headings(lines), _usual(lines)
    body = [x for x in lines if x not in heads and (_is_list(x) or len(x.text) > 60)] or [x for x in lines if x not in heads] or lines
    letters = [(f, len(t.strip())) for x in body for t, f in x.runs]
    size, font = _most((f["size"], n) for f, n in letters), _most((f["font"], n) for f, n in letters)
    got.font("font", font)
    got.number("size", size)
    got.color("text_color", _most((f["color"], n) for f, n in letters))
    high = [x.para["line"] / 20 / (size * 1.2) if x.para["exact"] else x.para["line"] / 240 for x in body]
    got.number("line", _most((round(h, 2), 1) for h in high), 2)
    for key_ in ("entry_color", "link_color"):
        got.values[key_] = got.values["text_color"]

    if heads:
        _of_headings(got, heads, font)
    else:
        says.append("No section headings were found, so those have the built-in look.")
    _of_name(got, lines, heads, usual, says)
    _of_jobs(got, lines, heads, says)
    _of_bullets(got, lines)
    links = [f["color"] for x in lines for t, f in x.runs if re.search(r"@|linkedin|https?:|www\.", t, re.I) and f["color"]]
    if links:
        got.color("link_color", _most((c, 1) for c in links))

    margins = [m for s in parts["document"].iter(W + "sectPr") if (m := s.find(W + "pgMar")) is not None]
    if margins:
        sides = [n / 56.7 for k in ("left", "right") if (n := _number(_val(margins[-1], k))) is not None]
        top = _number(_val(margins[-1], "top"))
        if sides:
            got.number("side_mm", round(statistics.mean(sides)), 0)
        if top is not None:
            got.number("top_mm", round(abs(top) / 56.7), 0)
    _shape(parts["document"], lines, says)
    if got.pale:
        says.append("Some text is too pale for white paper, so it is darker here.")
    if got.odd:
        says.append("Very small or large sizes and margins are brought to a readable size.")
    got.values["file"] = "".join(c for c in re.split(r"[\\/]", name)[-1] if c.isprintable())[:100].strip() or "Word file"
    own = Own(**got.values)
    return Found(replace(own, heading_font="") if own.heading_font == own.font else own, says)


def _of_headings(got: _Taken, heads: list[Line], font: str) -> None:
    def usual(of: Callable[[Line], Any]) -> Any:
        return _most((of(x), 1) for x in heads)
    look = [x.runs[0][1] for x in heads]
    got.font("heading_font", _most((f["font"], 1) for f in look))
    got.number("section_size", _most((f["size"], 1) for f in look))
    got.color("section_color", _most((f["color"], 1) for f in look))
    got.values["section_bold"] = _most((f["bold"], 1) for f in look)
    got.values["section_caps"] = usual(lambda x: x.runs[0][1]["caps"] or x.text.strip().isupper())
    got.values["section_align"] = "center" if usual(lambda x: x.para["align"]) == "center" else "left"
    got.values["rule"] = usual(lambda x: x.para["rule"])
    got.number("section_before", statistics.median(x.before for x in heads[1:] or heads))
    got.number("section_after", usual(lambda x: x.para["after"]))


def _of_name(got: _Taken, lines: list[Line], heads: list[Line], usual: float, says: list[str]) -> None:
    name = _name(lines, heads, usual)
    if not name:
        says.append("The name was not found, so it has the built-in look.")
        return
    f = name.runs[0][1]
    got.number("name_size", f["size"])
    got.color("name_color", f["color"])
    got.values["name_bold"] = f["bold"]
    got.values["name_caps"] = f["caps"] or name.text.strip().isupper()
    got.values["name_align"] = "center" if name.para["align"] == "center" else "left"
    after = lines[lines.index(name) + 1:][:1]
    headline = bool(after) and after[0] not in heads and not re.search(r"@|\d{4}", after[0].text) and len(after[0].text) <= 120
    got.number("label_size", after[0].runs[0][1]["size"] if headline else got.values["size"] + 1)


def _of_jobs(got: _Taken, lines: list[Line], heads: list[Line], says: list[str]) -> None:
    jobs = [j for j in _dated(lines) if j[3] not in heads]
    if not jobs:
        got.number("dates_size", got.values["size"] - 1)
        says.append("No jobs with dates were found, so those have the built-in look.")
        return
    got.values["entry_bold"] = _most((t["bold"], 1) for t, _, _, _ in jobs)
    got.color("entry_color", _most((t["color"], 1) for t, _, _, _ in jobs))
    got.number("dates_size", _most((d["size"], 1) for _, d, _, _ in jobs))
    got.color("dates_color", _most((d["color"], 1) for _, d, _, _ in jobs))
    got.values["dates"] = _most((where, 1) for _, _, where, _ in jobs)
    later = []
    for _, _, _, x in jobs:
        i = lines.index(x)
        above = lines[i - 1:i] if i else []
        if above and above[0] not in heads:     # the company may stand on a line of its own above the title, with the room above that
            lead = not _is_list(above[0]) and len(above[0].text) <= 60 and i > 1 and lines[i - 2] not in heads
            later.append(max(x.before, above[0].before if lead else 0))
    if later:
        got.number("entry_before", statistics.median(later))


def _of_bullets(got: _Taken, lines: list[Line]) -> None:
    items = [x for x in lines if _is_list(x)]
    if not items:
        return
    marks = [((x.para["list"] or "").strip() or x.text.lstrip()[:1])[:1] for x in items]
    got.values["bullet"] = _BULLET.get(_most((m, 1) for m in marks), "\u2022")
    got.number("bullet_after", _most((0.0 if x.para["tight"] else x.para["after"], 1) for x in items))


# ---------------------------------------------------------------- in words

def _color_name(color: str) -> str:
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    top, low = max(r, g, b), min(r, g, b)
    if top - low < 24:
        return "Black" if top < 70 else "Grey"
    d = top - low
    hue = 60 * ((g - b) / d % 6 if top == r else (b - r) / d + 2 if top == g else (r - g) / d + 4)
    name = next(n for limit, n in ((15, "red"), (45, "orange"), (70, "yellow"), (165, "green"), (195, "teal"), (255, "blue"), (290, "purple"), (345, "pink"), (361, "red")) if hue < limit)
    name = "brown" if name in ("orange", "yellow") and top < 170 else name
    return ("Dark " + name) if top < 130 else name.capitalize()


def describe(own: Own) -> list[dict[str, str]]:
    """The look as rows of (label, text), with a colour where there is one to show."""
    def put(align: str, *rest: str) -> str:
        return ", ".join(["Centred" if align == "center" else "On the left", *(x for x in rest if x)])
    fonts = f"{own.font}, {own.size:g} pt" + (f"; headings in {own.heading_font}" if own.heading_font else "")
    rule = {"below": "line below", "above": "line above", "none": "no line"}[own.rule]
    return [{"label": "Font", "text": fonts},
            {"label": "Colour", "text": _color_name(own.section_color), "color": own.section_color},
            {"label": "Name", "text": put(own.name_align, f"{own.name_size:g} pt", "capitals" if own.name_caps else "")},
            {"label": "Headings", "text": put(own.section_align, f"{own.section_size:g} pt", "capitals" if own.section_caps else "", rule)},
            {"label": "Dates", "text": "On the right" if own.dates == "right" else "On a line below the title"},
            {"label": "Bullets", "text": {"\u25aa": "Small squares", "\u25e6": "Open circles", "-": "Dashes"}.get(own.bullet, "Round dots")},
            {"label": "Margins", "text": f"{own.side_mm:g} mm at the sides, {own.top_mm:g} mm at the top"}]
