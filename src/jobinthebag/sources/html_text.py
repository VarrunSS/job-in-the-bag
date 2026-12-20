"""Shared HTML-to-text helper (standard library only).

Block elements become line breaks, list items become "- " lines, and scripts, styles
and other non-content elements are dropped. Entities are unescaped.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "head", "title", "noscript", "template", "svg"}
_PARA = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "pre", "ul", "ol"}
_LINE = {"div", "br", "tr", "section", "article", "header", "footer", "main", "nav", "aside",
         "dl", "dt", "dd", "hr", "form", "fieldset", "figure"}
_CELL = {"td", "th"}


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in _PARA:
            self.parts.append("\n\n")
        elif tag in _LINE:
            self.parts.append("\n")
        elif tag in _CELL:
            self.parts.append(" ")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag in _SKIP:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in _PARA:
            self.parts.append("\n\n")
        elif tag in _LINE or tag == "li":
            self.parts.append("\n")
        elif tag in _CELL:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(source: str | None) -> str:
    """Convert an HTML fragment or document to readable plain text."""
    if not source:
        return ""
    # Some APIs (Greenhouse) return the markup itself entity-escaped.
    if "<" not in source and "&lt;" in source:
        source = html.unescape(source)
    parser = _Extractor()
    try:
        parser.feed(source)
        parser.close()
    except Exception:  # malformed markup: keep what was extracted
        pass
    text = "".join(parser.parts).replace("\xa0", " ")
    # Collapse whitespace inside lines but keep the line structure the tags made.
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n- ?\n+", "\n- ", "\n" + text)  # bullet whose text sits in a nested block
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Keep consecutive bullets together (a list item ends with a line break, the next starts one).
    text = re.sub(r"(?<=\n- )([^\n]*)\n\n(?=- )", r"\1\n", text)
    return text.strip()
