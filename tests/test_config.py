import tempfile
import tomllib
import unittest
from pathlib import Path

from jobinthebag import config
from jobinthebag.errors import ProfileError

ROOT = Path(__file__).resolve().parent.parent


class ConfigTests(unittest.TestCase):
    def test_defaults_match_example_file(self):
        example = tomllib.loads((ROOT / "src" / "jobinthebag" / "data" / "profile.example.toml").read_text(encoding="utf-8"))
        from_file = config.parse_profile(example)
        defaults = config.parse_profile({})
        self.assertEqual(from_file.search, defaults.search)
        self.assertEqual(from_file.thresholds, defaults.thresholds)
        self.assertEqual(from_file.limits, defaults.limits)
        self.assertEqual(from_file.tracks, defaults.tracks)
        self.assertEqual(from_file.sources, defaults.sources)
        self.assertEqual(from_file.candidate, defaults.candidate)
        self.assertEqual(from_file.costs, defaults.costs)
        self.assertEqual(from_file.stats, defaults.stats)
        self.assertEqual(from_file.warnings, [])

    def test_shipped_defaults_are_neutral(self):
        d = config.parse_profile({})
        s = d.search
        self.assertEqual((s.locations, s.remote_countries, s.salary_floor, s.currency),
                         (["Remote"], [], 0.0, "USD"))
        self.assertEqual(s.exclude_languages, [])
        self.assertEqual(s.stack_words, ["python", "typescript", "java", "go", "react", "cloud", "data", "ai"])
        self.assertEqual([(t.name, t.label, t.resume) for t in d.tracks],
                         [("main", "Software engineer", "tracks/main.txt")])
        text = (ROOT / "src" / "jobinthebag" / "data" / "profile.example.toml").read_text(encoding="utf-8")
        for word in ("London", "GBP", ".NET", "Angular", "Client-facing", "United Kingdom"):
            self.assertNotIn(word, text)
        self.assertEqual(d.sources["email_alerts"]["mode"], "agent")

    def test_override_and_raw_sources(self):
        p = config.parse_profile({"search": {"salary_floor": 90000, "locations": ["Paris"]},
                                  "sources": {"greenhouse": {"boards": ["examplecorp"]}}})
        self.assertEqual(p.search.salary_floor, 90000.0)
        self.assertEqual(p.search.locations, ["Paris"])
        self.assertEqual(p.sources, {"greenhouse": {"boards": ["examplecorp"]}})

    def test_unknown_keys_are_warnings(self):
        p = config.parse_profile({"search": {"colour": "red"}, "extra": {}, "tracks": [
            {"name": "A", "resume": "a.txt", "mood": 1}]})
        self.assertEqual(len(p.warnings), 3)
        self.assertTrue(any("search.colour" in w for w in p.warnings))

    def test_wrong_types_are_errors(self):
        with self.assertRaises(ProfileError) as cm:
            config.parse_profile({"search": {"remote_ok": "yes", "locations": "London"},
                                  "limits": {"fetch_per_run": 0}, "thresholds": {"shortlist": 120}})
        msg = str(cm.exception)
        for part in ("search.remote_ok", "search.locations", "limits.fetch_per_run", "thresholds.shortlist"):
            self.assertIn(part, msg)

    def test_bool_is_not_a_number(self):
        with self.assertRaises(ProfileError):
            config.parse_profile({"limits": {"fetch_per_run": True}})

    def test_tracks_validation(self):
        with self.assertRaises(ProfileError):
            config.parse_profile({"tracks": [{"name": "A"}]})
        with self.assertRaises(ProfileError):
            config.parse_profile({"tracks": [{"name": "A", "resume": "x"}, {"name": "A", "resume": "y"}]})
        p = config.parse_profile({"tracks": [{"name": "Z", "resume": "z.txt"}]})
        self.assertEqual(p.tracks[0].label, "Z")

    def test_email_mode(self):
        with self.assertRaises(ProfileError):
            config.parse_profile({"sources": {"email_alerts": {"mode": "magic"}}})
        for mode in ("agent", "dir"):
            config.parse_profile({"sources": {"email_alerts": {"mode": mode}}})

    def imap(self, **kw):
        settings = {"mode": "imap", "senders": ["jobalerts-noreply@linkedin.com"], "imap_user": "me@example.com",
                    "imap_password_env": "JOBINTHEBAG_IMAP_PASSWORD", **kw}
        return config.parse_profile({"sources": {"email_alerts": settings}})

    def imap_error(self, **kw):
        with self.assertRaises(ProfileError) as cm:
            self.imap(**kw)
        return str(cm.exception)

    def test_imap_settings(self):
        p = self.imap()
        self.assertEqual(p.sources["email_alerts"]["mode"], "imap")
        self.imap(imap_host="mail.example.org", imap_folder="[Gmail]/All Mail")
        self.assertIn("imap_user", self.imap_error(imap_user=""))
        self.assertIn("imap_password_env", self.imap_error(imap_password_env=""))
        self.assertIn("senders", self.imap_error(senders=[]))
        self.assertIn("imap_host", self.imap_error(imap_host="bad host;x"))
        self.assertIn("imap_folder", self.imap_error(imap_folder=""))
        self.assertIn("must be text", self.imap_error(imap_user=5))

    def test_imap_password_is_never_stored_or_echoed(self):
        secret = "abcd efgh ijkl mnop"
        msg = self.imap_error(imap_password_env=secret)
        self.assertIn("NAME of an environment variable", msg)
        self.assertNotIn(secret, msg)
        msg = self.imap_error(imap_password=secret)
        self.assertIn("never store a password", msg)
        self.assertNotIn(secret, msg)

    def test_imap_senders_must_be_plain_addresses(self):
        self.assertIn("senders", self.imap_error(senders=["a@example.com FROM x"]))
        self.assertIn("senders", self.imap_error(senders=['a"b@example.com']))

    def test_imap_settings_are_only_checked_in_imap_mode(self):
        config.parse_profile({"sources": {"email_alerts": {"mode": "agent", "imap_user": ""}}})

    def test_load_profile_and_paths(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            with self.assertRaises(ProfileError):
                config.load_profile(home)
            (home / "profile.toml").write_text("[search\n", encoding="utf-8")
            with self.assertRaises(ProfileError):
                config.load_profile(home)
            (home / "profile.toml").write_text('[candidate]\nname = "Pat Sample"\n', encoding="utf-8")
            self.assertEqual(config.load_profile(home).candidate.name, "Pat Sample")
            self.assertEqual(config.db_path(home), home / "jobinthebag.db")
            self.assertEqual(config.jd_dir(home), home / "cache" / "jd")
            self.assertEqual(config.inbox_dir(home), home / "inbox")
            self.assertEqual(config.work_dir(home), home / "work")

    def test_key_safe_keeps_normal_keys_readable(self):
        self.assertEqual(config.key_safe("li:1000000001"), "li_1000000001")
        self.assertEqual(config.key_safe("gh:examplecorp:12345"), "gh_examplecorp_12345")
        self.assertEqual(config.key_safe("mn:ab12cd34ef"), "mn_ab12cd34ef")

    def test_key_safe_names_stay_inside_their_folder(self):
        hostile = ["../../../escaped", "..", ".", "a/b", "a\\b", "gh:b:12?34", "C:\\Windows\\x", "con", "NUL.txt",
                   "x" * 400, "", "   ", "..\\..\\y", "k\x00ey", "a:b/../../c", "\u202eevil", "~/x", "-rf"]
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "home"
            for key in hostile:
                name = config.key_safe(key)
                self.assertRegex(name, r"^[A-Za-z0-9._-]+$", key)
                self.assertNotIn("..", name, key)
                self.assertFalse(name.startswith((".", "-")), key)
                self.assertLessEqual(len(name), 100)
                for folder in (config.jd_dir(home), config.work_dir(home), config.out_dir(home)):
                    self.assertEqual((folder / (name + ".txt")).resolve().parent, folder.resolve(), key)
                self.assertEqual(config.job_work_dir(home, key).resolve().parent, config.work_dir(home).resolve())
                self.assertEqual(config.job_out_dir(home, key).resolve().parent, config.out_dir(home).resolve())

    def test_key_safe_does_not_collide(self):
        names = {config.key_safe(k) for k in ("a/b", "a_b", "a?b", "a*b", "a:b", "../a", "..a")}
        self.assertEqual(len(names), 6)    # "a_b" and "a:b" share a name, as they always have

    def test_run_section(self):
        self.assertEqual(config.parse_profile({}).run.stale_hours, 12)
        self.assertEqual(config.parse_profile({"run": {"stale_hours": 3}}).run.stale_hours, 3)
        with self.assertRaises(ProfileError):
            config.parse_profile({"run": {"stale_hours": 0}})

    def test_home_env(self):
        import os
        old = os.environ.get("JOBINTHEBAG_HOME")
        try:
            os.environ["JOBINTHEBAG_HOME"] = "somewhere"
            self.assertEqual(config.get_home(), Path("somewhere"))
        finally:
            if old is None:
                os.environ.pop("JOBINTHEBAG_HOME")
            else:
                os.environ["JOBINTHEBAG_HOME"] = old

    # -- [jd] chain

    def test_export_file_name(self):
        self.assertEqual(config.parse_profile({}).export.file_name, "")
        self.assertEqual(config.parse_profile({"export": {"file_name": "JaneQDoe_Resume"}}).export.file_name,
                         "JaneQDoe_Resume")
        with self.assertRaises(ProfileError):
            config.parse_profile({"export": {"file_name": 5}})

    def test_jd_defaults(self):
        jd = config.parse_profile({}).jd
        self.assertEqual(jd.chain, ["boards"])   # reading public job pages is opt-in
        self.assertEqual(jd.linkedin["gap_seconds"], 3)
        self.assertEqual(jd.linkedin["max_per_run"], 30)
        self.assertEqual(jd.browser["max_per_run"], 15)
        self.assertEqual(jd.browser["gap_seconds"], 20)

    def test_the_example_profile_reads_no_public_job_pages(self):
        text = (Path(config.__file__).parent / "data" / "profile.example.toml").read_text(encoding="utf-8")
        self.assertEqual(config.parse_profile(tomllib.loads(text)).jd.chain, ["boards"])

    def test_jd_browser_gap_seconds(self):
        jd = config.parse_profile({"jd": {"browser": {"gap_seconds": 30}}}).jd
        self.assertEqual(jd.browser["gap_seconds"], 30)
        with self.assertRaises(ProfileError):
            config.parse_profile({"jd": {"browser": {"gap_seconds": 0}}})

    def test_jd_chain_and_tables(self):
        jd = config.parse_profile({"jd": {"chain": ["linkedin"],
                                          "linkedin": {"max_per_run": 5, "gap_seconds": 2}}}).jd
        self.assertEqual(jd.chain, ["linkedin"])
        self.assertEqual(jd.linkedin["max_per_run"], 5)
        self.assertEqual(jd.linkedin["gap_seconds"], 2)
        self.assertEqual(jd.browser["max_per_run"], 15)

    def test_jd_unknown_resolver_rejected(self):
        with self.assertRaises(ProfileError) as cm:
            config.parse_profile({"jd": {"chain": ["boards", "jsearch"]}})
        self.assertIn("jd.chain", str(cm.exception))
        self.assertIn("boards, linkedin, browser", str(cm.exception))

    def test_jd_bad_numbers_rejected(self):
        for bad in ({"linkedin": {"gap_seconds": 0}}, {"browser": {"max_per_run": 0}},
                    {"linkedin": {"max_per_run": True}}, {"chain": ["boards", "boards"]},
                    {"chain": "boards"}, {"linkedin": "x"}):
            with self.subTest(bad=bad), self.assertRaises(ProfileError):
                config.parse_profile({"jd": bad})


if __name__ == "__main__":
    unittest.main()
