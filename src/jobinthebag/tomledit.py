"""Change single values in the text of a TOML file, keeping the user's comments and layout.

The standard library reads TOML but does not write it. This edits only the lines of the values asked for,
then reads the result back and refuses it unless it is the old data plus exactly those changes, with every
comment still there."""
from __future__ import annotations

import copy
import json
import tomllib
from collections.abc import Iterator
from typing import Any, NamedTuple

from jobinthebag.errors import JobInTheBagError

Key = tuple[str, str]   # (section, key)


def quote(value: str) -> str:
    """A TOML basic string (JSON's escaping is valid TOML, except that TOML also escapes DEL)."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def quote_list(values: list[str]) -> str:
    return "[" + ", ".join(quote(v) for v in values) + "]"


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return quote(value)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return quote_list(value)
    raise JobInTheBagError(f"cannot write {value!r} to a TOML file")


class _Item(NamedTuple):
    """A table header (key is None) or a `key = value`, on lines [start, end)."""
    section: tuple[str, ...] | None   # None inside an array of tables
    key: str | None
    start: int
    end: int


def _header_path(line: str) -> tuple[str, ...] | None:
    node: Any = tomllib.loads(line)
    path = []
    while isinstance(node, dict) and node:
        name, node = next(iter(node.items()))
        path.append(name)
    return None if isinstance(node, list) else tuple(path)


def _items(lines: list[str]) -> Iterator[_Item]:
    section: tuple[str, ...] | None = ()
    i = 0
    while i < len(lines):
        text = lines[i].strip()
        if not text or text.startswith("#"):
            i += 1
        elif text.startswith("["):
            section = _header_path(text)
            yield _Item(section, None, i, i + 1)
            i += 1
        else:   # a value runs over the fewest lines that parse, so text inside a string is never read as a key
            for end in range(i + 1, len(lines) + 1):
                try:
                    data = tomllib.loads("\n".join(x.removesuffix("\r") for x in lines[i:end]))
                except tomllib.TOMLDecodeError:
                    continue
                yield _Item(section, next(iter(data)), i, end)
                i = end
                break
            else:
                raise JobInTheBagError(f"cannot read line {i + 1}; edit it by hand")


def _comments(text: str) -> list[str]:
    """The comments in TOML text, in order. A # inside a string is not a comment."""
    out, i, closing = [], 0, ""
    while i < len(text):
        if closing:
            if text[i] == "\\" and closing[0] == '"':
                i += 2
            elif text.startswith(closing, i):
                i += len(closing)
                if len(closing) == 3:   # up to two more quotes here still belong to the string
                    i += next(n for n in (2, 1, 0) if text.startswith(closing[0] * n, i))
                closing = ""
            else:
                i += 1
        elif text[i] in "\"'":
            closing = text[i] * 3 if text.startswith(text[i] * 3, i) else text[i]
            i += len(closing)
        elif text[i] == "#":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            out.append(text[i:end].strip())
            i = end
        else:
            i += 1
    return out


def _set_one(lines: list[str], section: str, key: str, value: Any, cr: str) -> None:
    last = None   # the last line of the section, where a missing key goes
    for item in _items(lines):
        if item.section != (section,):
            continue
        last = item.end
        if item.key != key:
            continue
        old = lines[item.start:item.end]
        indent = old[0][:len(old[0]) - len(old[0].lstrip())]
        ending = "\r" if old[-1].endswith("\r") else ""
        comments = _comments("\n".join(old))
        new = f"{indent}{key} = {toml_value(value)}"
        if len(old) == 1:
            lines[item.start] = new + "".join(f"   {c}" for c in comments) + ending
        else:
            lines[item.start:item.end] = [f"{indent}{c}{cr}" for c in comments] + [new + ending]
        return
    line = f"{key} = {toml_value(value)}{cr}"
    if last is not None:
        if last == len(lines):   # the file has no final line break
            lines[-1] += cr
            line = line.removesuffix("\r")
        lines.insert(last, line)
        return
    if lines[-1]:
        lines[-1] += cr
        lines.append("")
    lines[-1:] = [cr, f"[{section}]{cr}", line, ""]


def set_values(text: str, changes: dict[Key, Any]) -> str:
    """`text` with each (section, key) set to its new value. Raises JobInTheBagError, changing nothing, when
    the file is laid out in a way this cannot edit safely."""
    lines = text.split("\n")
    cr = "\r" if "\r\n" in text else ""
    names = ", ".join(f"{s}.{k}" for s, k in changes)
    try:
        want = copy.deepcopy(tomllib.loads(text))
        for (section, key), value in changes.items():
            _set_one(lines, section, key, value, cr)
            if not isinstance(want.setdefault(section, {}), dict):
                raise JobInTheBagError(f"{section} is not a table; edit it by hand")
            want[section][key] = value
        out = "\n".join(lines)
        ok = tomllib.loads(out) == want and sorted(_comments(out)) == sorted(_comments(text))
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise JobInTheBagError(f"cannot change {names} safely because of how the file is laid out; edit it by hand")
    return out
