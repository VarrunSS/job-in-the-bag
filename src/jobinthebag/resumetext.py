"""Is this text in the resume, as written? Used to check what Claude read from it.

Line breaks, spaces, letter case, quote styles and the hyphen of a word split over two lines do not count. Everything
else does: a number must be the whole number, and a sentence must be the whole sentence, so that "Assisted in migrating
X" does not support "Migrating X"."""
from __future__ import annotations

import re
import unicodedata
from functools import cached_property

from jobinthebag.resume.tracer import DASHES, claim_hit

_MARKS = "\u2022\u25cf\u25aa\u25e6\u2023\u00b7\u25cb\u25a0*\uf0b7\uf0a7"
_QUOTES = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"") | {ord(d): "-" for d in DASHES} | {0x2010: "-", 0x2011: "-", 0x2212: "-"}
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(?P<name>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?,?")
_DATE = re.compile(rf"\b{_MONTH}\s+(?P<y1>(?:19|20)\d\d)\b|(?<!\d)(?:\d\d?[/.])?(?P<m2>\d\d?)[/.](?P<y2>(?:19|20)\d\d)(?!\d)|"
                   r"(?<!\d)(?P<y3>(?:19|20)\d\d)[-/.](?P<m3>0[1-9]|1[0-2])(?:[-/.]\d\d)?(?!\d)|(?<!\d)(?P<y4>(?:19|20)\d\d)(?!\d)", re.I)
_CURRENT = re.compile(r"\b(?:present|current(?:ly)?|now|today|ongoing|to date)\b", re.I)


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_QUOTES)


def clean(value: object) -> str:
    """One line of plain text: no hidden characters, a plain hyphen for each kind of dash, no bullet mark."""
    text = value.translate(_QUOTES) if isinstance(value, str) else ""
    text = "".join(" " if c.isspace() else c for c in text)
    text = re.sub(rf"^(?:[\s{_MARKS}]|-(?!\d))+(?=\S)", "", text)
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C"))
    return re.sub(r" +", " ", text).strip()


def _parts(m: re.Match[str]) -> str:
    year = m["y1"] or m["y2"] or m["y3"] or m["y4"]
    month = _MONTHS.index(m["name"][:3].lower()) + 1 if m["name"] else int(m["m2"] or m["m3"] or 0)
    return f"{year}-{month:02d}" if 1 <= month <= 12 else year if not month else ""


def date(value: object) -> str:
    """A date as YYYY-MM or YYYY; "" for the present. What cannot be read stays as it is, so it is never taken as current."""
    text = clean(value)
    if _CURRENT.fullmatch(text):
        return ""
    m = _DATE.fullmatch(text)
    return (_parts(m) if m else "") or text


class Source:
    """The text of a resume, to look things up in."""

    def __init__(self, text: str) -> None:
        self.text = _plain(text)
        self._key, self._at = _squash(self.text)

    def _spans(self, text: str) -> list[tuple[int, int]]:
        """Where the text is, as whole words and whole numbers: (first, last) character."""
        key, out, i = _squash(_plain(text))[0], [], -1
        while key and (i := self._key.find(key, i + 1)) >= 0:
            a, b = self._at[i], self._at[i + len(key) - 1]
            if self._edge(a, -1) and self._edge(b, 1):
                out.append((a, b))
        return out

    def _char(self, i: int) -> str:
        return self.text[i] if 0 <= i < len(self.text) else ""

    def _edge(self, i: int, step: int) -> bool:
        here, near, far = self._char(i), self._char(i + step), self._char(i + 2 * step)
        if here.isalnum() and near.isalnum():
            return False
        if here.isdigit():
            return not (near and near in ("-+~<>$\u00a3\u20ac" if step < 0 else "%+")) and not (near and near in ".," and far.isdigit())
        return not (step > 0 and near and near in "+#")

    def names(self, text: str) -> bool:
        """As whole words, anywhere."""
        return bool(self._spans(text))

    def says(self, text: str) -> bool:
        """As a whole sentence, line or bullet: nothing before or after it that could change what it says."""
        return any(self._starts(a) and self._ends(b) for a, b in self._spans(text))

    def _starts(self, i: int) -> bool:
        j = i - 1
        while self._char(j) and (self._char(j) in " \t\"'(" or self._char(j) == "-" and not self._char(i).isdigit()):
            j -= 1
        c = self._char(j)
        if c == "\n":
            return j < i - 1 and "-" in self.text[j:i] or not self._char(i).islower()
        label = self.text[self.text.rfind("\n", 0, i) + 1:j]
        return not c or c in _MARKS or c in ".!?|" and j < i - 1 or c == ":" and len(label) < 40

    def _ends(self, i: int) -> bool:
        if self._char(i) in ".!?":
            return True
        j = i + 1
        while self._char(j) and self._char(j) in " \t\"')":
            j += 1
        c = self._char(j)
        if c == "\n":
            rest = self.text[j:].lstrip()
            return not rest[:1].islower()
        return not c or c in _MARKS or c in ".!?|"

    def skill(self, name: str) -> bool:
        return claim_hit(" ".join(self.text.split()), name)

    @cached_property
    def _dates(self) -> set[str]:
        found = {_parts(m) for m in _DATE.finditer(self.text)}
        return found | {d[:4] for d in found}

    def dated(self, value: str) -> bool:
        return value in self._dates and bool(value)

    @cached_property
    def current(self) -> int:
        """How often the resume says "Present" or the like."""
        return len(_CURRENT.findall(self.text))


def _squash(text: str) -> tuple[str, list[int]]:
    """The characters that count, and where each one is in the text."""
    out, at = [], []
    for i, c in enumerate(text):
        if c.isspace() or c in _MARKS or unicodedata.category(c).startswith("C"):
            continue
        if c == "-" and not (text[i + 1:i + 2].isdigit() and not text[i - 1:i].isalpha()):
            continue   # joins words, or splits one over two lines; before a digit it is a range or a minus
        for k in c.casefold():
            out.append(k)
            at.append(i)
    return "".join(out), at
