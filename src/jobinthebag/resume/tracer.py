"""The honesty tracer, and the keyword and length checks.

`run_checks` takes the track, the plan, the bullet bank and the facts, rebuilds the resume from the plan
and judges it. It never calls a model: every rule is code. Results are PASS, WARN or FAIL lines.
"""
from __future__ import annotations

import functools
import math
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from jobinthebag.errors import ResumeError
from jobinthebag.resume import docx_template
from jobinthebag.resume.build import build_resume, fixed_parts
from jobinthebag.resume.look import DEFAULT, SPACINGS, Look
from jobinthebag.resume.model import Bullet, Facts, Skill, all_skill_terms, resume_plain_text, work_summary_lines

DASHES = ("\u2013", "\u2014", "\u2015")
# Measured against the real browser output (tests/test_resume_render.py): one page of the template holds
# about this many estimated lines. Chrome moves from N to N+1 pages at an estimate within 0.1 of N.
LINES_PER_PAGE = {"A4": 64.0, "Letter": 60.0}


# ---------------------------------------------------------------- results

@dataclass
class Result:
    level: str          # "PASS", "WARN" or "FAIL"
    name: str
    detail: str = ""

    def line(self) -> str:
        return f"{self.level:<4} {self.name}" + (f": {self.detail}" if self.detail else "")

    def as_text(self) -> str:
        """Short text for handing a FAIL back to the tailor."""
        return f"{self.name}: {self.detail}" if self.detail else self.name


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)
    keywords: dict[str, Any] = field(default_factory=dict)
    pages: float | None = None

    def add(self, level: str, name: str, detail: str = "") -> None:
        self.results.append(Result(level, name, detail))

    @property
    def fails(self) -> list[Result]:
        return [r for r in self.results if r.level == "FAIL"]

    @property
    def warns(self) -> list[Result]:
        return [r for r in self.results if r.level == "WARN"]

    @property
    def passed(self) -> bool:
        return not self.fails

    def result_line(self) -> str:
        return f"RESULT: {'PASS' if self.passed else 'FAIL'} ({len(self.fails)} fail, {len(self.warns)} warn)"

    def lines(self) -> list[str]:
        return [r.line() for r in self.results] + [self.result_line()]

    def to_dict(self) -> dict[str, Any]:
        return {"result": "PASS" if self.passed else "FAIL", "fails": len(self.fails),
                "warns": len(self.warns), "pages": self.pages, "keywords": self.keywords,
                "results": [{"level": r.level, "name": r.name, "detail": r.detail} for r in self.results]}


def _list(items: list[str], limit: int = 6) -> str:
    shown = "; ".join(items[:limit])
    return shown + (f"; and {len(items) - limit} more" if len(items) > limit else "")


# ---------------------------------------------------------------- spelling: the text every check sees

_CONFUSABLES = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0445": "x", "\u0443": "y",
    "\u0456": "i", "\u0458": "j", "\u0455": "s", "\u04bb": "h", "\u0501": "d", "\u0410": "A", "\u0412": "B",
    "\u0415": "E", "\u041a": "K", "\u041c": "M", "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C",
    "\u0422": "T", "\u0425": "X", "\u03bf": "o", "\u03bd": "v", "\u03b1": "a", "\u03b9": "i", "\u03ba": "k",
    "\u03c1": "p", "\u03c4": "t", "\u03c5": "u", "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z",
    "\u0397": "H", "\u0399": "I", "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u039f": "O", "\u03a1": "P",
    "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X"})


@functools.lru_cache(maxsize=4096)
def _script(ch: str) -> str:
    return unicodedata.name(ch, "?").split(" ")[0]


def mixed_script_words(text: str) -> list[str]:
    """Words whose letters come from more than one script (Latin with Cyrillic or Greek, for example)."""
    out: list[str] = []
    if text.isascii():
        return out
    for m in re.finditer(r"\w+", unicodedata.normalize("NFKC", text)):
        if len({_script(c) for c in m.group(0) if c.isalpha()}) > 1:
            out.append(m.group(0))
    return out


def format_characters(text: str) -> list[str]:
    """Invisible format characters (category Cf: zero-width space, soft hyphen, bidi marks) and other controls."""
    if text.isascii() and text.isprintable():
        return []
    return sorted({f"U+{ord(c):04X}" for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) == "Cf" or (unicodedata.category(c) == "Cc" and c not in "\t\n\r")})


def fold(text: str) -> str:
    """The text as the checks read it: NFKC, no format characters, and look-alike letters of a mixed-script
    word turned back into Latin ("Kub\u0435rnetes" reads as Kubernetes). The `characters` check still
    fails the original."""
    if text.isascii():
        return text
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    for w in mixed_script_words(text):
        text = text.replace(w, w.translate(_CONFUSABLES))
    return text


def _lower(text: str) -> str:
    """Lower case that keeps every character at its index (so spans stay valid)."""
    if text.isascii():
        return text.lower()
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in text)


# ---------------------------------------------------------------- phrase and skill matching

def phrase_regex(term: str) -> re.Pattern[str]:
    """Whole-word, case-insensitive match that works for C#, .NET, Node.js and C++."""
    term = term.strip()
    left = r"(?<![\w.])" if re.match(r"\w", term[0]) else r"(?<!\w)"
    return re.compile(left + re.escape(term) + r"(?![\w#+])(?!\.\w)", re.IGNORECASE)


def contains_phrase(text: str, phrase: str) -> bool:
    return bool(phrase.strip()) and phrase_regex(phrase).search(text) is not None


_TOK = re.compile(r"[a-z0-9#+]+")
# What may follow a name or banned word and still count as the same word.
_INFLECT = frozenset(("", "s", "es", "d", "ed", "ing", "ly", "er", "ers"))
_VARIANT = _INFLECT | frozenset(("ize", "ized", "izing", "ise", "ised", "ising", "ization", "isation", "js", "ts",
                                 "file", "files", "ify", "ified"))
_DROP_E = frozenset(("ing", "ed", "er", "ers", "es", "ion", "ions", "ation"))


def squash(text: str) -> str:
    """Lower case with dots, hyphens, slashes and spaces removed: "Ph.D." and "PhD" both give "phd"."""
    return "".join(_TOK.findall(_lower(fold(text))))


def stem_hit(word: str, target: str, suffixes: frozenset[str], digits_ok: bool = False) -> bool:
    """`word` is `target` or `target` plus an allowed ending (leverage: leveraged, leveraging; Angular: AngularJS).
    A target of 3 characters or fewer must match exactly, so Go never matches good."""
    if word == target:
        return True
    if len(target) <= 3:
        return False
    if word.startswith(target):
        rest = word[len(target):]
        return rest in suffixes or (digits_ok and rest.isdigit())
    if target.endswith("e") and word.startswith(target[:-1]):
        return word[len(target) - 1:] in _DROP_E
    if target.endswith("y") and word == target[:-1] + "ies":
        return True
    return len(target) > 4 and target.endswith("s") and word == target[:-1]


def token_windows(tokens: list[tuple[str, int, int]], target: str, suffixes: frozenset[str],
                  digits_ok: bool = False) -> list[tuple[int, int]]:
    """(start, end) character spans of runs of whole tokens that spell `target` (or a variant of it)."""
    found = []
    for i in range(len(tokens)):
        if tokens[i][0][:1] != target[:1]:
            continue
        acc = ""
        for j in range(i, min(len(tokens), i + 8)):
            acc += tokens[j][0]
            if stem_hit(acc, target, suffixes, digits_ok):
                found.append((tokens[i][1], tokens[j][2]))
                break
            k = min(len(acc), len(target) - 1)
            if acc[:k] != target[:k] or len(acc) > len(target) + 12:
                break
    return found


def _tokens_with_spans(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0), m.start(), m.end()) for m in _TOK.finditer(_lower(text))]


def claim_hit(text: str, term: str, aliases: list[str] | tuple[str, ...] = ()) -> bool:
    """Is the term, or one of its aliases, in the text? Case, dots, hyphens and spaces do not matter, and
    inflections count (leverage: leveraged), but "K8s" matches "Kubernetes" only through an alias."""
    toks = _tokens_with_spans(fold(text))
    for t in (term, *aliases):
        target = squash(t)
        if target and token_windows(toks, target, _INFLECT):
            return True
    return False


# A version number belongs to a skill name only when it directly follows it and is not a count or a unit.
_VERSION = re.compile(r"[ \t]+v?(?:(?:19|20)\d{2}|\d{1,2})(?:\.\d+)*")
_AFTER_VERSION = frozenset(("and", "or", "on", "in", "with", "for", "to", "using", "via", "as", "from", "by", "at",
                            "into", "that", "which", "plus", "then", "while", "after", "before", "across", "of",
                            "the", "a", "an", "but", "so", "where", "when", "lts"))


def _version_end(text: str, end: int) -> int | None:
    m = _VERSION.match(text, end)
    if not m:
        return None
    e = m.end()
    nxt = text[e:e + 1]
    if nxt and (nxt.isalnum() or nxt in "%+_#"):      # 8x, 8s, 15+, 40%, 300k: a count or a unit
        return None
    word = re.match(r"[ \t]+([A-Za-z]+)", text[e:])
    if word and word.group(1).lower() not in _AFTER_VERSION:      # 300 containers, 12 engineers
        return None
    return e


class SkillMatcher:
    """Finds the skills of facts.toml in a text by name, alias or close variant (AngularJS, Dockerized)."""

    def __init__(self, facts: Facts):
        self.terms = [(phrase_regex(t), t, s) for t, s in all_skill_terms(facts)]
        self.variants = [(sq, s) for t, s in all_skill_terms(facts) if len(sq := squash(t)) >= 4]

    def spans(self, text: str) -> list[tuple[int, int, Skill]]:
        """Non-overlapping matches, longest first. A version number after a name belongs to the match."""
        found = []
        for rx, _term, skill in self.terms:
            for m in rx.finditer(text):
                found.append((m.start(), m.end(), skill, 0))
        toks = _tokens_with_spans(text)
        for target, skill in self.variants:
            for s, e in token_windows(toks, target, _VARIANT, digits_ok=True):
                found.append((s, e, skill, 1))
        grown = []
        for s, e, skill, kind in found:
            v = _version_end(text, e)
            grown.append((s, v if v else e, skill, kind))
        grown.sort(key=lambda f: (-(f[1] - f[0]), f[3], f[0]))
        taken: list[tuple[int, int, Skill]] = []
        for s, e, skill, _ in grown:
            if all(e <= ts or s >= te for ts, te, _ in taken):
                taken.append((s, e, skill))
        return sorted(taken, key=lambda t: t[0])

    def skills_in(self, text: str) -> list[Skill]:
        seen: dict[str, Skill] = {}
        for _, _, skill in self.spans(fold(text)):
            seen.setdefault(skill.name, skill)
        return list(seen.values())


# ---------------------------------------------------------------- numbers

_NUM = re.compile(r"(?<![\w.])[£$€]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
                  r"(?:\s?%|[kKmMbB](?!\w)|x(?!\w)|ms(?!\w)|s(?!\w)|\+)?")

_WORD_VALUES = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14",
                "fifteen": "15", "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
                "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70",
                "eighty": "80", "ninety": "90", "dozen": "12", "hundred": "100", "thousand": "1000",
                "million": "1000000", "billion": "1000000000", "twice": "2x", "double": "2x", "triple": "3x",
                "quadruple": "4x"}
_SCALE_WORDS = ("hundred", "thousand", "million", "billion", "dozen")
_MULTIPLE_WORDS = {"double": "2x", "doubling": "2x", "triple": "3x", "tripling": "3x", "quadruple": "4x"}
_NUMBER_WORD = re.compile(
    r"(?<![A-Za-z])(?:(?P<plain>" + "|".join(k for k in _WORD_VALUES if k not in _SCALE_WORDS + ("double", "triple", "quadruple"))
    + r")|(?P<scale>" + "|".join(_SCALE_WORDS) + r")s?|(?P<multi>double[sd]?|doubling|triple[sd]?|tripling|quadruple[sd]?))"
    r"(?![A-Za-z])", re.IGNORECASE)


def _word_number(m: re.Match[str]) -> str:
    if m.group("plain"):
        return _WORD_VALUES[m.group("plain").lower()]
    if m.group("scale"):
        return _WORD_VALUES[m.group("scale").lower()]
    word = m.group("multi").lower()
    return _MULTIPLE_WORDS.get(word) or _WORD_VALUES[re.sub(r"(?:s|d)$", "", word)]


def number_words() -> dict[str, str]:
    """Every word that counts as a number, with the number it counts as: five is 5, doubled is 2x."""
    forms = [*_WORD_VALUES, *_MULTIPLE_WORDS, *(w + "s" for w in _SCALE_WORDS), *(w + e for w in ("double", "triple", "quadruple") for e in "sd")]
    return {w: _word_number(m) for w in forms if (m := _NUMBER_WORD.fullmatch(w))}


def _norm_num(token: str) -> str:
    return re.sub(r"[\s,]", "", token).lower()


def numbers_in(text: str, matcher: SkillMatcher | None = None) -> set[str]:
    """Normalized numbers in a text: 40%, 12s, 3x, 2m, 40+, 2021, 12. Number words count and are written as
    digits (fifteen is 15, twice is 2x). Skill versions (.NET 8) are skipped."""
    text = fold(text)
    if matcher is not None:
        chars = list(text)
        for s, e, _ in matcher.spans(text):
            chars[s:e] = " " * (e - s)
        text = "".join(chars)
    out = {_norm_num(m.group(0)) for m in _NUM.finditer(text)}
    out |= {_word_number(m) for m in _NUMBER_WORD.finditer(text)}
    return out


# ---------------------------------------------------------------- keywords

def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9#+]+", s.lower())


def normalized_in(phrase: str, text: str) -> bool:
    """The phrase with spaces, dots and hyphens ignored, matched on whole words (Node.js and NodeJS)."""
    target = "".join(_tokens(phrase))
    toks = _tokens(text)
    if not target:
        return False
    for i in range(len(toks)):
        acc = ""
        for j in range(i, len(toks)):
            acc += toks[j]
            if acc == target:
                return True
            if not target.startswith(acc):
                break
    return False


def keyword_hit(phrase: str, text: str) -> str:
    """"exact", "normalized" or "" ."""
    if contains_phrase(text, phrase):
        return "exact"
    return "normalized" if normalized_in(phrase, text) else ""


# ---------------------------------------------------------------- length

def estimate_pages(resume: dict[str, Any], paper: str = "A4", look: Look = DEFAULT) -> float:
    """A rough page count from the text, in the built-in layout."""
    def rows(text: str, width: int) -> int:
        return max(1, math.ceil(len(text) / (width * columns)))

    columns = look.columns(paper)
    b = resume.get("basics", {})
    lines = 5.0 + rows(b.get("label", ""), 90) + rows(b.get("summary", ""), 105) + 1.5
    if b.get("rightToWork"):
        lines += rows(b["rightToWork"], 105)
    lines += 2.0 + sum(rows(s["name"] + ": " + ", ".join(s["keywords"]), 105) for s in resume.get("skills", []))
    lines += 2.0
    for w in resume.get("work", []):
        lines += 2.4 + sum(rows(h, 98) + 0.25 for h in w.get("highlights", []))
        lines += sum(rows(t, 105) for t in work_summary_lines(w))
        if w.get("techStack"):
            lines += rows("Tech stack: " + ", ".join(w["techStack"]), 105)
    if resume.get("projects"):
        lines += 2.0 + sum(1.4 + rows(p.get("description", ""), 105) + sum(rows(h, 98) + 0.25 for h in p.get("highlights", []))
                           for p in resume["projects"])
    if resume.get("education"):
        lines += 2.0 + 1.6 * len(resume["education"])
    for s in resume.get("sections", []):
        lines += 2.0 + sum(rows(t, 105) for t in s["lines"])
    return lines * look.length / LINES_PER_PAGE.get(paper, 72.0)


def settled(resume: dict[str, Any], paper: str, look: Look) -> Look:
    """The look with its spacing, or a tighter one when that keeps the resume on 1 page, or on 2."""
    def pages(tried: Look) -> int:
        length = estimate_pages(resume, paper, tried)
        return 1 if length <= 0.98 else 2 if length <= 1.93 else 3     # a bullet that moves to page 2 whole leaves a gap

    looks = [replace(look, spacing=s) for s in SPACINGS[:SPACINGS.index(look.spacing) + 1]]
    fewest = pages(looks[0])
    return next(tried for tried in reversed(looks) if pages(tried) == fewest)


# ---------------------------------------------------------------- segments

@dataclass
class Seg:
    kind: str                     # "headline", "summary", "skills", "category", "bullet", "techstack"
    label: str
    text: str                     # folded: what the checks read
    role: str | None = None
    source: str | None = None     # the text numbers and words are judged against (bullets only)
    bullet_id: str | None = None
    raw: str = ""                 # as written in the plan, for the `characters` check
    items: list[str] = field(default_factory=list)    # the keywords of a skills line or tech stack line


def _segments(resume: dict[str, Any], plan: dict[str, Any], index: dict[str, Bullet]) -> list[Seg]:
    b = resume.get("basics", {})
    segs = [Seg("headline", "the headline", fold(b.get("label", "")), raw=b.get("label", "")),
            Seg("summary", "the summary", fold(b.get("summary", "")), raw=b.get("summary", ""))]
    for s in resume.get("skills", []):
        kws = s.get("keywords", [])
        segs.append(Seg("category", f"skills category {s['name']!r}", fold(s["name"]), raw=s["name"]))
        segs.append(Seg("skills", f"skills line {s['name']!r}", fold(", ".join(kws)), raw=", ".join(kws),
                        items=[fold(k).strip() for k in kws if k.strip()]))
    for w in resume.get("work", []):
        entries = plan.get("roles", {}).get(w["name"]) or []
        for i, text in enumerate(w.get("highlights", [])):
            bullet = index.get(entries[i]["id"]) if i < len(entries) else None
            segs.append(Seg("bullet", f"{w['name']} bullet {bullet.id if bullet else i + 1}", fold(text),
                            role=w["name"], source=fold(bullet.text if bullet else text),
                            bullet_id=bullet.id if bullet else None, raw=text))
        stack = [t for t in w.get("techStack", []) if t.strip()]
        if stack:
            segs.append(Seg("techstack", f"{w['name']} tech stack", fold(", ".join(stack)), role=w["name"],
                            raw=", ".join(stack), items=[fold(t).strip() for t in stack]))
    return segs


def _diff(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b)):
            here = f"{path}.{k}" if path else k
            out += _diff(a[k], b[k], here) if k in a and k in b else [here]
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path} (length {len(a)} vs {len(b)})"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in _diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [path or "(top level)"]


# ---------------------------------------------------------------- the checks

def run_checks(track: dict[str, Any], plan: dict[str, Any], bullets: list[Bullet], facts: Facts,
               resume: dict[str, Any] | None = None, pages: float | None = None,
               paper: str = "A4", track_name: str | None = None,
               template_lines: list[tuple[str, str]] | None = None, require_top: bool = False,
               most: dict[str, int] | None = None, look: Look = DEFAULT) -> Report:
    """All checks on one tailoring plan. `pages` is a real page count when a PDF exists. `template_lines` are the
    fixed lines of a DOCX template ((label, text) pairs), which no plan ever wrote: they get the text checks too.
    `require_top` is for a new plan: it must have the `top` field and tell each achievement once. An older plan skips
    those checks. `most` is the most bullets each company may have, for a new plan too."""
    rep = Report()
    try:
        built = build_resume(track, plan, bullets, track_name)
    except ResumeError as e:
        rep.add("FAIL", "build", str(e))
        return rep
    if resume is None:
        resume = built
    elif resume != built:
        rep.add("FAIL", "resume-matches-plan",
                "resume.json differs from what the plan builds; rebuild it instead of editing it by hand")
    index = {b.id: b for b in bullets}
    segs = _segments(resume, plan, index)
    matcher = SkillMatcher(facts)

    _check_bullets(rep, plan, index)
    if require_top:
        _check_repeats(rep, plan, index)
    if most:
        _check_most(rep, resume, most, {b.role for b in bullets})
    _check_characters(rep, segs)
    _check_skills(rep, segs, matcher, facts, track)
    _check_numbers(rep, segs, track, facts, matcher)
    _check_years(rep, segs, matcher, facts)
    if require_top or "top" in plan:
        _check_top(rep, plan, resume, index)
        _check_headline_tags(rep, resume, matcher, facts)
    _check_wording(rep, segs, facts)
    _check_rewording(rep, segs)
    _check_fixed(rep, resume, track)
    _check_dashes(rep, segs)
    if template_lines is not None:
        _check_template_text(rep, template_lines, track, facts, matcher)
    _check_keywords(rep, plan, resume, facts)
    _check_length(rep, resume, pages, paper, look)
    return rep


def _check_most(rep: Report, resume: dict[str, Any], most: dict[str, int], known: set[str]) -> None:
    """No company has more bullets than the user allows. One the bank has nothing for cannot be cut by a plan."""
    over = [f"{w['name']} has {n} bullets and may have at most {most[w['name']]}; pick the ones that fit this job best"
            for w in resume.get("work", []) if w["name"] in known and (n := len(w.get("highlights", []))) > most.get(w["name"], n)]
    if over:
        rep.add("FAIL", "bullet-limit", "; ".join(over))
    else:
        rep.add("PASS", "bullet-limit", "within the limit for each company")


def _check_repeats(rep: Report, plan: dict[str, Any], index: dict[str, Bullet]) -> None:
    """A new plan tells each achievement once."""
    bad = []
    for entries in plan["roles"].values():
        picks = [index[e["id"]] for e in entries if e["id"] in index]
        bad += [f"{a.id} and {b.id}" for i, a in enumerate(picks) for b in picks[i + 1:] if told_twice(a.text, b.text)]
    if bad:
        rep.add("FAIL", "repeats", f"{_list(bad)}: two wordings of one achievement; keep one")
    else:
        rep.add("PASS", "repeats", "each achievement is told once")


def _check_bullets(rep: Report, plan: dict[str, Any], index: dict[str, Bullet]) -> None:
    bad, n = [], 0
    for role, entries in plan["roles"].items():
        for e in entries:
            n += 1
            b = index.get(e["id"])
            if b is None:
                bad.append(f"{e['id']} is not in bullets.toml")
            elif b.role != role:
                bad.append(f"{e['id']} belongs to {b.role}, not {role}")
    if bad:
        rep.add("FAIL", "bullet-ids", _list(bad))
    else:
        rep.add("PASS", "bullet-ids", f"{n} bullets, all in the bank with the right role")


# ---------------------------------------------------------------- unknown technologies in prose

def _key(word: str) -> str:
    k = word.lower().strip(".")
    return k[:-1] if len(k) > 3 and k.endswith("s") and not k.endswith("ss") else k


# Common technology words. A word here is a claim of experience, so it must be in facts.toml or the source bullet.
_TECH_WORDS = frozenset(_key(w) for w in """
aws gcp azure kubernetes k8s docker kafka spark hadoop snowflake redshift bigquery dynamodb lambda s3 ec2 eks ecs
terraform ansible puppet chef jenkins graphql grpc golang rust java kotlin swift scala ruby rails php laravel django
flask fastapi react vue svelte nextjs node nodejs angular angularjs python typescript javascript mongodb postgres
postgresql mysql oracle redis elasticsearch kibana splunk grafana prometheus datadog openai llm llms rag langchain
pytorch tensorflow spring hibernate linux unix git github gitlab bitbucket jira microservices microservice serverless
devops mlops helm istio nginx rabbitmq activemq sqs sns cassandra couchbase neo4j mssql sqlite dbt airflow databricks
tableau powerbi selenium cypress playwright jest junit nunit xunit mocha sonarqube checkmarx oauth saml jwt sso oidc
ldap blazor wpf xamarin maui unity ios android flutter openshift vmware bash powershell perl haskell elixir erlang
clojure fsharp cobol matlab sap salesforce servicenow mulesoft pulumi cloudformation bicep argocd kubectl openapi
swagger mongo dynamo kinesis glue athena fargate cosmos cosmosdb eventhub servicebus graphite zipkin jaeger otel
opentelemetry agile scrum kanban safe tdd bdd ddd cqrs
""".split())

# Capitalised words that are ordinary in a headline or summary and claim no technology.
_ORDINARY_CAPS = frozenset(_key(w) for w in """
senior junior mid lead principal staff software engineer engineers engineering developer developers development
architect manager consultant specialist analyst director head full stack backend frontend cloud platform product data
delivery technical solutions solution systems system services service web mobile application applications team teams
english british european american
january february march april may june july august september october november december
""".split())
# Short forms of everyday work that claim no skill. Practices a job may ask for (RCA, UAT, SDLC, ETL) stay out.
_ORDINARY_ACRONYMS = frozenset("""
uk us eu usa emea apac latam gbp usd eur inr ceo cto cio cfo coo vp svp avp hr pm am ba po sme qa ux ui it ok
kpi sla roi okr eta faq hq bau wip pr mr poc mvp rfp rfi rfc sow nda b2b b2c id url pdf csv
q1 q2 q3 q4 h1 h2 p1 p2 p3
""".split())
_ABBREVIATIONS = frozenset(("e.g", "i.e", "vs", "etc", "u.s", "u.k", "a.m", "p.m"))
_CAMEL = re.compile(r"[a-z][A-Z]|[A-Z]{2,}[a-z]")


def _subwords(text: str) -> list[tuple[str, bool]]:
    """(word, starts a sentence) pairs. Words keep #, + and inner dots; hyphens, slashes, bars and apostrophes split."""
    out: list[tuple[str, bool]] = []
    start, last_end = True, 0
    for m in re.finditer(r"\S+", text):
        if "\n" in text[last_end:m.start()]:
            start = True
        last_end = m.end()
        chunk = m.group(0)
        parts = [p for p in re.split(r"[-/|,;:()\[\]\"\u201c\u201d&!?\u2019'_=<>*]+", chunk) if p]
        for i, part in enumerate(parts):
            word = part.rstrip(".") if not part.startswith(".") else "." + part[1:].rstrip(".")
            if word.strip("."):
                out.append((word, start and i == 0))
        if parts:
            start = bool(re.search(r"[.!?][\"')\]\u201d]*$", chunk))
    return out


def _keys(text: str) -> set[str]:
    return {_key(w) for w, _ in _subwords(text)}


def _tech_reason(word: str, sentence_start: bool) -> str:
    """Why a word looks like a technology name, or "" for an ordinary word."""
    core = word.lstrip(".").rstrip(".")
    if not core or not core[0].isalpha() or not any(c.isalpha() for c in core):
        return ""                                   # numbers are the numbers check's business
    key = _key(core)
    if key in _ABBREVIATIONS or key in _ORDINARY_ACRONYMS or (core.endswith("s") and key[:-1] in _ORDINARY_ACRONYMS):
        return ""
    letters = [c for c in core if c.isalpha()]
    if key in _TECH_WORDS:
        return "a technology name"
    if word.startswith(".") or "#" in core or "+" in core:
        return "a technology name"
    if any(c.isdigit() for c in core):
        return "a name with digits"
    if "." in core:
        return "a dotted name"
    if _CAMEL.search(core):
        return "a camel-case name"
    if len(letters) >= 2 and core.isupper():
        return "an acronym"
    if core[0].isupper() and not sentence_start and key not in _ORDINARY_CAPS:
        return "a capitalised name"
    return ""


def names_technology(name: str) -> bool:
    """Is a word of it on the list of technology words, or written as only technology is (.NET, C#)?"""
    return any(_tech_reason(w, False) == "a technology name" for w, _ in _subwords(fold(name)))


def unknown_terms(text: str, known: set[str], matcher: SkillMatcher | None = None) -> list[str]:
    """Technology-like words of a text that are neither in `known` (the keys of the source text and the facts
    terms) nor a variant of a facts skill (those go through the role and working-skill checks instead)."""
    out: list[str] = []
    for word, start in _subwords(text):
        core = word.rstrip(".")
        if not _tech_reason(word, start) or _key(core) in known:
            continue
        if matcher is not None and matcher.skills_in(core):
            continue
        if core not in out:
            out.append(core)
    return out


# ---------------------------------------------------------------- skills

NEUTRAL_CATEGORIES = frozenset(squash(c) for c in (
    "Backend", "Back end", "Frontend", "Front end", "Full stack", "Cloud", "Data", "Databases", "Tools", "Tooling",
    "Testing", "Languages", "Frameworks", "Libraries", "Platforms", "Infrastructure", "DevOps", "Practices",
    "Methods", "Methodologies", "Architecture", "Security", "Mobile", "Web", "APIs", "Messaging", "Monitoring",
    "Technologies", "Skills", "Core skills", "Key skills", "Technical skills", "Other", "Also used",
    "Working knowledge", "Familiar with", "Working experience", "Concepts"))
_CATEGORY_JOINERS = re.compile(r"\s*(?:,|/|&|\band\b)\s*", re.IGNORECASE)
_KEYWORD_VERSION = re.compile(r"\s+v?\d+(?:\.\d+)*$")


def category_ok(name: str, track_categories: set[str]) -> bool:
    if squash(name) in track_categories:
        return True
    parts = [p for p in _CATEGORY_JOINERS.split(name.strip()) if p.strip()]
    return bool(parts) and all(squash(p) in NEUTRAL_CATEGORIES for p in parts)


def keyword_known(keyword: str, terms: set[str]) -> bool:
    """A skills-line keyword must equal a facts name or alias, optionally followed by a version (.NET 8)."""
    kw = " ".join(fold(keyword).lower().split())
    return kw in terms or _KEYWORD_VERSION.sub("", kw) in terms


# ---------------------------------------------------------------- items of skills lines and tech stack lines
#
# One resolver reads every item of a skills line or tech stack line (tracer, validate-profile-data). An item is,
# in this order:
#   1. a whole facts name or alias ("C# and .NET (8+ years)", "Node.js (Express)", ".NET 8": one term);
#   2. alternatives "a / b" (spaces around the slash are required, so "async/await" is one item): each side is
#      resolved on its own, and may itself be a facts term or a group;
#   3. a group "Parent (a, b, c)", one level: the parent is a facts term and each child is a facts term as written
#      or as "Parent child" ("Functions" under "Azure" is "Azure Functions"). A child may be "x / y".
# Anything else is an error. Every resolved term then gets the checks of a flat item.

@dataclass(frozen=True)
class Term:
    text: str          # what the piece resolved as ("Azure Functions")
    skill: Skill


SkillLookup = Callable[[str], "Skill | None"]
NOT_A_TERM = "is not a facts.toml skill name or alias"


def skill_lookup(facts: Facts) -> SkillLookup:
    """text -> the facts skill of that exact name or alias (a trailing version is ignored), or None."""
    by_term = {" ".join(fold(t).lower().split()): sk for t, sk in all_skill_terms(facts)}

    def lookup(text: str) -> Skill | None:
        k = " ".join(fold(text).lower().split())
        return by_term.get(k) or by_term.get(_KEYWORD_VERSION.sub("", k))
    return lookup


def _bracket_problem(text: str) -> str:
    depth = 0
    for c in text:
        if c == "(":
            if depth:
                return "has nested brackets (a group is one level only)"
            depth = 1
        elif c == ")":
            if not depth:
                return "has unbalanced brackets"
            depth = 0
    return "has unbalanced brackets" if depth else ""


def _split_top(text: str, alternatives: bool) -> list[str]:
    """Pieces of `text` between commas (or between " / "), ignoring any inside brackets."""
    out, depth, start = [], 0, 0
    for i, c in enumerate(text):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and ((not alternatives and c == ",") or (
                alternatives and c == "/" and text[i - 1:i].isspace() and text[i + 1:i + 2].isspace())):
            out.append(text[start:i].strip())
            start = i + 1
    out.append(text[start:].strip())
    return out


def resolve_item(item: str, lookup: SkillLookup) -> tuple[list[Term], list[str]]:
    """(terms, problems) of one skills-line or tech-stack item. A problem is a phrase that follows the item."""
    s = " ".join(fold(item).split())
    if not s:
        return [], ["is empty"]
    sk = lookup(s)
    if sk:
        return [Term(s, sk)], []
    bad = _bracket_problem(s)
    if bad:
        return [], [bad]
    parts = _split_top(s, alternatives=True)
    if len(parts) == 1:
        return _resolve_one(s, lookup, alone=True)
    terms: list[Term] = []
    problems: list[str] = []
    for p in parts:
        if not p:
            problems.append("has an empty alternative around ' / '")
            continue
        t, e = _resolve_one(p, lookup, alone=False)
        terms += t
        problems += e
    return terms, problems


def _resolve_one(s: str, lookup: SkillLookup, alone: bool) -> tuple[list[Term], list[str]]:
    sk = lookup(s)
    if sk:
        return [Term(s, sk)], []
    if "(" not in s:
        return [], [NOT_A_TERM if alone else f"has the alternative {s!r}, which {NOT_A_TERM}"]
    open_at, close_at = s.index("("), s.index(")")
    if close_at != len(s) - 1:
        return [], [f"has text after the closing bracket of the group in {s!r}"]
    parent = s[:open_at].strip()
    if not parent:
        return [], [f"has a group with no parent before the bracket in {s!r}"]
    psk = lookup(parent)
    if psk is None:
        return [], [f"has the group parent {parent!r}, which {NOT_A_TERM}"]
    terms, problems = [Term(parent, psk)], []
    for child in _split_top(s[open_at + 1:close_at], alternatives=False):
        if not child:
            problems.append(f"has an empty item in the group {s!r}")
            continue
        for alt in _split_top(child, alternatives=True):
            if not alt:
                problems.append(f"has an empty alternative around ' / ' in the group {s!r}")
                continue
            found: list[Term] = []
            for text in (alt, f"{parent} {alt}"):
                csk = lookup(text)
                if csk is not None and all(csk.name != t.skill.name for t in found):
                    found.append(Term(text, csk))
            if not found:
                problems.append(f"has the child {alt!r} in the group {s!r}, which {NOT_A_TERM} "
                                f"(also tried {parent + ' ' + alt!r})")
            terms += found
    return terms, problems


def resolved_texts(resume: dict[str, Any], facts: Facts) -> str:
    """The terms every skills line and tech stack line of a resume resolves to, one per line, for keyword coverage."""
    lookup = skill_lookup(facts)
    lines = [k for s in resume.get("skills", []) for k in s.get("keywords", [])]
    lines += [t for w in resume.get("work", []) for t in w.get("techStack", [])]
    return "\n".join(t.text for item in lines for t in resolve_item(item, lookup)[0])


def _where(skill: Skill) -> str:
    return " and ".join(("a tech stack line" if p == "tech_stack" else "a skills line") for p in skill.placement)


def _check_skills(rep: Report, segs: list[Seg], matcher: SkillMatcher, facts: Facts, track: dict[str, Any]) -> None:
    working, wrong_role, unknown, misplaced = [], [], [], []
    lookup = skill_lookup(facts)
    track_categories = {squash(s["name"]) for s in track.get("skills", [])}
    fact_keys: set[str] = set()
    for t, _ in all_skill_terms(facts):
        fact_keys |= _keys(t)
    base = track.get("basics", {})
    vocab = set(fact_keys) | _keys(base.get("label", "")) | _keys(base.get("summary", ""))
    for w in track.get("work", []):
        vocab |= _keys(" ".join(str(w.get(k, "")) for k in ("name", "position", "location")))
    for key in ("projects", "education"):
        for item in track.get(key, []):
            vocab |= _keys(" ".join(str(v) for v in item.values() if isinstance(v, str)))
    for item in track.get("sections", []):
        vocab |= _keys(" ".join([item["name"], *item["lines"]]))
    for s in segs:
        if s.kind == "bullet":
            vocab |= _keys(s.source or "")

    for s in segs:
        if s.kind == "category":
            if not category_ok(s.text, track_categories):
                unknown.append(f"{s.text!r} is not a category of the track or a neutral label")
            continue
        if s.kind in ("skills", "techstack"):
            place = "skills" if s.kind == "skills" else "tech_stack"
            for kw in s.items:
                found, problems = resolve_item(kw, lookup)
                for p in problems:
                    unknown.append(f"{kw!r} in {s.label} {p}")
                for t in found:
                    sk = t.skill
                    where = f"{sk.name} in {s.label}" + (f" (from {kw!r})" if t.text != kw else "")
                    if s.kind == "techstack" and not sk.allowed_in(s.role or ""):
                        wrong_role.append(f"{where} is not confirmed for {s.role}")
                    if sk.placement and place not in sk.placement:
                        misplaced.append(f"{where} is limited to {_where(sk)}")
            continue
        for sk in matcher.skills_in(s.text):
            if s.kind == "bullet":
                if sk.depth_in(s.role or "") == "working":
                    working.append(f"{sk.name} in {s.label} (working knowledge in {s.role})")
                elif not sk.allowed_in(s.role or ""):
                    wrong_role.append(f"{sk.name} in {s.label} is not confirmed for {s.role}")
            elif not sk.strong_somewhere:
                working.append(f"{sk.name} in {s.label}")
            if sk.placement:
                misplaced.append(f"{sk.name} in {s.label} is limited to {_where(sk)}")
        known = fact_keys | _keys(s.source or "") if s.kind == "bullet" else vocab
        for word in unknown_terms(s.text, known, matcher):
            unknown.append(f"{word!r} in {s.label} is not in facts.toml or the source text")
    for name, items, ok in (
            ("skills-by-role", wrong_role, "every skill in a bullet or tech stack line is confirmed for that role"),
            ("working-skills", working, "working-knowledge skills appear only in skills lines and tech stack lines"),
            ("placement", misplaced, "every skill with a placement rule appears only where it allows"),
            ("skills-known", unknown, "every skill, category and technology word is in facts.toml or the source")):
        if items:
            hint = " (add a skill to facts.toml only if it is true)" if name == "skills-known" else ""
            rep.add("FAIL", name, _list(items) + hint)
        else:
            rep.add("PASS", name, ok)


def _fixed_numbers(track: dict[str, Any], facts: Facts) -> set[str]:
    allowed: set[str] = set()
    for item in facts.numbers_allowed:
        allowed |= numbers_in(item)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("startDate", "endDate", "date") and isinstance(v, str):
                    allowed.update(re.findall(r"\d{4}", v))
                else:
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk({k: v for k, v in track.items() if k not in ("skills",)})
    base = track.get("basics", {})
    allowed |= numbers_in(base.get("label", "")) | numbers_in(base.get("summary", ""))
    return allowed


def _check_numbers(rep: Report, segs: list[Seg], track: dict[str, Any], facts: Facts,
                   matcher: SkillMatcher) -> None:
    base = _fixed_numbers(track, facts)
    by_role = {role: set().union(*(numbers_in(i) for i in items)) for role, items in facts.numbers_by_role.items()}
    from_bullets: set[str] = set()
    for s in segs:
        if s.kind == "bullet":
            from_bullets |= numbers_in(s.source or "", matcher)
    bad = []
    for s in segs:
        have = numbers_in(s.text, matcher)
        if s.kind == "bullet":
            ok = base | numbers_in(s.source or "", matcher) | by_role.get(s.role or "", set())
        else:
            ok = base | from_bullets
        for n in sorted(have - ok):
            bad.append(f"{n} in {s.label} is not in the source bullet or numbers.allowed")
    if bad:
        rep.add("FAIL", "numbers", _list(bad))
    else:
        rep.add("PASS", "numbers", "every number is in its source bullet or numbers.allowed")


# ---------------------------------------------------------------- years of experience

_YEAR_WORDS = [w for w, v in _WORD_VALUES.items() if v.isdigit() and int(v) < 100]
# "8+ years", "nine years", "a decade", and the bare "5+ in" that follows an earlier count.
_YEARS = re.compile(
    r"(?<![\w.])(?:(?P<n>\d{1,2})\+?[\s-]*(?:years?|yrs?)\b|(?P<bare>\d{1,2})\+(?=\s+(?:in|of|with|on)\b)"
    r"|(?P<word>" + "|".join(_YEAR_WORDS) + r")[\s-]+(?:years?|yrs?)\b|(?P<tens>a|two|three)\s+decades?\b)", re.IGNORECASE)
_DECADES = {"a": 10, "two": 20, "three": 30}
# Where the list a year count covers ends inside a sentence.
_YEARS_END = re.compile(r"[;:|]|,\s+(?:plus|with|alongside)\b|\b(?:(?:most )?recent(?:ly)?|the last|the past|including|now)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9.])")


def sentences(text: str) -> list[str]:
    """Split on a full stop, ! or ? that is followed by a space (so ASP.NET and Node.js stay whole)."""
    return [s for s in _SENTENCE_END.split(text.strip()) if s.strip()]


def year_claims(text: str) -> list[tuple[int, str, str]]:
    """(years, the count as written, the text it covers) for every year count. A count covers what follows it, up to
    the next count or a phrase such as "most recently". In brackets, or with no text after it that names a skill, it
    covers what comes before: the caller gets both, joined by a newline, as "after\\nbefore"."""
    out = []
    for sent in sentences(text):
        hits = list(_YEARS.finditer(sent))
        for i, m in enumerate(hits):
            if m.group("word"):
                n = int(_WORD_VALUES[m.group("word").lower()])
            elif m.group("tens"):
                n = _DECADES[m.group("tens").lower()]
            else:
                n = int(m.group("n") or m.group("bare"))
            after = sent[m.end():hits[i + 1].start() if i + 1 < len(hits) else len(sent)]
            end = _YEARS_END.search(after)
            after = after[:end.start()] if end else after
            before = sent[hits[i - 1].end() if i else 0:m.start()]
            if before.rstrip().endswith("("):
                after, before = "", re.split(r"[,;:|]", before)[-1]
            out.append((n, m.group(0).strip(), after + "\n" + before))
    return out


def _check_years(rep: Report, segs: list[Seg], matcher: SkillMatcher, facts: Facts) -> None:
    """A year count may not be higher than facts.toml allows for any skill it covers."""
    stated = any(s.years for s in facts.skills.values())
    bad, seen = [], []
    for s in segs:
        if s.kind not in ("headline", "summary", "skills"):
            continue
        for part in s.items if s.kind == "skills" else [s.text]:
            for n, words, scope in year_claims(part):
                after, before = scope.split("\n", 1)
                skills = matcher.skills_in(after) or matcher.skills_in(before)
                if not skills:
                    continue
                seen.append(f"{words!r} in {s.label}")
                over = [f"{k.name} ({f'facts: {k.years}' if k.years else 'no years in facts.toml'})"
                        for k in skills if (k.years or 0) < n]
                if over:
                    bad.append(f"{words!r} in {s.label} covers " + ", ".join(over))
    if seen and not stated:
        rep.add("WARN", "years", f"cannot check {_list(seen)}: add a line such as `years = 9` to each skill in facts.toml")
    elif bad:
        rep.add("FAIL", "years", _list(bad) + "; give each skill its own true count, or name it without one")
    else:
        rep.add("PASS", "years", "every year count is supported for the skills it covers")


# ---------------------------------------------------------------- the top of the resume

MAX_SENTENCES, MAX_TAGS = 3, 3


def _check_top(rep: Report, plan: dict[str, Any], resume: dict[str, Any], index: dict[str, Bullet]) -> None:
    """The headline and summary answer the job's biggest needs, and the plan says where."""
    top = plan.get("top")
    if not top:
        rep.add("FAIL", "top", 'the plan has no "top": list the job\'s 2 to 4 biggest needs, then write the headline '
                               "and summary to answer them")
        return
    headline, summary = fold(resume["basics"]["label"]), fold(resume["basics"]["summary"])
    parts = sentences(summary)
    early = headline + "\n" + " ".join(parts[:2])
    texts = {e["id"]: e.get("text") or index[e["id"]].text for es in plan["roles"].values() for e in es}
    bad, loose, answered = [], [], 0
    for e in top:
        if e.get("gap") is True:
            continue
        answered += 1
        shown, bid = fold(e["shown"]), e["bullet"]
        if bid not in texts:
            bad.append(f"{bid} is not a bullet this plan picks (need {e['need']!r})")
        elif not _content_words(shown) & _content_words(texts[bid]):
            loose.append(f"{e['shown']!r} shares no word with bullet {bid}")
        if not keyword_hit(shown, headline + "\n" + summary):
            bad.append(f"{e['shown']!r} is not in the headline or summary")
        elif answered == 1 and not keyword_hit(shown, early):
            bad.append(f"{e['shown']!r} answers the first need, so it belongs in the headline or the first two sentences")
    if not answered:
        bad.append("the top answers none of the job's needs")
    if len(parts) > MAX_SENTENCES:
        bad.append(f"the summary has {len(parts)} sentences (at most {MAX_SENTENCES})")
    if bad:
        rep.add("FAIL", "top", _list(bad))
    elif loose:
        rep.add("WARN", "top", _list(loose) + "; check that the bullet really shows it")
    else:
        rep.add("PASS", "top", f"the headline and summary answer {answered} of the job's {len(top)} biggest needs")


def _check_headline_tags(rep: Report, resume: dict[str, Any], matcher: SkillMatcher, facts: Facts) -> None:
    """At most three tags after the title, and every skill in a tag is in a role's bullet or tech stack line."""
    tags = [t.strip() for t in fold(resume["basics"]["label"]).split("|")][1:]
    lookup, backed = skill_lookup(facts), set()
    for w in resume.get("work", []):
        for h in w.get("highlights", []):
            backed |= {s.name for s in matcher.skills_in(fold(h))}
        for item in w.get("techStack", []):
            backed |= {t.skill.name for t in resolve_item(item, lookup)[0]}
    bad = [f"{s.name} in the tag {t!r} is in no role's bullet or tech stack line"
           for t in tags for s in matcher.skills_in(t) if s.name not in backed]
    if len(tags) > MAX_TAGS:
        bad.append(f"the headline has {len(tags)} tags after the title (at most {MAX_TAGS})")
    if bad:
        rep.add("FAIL", "headline-tags", _list(bad))
    else:
        rep.add("PASS", "headline-tags", f"{len(tags)} tags, each skill shown in a role")


def _check_wording(rep: Report, segs: list[Seg], facts: Facts) -> None:
    for name, entries, ok in (("banned-wording", [(p, []) for p in facts.banned], "no banned wording"),
                              ("never-claim", facts.never_claim_terms(), "no never_claim item")):
        hits = [f"{p!r} in {s.label}" for p, aliases in entries for s in segs if claim_hit(s.text, p, aliases)]
        if hits:
            rep.add("FAIL", name, _list(hits))
        else:
            rep.add("PASS", name, ok)


# ---------------------------------------------------------------- characters and rewording

MIN_OVERLAP = 0.35      # Jaccard overlap of content words between a reworded bullet and its source
_STOPWORDS = frozenset("""a an the and or but of to in on at by for with from into onto as is are was were be been being
it its this that these those which who whom whose their our my your his her we i you they them than then so such via per
across over under after before while during within without using used use also both each every all any more most other
some can could would should will may might has have had do does did not no""".split())


def _content_words(text: str) -> set[str]:
    out = set()
    for tok in _TOK.findall(_lower(fold(text))):
        if len(tok) < 2 or tok in _STOPWORDS:
            continue
        for suffix in ("ing", "ed", "es", "s", "e"):
            if tok.endswith(suffix) and len(tok) - len(suffix) >= 4:
                tok = tok[:-len(suffix)]
                break
        out.add(tok)
    return out


def overlap(text: str, source: str) -> float:
    """Jaccard overlap of the content words of two texts, 0 to 1."""
    a, b = _content_words(text), _content_words(source)
    return len(a & b) / len(a | b) if a | b else 1.0


SAME_WORK = 0.7          # share of the shorter bullet's content words that another wording of the same work also has


def same_work(a: str, b: str) -> bool:
    """Perhaps two wordings of one achievement: one has nearly all that the other says. A suggestion for the user."""
    x, y = _content_words(a), _content_words(b)
    short = min(len(x), len(y))
    return short >= 4 and len(x & y) / short >= SAME_WORK


def told_twice(a: str, b: str) -> bool:
    """Surely one achievement: besides, one of them adds next to nothing. Two similar jobs each have words of their own."""
    x, y = _content_words(a), _content_words(b)
    return same_work(a, b) and min(len(x - y), len(y - x)) < 2


def wordings(bullets: list[Bullet]) -> list[list[Bullet]]:
    """The bullets with the wordings of one achievement together, the fullest first; otherwise in the order given.
    Each is compared with the fullest only, so that a short general bullet does not tie different ones together."""
    out: list[list[Bullet]] = []
    for b in sorted(bullets, key=lambda b: -len(_content_words(b.text))):
        near = next((g for g in out if g[0].role == b.role and same_work(b.text, g[0].text)), None)
        if near is None:
            out.append([b])
        else:
            near.append(b)
    place = {b.id: i for i, b in enumerate(bullets)}
    return sorted(out, key=lambda g: min(place[b.id] for b in g))


def _is_condensed(text: str, source: str) -> bool:
    """A shortened bullet: nearly all of its content words come from the source (and there are enough of them)."""
    a, b = _content_words(text), _content_words(source)
    return len(a & b) >= 3 and len(a & b) / len(a) >= 0.8


def _check_characters(rep: Report, segs: list[Seg]) -> None:
    bad = []
    for s in segs:
        chars = format_characters(s.raw)
        if chars:
            bad.append(f"invisible character {', '.join(chars)} in {s.label}")
        mixed = mixed_script_words(s.raw)
        if mixed:
            bad.append(f"mixed-script word {mixed[0]!r} in {s.label}")
    if bad:
        rep.add("FAIL", "characters", _list(bad) + "; use plain letters")
    else:
        rep.add("PASS", "characters", "no invisible characters or mixed-script words")


def _check_rewording(rep: Report, segs: list[Seg]) -> None:
    bad, n, worst = [], 0, 1.0
    for s in segs:
        if s.kind != "bullet" or not s.source or s.text.strip() == s.source.strip():
            continue
        n += 1
        o = overlap(s.text, s.source)
        worst = min(worst, o)
        if o < MIN_OVERLAP and not _is_condensed(s.text, s.source):
            bad.append(f"{s.label} shares {o:.2f} of its content words with the source bullet (needs {MIN_OVERLAP:.2f})")
    if bad:
        rep.add("FAIL", "rewording", _list(bad) + "; a reworded bullet must stay about its source")
    elif n:
        rep.add("PASS", "rewording", f"{n} reworded, lowest overlap {worst:.2f} (needs {MIN_OVERLAP:.2f})")
    else:
        rep.add("PASS", "rewording", "no bullet is reworded")


def _check_fixed(rep: Report, resume: dict[str, Any], track: dict[str, Any]) -> None:
    diff = _diff(fixed_parts(resume), fixed_parts(track))
    if diff:
        rep.add("FAIL", "fixed-fields", "changed from the track: " + _list(diff))
    else:
        rep.add("PASS", "fixed-fields", "name, contact, roles, dates, projects, education and other sections match the track")


def known_words(facts: Facts, extra: str = "") -> set[str]:
    """The keys of every word the facts name, and of the words of `extra`."""
    known: set[str] = set(_keys(extra))
    for t, _ in all_skill_terms(facts):
        known |= _keys(t)
    return known


def source_text_problems(text: str, facts: Facts, role: str, extra_known: str = "") -> list[str]:
    """The checks a new source bullet for `role` must pass before it joins the bullet bank: no en or em
    dash, no banned wording, no never_claim item, no invisible character or mixed-script word, every
    facts skill it names confirmed and strong for the role and free of placement limits, and no other
    technology word unless facts.toml (or `extra_known`, text the user already approved) has it. Words the user marked
    as not a skill pass here only: a tailored text is not judged by them."""
    out, matcher = _prose_problems(text, facts), SkillMatcher(facts)
    for sk in matcher.skills_in(text):
        if not sk.allowed_in(role):
            out.append(f"{sk.name} is not confirmed for {role}")
        elif sk.depth_in(role) == "working":
            out.append(f"{sk.name} is working knowledge in {role}, so it cannot be in a bullet")
        if sk.placement:
            out.append(f"{sk.name} is limited to {_where(sk)}")
    return out + _unknown_problems(text, facts, extra_known, matcher)


def top_text_problems(text: str, facts: Facts, extra_known: str = "") -> list[str]:
    """The same for the headline or summary of the main resume, where a skill has to be strong in any one job."""
    out, matcher = _prose_problems(text, facts), SkillMatcher(facts)
    for sk in matcher.skills_in(text):
        if not sk.strong_somewhere:
            out.append(f"{sk.name} is working knowledge in every job, so it cannot be in the headline or summary")
        if sk.placement:
            out.append(f"{sk.name} is limited to {_where(sk)}")
    return out + _unknown_problems(text, facts, extra_known, matcher)


def fixed_text_problems(text: str, facts: Facts) -> list[str]:
    """What no text of a resume may have, also where no plan rewrites it: a never_claim item, or an invisible or
    mixed-script character."""
    out = [f"{p!r} is on your never-claim list" for p, aliases in facts.never_claim_terms() if claim_hit(text, p, aliases)]
    return out + _character_problems(text)


def _character_problems(text: str) -> list[str]:
    chars, mixed = format_characters(text), mixed_script_words(text)
    return ([f"invisible character {', '.join(chars)}"] if chars else []) + ([f"mixed-script word {mixed[0]!r}"] if mixed else [])


def _prose_problems(text: str, facts: Facts) -> list[str]:
    out = ["an en or em dash; use a comma, a colon or a hyphen"] if any(d in text for d in DASHES) else []
    out += [f"{p!r} (banned wording or a never_claim item)" for p, aliases in [(b, []) for b in facts.banned] + facts.never_claim_terms()
            if claim_hit(text, p, aliases)]
    return out + _character_problems(text)


def _unknown_problems(text: str, facts: Facts, extra_known: str, matcher: SkillMatcher) -> list[str]:
    plain = {k for w in facts.not_skills if not names_technology(w) for k in _keys(fold(w))}
    return [f"{word!r} is not in facts.toml (add it as a skill first, only if it is true)"
            for word in unknown_terms(text, known_words(facts, extra_known) | plain, matcher)]


def _check_dashes(rep: Report, segs: list[Seg]) -> None:
    hits = [f"{s.label}" for s in segs if any(d in s.text for d in DASHES)]
    if hits:
        rep.add("FAIL", "dashes", "en or em dash in " + _list(hits) + "; use a comma, a colon or a hyphen")
    else:
        rep.add("PASS", "dashes", "no en or em dashes")


def _leaf_strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _leaf_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _leaf_strings(v)


def _check_template_text(rep: Report, lines: list[tuple[str, str]], track: dict[str, Any], facts: Facts,
                         matcher: SkillMatcher) -> None:
    """The lines a DOCX template owns (name, contact, headings, role lines, education, footer) never went through a
    plan, so they get the same text checks as everything else: characters, numbers, banned wording, never_claim
    items and dashes, plus a ban on placeholder text."""
    segs = [Seg("fixed", label, fold(text), raw=text) for label, text in lines]
    inner = Report()
    _check_characters(inner, segs)
    _check_wording(inner, segs, facts)
    _check_dashes(inner, segs)
    problems = [f"{r.name}: {r.detail}" for r in inner.fails]
    allowed = _fixed_numbers(track, facts)
    for s in _leaf_strings(fixed_parts(track)):
        allowed |= numbers_in(s)
    for items in facts.numbers_by_role.values():
        for item in items:
            allowed |= numbers_in(item)
    bad = [f"{n} in {s.label} is not in the track's fixed text or numbers.allowed"
           for s in segs for n in sorted(numbers_in(s.text, matcher) - allowed)]
    if bad:
        problems.append("numbers: " + _list(bad))
    marked = [f"{s.label}: {s.text[:60]!r}" for s in segs if docx_template.PLACEHOLDER.search(s.text)]
    if marked:
        problems.append("placeholder text: " + _list(marked))
    if problems:
        rep.add("FAIL", "template-text", "; ".join(problems))
    else:
        rep.add("PASS", "template-text", f"{len(lines)} fixed template lines: no bad number, wording, claim, "
                                         "character, dash or placeholder")


def docx_text_result(path: Any, template: Any, resume: dict[str, Any]) -> Result:
    """`docx-text`: read the filled DOCX back (body, headers, footers, hyperlinks and every other part) and compare it
    with what the template and the built resume allow. Any extra, missing or different paragraph is a FAIL."""
    problems = docx_template.verify_filled(path, template, resume)
    if problems:
        return Result("FAIL", "docx-text", _list(problems, 5))
    return Result("PASS", "docx-text", "every paragraph, hyperlink, header and footer is the template's fixed text "
                                       "or the built resume's text")


def _check_keywords(rep: Report, plan: dict[str, Any], resume: dict[str, Any], facts: Facts) -> None:
    kws = plan.get("keywords", [])
    # The children of a group count: "Azure (Functions)" covers "Azure Functions" as well as "Functions".
    allt = resume_plain_text(resume) + "\n" + resolved_texts(resume, facts)
    bullets_t = "\n".join(h for w in resume.get("work", []) for h in w.get("highlights", []))
    gaps = [k["phrase"] for k in kws if k.get("home") == "gap"]
    wanted = [k for k in kws if k.get("home", "skills") != "gap"]
    exact = norm = 0
    missing, bullet_missing = [], []
    for k in wanted:
        home = k.get("home", "skills")
        hit = keyword_hit(k["phrase"], bullets_t if home == "bullet" else allt)
        exact += hit == "exact"
        norm += hit != ""
        if not hit:
            missing.append(f"{k['phrase']} ({home})")
            if home == "bullet":
                bullet_missing.append(k["phrase"])
    gap_in = [g for g in gaps if keyword_hit(g, allt)]
    rep.keywords = {"exact": exact, "normalized": norm, "total": len(wanted), "gaps": len(gaps),
                    "missing": missing}
    detail = f"exact {exact}/{len(wanted)}, normalized {norm}/{len(wanted)}, gaps {len(gaps)}"
    if missing:
        detail += "; missing: " + _list(missing)
    rep.add("WARN" if missing else "PASS", "keywords", detail)
    if bullet_missing:
        rep.add("FAIL", "keywords-bullet",
                "keywords planned for a bullet but not in any bullet: " + _list(bullet_missing))
    elif any(k.get("home") == "bullet" for k in wanted):
        rep.add("PASS", "keywords-bullet", "every bullet keyword is in a bullet")
    if gap_in:
        rep.add("WARN", "keywords-gaps", "a gap keyword is on the resume: " + _list(gap_in))


def _check_length(rep: Report, resume: dict[str, Any], pages: float | None, paper: str, look: Look = DEFAULT) -> None:
    if pages is None:
        est = estimate_pages(resume, paper, settled(resume, paper, look))
        rep.pages = round(est, 2)
        n = math.ceil(est - 0.02)
        src = f"estimated {est:.2f} pages"
    else:
        rep.pages = pages
        n = int(math.ceil(pages))
        src = f"{n} pages in the PDF"
    if n > 2:
        rep.add("WARN", "length", f"{src}; trim bullets to fit 2 pages")
    else:
        rep.add("PASS", "length", src)
