"""The engine supports Python 3.11: no f-string may reuse its own quote inside a replacement field (PEP 701)."""
import io
import sys
import tokenize
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "jobinthebag"


def _quote(token_text: str) -> str:
    body = token_text.lstrip("rRbBfFuU")
    return body[:3] if body[:3] in ('"""', "'''") else body[:1]


def nested_same_quote(source: str) -> list[int]:
    lines, stack = [], []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.FSTRING_START:
            if stack and _quote(tok.string) == stack[-1]:
                lines.append(tok.start[0])
            stack.append(_quote(tok.string))
        elif tok.type == tokenize.FSTRING_END:
            stack.pop()
        elif tok.type == tokenize.STRING and stack and _quote(tok.string) == stack[-1]:
            lines.append(tok.start[0])
    return lines


@unittest.skipIf(sys.version_info < (3, 12), "the tokenizer marks f-strings from Python 3.12")
class Py311Syntax(unittest.TestCase):
    def test_detector_finds_the_pattern(self):
        self.assertEqual(nested_same_quote('x = f"a {d["k"]} b"\n'), [1])
        self.assertEqual(nested_same_quote("x = f\"a {d['k']} b\"\n"), [])

    def test_no_nested_same_quote_f_strings(self):
        bad = {str(p.relative_to(SRC)): nested_same_quote(p.read_text(encoding="utf-8"))
               for p in SRC.rglob("*.py")}
        self.assertEqual({k: v for k, v in bad.items() if v}, {})


if __name__ == "__main__":
    unittest.main()
