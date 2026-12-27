"""Is this text in the resume, as written? Used to check what Claude read from it.

Line breaks, spaces, letter case, quote styles and the hyphen of a word split over two lines do not count. Everything
else does: a number must be the whole number, and a sentence must be the whole sentence, so that "Assisted in migrating
X" does not support "Migrating X"."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import cached_property

from jobinthebag.resume.tracer import DASHES, claim_hit

_MARK = "\u2022"
_GLYPHS = r"\u2022\u25cf\u25aa\u25e6\u2023\u00b7*\u2190-\u21ff\u2500-\u27bf\u2b00-\u2bff\ue000-\uf8ff"
_LEAD = re.compile(rf"^[ \t]*(?:[{_GLYPHS}]+\s*|(?:-|o|\d\d?[.)]|[a-z]\))[ \t]+)(?=\S)", re.M)   # what a bullet starts with
_QUOTES = str.maketrans("\u2018\u2019\u201c\u201d", "''\"\"") | {ord(d): "-" for d in DASHES} | {0x2010: "-", 0x2011: "-", 0x2212: "-"}
_HEADINGS = frozenset(("summary", "professional summary", "profile", "about", "about me", "objective", "achievements", "key achievements",
                       "highlights", "responsibilities"))
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
          r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?,?")
_YEAR = r"(?:19|20)\d\d"
_FORMS = tuple(re.compile(p, re.I) for p in (
    rf"(?P<name>{_MONTH})\s*'?(?P<y>{_YEAR})", rf"(?P<name>{_MONTH})\s*'(?P<yy>\d\d)", rf"(?P<y>{_YEAR})[-/.](?P<m>0[1-9]|1[0-2])(?:[-/.]\d\d)?",
    rf"(?:\d\d?[/.-])?(?P<m>0?[1-9]|1[0-2])[/.-](?P<y>{_YEAR})", rf"(?P<m>0?[1-9]|1[0-2])/\d\d?/(?P<y>{_YEAR})",
    r"(?P<m>0[1-9]|1[0-2])/(?P<yy>\d\d)", rf"(?P<y>{_YEAR})"))
_ANY = "|".join(re.sub(r"\?P<\w+>", "?:", f.pattern) for f in _FORMS)
_DATE = re.compile(rf"(?<![\w/.])(?:{_ANY})(?![\w/])", re.I)
_NOW = r"(?:present|current|now|today|ongoing|to date)"
_OPEN = re.compile(rf"(?<![\w/.])(?P<d>{_ANY})\s*(?:(?:-+|to|until|till)\s*{_NOW}\b|-+[ \t]*(?:$|\n))|\bsince\s+(?P<s>{_ANY})(?![\w/])", re.I)
_TWO_MONTHS = re.compile(rf"\b({_MONTH})\s*(?:-+|to)\s*{_MONTH}\s+({_YEAR})\b", re.I)
_JOINS = re.compile(r"(?:^|[\n\t|,;:/(\[@&\u2022]|- ?|  |\b(?:at|as|for|with|by|a|an|the|and) )\s*$", re.I)
_LEAVES = re.compile(rf"\s*(?:$|[\n\t|,;:/()\[\].@&\u2022-]|(?:at|for|with|in|and)\b|{_ANY})|  ", re.I)


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text.replace("\r\n", "\n")).translate(_QUOTES)


def clean(value: object) -> str:
    """One line of plain text: no hidden characters, a plain hyphen for each kind of dash, no bullet mark."""
    text = value.translate(_QUOTES) if isinstance(value, str) else ""
    text = _LEAD.sub("", " ".join(text.split()), count=1)
    return re.sub(r" +", " ", "".join(c for c in text if not unicodedata.category(c).startswith("C"))).strip()


def _read_date(text: str) -> str:
    for form in _FORMS:
        m = form.fullmatch(text)
        if m:
            g = m.groupdict()
            year = g.get("y") or ("20" if int(g["yy"]) <= 50 else "19") + g["yy"]
            month = _MONTHS.index(g["name"][:3].lower()) + 1 if g.get("name") else int(g.get("m") or 0)
            return f"{year}-{month:02d}" if month else year
    return ""


def date(value: object) -> str:
    """A date as YYYY-MM or YYYY; "" for the present. What cannot be read stays as it is, so it is never taken as current."""
    text = clean(value)
    return "" if re.fullmatch(_NOW, text, re.I) else _read_date(text) or text


def _with_years(dates: Iterable[str]) -> set[str]:
    return {x for d in dates if d for x in (d, d[:4])}


class Source:
    """The text of a resume, to look things up in."""

    def __init__(self, text: str) -> None:
        self.text = _LEAD.sub(f"{_MARK} ", _plain(text))
        self._key, self._at = _squash(self.text)
        self._long = 0.8 * max((len(x) for x in self.text.split("\n")), default=0)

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
        if here.isalnum() and near.isalnum() or here in ".," and near.isdigit():
            return False
        if here.isdigit():
            return not (near and near in ("-+~<>$\u00a3\u20ac" if step < 0 else "%+")) and not (near and near in ".," and far.isdigit())
        return not (step > 0 and near and near in "+#")

    def names(self, text: str) -> bool:
        """As whole words, anywhere."""
        return bool(self._spans(text))

    def titled(self, text: str, beside: str = "") -> bool:
        """As a whole name or title: "Assistant Manager" does not support "Manager". `beside` is what may stand next to
        it with only a space between, such as the company beside the job title."""
        def next_to(a: int, b: int) -> tuple[bool, bool]:
            other = _squash(_plain(beside))[0]
            return (bool(other) and _squash(self.text[:a])[0].endswith(other), bool(other) and _squash(self.text[b + 1:])[0].startswith(other))
        for a, b in self._spans(text):
            before, after = next_to(a, b)
            if (before or _JOINS.search(self.text[max(0, a - 12):a] or "\n")) and (after or _LEAVES.match(self.text, b + 1)):
                return True
        return False

    def says(self, text: str, after: str = "") -> bool:
        """As a whole sentence, line or bullet: nothing before or after it that could change what it says. `after` is a
        name that may stand before it with a colon, or on the line above it."""
        return any(self._starts(a, after) and self._ends(b) for a, b in self._spans(text))

    def _starts(self, i: int, after: str) -> bool:
        j = i - 1
        while self._char(j) and self._char(j) in " \t\"'(":
            j -= 1
        c = self._char(j)
        if not c or c == _MARK or c in ".!?|" and j < i - 1:
            return True
        above = self.text[:j].split("\n")
        if c == ":":
            label = " ".join(above[-1].replace(_MARK, "").split()).casefold()
            return label in _HEADINGS or bool(after) and label == clean(after).casefold()
        if c == "-" and self._char(j - 1) in ("", "\n"):
            return not self._char(i).isdigit()
        if c != "\n":
            return False
        if after and " ".join(above[-1].split()).casefold().rstrip(":") == clean(after).casefold():   # under its own heading
            return True
        if not above[-1].strip() or above[-1].rstrip()[-1] in ".!?;":
            return True
        for line in reversed(above):   # a line under a bullet, with nothing between them, goes on with it
            if not line.strip():
                break
            if line.startswith(_MARK):
                return False
        return not self._char(i).islower() and len(above[-1]) < self._long

    def _ends(self, i: int) -> bool:
        if self._char(i) in ".!?":
            return True
        rest = self.text[i + 1:i + 200].lstrip(" \t\"')")
        if rest[:1] == ";":
            return rest[1:].lstrip(" \t")[:1] in ("", "\n")
        if rest[:1] != "\n":
            return rest[:1] in ("", _MARK, ".", "!", "?", "|")
        more = rest.lstrip()
        if rest[1:].lstrip(" \t").startswith("\n"):   # an empty line
            return True
        return not (more[:1].islower() or more[:1] == "(" or more[:1].isdigit() and not _DATE.match(more))

    def skill(self, name: str) -> bool:
        return claim_hit(" ".join(self.text.split()), name)

    @cached_property
    def _dates(self) -> set[str]:
        months = (_read_date(f"{m[1].rstrip('.,')} {m[2]}") for m in _TWO_MONTHS.finditer(self.text))
        return _with_years([*(_read_date(m[0]) for m in _DATE.finditer(self.text)), *months])

    def dated(self, value: str) -> bool:
        return bool(value) and value in self._dates

    @cached_property
    def _open(self) -> set[str]:
        return _with_years(_read_date(m["d"] or m["s"]) for m in _OPEN.finditer(self.text))

    def open_since(self, start: str) -> bool:
        """The resume has this start with "Present", or nothing, as its end."""
        return start in self._open


def _squash(text: str) -> tuple[str, list[int]]:
    """The characters that count, and where each one is in the text. Two numbers never become one."""
    out: list[str] = []
    at: list[int] = []
    gap = ""
    for i, c in enumerate(text):
        if c.isspace() or c == _MARK or unicodedata.category(c).startswith("C"):
            gap = gap or " "
            continue
        if c == "-":
            if text[i + 1:i + 2].isdigit() and not text[i - 1:i].isalnum() and not (out and out[-1].isdigit()):
                out.append(c)   # a minus
                at.append(i)
            gap = "-"
            continue
        if gap and c.isdigit() and out and out[-1].isdigit():
            out.append(gap)
            at.append(i - 1)
        gap = ""
        for k in c.casefold():
            out.append(k)
            at.append(i)
    return "".join(out), at
