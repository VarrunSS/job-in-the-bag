import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from jobinthebag.sources.email_alerts import EmailAlertsSource

FIX = Path(__file__).parent / "fixtures" / "sources"
SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


class EmailAlertsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.inbox = self.home / "inbox"
        self.inbox.mkdir()
        (self.inbox / "sub").mkdir()
        shutil.copy(FIX / "unknown_sender.json", self.inbox / "sub" / "ignored.json")

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, *names):
        for n in names:
            shutil.copy(FIX / n, self.inbox / n)

    def source(self, senders=None):
        return EmailAlertsSource(self.home, senders or [], "dir")

    def by_key(self, jobs):
        return {j.key: j for j in jobs}

    def test_linkedin_json_parsing(self):
        self.put("linkedin_alert_1.json")
        src = self.source()
        jobs = self.by_key(src.collect(SINCE))
        self.assertEqual(sorted(jobs), ["li:1000000001", "li:1000000002", "li:1000000003"])
        j = jobs["li:1000000001"]
        self.assertEqual((j.role, j.company), ("Senior .NET Developer", "Examplecorp"))
        self.assertEqual(j.location, "London, England, United Kingdom")
        self.assertEqual(j.url, "https://www.linkedin.com/jobs/view/1000000001/")
        self.assertEqual(j.salary_text, "£80K/yr - £95K/yr")
        self.assertEqual((j.salary_min, j.salary_max, j.currency, j.salary_period),
                         (80000.0, 95000.0, "GBP", "year"))
        self.assertEqual(j.source, "email_alerts")
        self.assertEqual(j.posted_at, datetime(2026, 12, 10, 8, 15, tzinfo=timezone.utc))
        self.assertIsNone(j.jd_text)
        # Noise lines are not mistaken for the location or salary.
        self.assertEqual(jobs["li:1000000002"].salary_text, "")
        self.assertEqual(jobs["li:1000000003"].location, "United Kingdom (Remote)")
        self.assertIsNone(src.fetch_jd(j))

    def test_linkedin_garbled_non_breaking_spaces_are_cleaned(self):
        text = (FIX / "linkedin_alert_1.json").read_text(encoding="utf-8")
        for garbled, want in (("Senior .NET Developer |\u00c2 React", "Senior .NET Developer | React"),
                              ("Senior\u00c2\u00a0.NET Developer", "Senior .NET Developer"),
                              ("Senior .NET D\u00c2veloper", "Senior .NET D\u00c2veloper")):
            with self.subTest(garbled=garbled):
                (self.inbox / "garbled.json").write_text(text.replace("Senior .NET Developer", garbled),
                                                         encoding="utf-8")
                jobs = self.by_key(self.source().collect(SINCE))
                self.assertEqual(jobs["li:1000000001"].role, want)

    def test_linkedin_greeting_and_hiring_for_lines_are_skipped(self):
        self.put("linkedin_hiring_for.json")
        jobs = self.by_key(self.source().collect(SINCE))
        self.assertEqual(sorted(jobs), ["li:1000000011", "li:1000000012"])
        j = jobs["li:1000000011"]
        self.assertEqual((j.role, j.company, j.location),
                         ("Lead Software Engineer", "Examplecorp", "London Area, United Kingdom"))
        k = jobs["li:1000000012"]
        self.assertEqual((k.role, k.company, k.location), ("Full Stack Engineer", "Sampleworks Ltd", "London"))

    def test_duplicate_across_emails_collapses(self):
        self.put("linkedin_alert_1.json", "linkedin_alert_2.json", "linkedin_alert.eml")
        src = self.source()
        jobs = src.collect(SINCE)
        keys = [j.key for j in jobs]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys.count("li:1000000001"), 1)
        self.assertIn("li:1000000004", keys)
        self.assertEqual(self.by_key(jobs)["li:1000000004"].salary_period, "day")
        self.assertEqual(src.parsed, 3)

    def test_eml_parsing_prefers_plain_text(self):
        self.put("linkedin_alert.eml")
        jobs = self.by_key(self.source().collect(SINCE))
        self.assertEqual(sorted(jobs), ["li:1000000001", "li:2000000001", "li:2000000003"])
        self.assertEqual(jobs["li:2000000001"].salary_min, 110000.0)
        self.assertEqual(jobs["li:2000000001"].posted_at, datetime(2026, 12, 12, 7, 30, tzinfo=timezone.utc))

    def test_html_only_json_falls_back_to_stripped_html(self):
        self.put("linkedin_html_only.json")
        jobs = self.by_key(self.source().collect(SINCE))
        self.assertEqual(list(jobs), ["li:1000000005"])
        self.assertEqual(jobs["li:1000000005"].role, "Staff Engineer")
        self.assertEqual(jobs["li:1000000005"].company, "Htmlco")
        # no `date`: internalDate is used
        self.assertEqual(jobs["li:1000000005"].posted_at, datetime(2026, 12, 11, 8, 15, tzinfo=timezone.utc))

    def test_totaljobs(self):
        self.put("totaljobs_alert.json")
        jobs = self.by_key(self.source().collect(SINCE))
        self.assertEqual(sorted(j for j in jobs), sorted(jobs))
        self.assertEqual(len(jobs), 2)
        perm = jobs["tj:12345678"]
        self.assertEqual((perm.role, perm.company, perm.location),
                         ("Senior .NET Developer", "Examplecorp", "London"))
        self.assertEqual(perm.url, "https://www.totaljobs.com/job/12345678")
        self.assertEqual((perm.salary_min, perm.salary_max, perm.salary_period), (70000.0, 85000.0, "year"))
        contract = next(j for j in jobs.values() if j.company == "Sampleworks Ltd")
        self.assertRegex(contract.key, r"^tj:[0-9a-f]{10}$")
        self.assertEqual(contract.url, "")  # tracking links are never stored
        self.assertEqual((contract.salary_min, contract.salary_period), (550.0, "day"))
        # stable across runs
        self.assertEqual(contract.key, self.by_key(self._recollect())[contract.key].key)

    def _recollect(self):
        shutil.move(str(self.inbox / "done" / "totaljobs_alert.json"), str(self.inbox))
        return self.source().collect(SINCE)

    def test_since_filter_skips_old_messages(self):
        self.put("linkedin_old.json", "linkedin_alert_1.json")
        src = self.source()
        keys = [j.key for j in src.collect(SINCE)]
        self.assertNotIn("li:1000000099", keys)
        self.assertEqual((src.parsed, src.skipped, src.failed), (1, 1, 0))
        self.assertTrue((self.inbox / "done" / "linkedin_old.json").exists())

    def test_unknown_sender_skipped_and_counted(self):
        self.put("unknown_sender.json", "linkedin_alert_1.json")
        src = self.source()
        src.collect(SINCE)
        self.assertEqual((src.parsed, src.skipped, src.failed), (1, 1, 0))
        self.assertTrue((self.inbox / "unknown_sender.json").exists())

    def test_sender_allowlist(self):
        self.put("linkedin_alert_1.json", "totaljobs_alert.json")
        src = self.source(["jobalerts-noreply@linkedin.com"])
        keys = [j.key for j in src.collect(SINCE)]
        self.assertTrue(all(k.startswith("li:") for k in keys))
        self.assertEqual((src.parsed, src.skipped), (1, 1))

    def test_corrupt_file_moves_to_failed_and_run_continues(self):
        self.put("corrupt.json", "linkedin_alert_1.json")
        src = self.source()
        jobs = src.collect(SINCE)
        self.assertEqual(len(jobs), 3)
        self.assertEqual((src.parsed, src.skipped, src.failed), (1, 0, 1))
        self.assertTrue((self.inbox / "failed" / "corrupt.json").exists())
        self.assertFalse((self.inbox / "corrupt.json").exists())
        self.assertEqual(len(src.errors), 1)

    def test_parsed_files_move_to_done_and_subfolders_ignored(self):
        self.put("linkedin_alert_1.json", "linkedin_alert.eml")
        src = self.source()
        src.collect(SINCE)
        self.assertTrue((self.inbox / "done" / "linkedin_alert_1.json").exists())
        self.assertTrue((self.inbox / "done" / "linkedin_alert.eml").exists())
        self.assertTrue((self.inbox / "sub" / "ignored.json").exists())
        self.assertEqual(src.collect(SINCE), [])  # nothing left to parse
        self.assertEqual((src.parsed, src.skipped, src.failed), (0, 0, 0))

    def test_name_clash_in_done_is_not_overwritten(self):
        self.put("linkedin_alert_1.json")
        self.source().collect(SINCE)
        self.put("linkedin_alert_1.json")
        self.source().collect(SINCE)
        self.assertEqual(len(list((self.inbox / "done").iterdir())), 2)

    def test_missing_inbox(self):
        shutil.rmtree(self.inbox)
        self.assertEqual(self.source().collect(SINCE), [])


if __name__ == "__main__":
    unittest.main()
