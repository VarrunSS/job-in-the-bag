"""Output folders: out/<YYYY-MM>/<Company> - <Role> (<key>)/, reused once made, old flat folders moved."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from jobinthebag import config

DEC = date(2026, 12, 17)
JAN = date(2027, 1, 5)


class OutFolderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.out = config.out_dir(self.home)

    def tearDown(self):
        self._tmp.cleanup()

    def test_new_folder_is_month_then_company_role_and_key(self):
        d = config.job_out_dir(self.home, "li:1000000021", "Samplesoft", "Forward Deployed Engineer", when=DEC)
        self.assertEqual(d, self.out / "2026-12" / "Samplesoft - Forward Deployed Engineer (li_1000000021)")

    def test_folder_made_in_one_month_is_reused_later(self):
        first = config.job_out_dir(self.home, "li:7", "Acme", "Dev", when=DEC)
        first.mkdir(parents=True)
        again = config.job_out_dir(self.home, "li:7", "Acme", "Dev", when=JAN)
        self.assertEqual(again, first)

    def test_lookup_without_company_finds_the_month_folder(self):
        first = config.job_out_dir(self.home, "li:7", "Acme", "Dev", when=DEC)
        first.mkdir(parents=True)
        self.assertEqual(config.job_out_dir(self.home, "li:7"), first)

    def test_old_flat_folder_is_moved_into_the_new_layout(self):
        old = self.out / "li_9"
        old.mkdir(parents=True)
        (old / "Sam_Resume.pdf").write_bytes(b"%PDF")
        d = config.job_out_dir(self.home, "li:9", "Bolt", "Engineer", when=DEC)
        self.assertEqual(d, self.out / "2026-12" / "Bolt - Engineer (li_9)")
        self.assertTrue((d / "Sam_Resume.pdf").is_file())
        self.assertFalse(old.exists())

    def test_lookup_without_company_and_no_folder_gives_the_flat_path(self):
        self.assertEqual(config.job_out_dir(self.home, "li:9"), self.out / "li_9")

    def test_unsafe_characters_are_removed_and_parts_shortened(self):
        d = config.job_out_dir(self.home, "li:1", 'A/B: C*?"<>|', "  Lead.  ", when=DEC)
        self.assertEqual(d.name, "AB C - Lead (li_1)")
        long = config.job_out_dir(self.home, "li:2", "X" * 100, "Y" * 100, when=DEC)
        self.assertEqual(long.name, "X" * 40 + " - " + "Y" * 40 + " (li_2)")

    def test_company_repeated_in_the_role_is_dropped(self):
        d = config.job_out_dir(self.home, "li:3", "Examplecorp, AI by Sample Group",
                               "Senior Software Engineer - Examplecorp, AI by Sample Group", when=DEC)
        self.assertEqual(d.name, "Examplecorp, AI by Sample Group - Senior Software Engineer (li_3)")

    def test_a_cut_part_does_not_end_in_punctuation(self):
        d = config.job_out_dir(self.home, "li:4", "A" * 39 + ", B", "Dev", when=DEC)
        self.assertEqual(d.name, "A" * 39 + " - Dev (li_4)")

    def test_missing_company_and_role_uses_the_key_alone(self):
        d = config.job_out_dir(self.home, "mn:3f9a1c2b7d", "", "", when=DEC)
        self.assertEqual(d, self.out / "2026-12" / "mn_3f9a1c2b7d")

    def test_adhoc_folder_is_separate_from_the_real_one(self):
        real = config.job_out_dir(self.home, "li:1", "Acme", "Dev", when=DEC)
        real.mkdir(parents=True)
        self.assertNotEqual(config.job_out_dir(self.home, "li:1-adhoc"), real)
        adhoc = config.job_out_dir(self.home, "li:1-adhoc", "Acme", "Dev", when=DEC)
        self.assertEqual(adhoc.name, "Acme - Dev (li_1-adhoc)")

    def test_folder_stays_inside_out(self):
        d = config.job_out_dir(self.home, "li:1", "..", "..", when=DEC)
        self.assertEqual(d.resolve().parent.parent, self.out.resolve())


if __name__ == "__main__":
    unittest.main()
