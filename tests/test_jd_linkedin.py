import io
import unittest
import urllib.error
from pathlib import Path

from jobinthebag.jd.base import Blocked
from jobinthebag.jd.linkedin import LinkedInResolver

FIX = Path(__file__).parent / "fixtures" / "jd"
VIEW = "https://www.linkedin.com/jobs/view/{}/"


def page(name):
    return (FIX / name).read_bytes()


def http_error(code):
    e = urllib.error.HTTPError("https://www.linkedin.com/x", code, "x", {}, io.BytesIO(b""))
    e.close()   # raised later as an exception only; keeps the test run free of ResourceWarnings
    return e


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.urls = routes, []

    def __call__(self, url):
        self.urls.append(url)
        result = self.routes[url]
        if isinstance(result, Exception):
            raise result
        return result


def job(n):
    return {"key": f"li:{n}", "company": "Examplecorp", "role": "Senior .NET Engineer"}


class LinkedInResolverTests(unittest.TestCase):
    def make(self, routes, max_per_run=30):
        self.http = FakeHttp({VIEW.format(k): v for k, v in routes.items()})
        return LinkedInResolver(self.http, max_per_run)

    def test_applies_only_to_li_keys(self):
        r = self.make({})
        self.assertTrue(r.applies({"key": "li:123"}))
        self.assertFalse(r.applies({"key": "gh:x:1"}))
        self.assertEqual(r.name, "linkedin")

    def test_fetches_view_url_and_returns_jd(self):
        result = self.make({123: page("linkedin_job.html")}).resolve(job(123))
        self.assertEqual(self.http.urls, [VIEW.format(123)])
        self.assertTrue(result.open)
        self.assertIn("Azure Functions and Azure Service Bus", result.text)
        self.assertIn("Kafka is a plus", result.text)
        self.assertNotIn("Similar jobs", result.text)
        self.assertNotIn("People", result.text)

    def test_closed_posting(self):
        result = self.make({1: page("linkedin_closed.html")}).resolve(job(1))
        self.assertFalse(result.open)

    def test_404_closes_and_continues(self):
        r = self.make({1: http_error(404), 2: page("linkedin_job.html")})
        self.assertFalse(r.resolve(job(1)).open)
        self.assertTrue(r.resolve(job(2)).open)
        r = self.make({1: http_error(410)})
        self.assertFalse(r.resolve(job(1)).open)

    def test_429_blocks(self):
        with self.assertRaises(Blocked):
            self.make({1: http_error(429)}).resolve(job(1))

    def test_login_wall_blocks(self):
        with self.assertRaises(Blocked):
            self.make({1: page("linkedin_login.html")}).resolve(job(1))

    def test_three_empty_pages_block(self):
        r = self.make({1: page("linkedin_empty.html"), 2: page("linkedin_empty.html"),
                       3: page("linkedin_job.html"), 4: page("linkedin_empty.html"),
                       5: page("linkedin_empty.html"), 6: page("linkedin_empty.html")})
        self.assertIsNone(r.resolve(job(1)))
        self.assertIsNone(r.resolve(job(2)))
        self.assertIsNotNone(r.resolve(job(3)))       # a good page resets the count
        self.assertIsNone(r.resolve(job(4)))
        self.assertIsNone(r.resolve(job(5)))
        with self.assertRaises(Blocked):
            r.resolve(job(6))

    def test_bot_block_codes_block(self):
        for code in (999, 403):
            with self.subTest(code=code), self.assertRaises(Blocked):
                self.make({1: http_error(code)}).resolve(job(1))

    def test_errors_in_a_row_block(self):
        r = self.make({1: http_error(503), 2: OSError("timed out"), 3: http_error(500)})
        self.assertIsNone(r.resolve(job(1)))
        self.assertIsNone(r.resolve(job(2)))
        with self.assertRaises(Blocked):
            r.resolve(job(3))

    def test_snapshot_and_restore(self):
        r = self.make({1: page("linkedin_empty.html"), 2: page("linkedin_empty.html")}, max_per_run=5)
        r.resolve(job(1))
        r.resolve(job(2))
        again = self.make({3: page("linkedin_empty.html")}, max_per_run=5)
        again.restore(r.snapshot())
        self.assertEqual(again.snapshot(), {"requests": 2, "empty_in_a_row": 2})
        with self.assertRaises(Blocked):
            again.resolve(job(3))
        capped = self.make({}, max_per_run=2)
        capped.restore({"requests": 2})
        self.assertIsNone(capped.resolve(job(9)))
        self.assertEqual(self.http.urls, [])

    def test_5xx_and_network_error_give_none(self):
        r = self.make({1: http_error(503), 2: OSError("timed out"), 3: page("linkedin_job.html")})
        self.assertIsNone(r.resolve(job(1)))
        self.assertIsNone(r.resolve(job(2)))
        self.assertIsNotNone(r.resolve(job(3)))

    def test_max_per_run(self):
        r = self.make({1: page("linkedin_job.html"), 2: page("linkedin_job.html"),
                       3: page("linkedin_job.html")}, max_per_run=2)
        r.resolve(job(1))
        r.resolve(job(2))
        self.assertIsNone(r.resolve(job(3)))
        self.assertEqual(len(self.http.urls), 2)

    def test_bad_key_is_none_without_a_request(self):
        r = self.make({})
        self.assertIsNone(r.resolve({"key": "li:abc"}))
        self.assertEqual(self.http.urls, [])


if __name__ == "__main__":
    unittest.main()
