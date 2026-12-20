import io
import json
import sqlite3
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobinthebag import db
from jobinthebag.jd.base import Blocked
from jobinthebag.jd.boards import BoardsResolver, board_tokens

FIX = Path(__file__).parent / "fixtures" / "sources"
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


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
        raise http_error(404)


def http_error(code):
    e = urllib.error.HTTPError("https://example.com", code, "x", {}, io.BytesIO(b""))
    e.close()   # raised later as an exception only; keeps the test run free of ResourceWarnings
    return e


def job(company, role, key="li:1"):
    return {"key": key, "company": company, "role": role}


class TokenTests(unittest.TestCase):
    def test_tokens_from_company(self):
        self.assertEqual(board_tokens("Sample Ledger Ltd"), ["sampleledger", "sample-ledger"])
        self.assertEqual(board_tokens("Sample AI"), ["sampleai", "sample-ai", "sample"])
        self.assertEqual(board_tokens("Examplecorp"), ["examplecorp"])
        self.assertEqual(board_tokens("Demo Labs"), ["demolabs", "demo-labs", "demo"])
        self.assertEqual(board_tokens(""), [])
        for name in ("A B C D E F", "Big & Small Co. Limited", "Café Ünïcode AI Labs"):
            tokens = board_tokens(name)
            self.assertEqual(len(tokens), len(set(tokens)))
            self.assertLessEqual(len(tokens), 4)


class BoardsResolverTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)

    def resolver(self, http, now=NOW):
        return BoardsResolver(self.conn, http, now)

    def test_applies_to_jobs_with_a_company(self):
        r = self.resolver(FakeHttp({}))
        self.assertTrue(r.applies(job("Examplecorp", "x")))
        self.assertFalse(r.applies(job("", "x")))

    def test_finds_matching_posting(self):
        http = FakeHttp({"boards-api.greenhouse.io/v1/boards/examplecorp/": (FIX / "greenhouse.json").read_bytes()})
        result = self.resolver(http).resolve(job("Examplecorp", "Senior Backend Engineer"))
        self.assertIsNotNone(result)
        self.assertTrue(result.open)
        self.assertGreater(len(result.text), 20)
        row = db.get_board(self.conn, "examplecorp")
        self.assertEqual((row["kind"], row["token"]), ("greenhouse", "examplecorp"))

    def test_lever_and_ashby_are_tried_after_greenhouse(self):
        http = FakeHttp({"api.lever.co/v0/postings/sampleworks": (FIX / "lever.json").read_bytes()})
        result = self.resolver(http).resolve(job("Sampleworks", "Senior Full-Stack Engineer"))
        self.assertIsNotNone(result)
        self.assertEqual(db.get_board(self.conn, "sampleworks")["kind"], "lever")
        self.assertIn("greenhouse", http.urls[0])

        http = FakeHttp({"api.ashbyhq.com/posting-api/job-board/demo-labs": (FIX / "ashby.json").read_bytes()})
        result = self.resolver(http).resolve(job("Demo Labs", "Founding Engineer"))
        self.assertIsNotNone(result)
        self.assertEqual(db.get_board(self.conn, "demolabs")["token"], "demo-labs")

    def test_board_without_match_returns_none(self):
        http = FakeHttp({"/boards/examplecorp/": (FIX / "greenhouse.json").read_bytes()})
        self.assertIsNone(self.resolver(http).resolve(job("Examplecorp", "Chief Banana Officer")))
        self.assertEqual(db.get_board(self.conn, "examplecorp")["kind"], "greenhouse")

    def test_cached_miss_skips_lookup(self):
        http = FakeHttp({})
        self.assertIsNone(self.resolver(http).resolve(job("Nowhere Ltd", "Engineer")))
        self.assertEqual(db.get_board(self.conn, "nowhere")["kind"], "")
        first = len(http.urls)
        self.assertGreater(first, 0)
        self.assertIsNone(self.resolver(http, NOW + timedelta(days=13)).resolve(job("Nowhere Ltd", "Engineer")))
        self.assertEqual(len(http.urls), first)
        self.resolver(http, NOW + timedelta(days=15)).resolve(job("Nowhere Ltd", "Engineer"))
        self.assertGreater(len(http.urls), first)

    def test_cached_hit_uses_only_that_board(self):
        body = (FIX / "lever.json").read_bytes()
        self.resolver(FakeHttp({"api.lever.co/v0/postings/sampleworks": body})).resolve(
            job("Sampleworks", "Platform Engineer"))
        http = FakeHttp({"api.lever.co/v0/postings/sampleworks": body})
        self.assertIsNotNone(self.resolver(http).resolve(job("Sampleworks", "Senior Full-Stack Engineer")))
        self.assertEqual(len(http.urls), 1)
        self.assertIn("api.lever.co", http.urls[0])

    def test_a_board_that_is_gone_is_looked_up_again(self):
        self.resolver(FakeHttp({"greenhouse.io/v1/boards/sampleworks/": (FIX / "greenhouse.json").read_bytes()})).resolve(
            job("Sampleworks", "Engineer"))
        self.assertEqual(db.get_board(self.conn, "sampleworks")["kind"], "greenhouse")
        http = FakeHttp({"api.lever.co/v0/postings/sampleworks": (FIX / "lever.json").read_bytes()})   # it moved
        self.assertIsNotNone(self.resolver(http).resolve(job("Sampleworks", "Senior Full-Stack Engineer")))
        self.assertEqual(db.get_board(self.conn, "sampleworks")["kind"], "lever")

    def test_a_board_that_is_gone_for_good_becomes_a_miss(self):
        db.set_board(self.conn, "sampleworks", "greenhouse", "sampleworks", NOW)
        http = FakeHttp({})
        self.assertIsNone(self.resolver(http).resolve(job("Sampleworks", "Engineer")))
        self.assertEqual(db.get_board(self.conn, "sampleworks")["kind"], "")
        first = len(http.urls)
        self.assertIsNone(self.resolver(http).resolve(job("Sampleworks", "Engineer")))
        self.assertEqual(len(http.urls), first)

    def test_a_known_board_with_a_temporary_failure_is_kept(self):
        db.set_board(self.conn, "sampleworks", "greenhouse", "sampleworks", NOW)
        http = FakeHttp({"greenhouse": http_error(503)})
        self.assertIsNone(self.resolver(http).resolve(job("Sampleworks", "Engineer")))
        self.assertEqual(len(http.urls), 1)
        self.assertEqual(db.get_board(self.conn, "sampleworks")["kind"], "greenhouse")

    def test_not_found_and_bad_json_are_cached_misses(self):
        http = FakeHttp({"greenhouse": http_error(404), "lever": b"<html>not json</html>",
                         "ashby": b'{"unexpected": true}'})
        self.assertIsNone(self.resolver(http).resolve(job("Examplecorp", "Senior Backend Engineer")))
        self.assertEqual(db.get_board(self.conn, "examplecorp")["kind"], "")

    def test_lever_object_instead_of_list_is_not_a_board(self):
        http = FakeHttp({"api.lever.co": b'{"ok": false, "error": "Document not found"}'})
        self.assertIsNone(self.resolver(http).resolve(job("Examplecorp", "Engineer")))
        self.assertEqual(db.get_board(self.conn, "examplecorp")["kind"], "")

    def test_transient_errors_are_not_cached(self):
        http = FakeHttp({"greenhouse": http_error(503), "lever": OSError("timed out")})
        self.assertIsNone(self.resolver(http).resolve(job("Examplecorp", "Senior Backend Engineer")))
        self.assertIsNone(db.get_board(self.conn, "examplecorp"))

    def test_rate_limit_blocks_the_resolver(self):
        with self.assertRaises(Blocked):
            self.resolver(FakeHttp({"greenhouse": http_error(429)})).resolve(job("Examplecorp", "Engineer"))
        self.assertIsNone(db.get_board(self.conn, "examplecorp"))

    def test_fallback_token_needs_the_company_name_to_match(self):
        posting = {"id": 1, "title": "Senior Engineer", "company_name": "Sample Hill Partners",
                   "content": "<p>" + "A long description of the role. " * 20 + "</p>",
                   "location": {"name": "London"}, "absolute_url": "https://x", "first_published": None,
                   "updated_at": None}
        body = json.dumps({"jobs": [posting]}).encode()
        http = FakeHttp({"/boards/sample/": body})
        self.assertIsNone(self.resolver(http).resolve(job("Sample AI", "Senior Engineer")))
        self.assertNotEqual((db.get_board(self.conn, "sampleai") or {"kind": ""})["kind"], "greenhouse")

        posting["company_name"] = "Sample AI"
        self.conn.execute("DELETE FROM boards")
        http = FakeHttp({"/boards/sample/": json.dumps({"jobs": [posting]}).encode()})
        self.assertIsNotNone(self.resolver(http).resolve(job("Sample AI", "Senior Engineer")))
        self.assertEqual(db.get_board(self.conn, "sampleai")["token"], "sample")


class MigrationTests(unittest.TestCase):
    def test_version_2_database_migrates_to_3(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        db.migrate(conn, {k: v for k, v in db.MIGRATIONS.items() if k <= 2})
        conn.execute("INSERT INTO jobs (key, source, found_at, status, updated_at) "
                     "VALUES ('li:1', 'email_alerts', 'x', 'queued', 'x')")
        conn.commit()
        self.assertEqual(db.migrate(conn), max(db.MIGRATIONS))
        self.assertEqual(conn.execute("SELECT jd_tried_at FROM jobs").fetchone()[0], "")
        db.set_board(conn, "examplecorp", "greenhouse", "examplecorp", NOW)
        self.assertEqual(db.get_board(conn, "examplecorp")["checked_at"], db.iso(NOW))
        db.set_board(conn, "examplecorp", "", "", NOW)   # replaces, does not duplicate
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM boards").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()


class BuildChainTests(unittest.TestCase):
    def test_engine_resolvers_in_chain_order_without_browser(self):
        from jobinthebag import config
        from jobinthebag.jd import build_chain
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        profile = config.parse_profile({"jd": {"chain": ["browser", "boards"]}})
        chain = build_chain(profile, Path("."), conn, FakeHttp({}), now=NOW)
        self.assertEqual([r.name for r in chain], ["boards"])
        self.assertEqual(build_chain(config.parse_profile({"jd": {"chain": ["browser"]}}), Path("."), conn,
                                     FakeHttp({}), now=NOW), [])
        profile = config.parse_profile({"jd": {"chain": ["linkedin", "boards", "browser"],
                                               "linkedin": {"max_per_run": 7}}})
        chain = build_chain(profile, Path("."), conn, FakeHttp({}), now=NOW)
        self.assertEqual([r.name for r in chain], ["linkedin", "boards"])
        self.assertEqual(chain[0].max_per_run, 7)

    def test_linkedin_gets_its_own_polite_html_client(self):
        from jobinthebag import config
        from jobinthebag.jd import build_chain
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        profile = config.parse_profile({"jd": {"chain": ["linkedin"], "linkedin": {"gap_seconds": 4}}})
        http = build_chain(profile, Path("."), conn, now=NOW)[0].http_get
        self.assertEqual((http._gap, http._accept), (4, "text/html"))
