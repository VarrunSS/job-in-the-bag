"""How a resume in the built-in layout looks: its colour, font and spacing, from `[render]` in the profile, or the look of
a Word file, from `[look]`. The DOCX, the HTML and the length estimate all read their sizes here, so that they agree."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

COLORS = {"blue": "1155CC", "navy": "1F3A5F", "green": "0F6E56", "burgundy": "7A2E3A", "black": "111111"}
FONTS = ("calibri", "arial")
SPACINGS = ("compact", "normal", "roomy")
TEXT, MUTED = "111111", "444444"
SIDE_MM, TOP_MM = 15, 13                                    # the page margins
_PAGE_MM = {"A4": 210, "Letter": 216}


@dataclass(frozen=True)
class _Font:
    word: str
    css: str
    base: float         # sizes in points
    name: float
    label: float
    section: float
    dates: float
    line: float         # the height of a line set solid, in ems: what Word calls single
    lines: tuple[float, float, float]                       # times that, for each spacing
    length: tuple[float, float, float]                      # how long a resume gets, against the estimate, for each spacing
    wide: tuple[float, float]                               # the average letter in ems, regular and bold


_FONTS = {
    "calibri": _Font("Calibri", 'Calibri, Carlito, "Segoe UI", Arial, sans-serif', 10.5, 22, 11.5, 13, 9.5, 1.22, (1.0, 1.04, 1.12), (0.99, 1.09, 1.23), (0.49, 0.51)),
    "arial": _Font("Arial", 'Arial, "Liberation Sans", Helvetica, sans-serif', 9.5, 20, 10.5, 12, 9, 1.15, (1.08, 1.13, 1.2), (0.92, 1.03, 1.15), (0.53, 0.57)),
}
# Points above or below each kind of line, with normal spacing. They add up: nothing collapses.
_SPACE = {"name": 1, "label": 1.5, "contact": 1.5, "section_before": 11, "section_after": 4.5, "entry_before": 7, "entry_after": 1.5,
          "text_after": 3, "bullet": 2, "last": 3.5, "skill": 1.5}
_TIMES = {"compact": 0.6, "normal": 1.0, "roomy": 1.4}


# How wide the average letter of a font is and how high its lines are, in ems. Others count as _OTHER.
_FACES = {"aptos": (0.52, 1.28), "arial": (0.53, 1.15), "book antiqua": (0.50, 1.25), "calibri": (0.49, 1.22), "cambria": (0.50, 1.17), "candara": (0.50, 1.22),
          "carlito": (0.49, 1.22), "century gothic": (0.56, 1.23), "corbel": (0.49, 1.22), "courier new": (0.60, 1.13), "eb garamond": (0.44, 1.31),
          "franklin gothic book": (0.49, 1.13), "garamond": (0.43, 1.12), "georgia": (0.51, 1.14), "gill sans mt": (0.48, 1.16), "helvetica": (0.53, 1.15),
          "inter": (0.56, 1.21), "lato": (0.52, 1.2), "liberation sans": (0.53, 1.15), "merriweather": (0.57, 1.26), "montserrat": (0.60, 1.22), "open sans": (0.55, 1.36),
          "palatino linotype": (0.51, 1.35), "poppins": (0.59, 1.5), "raleway": (0.55, 1.17), "roboto": (0.53, 1.17), "segoe ui": (0.53, 1.33), "source sans pro": (0.49, 1.26),
          "tahoma": (0.52, 1.21), "times new roman": (0.45, 1.15), "trebuchet ms": (0.52, 1.16), "verdana": (0.60, 1.22)}
_OTHER = (0.54, 1.22)
_SERIFS = ("antiqua", "baskerville", "bodoni", "bookman", "cambria", "caslon", "century schoolbook", "constantia", "didot", "garamond", "georgia", "lora", "merriweather",
           "minion", "palatino", "playfair", "serif", "times")
BULLETS = {"\u2022": "disc", "\u25aa": "square", "\u25e6": "circle", "-": '"-  "'}      # each with its name in CSS


def _face(font: str) -> tuple[float, float]:
    return _FACES.get(font.lower(), _OTHER)


@dataclass(frozen=True)
class Own:
    """The look of a Word file, as `[look]` keeps it. The defaults are the built-in look. Sizes and spaces are in points."""
    file: str = ""                  # its name; "" means that there is none
    font: str = "Calibri"
    heading_font: str = ""          # of the name and the section headings; "" is the same
    size: float = 10.5
    name_size: float = 22.0
    label_size: float = 11.5
    section_size: float = 13.0
    dates_size: float = 9.5
    text_color: str = TEXT
    name_color: str = COLORS["blue"]
    section_color: str = COLORS["blue"]
    entry_color: str = TEXT
    dates_color: str = MUTED
    link_color: str = COLORS["blue"]
    name_align: str = "left"        # with the lines below it, up to the first section
    section_align: str = "left"
    name_bold: bool = True
    name_caps: bool = False
    section_bold: bool = True
    section_caps: bool = False
    entry_bold: bool = True
    rule: str = "below"             # the line at a section heading
    dates: str = "right"
    bullet: str = "\u2022"
    side_mm: float = SIDE_MM
    top_mm: float = TOP_MM
    line: float = 1.04              # as a share of single
    section_before: float = 11.0
    section_after: float = 4.5
    entry_before: float = 7.0
    bullet_after: float = 2.0


RANGES = {"size": (9, 12), "name_size": (14, 34), "label_size": (9, 16), "section_size": (9.5, 18), "dates_size": (8, 12), "side_mm": (10, 30), "top_mm": (10, 30),
          "line": (1, 1.5), "section_before": (4, 22), "section_after": (0, 10), "entry_before": (4, 14), "bullet_after": (0, 8)}
_ONE_OF = {"name_align": ("left", "center"), "section_align": ("left", "center"), "rule": ("below", "above", "none"), "dates": ("right", "below"), "bullet": tuple(BULLETS)}
_FONT_NAME = re.compile(r"\w[\w .+-]{0,59}")


def own_problems(values: dict[str, Any]) -> list[str]:
    """What is wrong with the values of a `[look]`, which go into a style sheet and into a Word file. Types are checked before."""
    out = []
    for key, v in values.items():
        if key in RANGES and not (math.isfinite(v) and RANGES[key][0] <= v <= RANGES[key][1]):
            out.append(f"{key} must be from {RANGES[key][0]} to {RANGES[key][1]}")
        elif key in _ONE_OF and v not in _ONE_OF[key]:
            out.append(f"{key} must be one of {list(_ONE_OF[key])}")
        elif key.endswith("_color") and not re.fullmatch("[0-9A-F]{6}", v):
            out.append(f"{key} must be six hex digits, such as 1F3A5F")
        elif key in ("font", "heading_font") and not (_FONT_NAME.fullmatch(v) or key == "heading_font" and not v):
            out.append(f"{key} must be the name of a font")
        elif key == "file" and (len(v) > 100 or not v.isprintable()):
            out.append("file must be a file name")
    return out


@dataclass(frozen=True)
class Look:
    color: str = "blue"
    font: str = "calibri"
    spacing: str = "normal"
    own: Own | None = field(default=None, repr=False)       # the look of a Word file, in place of the colour and the font

    @cached_property
    def sheet(self) -> Own:
        """Every value of the look, whichever kind it is."""
        if self.own:
            return self.own
        f, accent = self.type, self.accent
        return Own(font=f.word, size=f.base, name_size=f.name, label_size=f.label, section_size=f.section, dates_size=f.dates,
                   name_color=accent, section_color=accent, link_color=accent, line=self.line)

    @property
    def accent(self) -> str:
        return self.own.section_color if self.own else COLORS[self.color]

    @property
    def type(self) -> _Font:
        return _FONTS[self.font]

    @property
    def line(self) -> float:
        """Line spacing, as a share of single."""
        if self.own:
            return round(1 + (self.own.line - 1) * 0.5, 3) if self.spacing == "compact" else self.own.line
        return self.type.lines[SPACINGS.index(self.spacing)]

    @property
    def length(self) -> float:
        """How long a resume gets, against the estimate."""
        if not self.own:
            return self.type.length[SPACINGS.index(self.spacing)]
        o, usual = self.own, _FONTS["calibri"]
        text = self.line * o.size * _face(o.font)[1] / (usual.base * usual.line)
        room = sum(self.space(k) for k in _FROM_OWN) / sum(_SPACE[k] for k in _FROM_OWN)
        return (0.894 * text + 0.16 * room) * (297 - 2 * TOP_MM) / (297 - 2 * o.top_mm)      # these shares give the measured lengths of the built-in looks

    def columns(self, paper: str = "A4") -> float:
        """How many letters go on a line, against the estimate."""
        if not self.own:
            return 1.0
        o, usual, wide = self.own, _FONTS["calibri"], _PAGE_MM.get(paper, 210)
        return (wide - 2 * o.side_mm) / (o.size * _face(o.font)[0]) * (usual.base * usual.wide[0]) / (wide - 2 * SIDE_MM)

    def space(self, what: str) -> float:
        base = _SPACE[what]
        if self.own and what in _FROM_OWN:
            base = getattr(self.own, _FROM_OWN[what])
        elif self.own and what in ("last", "skill"):
            base = self.own.bullet_after + (1.5 if what == "last" else 0)
        return round(base * _TIMES[self.spacing], 1)

    def css(self) -> str:
        """The values for resume.html, as CSS variables."""
        o = self.sheet
        sizes = {"base": o.size, "name": o.name_size, "label": o.label_size, "section": o.section_size, "dates": o.dates_size}

        def family(font: str) -> str:
            return f'"{font}", ' + ("Georgia, serif" if any(s in font.lower() for s in _SERIFS) and "sans" not in font.lower() else "Arial, sans-serif")

        def weight(bold: bool) -> str:
            return "bold" if bold else "normal"

        def case(caps: bool) -> str:
            return "uppercase" if caps else "none"

        def rule(where: str) -> str:
            return f"0.75pt solid #{o.section_color}" if o.rule == where else "0 none"
        font = family(o.font) if self.own else self.type.css
        high = _face(o.font)[1] if self.own else self.type.line
        return "; ".join([f"--accent: #{o.section_color}", f"--text: #{o.text_color}", f"--muted: #{o.dates_color}", f"--name-color: #{o.name_color}",
                          f"--entry-color: #{o.entry_color}", f"--link: #{o.link_color}", f"--font: {font}", f"--heading-font: {family(o.heading_font) if o.heading_font else font}",
                          f"--line: {high * self.line:.3f}", f"--name-align: {o.name_align}", f"--section-align: {o.section_align}",
                          f"--name-weight: {weight(o.name_bold)}", f"--section-weight: {weight(o.section_bold)}", f"--entry-weight: {weight(o.entry_bold)}",
                          f"--name-caps: {case(o.name_caps)}", f"--section-caps: {case(o.section_caps)}", f"--rule-below: {rule('below')}", f"--rule-above: {rule('above')}",
                          f"--marker: {BULLETS[o.bullet]}", *(f"--size-{k}: {v}pt" for k, v in sizes.items()),
                          *(f"--{k.replace('_', '-')}: {self.space(k)}pt" for k in _SPACE)]) + ";"

    def beside(self, rows: list[tuple[str, str]], paper: str = "A4") -> bool:
        """Whether the dates of every row fit on the right of its title. All of them or none, so that the rows match."""
        o = self.sheet
        wide = _face(o.font)[0]
        thick = wide * (1.06 if o.entry_bold else 1) if self.own else self.type.wide[1]
        room = (_PAGE_MM.get(paper, 210) - 2 * o.side_mm) / 25.4 * 72 - 8
        return o.dates == "right" and any(dates for _, dates in rows) and all(
            len(title) * o.size * thick + len(dates) * o.dates_size * wide <= room for title, dates in rows)


_FROM_OWN = {"section_before": "section_before", "section_after": "section_after", "entry_before": "entry_before", "bullet": "bullet_after"}
DEFAULT = Look()
KINDS = ("choices", "file")         # [render] look


def of_file(own: Own) -> Look:
    return Look(own=own)


def chosen(render: Any) -> Look:
    """The look in the `[render]` section of a profile, or the one of a Word file."""
    if render.look == "file" and render.own.file:
        return of_file(render.own)
    return Look(render.color, render.font, render.spacing)



def right_to_work(text: str) -> list[tuple[str, bool]]:
    """The line on the right to work as (text, bold) parts: named, unless it names itself, and with what matters in bold."""
    text = str(text).strip()
    named = re.match(r"(?i)(right|authori[sz]ed|eligible|permi|visa|work (authori[sz]ation|permit|status))", text)
    parts = [] if named else [("Work authorization: ", False)]
    found = re.fullmatch(r"([^()]*\()([^()]+)(\).{0,3})", text)
    if found:
        return [*parts, (found[1], False), (found[2], True), (found[3], False)]
    return [*parts, (text, not named)]
