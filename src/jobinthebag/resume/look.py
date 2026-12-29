"""How a resume in the built-in layout looks: its colour, font and spacing, from `[render]` in the profile. The DOCX, the
HTML and the length estimate all read their sizes here, so that they agree."""
from __future__ import annotations

import re
from dataclasses import dataclass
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


@dataclass(frozen=True)
class Look:
    color: str = "blue"
    font: str = "calibri"
    spacing: str = "normal"

    @property
    def accent(self) -> str:
        return COLORS[self.color]

    @property
    def type(self) -> _Font:
        return _FONTS[self.font]

    @property
    def line(self) -> float:
        """Line spacing, as a share of single."""
        return self.type.lines[SPACINGS.index(self.spacing)]

    @property
    def length(self) -> float:
        return self.type.length[SPACINGS.index(self.spacing)]

    def space(self, what: str) -> float:
        return round(_SPACE[what] * _TIMES[self.spacing], 1)

    def css(self) -> str:
        """The values for resume.html, as CSS variables."""
        f = self.type
        sizes = {"base": f.base, "name": f.name, "label": f.label, "section": f.section, "dates": f.dates}
        return "; ".join([f"--accent: #{self.accent}", f"--text: #{TEXT}", f"--muted: #{MUTED}", f"--font: {f.css}",
                          f"--line: {f.line * self.line:.3f}", *(f"--size-{k}: {v}pt" for k, v in sizes.items()),
                          *(f"--{k.replace('_', '-')}: {self.space(k)}pt" for k in _SPACE)]) + ";"

    def beside(self, rows: list[tuple[str, str]], paper: str = "A4") -> bool:
        """Whether the dates of every row fit on the right of its title. All of them or none, so that the rows match."""
        f = self.type
        room = (_PAGE_MM.get(paper, 210) - 2 * SIDE_MM) / 25.4 * 72 - 8
        return any(dates for _, dates in rows) and all(
            len(title) * f.base * f.wide[1] + len(dates) * f.dates * f.wide[0] <= room for title, dates in rows)


DEFAULT = Look()


def chosen(render: Any) -> Look:
    """The look in the `[render]` section of a profile."""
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
