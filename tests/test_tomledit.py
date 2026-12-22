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
        out = tomledit.set_table(BANK, ("bullet", 1), {"text": "New", "tags": ["x"]})
        want = self.bank(BANK)
        want[1].update(text="New", tags=["x"])
        self.assertEqual(self.bank(out), want)
        for c in ("# ---- Testco", "# inner", "# why a"):
            self.assertIn(c, out)

    def test_change_keeps_comments_inside_the_entry(self):
        out = tomledit.set_table(BANK, ("bullet", 0), {"role": "Testco", "tags": []})
        self.assertIn('role = "Testco"   # inner', out)
        self.assertIn("# why a\ntags = []", out)

    def test_add_goes_at_the_end_with_its_comment(self):
        for text in (BANK, BANK.rstrip("\n")):
            out = tomledit.add_table(text, ("bullet",), {"id": "n", "tags": ["q\"#"]}, "# mine", many=True)
            self.assertEqual(self.bank(out), [*self.bank(BANK), {"id": "n", "tags": ["q\"#"]}])
            self.assertTrue(out.endswith('\n\n# mine\n[[bullet]]\nid = "n"\ntags = ["q\\"#"]\n'))

    def test_remove_keeps_headings_and_drops_the_tools_own_line(self):
        for i in range(3):
            out = tomledit.remove_table(BANK, ("bullet", i), ("# added by a tool",))
            want = self.bank(BANK)
            del want[i]
            self.assertEqual(self.bank(out), want)
            self.assertIn("# ---- Examplecorp", out)
            self.assertIn("# ---- Testco", out)
            self.assertEqual("# added by a tool" in out, i != 2)
            self.assertNotIn("\n\n\n", out)

    def test_items_keep_crlf(self):
        text = BANK.replace("\n", "\r\n")
        for out in (tomledit.set_table(text, ("bullet", 0), {"id": "z", "more": "y"}), tomledit.remove_table(text, ("bullet", 1)),
                    tomledit.add_table(text, ("bullet",), {"id": "n"}, "# mine", many=True),
                    tomledit.add_table(text.removesuffix("\r\n"), ("bullet",), {"id": "n"}, "# mine", many=True)):
            self.assertNotIn("\n", out.replace("\r\n", ""))
            self.bank(out)

    def test_remove_the_last_entry_without_a_final_line_break(self):
        for text in (BANK.rstrip("\n"), BANK.rstrip("\n").replace("\n", "\r\n")):
            self.assertEqual(self.bank(tomledit.remove_table(text, ("bullet", 2))), self.bank(BANK)[:2])

    def test_entries_laid_out_another_way_are_refused(self):
        for text in ('bullet = [{ id = "a" }, { id = "b" }]\n',
                     '[[bullet]]\nid = "a"\n[[bullet]]\nid = "b"\n[bullet.more]\nx = 1\n'):
            for act in (lambda t=text: tomledit.remove_table(t, ("bullet", 1)),
                        lambda t=text: tomledit.set_table(t, ("bullet", 5), {"id": "z"})):
                with self.subTest(text), self.assertRaisesRegex(JobInTheBagError, "edit it by hand"):
                    act()


FACTS = '''\
# What is true.
[skills."C#"]   # main
depth = "strong"
years = 9   # since 2015
roles = ["Testco"]

# ---- Tools
[skills.Redis]
depth = "strong"

[skills.Redis.depth_by_role]
Testco = "working"

[numbers.allowed]
"*" = ["9 years"]
Testco = ["40%",
  "3x"]

[never_claim]
items = [
  # tools
  { name = "Kubernetes", aliases = ["K8s", "kube"] },   # never ran it
  "Kafka, or streams",  # only read about it
  "PhD"   # no
]
'''
NEVER = ("never_claim",)


class TableTest(unittest.TestCase):
    def test_set_and_remove_keys_of_a_named_table(self):
        out = tomledit.set_table(FACTS, ("skills", "C#"), {"roles": ["Testco", "Examplecorp"], "years": None,
                                                         "depth_by_role": {"Testco": "working", "A b": "strong"}})
        want = tomllib.loads(FACTS)
        del want["skills"]["C#"]["years"]
        want["skills"]["C#"].update(roles=["Testco", "Examplecorp"], depth_by_role={"Testco": "working", "A b": "strong"})
        self.assertEqual(tomllib.loads(out), want)
        self.assertIn('depth_by_role = { Testco = "working", "A b" = "strong" }', out)
        self.assertIn("# main", out)
        self.assertNotIn("# since 2015", out)

    def test_removing_a_missing_key_changes_nothing(self):
        self.assertEqual(tomledit.set_table(FACTS, ("skills", "Redis"), {"years": None}), FACTS)

    def test_add_and_remove_a_named_table(self):
        for name in ("Go", "ASP.NET Core", 'a"b'):
            for text in (FACTS, FACTS.replace("\n", "\r\n")):
                out = tomledit.add_table(text, ("skills", name), {"depth": "strong", "roles": []}, "# mine")
                self.assertEqual(tomllib.loads(out)["skills"][name], {"depth": "strong", "roles": []})
                self.assertEqual(tomledit.remove_table(out, ("skills", name), ("# mine",)), text)

    def test_remove_takes_the_sub_tables_and_keeps_the_heading(self):
        out = tomledit.remove_table(FACTS, ("skills", "Redis"))
        want = tomllib.loads(FACTS)
        del want["skills"]["Redis"]
        self.assertEqual(tomllib.loads(out), want)
        self.assertIn("# ---- Tools", out)

    def test_a_sub_table_is_changed_where_it_is(self):
        text = FACTS.replace('Testco = "working"', 'Testco = "working"  # one project\n"B c" = "strong"')
        for value in ({"Testco": "strong", "New co": "working"}, {"B c": "working"}, None):
            with self.subTest(value=value):
                out = tomledit.set_table(text, ("skills", "Redis"), {"depth_by_role": value, "years": 2})
                got = tomllib.loads(out)["skills"]["Redis"]
                self.assertEqual(got, {"depth": "strong", "years": 2, **({"depth_by_role": value} if value else {})})
                self.assertIn("# ---- Tools", out)
                self.assertEqual("# one project" in out, bool(value) and "Testco" in value)

    def test_the_only_table_of_its_kind(self):
        out = tomledit.add_table("", ("skills", "Go"), {"depth": "strong"}, "# mine")
        self.assertNotIn("Go", tomledit.remove_table(out, ("skills", "Go"), ("# mine",)))

    def test_a_table_that_is_not_there(self):
        for act in (lambda: tomledit.remove_table(FACTS, ("skills", "Go")),
                    lambda: tomledit.set_table(FACTS, ("skills", "Go"), {"depth": "strong"})):
            with self.assertRaisesRegex(JobInTheBagError, "by hand"):
                act()


class ListTest(unittest.TestCase):
    def change(self, text, section, key, index, value):
        out = tomledit.set_entry(text, section, key, index, value)
        want = tomllib.loads(text)
        node = want
        for name in section:
            node = node[name]
        items = node[key]
        if index is None:
            items.append(value)
        elif value is None:
            del items[index]
        else:
            items[index] = value
        self.assertEqual(tomllib.loads(out), want)
        return out

    def test_other_entries_keep_their_lines(self):
        for text in (FACTS, FACTS.replace("\n", "\r\n")):
            nl = "\r\n" if "\r" in text else "\n"
            for index, value in ((None, "New"), (0, None), (1, None), (2, None), (0, {"name": "Kubernetes", "aliases": []}),
                                 (1, "Kafka")):
                with self.subTest(index=index, value=value, nl=nl):
                    out = self.change(text, NEVER, "items", index, value)
                    self.assertNotIn("\n", out.replace("\r\n", "") if nl == "\r\n" else "")
                    before = [x for i, x in enumerate(text.split(nl)) if "items" in x or "#" in x]
                    lost = [x for x in before if x not in out.split(nl)]
                    self.assertLessEqual(len(lost), 1, lost)

    def test_a_new_entry_goes_on_its_own_line(self):
        self.assertIn('  "PhD",   # no\n  "New",\n]', self.change(FACTS, NEVER, "items", None, "New"))

    def test_a_removed_entry_takes_its_own_comment(self):
        out = self.change(FACTS, NEVER, "items", 1, None)
        self.assertNotIn("only read", out)
        self.assertIn("# never ran it", out)

    def test_lists_on_one_line_and_in_other_shapes(self):
        for items in ('["a", "b"]', '["a, ]", \'b"\',]', "[ ]", "[]", '[\n]', '["a",\n"b", "c"]', '[ # why\n]', '["""a\n,b""", "c"]'):
            text = f'[never_claim]\nitems = {items}   # end\nother = 1\n'
            n = len(tomllib.loads(text)["never_claim"]["items"])
            for index, value in [(None, "x"), *((i, None) for i in range(n)), *((i, "y") for i in range(n))]:
                with self.subTest(items=items, index=index, value=value):
                    self.assertIn("# end", self.change(text, NEVER, "items", index, value))

    def test_a_removed_entry_leaves_every_other_comment(self):
        for items, index, kept in (('["Kubernetes",  # about kube\n  "Kafka"]', 1, "# about kube"),
                                   ('["Kafka",\n  # asked in every interview\n  "PhD"]', 0, "# asked in every interview"),
                                   ('[\n  "Kubernetes", "Kafka",  # both infra\n  "PhD",  # no degree\n]', 1, "# both infra"),
                                   ('[\n  "Kubernetes", "Kafka",  # both infra\n  "PhD",  # no degree\n]', 0, "# both infra")):
            with self.subTest(items=items, index=index):
                self.assertIn(kept, self.change(f"[never_claim]\nitems = {items}\n", NEVER, "items", index, None))

    def test_a_missing_list_in_a_table_by_role(self):
        text = '[numbers.allowed]\nTestco = ["40%"]\n'
        out = tomledit.set_entry(text, ("numbers", "allowed"), "*", None, "3x")
        self.assertEqual(tomllib.loads(out)["numbers"]["allowed"], {"Testco": ["40%"], "*": ["3x"]})

    def test_numbers_by_role(self):
        self.change(FACTS, ("numbers", "allowed"), "Testco", None, "5s")
        self.change(FACTS, ("numbers", "allowed"), "*", 0, None)

    def test_a_missing_list_is_made(self):
        for text in ("", "[never_claim]\n"):
            self.assertEqual(tomllib.loads(tomledit.set_entry(text, NEVER, "items", None, "x")), {"never_claim": {"items": ["x"]}})


if __name__ == "__main__":
    unittest.main()
