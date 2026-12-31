"""Workable, SmartRecruiters, Recruitee and Reed, on made-up answers."""
import base64
import io
import json
import unittest
import urllib.error
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from jobinthebag.sources import build_sources
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.recruitee import RecruiteeSource
from jobinthebag.sources.reed import ReedSource, http_for
from jobinthebag.sources.smartrecruiters import SmartRecruitersSource
from jobinthebag.sources.workable import WorkableSource

SINCE = datetime(2026, 12, 1, tzinfo=UTC)


def http_error(code, url="https://example.com"):
    e = urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b""))
    e.close()
    return e


class Web:
    """Answers with what `answer(url)` returns, and keeps the addresses."""

    def __init__(self, answer):
        self.answer, self.urls = answer, []

    def __call__(self, url):
        self.urls.append(url)
        got = self.answer(url)
        if isinstance(got, Exception):
            raise got
        return json.dumps(got).encode()


class WorkableTests(unittest.TestCase):
    def test_a_board(self):
        job = {"title": "Developer ", "shortcode": "AB12", "telecommuting": True, "url": "https://apply.workable.com/j/AB12", "published_on": "2026-12-08",
               "city": "Leeds", "country": "United Kingdom", "description": "<p>Write code.</p>"}
        web = Web(lambda u: {"name": "Sample Works", "jobs": [job, {**job, "shortcode": "OLD", "published_on": "2026-10-01"}, {"title": "broken"}]})
        (j,) = WorkableSource(["sampleworks"], web).collect(SINCE)
        self.assertEqual((j.key, j.company, j.role, j.location, j.remote, j.jd_text),
                         ("wk:sampleworks:AB12", "Sample Works", "Developer", "Leeds, United Kingdom", True, "Write code."))
        self.assertEqual(web.urls, ["https://apply.workable.com/api/v1/widget/accounts/sampleworks?details=true"])


class RecruiteeTests(unittest.TestCase):
    def test_a_board(self):
        offer = {"id": 7, "title": "Tester", "company_name": "Testco", "location": "London, United Kingdom", "remote": False, "careers_url": "https://testco.recruitee.com/o/tester",
                 "published_at": "2026-12-20 08:41:59 UTC", "description": "<p>Test it.</p>", "requirements": "<p>Care.</p>",
                 "salary": {"min": "50000", "max": 60000, "period": "year", "currency": "GBP"}}
        web = Web(lambda u: {"offers": [offer, {**offer, "id": 8, "salary": {"min": None, "max": None, "period": None, "currency": None}}]})
        a, b = RecruiteeSource(["testco"], web).collect(SINCE)
        self.assertEqual((a.key, a.company, a.posted_at, a.remote), ("rc:testco:7", "Testco", datetime(2026, 12, 20, 8, 41, 59, tzinfo=UTC), None))
        self.assertEqual((a.salary_min, a.salary_max, a.currency, a.salary_period), (50000.0, 60000.0, "GBP", "year"))
        self.assertIn("Test it.", a.jd_text)
        self.assertIn("Care.", a.jd_text)
        self.assertIsNone(b.salary_min)


def posting(n, day=20):
    return {"id": str(n), "name": f"Engineer {n}", "company": {"identifier": "Examplecorp", "name": "Example Corp"}, "releasedDate": f"2026-12-{day:02}T10:00:00.000Z",
            "location": {"city": "London", "country": "gb", "remote": False, "fullLocation": "London, , United Kingdom"}}


class SmartRecruitersTests(unittest.TestCase):
    def test_pages_until_the_jobs_are_too_old(self):
        def answer(url):
            offset = int(parse_qs(urlsplit(url).query)["offset"][0])
            day = 20 if offset < 100 else 15
            return {"totalFound": 900, "content": [{**posting(offset + i), "releasedDate": f"2026-{12 if offset < 100 else 11}-{day}T10:00:00Z"} for i in range(100)]}
        web = Web(answer)
        jobs = SmartRecruitersSource(["Examplecorp"], web).collect(SINCE)
        self.assertEqual((len(jobs), len(web.urls)), (100, 2))
        self.assertEqual((jobs[0].key, jobs[0].company, jobs[0].location, jobs[0].url, jobs[0].jd_text),
                         ("sr:examplecorp:0", "Example Corp", "London, United Kingdom", "https://jobs.smartrecruiters.com/Examplecorp/0", None))

    def test_the_description_is_a_request_of_its_own(self):
        detail = {"active": True, "jobAd": {"sections": {"companyDescription": {"title": "Company", "text": "<p>We are.</p>"}, "jobDescription": {"title": "Job", "text": "<p>You do.</p>"},
                                                         "videos": {"urls": []}}}}
        web = Web(lambda u: detail if u.endswith("/postings/1") else {"totalFound": 1, "content": [posting(1)]})
        src = SmartRecruitersSource(["Examplecorp"], web)
        (job,) = src.collect(SINCE)
        got = src.fetch_jd(job)
        self.assertTrue(got.open)
        self.assertIn("You do.", got.text)
        self.assertEqual(web.urls[-1], "https://api.smartrecruiters.com/v1/companies/examplecorp/postings/1")
        self.assertFalse(SmartRecruitersSource([], Web(lambda u: http_error(404))).fetch_jd(job).open)
        self.assertFalse(SmartRecruitersSource([], Web(lambda u: {**detail, "active": False})).fetch_jd(job).open)


def hit(n, **more):
    return {"jobId": n, "employerName": "Sample Ledger", "jobTitle": "Developer", "locationName": "Croydon", "minimumSalary": 60000.0, "maximumSalary": 70000.0,
            "currency": "GBP", "jobDescription": "Join us...", "jobUrl": f"https://www.reed.co.uk/jobs/developer/{n}", **more}


def reed(answer, searches=("developer",), places=("London",), **more):
    web = Web(answer)
    return ReedSource(list(searches), "k", list(places), http_get=web, **more), web


class ReedTests(unittest.TestCase):
    def test_a_search(self):
        src, web = reed(lambda u: {"results": [hit(1), hit(2, minimumSalary=None, maximumSalary=None)], "totalResults": 2})
        a, b = src.collect(SINCE)
        q = {k: v[0] for k, v in parse_qs(urlsplit(web.urls[0]).query).items()}
        self.assertEqual((q["keywords"], q["locationName"]), ("developer", "London"))
        self.assertNotIn("minimumSalary", q)
        self.assertNotIn("postedByDirectEmployer", q)
        self.assertEqual((a.key, a.company, a.salary_max, a.currency, a.salary_period, a.jd_text), ("rd:1", "Sample Ledger", 70000.0, "GBP", "year", None))
        self.assertIn("near", a.flags)
        self.assertEqual((b.salary_min, b.salary_text), (None, ""))

    def test_small_pay_is_not_called_yearly(self):
        src, _ = reed(lambda u: {"results": [hit(1, minimumSalary=500, maximumSalary=600)], "totalResults": 1})
        self.assertEqual(src.collect(SINCE)[0].salary_period, "")

    def test_places_that_are_no_place(self):
        src, web = reed(lambda u: {"results": [], "totalResults": 0}, places=("Remote", "London", "Hybrid"))
        src.collect(SINCE)
        self.assertEqual([parse_qs(urlsplit(u).query).get("locationName") for u in web.urls], [["London"]])
        src, web = reed(lambda u: {"results": [hit(1)], "totalResults": 1}, places=("United Kingdom",))
        self.assertIn("near", src.collect(SINCE)[0].flags)
        self.assertNotIn("locationName", web.urls[0])

    def test_remote_jobs_from_everywhere(self):
        def answer(url):
            far = "locationName" not in url
            return {"totalResults": 3, "results": [hit(1, jobDescription="Fully remote role"), hit(2), hit(3, jobDescription="No remote working"),
                                                   hit(4, jobDescription="not a remote job")] if far else [hit(9)]}
        src, web = reed(answer, remote=True)
        jobs = {j.key: j for j in src.collect(SINCE)}
        self.assertEqual((sorted(jobs), len(web.urls)), (["rd:1", "rd:9"], 2))
        self.assertTrue(jobs["rd:1"].remote)
        self.assertNotIn("near", jobs["rd:1"].flags)
        self.assertIsNone(jobs["rd:9"].remote)

    def test_a_job_in_two_searches_is_there_once(self):
        src, _ = reed(lambda u: {"results": [hit(1)], "totalResults": 1}, searches=("a", "b"), places=("London", "Leeds"))
        self.assertEqual(len(src.collect(SINCE)), 1)

    def test_known_jobs_do_not_use_up_a_search(self):
        def answer(url):
            skip = int(parse_qs(urlsplit(url).query)["resultsToSkip"][0])
            return {"totalResults": 400, "results": [hit(skip + i) for i in range(100)]}
        src, web = reed(answer)
        self.assertEqual((len(src.collect(SINCE)), len(web.urls)), (50, 1))
        src, web = reed(answer)
        src.known = lambda key: int(key[3:]) < 170
        self.assertEqual([j.key for j in src.collect(SINCE)][:1], ["rd:170"])
        self.assertLessEqual(len(web.urls), 3)

    def test_there_is_an_end_to_the_requests(self):
        src, web = reed(lambda u: {"results": [], "totalResults": 0}, searches=[f"t{i}" for i in range(40)], places=("London", "Leeds"))
        src.collect(SINCE)
        self.assertEqual(len(web.urls), 60)
        self.assertRegex(src.errors[0], "60 requests")

    def test_a_date_when_reed_gives_one(self):
        src, _ = reed(lambda u: {"results": [hit(1, date="12/11/2026"), hit(2, date="12/12/2026"), hit(3, expirationDate="02/12/2020")], "totalResults": 3})
        (j,) = src.collect(SINCE)
        self.assertEqual((j.key, j.posted_at), ("rd:2", datetime(2026, 12, 12, tzinfo=UTC)))

    def test_only_employers_and_only_permanent(self):
        src, web = reed(lambda u: {"results": [], "totalResults": 0}, agencies=False, contracts=False)
        src.collect(SINCE)
        self.assertIn("postedByDirectEmployer=true", web.urls[0])
        self.assertIn("permanent=true", web.urls[0])

    def test_a_refused_key_stops_at_once(self):
        src, web = reed(lambda u: http_error(401), searches=("a", "b", "c"))
        with self.assertRaisesRegex(SourceError, "did not accept the key"):
            src.collect(SINCE)
        self.assertEqual(len(web.urls), 1)
        with self.assertRaisesRegex(SourceError, "no Reed key"):
            ReedSource(["a"], "", [], http_get=web).collect(SINCE)

    def test_too_many_requests_keep_what_was_found(self):
        answers = [{"results": [hit(1)], "totalResults": 1}, http_error(429)]
        src, web = reed(lambda u: answers.pop(0), searches=("a", "b", "c"))
        self.assertEqual(len(src.collect(SINCE)), 1)
        self.assertRegex(src.errors[0], "too many requests")
        self.assertIsNone(src.fetch_jd(src_job()))       # and no more are sent
        self.assertEqual(len(web.urls), 2)

    def test_the_description(self):
        src, web = reed(lambda u: {"jobId": 5, "jobTitle": "Developer", "jobDescription": "<p>All of it.</p>", "salaryType": "per day", "contractType": "Contract",
                                   "minimumSalary": 500, "maximumSalary": 600, "currency": "GBP"})
        got = src.fetch_jd(src_job())
        self.assertEqual(web.urls, ["https://www.reed.co.uk/api/1.0/jobs/5"])
        self.assertIn("All of it.", got.text)
        self.assertIn("500 to 600 GBP per day", got.text)
        self.assertFalse(reed(lambda u: {"jobId": 0, "jobTitle": None, "jobDescription": None})[0].fetch_jd(src_job()).open)
        self.assertFalse(reed(lambda u: {"jobId": 5, "jobTitle": "x", "jobDescription": "<p>y</p>", "expirationDate": "01/01/2020"})[0].fetch_jd(src_job()).open)
        self.assertIsNone(reed(lambda u: {"jobId": 5, "jobTitle": "x", "jobDescription": " "})[0].fetch_jd(src_job()))

    def test_the_key_is_sent_to_reed_and_nowhere_else(self):
        seen = []

        class Opener:
            def __call__(self, request, timeout):
                seen.append(request)
                return io.BytesIO(b"{}")
        http_for("my-key", opener=Opener())("https://www.reed.co.uk/api/1.0/search?keywords=x")
        self.assertEqual(seen[0].get_header("Authorization"), "Basic " + base64.b64encode(b"my-key:").decode())
        self.assertNotIn("my-key", seen[0].full_url)
        with self.assertRaises(ValueError):
            http_for("my-key", opener=Opener())("https://example.com/x")
        self.assertEqual(len(seen), 1)

    def test_a_redirect_is_not_followed(self):
        from jobinthebag.sources.reed import _Stay
        self.assertIsNone(_Stay().redirect_request(None, None, 302, "Found", {}, "https://example.com"))


def src_job():
    from jobinthebag.models import RawJob
    return RawJob(key="rd:5", source="reed", company="A", role="B")


class BuildTests(unittest.TestCase):
    def test_the_new_names(self):
        got = build_sources({"workable": {"boards": ["a"]}, "smartrecruiters": {"boards": ["b"]}, "recruitee": {"boards": ["c"]},
                             "reed": {"enabled": True, "searches": ["developer"]}}, ".", http_get=Web(lambda u: {}))
        self.assertEqual([s.name for s in got], ["workable", "smartrecruiters", "recruitee", "reed"])
        self.assertEqual(build_sources({"reed": {"enabled": False, "searches": ["x"]}}, "."), [])


if __name__ == "__main__":
    unittest.main()
