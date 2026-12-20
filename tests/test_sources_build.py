import tempfile
import unittest
import urllib.request
from pathlib import Path

from jobinthebag.sources import build_sources
from jobinthebag.sources.ashby import AshbySource
from jobinthebag.sources.base import SourceError
from jobinthebag.sources.email_alerts import EmailAlertsSource
from jobinthebag.sources.greenhouse import GreenhouseSource
from jobinthebag.sources.http import USER_AGENT, PoliteHttp
from jobinthebag.sources.lever import LeverSource


class BuildSourcesTests(unittest.TestCase):
    home = Path(tempfile.gettempdir())

    def names(self, settings):
        return [s.name for s in build_sources(settings, self.home, http_get=lambda u: b"")]

    def test_empty_and_missing_tables_are_off(self):
        self.assertEqual(self.names({}), [])
        self.assertEqual(self.names({"greenhouse": {}, "lever": {"boards": []}, "email_alerts": {}}), [])

    def test_enabled_sources(self):
        settings = {
            "email_alerts": {"enabled": True, "mode": "agent", "senders": ["jobalerts-noreply@linkedin.com"]},
            "greenhouse": {"boards": ["examplecorp"]},
            "lever": {"boards": ["sampleworks"]},
            "ashby": {"boards": ["demo-labs"]},
        }
        sources = build_sources(settings, self.home)
        self.assertEqual([type(s) for s in sources],
                         [EmailAlertsSource, GreenhouseSource, LeverSource, AshbySource])
        self.assertEqual(sources[0].senders, ["jobalerts-noreply@linkedin.com"])
        self.assertEqual(sources[0].mode, "agent")
        self.assertEqual(sources[1].boards, ["examplecorp"])

    def test_http_get_is_injected(self):
        def fake(url):
            return b"{}"
        (src,) = build_sources({"ashby": {"boards": ["x"]}}, self.home, http_get=fake)
        self.assertIs(src.http_get, fake)

    def test_enabled_false(self):
        self.assertEqual(self.names({"email_alerts": {"enabled": False, "mode": "dir"}}), [])

    def test_unknown_source_raises(self):
        with self.assertRaises(SourceError) as cm:
            build_sources({"monster": {"boards": ["x"]}}, self.home)
        self.assertIn("monster", str(cm.exception))

    def test_bad_values_raise(self):
        for settings in ({"email_alerts": {"mode": "magic"}},
                         {"greenhouse": {"boards": "examplecorp"}},
                         {"email_alerts": {"senders": "a@b.c"}}):
            with self.assertRaises(SourceError):
                build_sources(settings, self.home)


class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PoliteHttpTests(unittest.TestCase):
    def make(self):
        self.calls, self.sleeps, self.now = [], [], [0.0]

        def opener(request, timeout):
            self.calls.append((request, timeout))
            return _Response(b"ok")
        return PoliteHttp(opener=opener, clock=lambda: self.now[0], sleep=self.sleeps.append)

    def test_user_agent_timeout_and_body(self):
        get = self.make()
        self.assertEqual(get("https://api.example.com/x"), b"ok")
        request, timeout = self.calls[0]
        self.assertIsInstance(request, urllib.request.Request)
        self.assertEqual(request.get_header("User-agent"), USER_AGENT)
        self.assertRegex(USER_AGENT, r"^jobinthebag/\S+$")
        self.assertEqual(timeout, 20)

    def test_one_second_gap_per_host(self):
        get = self.make()
        get("https://a.example.com/1")
        self.now[0] = 0.25
        get("https://a.example.com/2")
        self.assertEqual(self.sleeps, [0.75])
        get("https://b.example.com/1")  # a different host is not delayed
        self.assertEqual(self.sleeps, [0.75])

    def test_accept_header_default_and_override(self):
        self.make()("https://a.example.com/1")
        self.assertEqual(self.calls[0][0].get_header("Accept"), "application/json")
        calls = []
        html_get = PoliteHttp(opener=lambda r, timeout: calls.append(r) or _Response(b"<p/>"),
                              accept="text/html")
        html_get("https://a.example.com/2")
        self.assertEqual(calls[0].get_header("Accept"), "text/html")

    def test_no_sleep_when_gap_already_passed(self):
        get = self.make()
        get("https://a.example.com/1")
        self.now[0] = 5.0
        get("https://a.example.com/2")
        self.assertEqual(self.sleeps, [])


if __name__ == "__main__":
    unittest.main()
