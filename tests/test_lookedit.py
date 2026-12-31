"""The look of a Word file in Preferences: read, saved, undone, and which look is in use."""
import base64
import dataclasses
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import mydata, prefspage, profileedit, workflow
from jobinthebag.config import load_profile
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import docx_convert, look
from tests.resume_fixtures import copy_home
from tests.test_docx_workflow import TemplateCase
from tests.test_lookfile import NUMBERING, classic, docx

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
FILE = docx(classic(), numbering=NUMBERING)


def sent(data=FILE, name="Classic.docx"):
    return {"docx": base64.b64encode(data).decode(), "name": name}


class LookEditTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = copy_home(Path(tmp.name))
        self.file = self.home / "profile.toml"

    def save(self, **changes):
        return profileedit.save(self.home, profileedit.current(self.home)["base"], changes, NOW)

    def own(self):
        return profileedit.read_look(self.home, sent())["own"]

    def used(self):
        return look.chosen(load_profile(self.home).render)

    def test_reading_keeps_nothing(self):
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        got = profileedit.read_look(self.home, sent(name="C:\\files\\Classic.docx"))
        self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, before)
        self.assertEqual(got["file"], "Classic.docx")
        self.assertIn({"label": "Colour", "text": "Dark green", "color": "1F5A41"}, got["rows"])
        self.assertIn({"label": "Bullets", "text": "Small squares"}, got["rows"])
        self.assertIn('--font: "Georgia"', got["css"])
        self.assertNotIn("Robin", json.dumps(got))

    def test_save_undo_and_remove(self):
        self.assertEqual(self.save(look="file", own=self.own()), "saved: Resume look, Look of the Word file")
        self.assertEqual((self.used().own.font, self.used().own.file), ("Georgia", "Classic.docx"))
        self.assertNotIn("Robin", self.file.read_text(encoding="utf-8"))
        state = profileedit.current(self.home)
        self.assertEqual((state["values"]["look"], state["look"]["file"]["file"]), ("file", "Classic.docx"))
        self.save(look="builtin")                 # the look of the file stays, for later
        self.assertIsNone(self.used().own)
        self.assertTrue(profileedit.current(self.home)["values"]["own"])
        profileedit.undo(self.home, NOW)
        self.assertEqual(self.used().own.font, "Georgia")
        self.save(look="builtin", own="")
        self.assertEqual((self.used().own, profileedit.current(self.home)["look"]["file"]), (None, None))
        self.save(look="file", own=self.own())
        self.assertEqual(self.used().own.font, "Georgia")

    def test_bad_saves_change_nothing(self):
        own = json.loads(self.own())
        before = self.file.read_bytes()
        for changes, why in (({"look": "file"}, "add a Word file first"), ({"look": "word"}, "Resume look must be"), ({"own": "{"}, "could not be read"),
                             ({"own": "[]"}, "not complete"), ({"own": json.dumps({"file": "x"})}, "not complete"), ({"own": 5}, "could not be read|not complete"),
                             ({"own": json.dumps({**own, "font": "x;}"})}, "font must be"), ({"own": json.dumps({**own, "size": 99})}, "size must be")):
            with self.subTest(changes=changes), self.assertRaisesRegex(JobInTheBagError, why):
                self.save(**changes)
            self.assertEqual(self.file.read_bytes(), before)
        for bad in ({}, None, {"docx": "%", "name": "x"}, {"docx": ""}):
            with self.subTest(bad=bad), self.assertRaisesRegex(JobInTheBagError, "could not send"):
                profileedit.read_look(self.home, bad)

    def test_what_the_card_says_about_this_computer(self):
        with mock.patch.object(docx_convert, "installed_fonts", return_value={"arial"}):
            self.assertIn("Georgia is not installed", " ".join(profileedit.read_look(self.home, sent())["says"]))
        with mock.patch.object(docx_convert, "installed_fonts", return_value=set()):       # cannot tell
            self.assertEqual(profileedit.read_look(self.home, sent())["says"], [])
        for found in (None, "soffice"):
            with mock.patch.object(docx_convert, "find_libreoffice", return_value=found), mock.patch.object(docx_convert, "find_word", return_value=None):
                state = profileedit.current(self.home)
                self.assertEqual(state["look"]["edits"], bool(found))
                self.assertEqual("LibreOffice is free" in prefspage.render(state), not found)

    def test_a_look_that_makes_resumes_too_long(self):
        with mock.patch("jobinthebag.resume.fit.longest_pages", side_effect=lambda *a: 2.4 if a[-1].own else 1.9):
            self.assertIn("past 2 pages", " ".join(profileedit.read_look(self.home, sent())["says"]))
        with mock.patch("jobinthebag.resume.fit.longest_pages", return_value=2.4):       # too long in any look: the Bullets page says that
            self.assertNotIn("past 2 pages", " ".join(profileedit.read_look(self.home, sent())["says"]))

    def test_clear_and_restore_bring_it_back(self):
        self.save(look="file", own=self.own())
        mydata.clear(self.home, "profile", NOW)
        self.assertFalse(self.file.is_file())
        mydata.restore(self.home, mydata.current(self.home, NOW)["backups"][0]["id"], NOW)
        self.assertEqual(self.used().own.font, "Georgia")


class ImportedLayoutTest(TemplateCase):
    """With a layout from `template import`, the latest choice wins."""

    def save(self, **changes):
        profileedit.save(self.home, profileedit.current(self.home)["base"], changes, NOW)

    def template(self):
        return workflow._load_tailor_data(self.home, load_profile(self.home), "A").template

    def test_each_choice_takes_the_place_of_the_other(self):
        state = profileedit.current(self.home)
        self.assertEqual((state["values"]["look"], state["look"]["word"]), ("word", True))
        self.assertIsNotNone(self.template())
        self.save(look="file", own=profileedit.read_look(self.home, sent())["own"])
        self.assertIsNone(self.template())
        self.assertEqual(profileedit.current(self.home)["values"]["look"], "file")
        self.save(look="word")
        self.assertIsNotNone(self.template())
        self.save(look="builtin")
        self.assertIsNone(self.template())
        self.assertTrue((self.home / "tracks" / "a.docx").is_file())


class DefaultsTest(unittest.TestCase):
    def test_a_file_look_equal_to_the_built_in_one_reads_the_same(self):
        self.assertEqual(look.of_file(dataclasses.replace(look.DEFAULT.sheet, file="x")).css().split("--font")[0], look.DEFAULT.css().split("--font")[0])


if __name__ == "__main__":
    unittest.main()
