import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from jobinthebag.models import RawJob
from jobinthebag.sources.ashby import AshbySource
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.greenhouse import GreenhouseSource
from jobinthebag.sources.lever import LeverSource

FIX = Path(__file__).parent / "fixtures" / "sources"
SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


def fixture(name):
    return (FIX / name).read_bytes()


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.urls = routes, []

    def __call__(self, url):
        self.urls.append(url)
        for part, result in self.routes.items():
            if part in url:
                if isinstance(result, Exception):
                    raise result
                return result
        raise OSError("no route " + url)


class GreenhouseTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp({"/boards/examplecorp/": fixture("greenhouse.json")})
        self.src = GreenhouseSource(["examplecorp"], self.http)
        self.jobs = {j.key: j for j in self.src.collect(SINCE)}

    def test_url_keys_and_since(self):
        self.assertEqual(self.http.urls,
                         ["https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs?content=true"])
        self.assertEqual(sorted(self.jobs), ["gh:examplecorp:4001001", "gh:examplecorp:4001002"])

    def test_fields(self):
        j = self.jobs["gh:examplecorp:4001001"]
        self.assertEqual((j.company, j.role, j.location), ("Examplecorp", "Senior Backend Engineer", "London, UK"))
        self.assertEqual(j.url, "https://boards.greenhouse.io/examplecorp/jobs/4001001")
        self.assertEqual(j.posted_at, datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc))
        self.assertIsNone(j.remote)
        self.assertEqual(j.source, "greenhouse")

    def test_company_fallback_remote_and_pay(self):
        j = self.jobs["gh:examplecorp:4001002"]
        self.assertEqual(j.company, "Examplecorp")
        self.assertTrue(j.remote)
        self.assertEqual((j.salary_min, j.salary_max, j.currency, j.salary_period),
                         (90000.0, 110000.0, "GBP", "year"))

    def test_jd_text_quality(self):
        text = self.jobs["gh:examplecorp:4001001"].jd_text
        self.assertEqual(text, "About the role\n\nWe build payment tools & APIs.\n\nYou will:\n\n"
                               "- Design services in C#\n- Review code\n\nApply today.")
        self.assertNotIn("alert", text)
        self.assertNotIn("color", text)
        res = self.src.fetch_jd(self.jobs["gh:examplecorp:4001001"])
        self.assertEqual(res.text, text)
        self.assertTrue(res.open)

    def test_fetch_jd_none_without_text(self):
        self.assertIsNone(self.src.fetch_jd(RawJob(key="x", source="greenhouse", company="c", role="r")))


class LeverTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp({"/postings/sampleworks": fixture("lever.json")})
        self.src = LeverSource(["sampleworks"], self.http)
        self.jobs = {j.key: j for j in self.src.collect(SINCE)}

    def test_url_keys_and_since(self):
        self.assertEqual(self.http.urls, ["https://api.lever.co/v0/postings/sampleworks?mode=json"])
        self.assertEqual(sorted(self.jobs), ["lv:sampleworks:aaaa1111-0000-4000-8000-000000000001",
                                             "lv:sampleworks:aaaa1111-0000-4000-8000-000000000002"])

    def test_fields_and_salary(self):
        j = self.jobs["lv:sampleworks:aaaa1111-0000-4000-8000-000000000001"]
        self.assertEqual((j.company, j.role, j.location), ("Sampleworks", "Senior Full-Stack Engineer", "London"))
        self.assertEqual(j.posted_at, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
        self.assertEqual((j.salary_min, j.salary_max, j.currency, j.salary_period),
                         (85000.0, 105000.0, "GBP", "year"))
        self.assertIsNone(j.remote)

    def test_remote_flag_and_no_salary(self):
        j = self.jobs["lv:sampleworks:aaaa1111-0000-4000-8000-000000000002"]
        self.assertTrue(j.remote)
        self.assertIsNone(j.salary_min)
        self.assertEqual(j.salary_text, "")

    def test_jd_text_includes_lists(self):
        text = self.jobs["lv:sampleworks:aaaa1111-0000-4000-8000-000000000001"].jd_text
        self.assertIn("We make scheduling software.\n\nYou join a small team.", text)
        self.assertIn("What you will do\n\n- Ship features end to end\n- Mentor engineers", text)
        self.assertTrue(text.endswith("We welcome all applicants."))


class AshbyTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp({"/job-board/demo-labs": fixture("ashby.json")})
        self.src = AshbySource(["demo-labs"], self.http)
        self.jobs = {j.key: j for j in self.src.collect(SINCE)}

    def test_url_keys_since_and_unlisted(self):
        self.assertEqual(self.http.urls, [
            "https://api.ashbyhq.com/posting-api/job-board/demo-labs?includeCompensation=true"])
        self.assertEqual(sorted(self.jobs), ["ab:demo-labs:bbbb2222-0000-4000-8000-000000000001",
                                             "ab:demo-labs:bbbb2222-0000-4000-8000-000000000002"])

    def test_fields_and_compensation(self):
        j = self.jobs["ab:demo-labs:bbbb2222-0000-4000-8000-000000000001"]
        self.assertEqual((j.company, j.role, j.location), ("Demo Labs", "Founding Engineer", "London, UK"))
        self.assertEqual(j.posted_at, datetime(2026, 12, 9, 9, 30, tzinfo=timezone.utc))
        self.assertEqual((j.salary_min, j.salary_max, j.currency, j.salary_period),
                         (90000.0, 120000.0, "GBP", "year"))
        self.assertEqual(j.salary_text, "£90K - £120K")
        self.assertIsNone(j.remote)
        self.assertEqual(j.jd_text, "About us\n\nDemo Labs builds AI tools.\n\n- Own the stack\n- Talk to customers")

    def test_remote(self):
        j = self.jobs["ab:demo-labs:bbbb2222-0000-4000-8000-000000000002"]
        self.assertTrue(j.remote)
        self.assertEqual(j.salary_text, "")


class BoardErrorTests(unittest.TestCase):
    def test_failing_board_is_isolated(self):
        http = FakeHttp({"/boards/bad/": OSError("HTTP 404"), "/boards/examplecorp/": fixture("greenhouse.json")})
        src = GreenhouseSource(["bad", "examplecorp"], http)
        jobs = src.collect(SINCE)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(len(src.errors), 1)
        self.assertIn("bad", src.errors[0])

    def test_malformed_json_is_a_board_error(self):
        http = FakeHttp({"/boards/bad/": b"<html>nope</html>", "/boards/examplecorp/": fixture("greenhouse.json")})
        src = GreenhouseSource(["bad", "examplecorp"], http)
        self.assertEqual(len(src.collect(SINCE)), 2)
        self.assertEqual(len(src.errors), 1)

    def test_errors_reset_each_collect(self):
        http = FakeHttp({"/boards/bad/": OSError("x"), "/boards/ok/": b'{"jobs": []}'})
        src = GreenhouseSource(["bad", "ok"], http)
        src.collect(SINCE)
        src.collect(SINCE)
        self.assertEqual(len(src.errors), 1)

    def test_all_boards_failing_raises(self):
        for cls in (GreenhouseSource, LeverSource, AshbySource):
            src = cls(["a", "b"], FakeHttp({}))
            with self.assertRaises(SourceError):
                src.collect(SINCE)
            self.assertEqual(len(src.errors), 2)

    def test_bad_posting_is_skipped(self):
        data = json.dumps({"jobs": [{"title": "no id"}, {"id": 1, "title": "Fine"}]}).encode()
        src = GreenhouseSource(["x"], FakeHttp({"/x/": data}))
        self.assertEqual([j.key for j in src.collect(SINCE)], ["gh:x:1"])

    def test_naive_since_is_treated_as_utc(self):
        src = GreenhouseSource(["examplecorp"], FakeHttp({"/examplecorp/": fixture("greenhouse.json")}))
        self.assertEqual(len(src.collect(datetime(2026, 12, 1))), 2)


if __name__ == "__main__":
    unittest.main()
