"""Changing single values in a TOML file's text: comments, layout and every other value stay."""
import tomllib
import unittest
from unittest import mock

from jobinthebag import tomledit
from jobinthebag.errors import JobInTheBagError

TEXT = """\
# My profile.
[search]
locations = [
  "London",   # home
  "Leeds",
]
salary_floor = 0      # yearly
currency = "GBP"      # not "USD"
stack_words = ["c#", ".net"]   # what I use

# How much per run
[limits]
tailor_per_run = 3    # automatic
"""
LOC, FLOOR, WORDS = ("search", "locations"), ("search", "salary_floor"), ("search", "stack_words")


class SetValuesTest(unittest.TestCase):
    def one(self, key, value, text=TEXT):
        out = tomledit.set_values(text, {key: value})
        want = tomllib.loads(text)
        want.setdefault(key[0], {})[key[1]] = value
        self.assertEqual(tomllib.loads(out), want)
        return out

    def test_one_line_value_keeps_its_comment(self):
        out = self.one(FLOOR, 70000)
        line = next(x for x in out.splitlines() if x.startswith("salary_floor"))
        self.assertTrue(line.startswith("salary_floor = 70000"))
        self.assertTrue(line.endswith("# yearly"))
        self.assertEqual([x for x in out.splitlines() if x != line],
                         [x for x in TEXT.splitlines() if not x.startswith("salary_floor")])

    def test_comment_with_quotes_and_value_with_a_hash(self):
        self.assertIn('# not "USD"', self.one(("search", "currency"), "EUR"))
        self.assertIn("# what I use", self.one(WORDS, ["f#"]))

    def test_multi_line_list_keeps_inner_comments(self):
        out = self.one(LOC, ["York"]).splitlines()
        i = next(i for i, x in enumerate(out) if x.startswith("locations"))
        self.assertEqual(out[i], 'locations = ["York"]')
        self.assertEqual(out[i - 1], "# home")

    def test_special_characters_round_trip(self):
        for v in (["c#", 'a"b', "x\\y", "a]b"], ["caf\u00e9", "\u6771\u4eac", "\x7f", "tab\there"]):
            again = self.one(WORDS, v)
            self.one(WORDS, ["plain"], again)

    def test_triple_quoted_text_is_a_value(self):
        text = '[search]\ntitle_guidance = """\nKeep # this\n"""  # note\nsalary_floor = 0\n'
        self.assertIn("# note", self.one(("search", "title_guidance"), "short", text))
        self.one(FLOOR, 5, text)

    def test_key_like_text_inside_a_string_is_not_a_key(self):
        text = '[search]\ntitle_guidance = """\nsalary_floor = 1\n[limits]\n"""\nsalary_floor = 0\n'
        out = self.one(FLOOR, 9, text)
        self.assertIn("salary_floor = 1\n[limits]", out)

    def test_comment_after_a_string_that_ends_in_a_quote(self):
        for q in ('"', "'"):
            for extra in (1, 2):
                text = f"[search]\nlocations = [{q * 3}a{q * (3 + extra)}]   # keep me\n"
                with self.subTest(text):
                    self.assertIn("# keep me", self.one(LOC, ["York"], text))

    def test_a_lost_comment_is_refused(self):
        def wrong(lines, section, key, value, cr):
            lines[:] = TEXT.replace("floor = 0      # yearly", "floor = 1").split("\n")

        with mock.patch.object(tomledit, "_set_one", wrong), self.assertRaisesRegex(JobInTheBagError, "edit it by hand"):
            tomledit.set_values(TEXT, {FLOOR: 1})

    def test_a_result_that_changes_anything_else_is_refused(self):
        def wrong(lines, section, key, value, cr):
            lines[:] = TEXT.replace('"Leeds"', '"Hull"').replace("floor = 0", "floor = 1").split("\n")

        with mock.patch.object(tomledit, "_set_one", wrong), self.assertRaisesRegex(JobInTheBagError, "edit it by hand"):
            tomledit.set_values(TEXT, {FLOOR: 1})

    def test_missing_key_goes_at_the_end_of_its_section(self):
        out = self.one(("search", "remote_ok"), False).splitlines()
        i = out.index("remote_ok = false")
        self.assertTrue(out[i - 1].startswith("stack_words"))

    def test_missing_section_is_appended(self):
        self.one(("thresholds", "tailor"), 80)
        self.one(("thresholds", "tailor"), 80, TEXT.rstrip("\n"))
        self.one(("thresholds", "tailor"), 80, "")

    def test_crlf_kept(self):
        out = tomledit.set_values(TEXT.replace("\n", "\r\n"),
                                  {LOC: ["York"], ("search", "remote_ok"): True, ("run", "stale_hours"): 5})
        self.assertNotIn("\n", out.replace("\r\n", ""))

    def test_several_changes_at_once(self):
        out = tomledit.set_values(TEXT, {LOC: [], FLOOR: 1.5, ("limits", "tailor_per_run"): 1})
        d = tomllib.loads(out)
        self.assertEqual((d["search"]["locations"], d["search"]["salary_floor"], d["limits"]["tailor_per_run"]),
                         ([], 1.5, 1))

    def test_unusual_layout_is_refused(self):
        for text in ('search = { locations = ["London"] }\n', 'search.locations = ["London"]\n'):
            with self.subTest(text), self.assertRaisesRegex(JobInTheBagError, "edit it by hand"):
                tomledit.set_values(text, {LOC: ["York"]})

    def test_quoted_key_and_spaced_header(self):
        self.one(LOC, ["York"], '[ search ]  # mine\n"locations" = ["London"]\n')


BANK = '''\
# The bank.

# ---- Examplecorp
[[bullet]]
id = "ex-1"
role = "Examplecorp"   # inner
text = "One # not a comment"
tags = [
  "a",   # why a
]

[[bullet]]
id = "ex-2"
text = """
Two
[[bullet]]
"""

# ---- Testco
# added by a tool
[[bullet]]
id = "te-1"
text = "Three"
'''


class ItemTest(unittest.TestCase):
    def bank(self, text):
        return tomllib.loads(text)["bullet"]

    def test_change_one_entry(self):
        out = tomledit.set_item(BANK, "bullet", 1, {"text": "New", "tags": ["x"]})
        want = self.bank(BANK)
        want[1].update(text="New", tags=["x"])
        self.assertEqual(self.bank(out), want)
        for c in ("# ---- Testco", "# inner", "# why a"):
            self.assertIn(c, out)

    def test_change_keeps_comments_inside_the_entry(self):
        out = tomledit.set_item(BANK, "bullet", 0, {"role": "Testco", "tags": []})
        self.assertIn('role = "Testco"   # inner', out)
        self.assertIn("# why a\ntags = []", out)

    def test_add_goes_at_the_end_with_its_comment(self):
        for text in (BANK, BANK.rstrip("\n")):
            out = tomledit.add_item(text, "bullet", {"id": "n", "tags": ["q\"#"]}, "# mine")
            self.assertEqual(self.bank(out), [*self.bank(BANK), {"id": "n", "tags": ["q\"#"]}])
            self.assertTrue(out.endswith('\n\n# mine\n[[bullet]]\nid = "n"\ntags = ["q\\"#"]\n'))

    def test_remove_keeps_headings_and_drops_the_tools_own_line(self):
        for i in range(3):
            out = tomledit.remove_item(BANK, "bullet", i, ("# added by a tool",))
            want = self.bank(BANK)
            del want[i]
            self.assertEqual(self.bank(out), want)
            self.assertIn("# ---- Examplecorp", out)
            self.assertIn("# ---- Testco", out)
            self.assertEqual("# added by a tool" in out, i != 2)
            self.assertNotIn("\n\n\n", out)

    def test_items_keep_crlf(self):
        text = BANK.replace("\n", "\r\n")
        for out in (tomledit.set_item(text, "bullet", 0, {"id": "z", "more": "y"}), tomledit.remove_item(text, "bullet", 1),
                    tomledit.add_item(text, "bullet", {"id": "n"}, "# mine"),
                    tomledit.add_item(text.removesuffix("\r\n"), "bullet", {"id": "n"}, "# mine")):
            self.assertNotIn("\n", out.replace("\r\n", ""))
            self.bank(out)

    def test_remove_the_last_entry_without_a_final_line_break(self):
        for text in (BANK.rstrip("\n"), BANK.rstrip("\n").replace("\n", "\r\n")):
            self.assertEqual(self.bank(tomledit.remove_item(text, "bullet", 2)), self.bank(BANK)[:2])

    def test_entries_laid_out_another_way_are_refused(self):
        for text in ('bullet = [{ id = "a" }, { id = "b" }]\n',
                     '[[bullet]]\nid = "a"\n[[bullet]]\nid = "b"\n[bullet.more]\nx = 1\n'):
            for act in (lambda t=text: tomledit.remove_item(t, "bullet", 1),
                        lambda t=text: tomledit.set_item(t, "bullet", 5, {"id": "z"})):
                with self.subTest(text), self.assertRaisesRegex(JobInTheBagError, "edit it by hand"):
                    act()


if __name__ == "__main__":
    unittest.main()
