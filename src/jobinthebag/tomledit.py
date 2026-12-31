"""Change single values in the text of a TOML file, keeping the user's comments and layout.

The standard library reads TOML but does not write it. This edits only the lines of the values asked for,
then reads the result back and refuses it unless it is the old data plus exactly those changes, with every
comment still there."""
from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from jobinthebag.errors import JobInTheBagError

Key = tuple[str, str]            # (section, key)
Path = tuple[str | int, ...]     # a table: ("search",) or ("skills", "C#"); the n-th [[name]] is ("name", n)


def quote(value: str) -> str:
    """A TOML basic string (JSON's escaping is valid TOML, except that TOML also escapes DEL)."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def quote_list(values: list[str]) -> str:
    return "[" + ", ".join(quote(v) for v in values) + "]"


_BARE = re.compile(r"[A-Za-z0-9_-]+")


def _key(name: str) -> str:
    return name if _BARE.fullmatch(name) else quote(name)


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return quote(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_key(k)} = {toml_value(v)}" for k, v in value.items()) + " }" if value else "{}"
    raise JobInTheBagError(f"cannot write {value!r} to a TOML file")


class _Item(NamedTuple):
    """A table header (key is None) or a `key = value`, on lines [start, end)."""
    section: Path
    key: str | None
    start: int
    end: int


def _header_path(line: str) -> tuple[tuple[str, ...], bool]:
    """The names in a header, and whether it is a [[header]]."""
    node: Any = tomllib.loads(line)
    path = []
    while isinstance(node, dict) and node:
        name, node = next(iter(node.items()))
        path.append(name)
    return tuple(path), isinstance(node, list)


def _items(lines: list[str]) -> Iterator[_Item]:
    section: Path = ()
    count: dict[Path, int] = {}
    i = 0
    while i < len(lines):
        text = lines[i].strip()
        if not text or text.startswith("#"):
            i += 1
        elif text.startswith("["):
            section, many = _header_path(text)
            if many:
                count[section] = count.get(section, -1) + 1
                section = (*section, count[section])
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


def _string_end(text: str, i: int) -> int:
    """Where the string that opens at `i` ends."""
    closing = text[i] * 3 if text.startswith(text[i] * 3, i) else text[i]
    i += len(closing)
    while i < len(text):
        if text[i] == "\\" and closing[0] == '"':
            i += 2
        elif text.startswith(closing, i):
            i += len(closing)
            if len(closing) == 3:   # up to two more quotes here still belong to the string
                i += next(n for n in (2, 1, 0) if text.startswith(closing[0] * n, i))
            return i
        else:
            i += 1
    return i


def _comments(text: str) -> list[str]:
    """The comments in TOML text, in order. A # inside a string is not a comment."""
    out, i = [], 0
    while i < len(text):
        if text[i] in "\"'":
            i = _string_end(text, i)
        elif text[i] == "#":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            out.append(text[i:end].strip())
            i = end
        else:
            i += 1
    return out


def _set_one(lines: list[str], section: Path, key: str, value: Any, cr: str) -> None:
    last = None   # the last line of the section, where a missing key goes
    for item in _items(lines):
        if item.section != section:
            continue
        last = item.end
        if item.key != key:
            continue
        old = lines[item.start:item.end]
        indent = old[0][:len(old[0]) - len(old[0].lstrip())]
        ending = "\r" if old[-1].endswith("\r") else ""
        comments = _comments("\n".join(old))
        new = f"{indent}{_key(key)} = {toml_value(value)}"
        if len(old) == 1:
            lines[item.start] = new + "".join(f"   {c}" for c in comments) + ending
        else:
            lines[item.start:item.end] = [f"{indent}{c}{cr}" for c in comments] + [new + ending]
        return
    line = f"{_key(key)} = {toml_value(value)}{cr}"
    if last is not None:
        if last == len(lines):   # the file has no final line break
            lines[-1] += cr
            line = line.removesuffix("\r")
        lines.insert(last, line)
        return
    if len(section) != 1:
        raise _missing(section)
    _append(lines, [f"[{section[0]}]", f"{_key(key)} = {toml_value(value)}"], cr)


def _missing(section: Path) -> JobInTheBagError:
    where = f"{section[0]} number {section[1] + 1}" if len(section) > 1 and isinstance(section[1], int) \
        else ".".join(map(str, section))
    return JobInTheBagError(f"{where} is missing, or written in a form that cannot be edited here; edit it by hand")


def _append(lines: list[str], block: list[str], cr: str) -> None:
    if lines[-1]:
        lines[-1] += cr
        lines.append("")
    lines[-1:] = [cr, *(x + cr for x in block), ""]


def _checked(text: str, what: str, edit: Callable[[list[str], str, dict[str, Any]], list[str]],
             new: tuple[str, ...] = ()) -> str:
    """Run `edit(lines, line ending, data)`, which changes the lines, makes the same change to the data, and
    returns the comments it means to drop; `new` are the ones it adds. Refuses a result that is anything else."""
    lines = text.split("\n")
    cr = "\r" if "\r\n" in text else ""
    try:
        want = tomllib.loads(text)
        gone = edit(lines, cr, want)
        out = "\n".join(lines)
        ok = tomllib.loads(out) == want and sorted([*_comments(out), *gone]) == sorted([*_comments(text), *new])
    except tomllib.TOMLDecodeError:
        ok = False
    if not ok:
        raise JobInTheBagError(f"cannot change {what} safely because of how the file is laid out; edit it by hand")
    return out


def set_values(text: str, changes: dict[Key, Any]) -> str:
    """`text` with each (section, key) set to its new value. Raises JobInTheBagError, changing nothing, when
    the file is laid out in a way this cannot edit safely."""
    def edit(lines: list[str], cr: str, data: dict[str, Any]) -> list[str]:
        for (section, key), value in changes.items():
            _set_one(lines, (section,), key, value, cr)
            if not isinstance(data.setdefault(section, {}), dict):
                raise JobInTheBagError(f"{section} is not a table; edit it by hand")
            data[section][key] = value
        return []

    return _checked(text, ", ".join(f"{s}.{k}" for s, k in changes), edit)


def _at(data: Any, path: Path) -> Any:
    for name in path:
        try:
            data = data[name]
        except (KeyError, IndexError, TypeError):
            raise _missing(path) from None
    return data


def set_table(text: str, path: Path, values: dict[str, Any]) -> str:
    """`text` with these keys of one table set. A key set to None is removed, with the comment on its line."""
    def edit(lines: list[str], cr: str, data: dict[str, Any]) -> list[str]:
        table, gone = _at(data, path), []
        for key, value in values.items():
            sub = (*path, key)
            if any(x.section == sub for x in _items(lines)):   # a dict with a [header] of its own
                if value:
                    for k, v in value.items():
                        if table[key].get(k) != v:
                            _set_one(lines, sub, k, v, cr)
                    for k in set(table[key]) - set(value):
                        gone += _cut_key(lines, sub, k)
                    table[key] = value
                else:
                    gone += _cut_table(lines, sub)
                    del table[key]
            elif value is not None:
                _set_one(lines, path, key, value, cr)
                table[key] = value
            elif key in table:
                gone += _cut_key(lines, path, key)
                del table[key]
        return gone

    return _checked(text, f"this {path[0]} entry", edit)


def add_table(text: str, path: tuple[str, ...], values: dict[str, Any], comment: str, many: bool = False) -> str:
    """`text` with a new [table], or [[table]] when `many`, at the end, under a one-line comment when there is one."""
    def edit(lines: list[str], cr: str, data: dict[str, Any]) -> list[str]:
        name = ".".join(_key(p) for p in path)
        header = f"[[{name}]]" if many else f"[{name}]"
        _append(lines, [*([comment] if comment else []), header, *(f"{_key(k)} = {toml_value(v)}" for k, v in values.items())], cr)
        node = data
        for part in path[:-1]:
            node = node.setdefault(part, {})
        if many:
            node.setdefault(path[-1], []).append(dict(values))
        else:
            node[path[-1]] = dict(values)
        return []

    return _checked(text, f"this {path[0]} entry", edit, new=(comment,) if comment else ())


def remove_table(text: str, path: Path, own: tuple[str, ...] = ()) -> str:
    """`text` without one table, its sub-tables and the comments inside it. A comment above it stays, since it
    is often a heading for what follows, unless it starts with one of `own`: a line a tool wrote."""
    def edit(lines: list[str], cr: str, data: dict[str, Any]) -> list[str]:
        gone = _cut_table(lines, path, own)
        parent = _at(data, path[:-1])
        del parent[path[-1]]
        if not parent and path[0] not in tomllib.loads("\n".join(lines)):   # it was the only one, with no header above it
            del data[path[0]]
        return gone

    return _checked(text, f"this {path[0]} entry", edit)


def _cut_table(lines: list[str], path: Path, own: tuple[str, ...] = ()) -> list[str]:
    spans = [(x.start, x.end) for x in _items(lines) if x.section[:len(path)] == path]
    if not spans:
        raise _missing(path)
    start, end = spans[0][0], spans[-1][1]
    if own and start and lines[start - 1].strip().startswith(own):
        start -= 1
    gone = _comments("\n".join(lines[start:end]))
    while end < len(lines) - 1 and not lines[end].strip():   # the blank lines that followed it
        end += 1
    if end == len(lines) - 1 and not lines[end].strip():     # it was the last thing in the file
        while start and not lines[start - 1].strip():
            start -= 1
    _cut(lines, start, end)
    return gone


def _cut_key(lines: list[str], section: Path, key: str) -> list[str]:
    item = next((x for x in _items(lines) if x.section == section and x.key == key), None)
    if item is None:
        raise _missing((*section, key))
    gone = _comments("\n".join(lines[item.start:item.end]))
    _cut(lines, item.start, item.end)
    return gone


def _cut(lines: list[str], start: int, end: int) -> None:
    if end == len(lines) and start:
        lines[start - 1] = lines[start - 1].removesuffix("\r")   # the file still ends without a line break
    del lines[start:end]


# ---------------------------------------------------------------- one entry of a list

def _entries(text: str) -> tuple[int, list[tuple[int, int]], int]:
    """In a `key = [...]`: where the list opens, the [start, end) of each entry, and where it closes."""
    begin = i = text.index("[", text.index("=")) + 1
    spans: list[tuple[int, int]] = []
    start, last, depth = None, i, 0
    while i < len(text):
        c, j = text[i], i + 1
        if c == "#":
            j = text.find("\n", i)
            i = len(text) if j < 0 else j
            continue
        if c in "\"'":
            j = _string_end(text, i)
        elif c in "[{":
            depth += 1
        elif c in "]}" and depth:
            depth -= 1
        elif c in ",]" and not depth:
            if start is not None:
                spans.append((start, last))
                start = None
            if c == "]":
                return begin, spans, i
            i = j
            continue
        if not c.isspace():
            start = i if start is None else start
            last = j
        i = j
    raise JobInTheBagError("cannot read this list; edit it by hand")


def _add_entry(text: str, value: str, cr: str) -> str:
    begin, spans, close = _entries(text)
    if not spans:
        return text[:begin] + value + text[begin:]
    end = spans[-1][1]
    tail = text[end:close]
    comma = tail.lstrip().startswith(",")
    line = text.rfind("\n", 0, close) + 1
    if "\n" in tail and not text[line:close].strip():   # the closing bracket has a line of its own
        first = text.rfind("\n", 0, spans[-1][0]) + 1
        indent = text[first:spans[-1][0]]
        indent = indent if not indent.strip() else "  "
        return text[:end] + ("" if comma else ",") + text[end:line] + f"{indent}{value},{cr}\n" + text[line:]
    if "#" in tail:
        raise JobInTheBagError("cannot add to this list; edit it by hand")
    return text[:end] + f", {value}" + text[end:]


def _remove_entry(text: str, index: int) -> tuple[str, list[str]]:
    """The list without one entry, and the comments that went with it: its own, when it is alone on its lines."""
    _, spans, close = _entries(text)
    start, end = spans[index]
    after = end + len(text[end:close]) - len(text[end:close].lstrip())
    stop = after + 1 if text[after:after + 1] == "," else end
    line, eol = text.rfind("\n", 0, start) + 1, text.find("\n", stop)
    rest = text[stop:eol].strip() if eol >= 0 else "]"
    if line and not text[line:start].strip() and (not rest or rest.startswith("#")):
        return text[:line] + text[eol + 1:], _comments(text[start:eol])
    before = spans[index - 1][1] if index else start
    if index and "\n" not in text[before:start]:   # with the comma before it; the one after it stays
        start, stop = before, end
    else:
        while text[stop:stop + 1] in (" ", "\t"):
            stop += 1
    return text[:start] + text[stop:], _comments(text[start:stop])


def set_entry(text: str, section: tuple[str, ...], key: str, index: int | None, value: Any) -> str:
    """`text` with one entry of a list added (`index` None), replaced, or removed (`value` None). The other
    entries keep their lines and comments; a removed entry takes the comment on its own line."""
    def edit(lines: list[str], cr: str, data: dict[str, Any]) -> list[str]:
        node = data
        for part in section:
            node = node.setdefault(part, {})
        if key not in node:
            _set_one(lines, section, key, [value], cr)
            node[key] = [value]
            return []
        item = next((x for x in _items(lines) if x.section == section and x.key == key), None)
        if item is None or not isinstance(node[key], list):
            raise _missing((*section, key))
        old, gone = "\n".join(lines[item.start:item.end]), []
        if index is None:
            new = _add_entry(old, toml_value(value), cr)
            node[key].append(value)
        elif value is None:
            new, gone = _remove_entry(old, index)
            del node[key][index]
        else:
            start, end = _entries(old)[1][index]
            new, gone = old[:start] + toml_value(value) + old[end:], _comments(old[start:end])
            node[key][index] = value
        lines[item.start:item.end] = new.split("\n")
        return gone

    return _checked(text, f"{'.'.join(section)}.{key}", edit)
