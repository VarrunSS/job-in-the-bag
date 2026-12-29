"""Saving preferences into profile.toml: checked first, backed up, and undone in one step."""
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from jobinthebag import db, fileedit, profileedit
from jobinthebag.config import db_path, load_profile
from jobinthebag.errors import JobInTheBagError
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


class ProfileEditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.file = self.home / "profile.toml"

    def save(self, changes, base=None, now=NOW):
        return profileedit.save(self.home, base or profileedit.current(self.home)["base"], changes, now)

    def refused(self, changes, pattern=".", **kw):
        before = self.file.read_bytes()
        with self.assertRaisesRegex(JobInTheBagError, pattern) as e:
            self.save(changes, **kw)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertNotIn("\n", str(e.exception))

    def test_current_values(self):
        got = profileedit.current(self.home)
        self.assertEqual(set(got["values"]), set(profileedit.FIELDS))
        self.assertEqual((got["values"]["salary_floor"], got["values"]["tailor"], got["can_undo"]), (70000, 70, False))

    def test_save_changes_only_what_was_sent(self):
        before = load_profile(self.home)
        self.save({"locations": ["York"], "tailor": 80})
        after = load_profile(self.home)
        self.assertEqual((after.search.locations, after.thresholds.tailor), (["York"], 80))
        after.search.locations, after.thresholds.tailor = before.search.locations, before.thresholds.tailor
        self.assertEqual(after, before)
        self.assertIn("# Sam's search is set out in full", self.file.read_text(encoding="utf-8"))

    def test_list_items_are_trimmed_and_unique(self):
        self.save({"locations": [" York ", "York", "", "york"]})
        self.assertEqual(load_profile(self.home).search.locations, ["York"])

    def test_whole_salary_is_written_without_a_decimal(self):
        self.save({"salary_floor": 80000.0})
        self.assertIn("salary_floor = 80000\n", self.file.read_text(encoding="utf-8"))

    def test_bad_values_refused(self):
        for changes in ({"sources": {}}, {"shortlist": 101}, {"salary_floor": -1}, {"salary_floor": float("nan")},
                        {"salary_floor": float("inf")}, {"remote_ok": "yes"}, {"tailor_per_run": 0},
                        {"tailor": 70.5}, {"locations": ["a\nb"]}, {"locations": "York"}, {"locations": [1]},
                        {"currency": ""}, {"currency": "pounds"}, {"locations": ["\ud800"]}, {}, []):
            with self.subTest(changes=changes):
                self.refused(changes)

    def test_currency_is_upper_cased(self):
        self.save({"currency": " eur "})
        self.assertEqual(load_profile(self.home).search.currency, "EUR")

    def test_file_changed_since_load_refused(self):
        base = profileedit.current(self.home)["base"]
        self.file.write_text(self.file.read_text(encoding="utf-8") + "\n# by hand\n", encoding="utf-8")
        self.refused({"tailor": 80}, "Refresh", base=base)

    def open_step(self, payload):
        conn = db.connect(db_path(self.home))
        self.addCleanup(conn.close)
        run = db.start_run(conn, NOW, NOW)
        action = db.create_action(conn, run, "score", payload, NOW)
        conn.commit()
        return conn, action

    def test_refused_while_a_step_is_open(self):
        conn, action = self.open_step({"_hashes": {"profile": "x"}})
        self.refused({"tailor": 80}, "scout run")
        db.close_action(conn, action, {}, NOW)
        conn.commit()
        self.save({"tailor": 80})

    def test_a_stale_run_or_a_step_without_hashes_does_not_block(self):
        self.open_step({"_hashes": {"profile": "x"}})
        self.save({"tailor": 80}, now=NOW + timedelta(hours=13))

    def test_a_step_that_does_not_rest_on_the_profile_does_not_block(self):
        self.open_step({"ids": []})
        self.save({"tailor": 80})

    def test_undo_restores_the_previous_bytes(self):
        before = self.file.read_bytes()
        self.save({"tailor": 80})
        self.assertTrue(profileedit.current(self.home)["can_undo"])
        profileedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertFalse(profileedit.current(self.home)["can_undo"])

    def test_undo_goes_back_one_save(self):
        self.save({"tailor": 80})
        middle = self.file.read_bytes()
        self.save({"tailor": 90})
        profileedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), middle)

    def test_undo_refused_after_a_later_hand_edit(self):
        self.save({"tailor": 80})
        edited = self.file.read_bytes() + b"\n# by hand\n"
        self.file.write_bytes(edited)
        self.assertFalse(profileedit.current(self.home)["can_undo"])
        with self.assertRaisesRegex(JobInTheBagError, "changed"):
            profileedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), edited)

    def test_undo_with_nothing_saved_refused(self):
        with self.assertRaisesRegex(JobInTheBagError, "nothing to undo"):
            profileedit.undo(self.home, NOW)

    def test_undo_refused_while_a_step_is_open(self):
        self.save({"tailor": 80})
        self.open_step({"_hashes": {"profile": "x"}})
        with self.assertRaisesRegex(JobInTheBagError, "scout run"):
            profileedit.undo(self.home, NOW)

    def test_same_values_save_nothing(self):
        before = self.file.read_bytes()
        self.assertIn("no changes", self.save({"tailor": 70}))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertFalse((self.home / "backups").exists())

    def failing_replace(self, target):
        real = fileedit.os.replace

        def replace(src, dst):
            if target(Path(dst)):
                raise PermissionError(13, "in use")
            return real(src, dst)
        return mock.patch.object(fileedit.os, "replace", replace)

    def test_a_failed_profile_write_leaves_the_file_and_the_earlier_undo(self):
        first = self.file.read_bytes()
        self.save({"tailor": 80})
        before = self.file.read_bytes()
        with self.failing_replace(lambda p: p == self.file):
            self.refused({"tailor": 90})
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.home.glob("**/*.tmp")), [])
        profileedit.undo(self.home, NOW)
        self.assertEqual(self.file.read_bytes(), first)

    def test_a_failed_backup_means_nothing_is_saved(self):
        with self.failing_replace(lambda p: p.parent.name == "backups"):
            self.refused({"tailor": 80})
        (self.home / "backups").rmdir()
        (self.home / "backups").write_text("in the way", encoding="utf-8")
        self.refused({"tailor": 80})

    def test_clean_up_that_fails_does_not_fail_the_save_or_the_undo(self):
        first = self.file.read_bytes()
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(32, "in use")):
            self.save({"tailor": 80})
            middle = self.file.read_bytes()
            self.save({"tailor": 90})
            profileedit.undo(self.home, NOW)
            self.assertEqual(self.file.read_bytes(), middle)
            profileedit.undo(self.home, NOW)   # the older backup is still there, and still the right one
        self.assertEqual(self.file.read_bytes(), first)

    def test_only_the_latest_backup_is_kept(self):
        for score in (80, 81, 82):
            self.save({"tailor": score})
        self.assertEqual(len(list((self.home / "backups").iterdir())), 1)

    def test_a_hand_edit_during_the_save_is_kept(self):
        real = profileedit.tomledit.set_values

        def slow(text, changes):
            self.file.write_bytes(self.file.read_bytes() + b"# by hand\n")
            return real(text, changes)

        base = profileedit.current(self.home)["base"]
        with mock.patch.object(profileedit.tomledit, "set_values", slow), \
                self.assertRaisesRegex(JobInTheBagError, "Refresh"):
            profileedit.save(self.home, base, {"tailor": 80}, NOW)
        self.assertTrue(self.file.read_bytes().endswith(b"# by hand\n"))

    def test_huge_numbers_refused(self):
        for changes in ({"max_age_hours": 10**12}, {"tailor_per_run": 10**30}, {"salary_floor": 10**400}):
            with self.subTest(changes=list(changes)):
                self.refused(changes, "too large")

    def test_the_switch_adds_and_removes_browser_only(self):
        text = self.file.read_text(encoding="utf-8").split("[jd]")[0]
        with_jd = text + '[jd]\n# where to look\nchain = ["boards", "linkedin"]   # in this order\n'
        for start, after in ((with_jd, ["boards", "linkedin", "browser"]), (text, ["boards", "browser"])):
            with self.subTest(start=start[-20:]):
                self.file.write_text(start, encoding="utf-8")
                self.assertIs(profileedit.current(self.home)["values"]["read_pages"], False)
                self.assertEqual(self.save({"read_pages": True}), "saved: Read job pages in Claude's browser")
                self.assertEqual(load_profile(self.home).jd.chain, after)
                self.assertIs(profileedit.current(self.home)["values"]["read_pages"], True)
                self.save({"read_pages": False})
                self.assertEqual(load_profile(self.home).jd.chain, after[:-1])
                profileedit.undo(self.home, NOW)
                self.assertEqual(load_profile(self.home).jd.chain, after)
        self.file.write_text(with_jd, encoding="utf-8")
        self.save({"read_pages": True})
        self.assertIn('# where to look\n', self.file.read_text(encoding="utf-8"))
        self.assertIn("# in this order", self.file.read_text(encoding="utf-8"))
        self.refused({"read_pages": "yes"}, "on or off")

    def test_contract_roles_can_be_turned_off(self):
        self.save({"contracts_ok": False})
        self.assertFalse(load_profile(self.home).search.contracts_ok)


if __name__ == "__main__":
    unittest.main()
