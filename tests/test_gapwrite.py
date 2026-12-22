"""Writing gap interview answers into facts.toml and bullets.toml: checked, add-only and restorable."""
import json
import tempfile
import tomllib
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from jobinthebag import gapwrite
from jobinthebag.errors import JobInTheBagError
from jobinthebag.resume import model
from tests.resume_fixtures import copy_home

NOW = datetime(2026, 12, 17, 9, 30, 5, tzinfo=UTC)
RXJS = {"name": "RxJS", "roles": ["Examplecorp"], "depth": "strong"}


def bullet(text="Built live search in Angular with RxJS streams.", role="Examplecorp", skills=("RxJS",),
           tracks=("A",)):
    return {"role": role, "text": text, "skills": list(skills), "tracks": list(tracks)}


class GapWriteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = copy_home(Path(self.tmp.name))
        self.facts_file = self.home / "facts.toml"
        self.bullets_file = self.home / "bullets.toml"

    def write(self, answer, topic="RxJS"):
        return gapwrite.write_yes(self.home, answer, NOW, topic)

    def facts(self):
        return model.load_facts(self.facts_file)

    def bullets(self):
        return model.load_bullets(self.bullets_file)

    def snapshot(self):
        return self.facts_file.read_bytes(), self.bullets_file.read_bytes()

    def test_new_skill_appended_and_loads(self):
        before = self.facts_file.read_text(encoding="utf-8")
        out = self.write({"skill": RXJS})
        self.assertEqual(out["skill"], "RxJS")
        sk = self.facts().skills["RxJS"]
        self.assertEqual((sk.depth, sk.roles), ("strong", ["Examplecorp"]))
        self.assertTrue(self.facts_file.read_text(encoding="utf-8").startswith(before))

    def test_quoted_names_round_trip(self):
        for name in ("C#2", "Node.js", 'a"b\\c'):
            self.write({"skill": {"name": name, "roles": ["Testco"], "depth": "working"}}, topic=name)
            self.assertIn(name, self.facts().skills)

    def test_existing_skill_gets_roles_only(self):
        out = self.write({"skill": {"name": "redis", "roles": ["Testco"], "depth": "strong"}}, topic="Redis")
        self.assertEqual(out["roles_added"], ["Testco"])
        sk = self.facts().skills["Redis"]
        self.assertEqual((sk.depth, sk.roles, sk.depth_by_role), ("strong", ["Examplecorp", "Testco"], {}))

    def test_existing_skill_different_depth_uses_depth_by_role(self):
        self.write({"skill": {"name": "Redis", "roles": ["Testco"], "depth": "working"}}, topic="Redis")
        sk = self.facts().skills["Redis"]
        self.assertEqual(sk.depth, "strong")
        self.assertEqual(sk.depth_by_role, {"Testco": "working"})
        self.write({"skill": {"name": "Redis", "roles": ["Samplesoft"], "depth": "working"}}, topic="Redis")
        self.assertEqual(self.facts().skills["Redis"].depth_by_role, {"Testco": "working", "Samplesoft": "working"})

    def test_existing_skill_new_aliases_refused(self):
        before = self.snapshot()
        with self.assertRaises(JobInTheBagError):
            self.write({"skill": {"name": "Redis", "roles": ["Testco"], "depth": "strong", "aliases": ["RedisDB"]}})
        self.assertEqual(self.snapshot(), before)

    def test_multiline_roles_keep_their_comments(self):
        text = self.facts_file.read_text(encoding="utf-8")
        start = text.index("[skills.Redis]")
        block_end = text.index("\n\n", start)
        block = text[start:block_end].replace('roles = ["Examplecorp"]', 'roles = [\n  "Examplecorp",   # the cache\n]')
        self.facts_file.write_text(text[:start] + block + text[block_end:], encoding="utf-8")
        self.write({"skill": {"name": "Redis", "roles": ["Testco"], "depth": "strong"}}, topic="Redis")
        self.assertEqual(self.facts().skills["Redis"].roles, ["Examplecorp", "Testco"])
        self.assertIn("# the cache", self.facts_file.read_text(encoding="utf-8"))

    def test_never_claim_skill_refused_by_name_or_alias(self):
        before = self.snapshot()
        for skill in ({"name": "kafka", "roles": ["Testco"], "depth": "working"},
                      {"name": "K8s", "roles": ["Testco"], "depth": "working"},
                      {"name": "Orchestration", "roles": ["Testco"], "depth": "working", "aliases": ["Kubernetes"]}):
            with self.assertRaises(JobInTheBagError) as e:
                self.write({"skill": skill})
            self.assertIn("never-claim", str(e.exception))
            self.assertIn("delete it there first", str(e.exception))
        self.assertEqual(self.snapshot(), before)

    def test_new_alias_clashing_with_existing_skill_refused(self):
        before = self.snapshot()
        with self.assertRaises(JobInTheBagError):
            self.write({"skill": {"name": "Cache", "roles": ["Testco"], "depth": "strong", "aliases": ["redis"]}})
        self.assertEqual(self.snapshot(), before)

    def test_bullet_appended_with_gap_id(self):
        out = self.write({"skill": RXJS, "bullets": [bullet()]})
        self.assertEqual(out["bullets"], ["gap-20261217-093005"])
        out = self.write({"bullets": [bullet("Cut search requests with RxJS debouncing in Angular.")]})
        self.assertEqual(out["bullets"], ["gap-20261217-093005-2"])
        b = {x.id: x for x in self.bullets()}["gap-20261217-093005"]
        self.assertEqual((b.role, b.skills, b.tracks), ("Examplecorp", ["RxJS"], ["A"]))
        self.assertIn(f"# added by the gap interview on {NOW:%Y-%m-%d}, topic RxJS",
                      self.bullets_file.read_text(encoding="utf-8"))

    def test_bullet_refusals(self):
        self.add_track_b()
        cases = {
            "unknown role": {"skill": RXJS, "bullets": [bullet(role="Nowhere Ltd")]},
            "track lacks role": {"skill": RXJS, "bullets": [bullet(tracks=["B"])]},
            "unknown track": {"skill": RXJS, "bullets": [bullet(tracks=["Z"])]},
            "skill not in role": {"skill": RXJS, "bullets": [bullet(role="Testco")]},
            "working skill": {"bullets": [bullet("Wrote PowerShell build scripts.", role="Testco", skills=["PowerShell"])]},
            "dash": {"skill": RXJS, "bullets": [bullet("Built search — fast, with RxJS.")]},
            "never claim": {"skill": RXJS, "bullets": [bullet("Ran RxJS services on Kubernetes.")]},
            "unknown tech": {"skill": RXJS, "bullets": [bullet("Built RxJS clients for Kotlin services.")]},
            "two lines": {"skill": RXJS, "bullets": [bullet("Built search\nwith RxJS.")]},
            "no tracks": {"skill": RXJS, "bullets": [bullet(tracks=[])]},
        }
        for why, answer in cases.items():
            with self.subTest(why):
                before = self.snapshot()
                with self.assertRaises(JobInTheBagError):
                    self.write(answer)
                self.assertEqual(self.snapshot(), before)

    def test_bad_skill_fields_refused(self):
        for bad in ({"name": "", "roles": ["Testco"], "depth": "strong"},
                    {"name": "X", "roles": ["Nowhere"], "depth": "strong"},
                    {"name": "X", "roles": [], "depth": "strong"},
                    {"name": "X", "roles": ["Testco"], "depth": "expert"}):
            with self.subTest(bad):
                before = self.snapshot()
                with self.assertRaises(JobInTheBagError):
                    self.write({"skill": bad})
                self.assertEqual(self.snapshot(), before)

    def test_empty_answer_refused(self):
        with self.assertRaises(JobInTheBagError):
            self.write({})

    def test_repeat_answer_is_idempotent(self):
        answer = {"skill": RXJS, "bullets": [bullet()]}
        self.write(answer)
        before = self.snapshot()
        with self.assertRaises(JobInTheBagError) as e:
            self.write(answer)
        self.assertIn("already", str(e.exception))
        self.assertEqual(self.snapshot(), before)
        self.write({"skill": RXJS})                       # the skill alone again: nothing to add, no error
        text = self.facts_file.read_text(encoding="utf-8")
        self.assertEqual(text.count("[skills.RxJS]"), 1)
        self.assertEqual(self.facts().skills["RxJS"].roles, ["Examplecorp"])

    def test_crlf_and_no_final_newline(self):
        text = self.facts_file.read_text(encoding="utf-8").rstrip("\n").replace("\n", "\r\n")
        self.facts_file.write_bytes(text.encode("utf-8"))
        self.write({"skill": RXJS})
        self.write({"skill": {"name": "Redis", "roles": ["Testco"], "depth": "working"}}, topic="Redis")
        data = self.facts_file.read_bytes()
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertIn("RxJS", tomllib.loads(data.decode("utf-8"))["skills"])

    def test_failed_validation_restores_files(self):
        before = self.snapshot()
        with mock.patch("jobinthebag.gapwrite.validate_profile_data", side_effect=[[], [("FAIL", "broken")]]):
            with self.assertRaises(JobInTheBagError) as e:
                self.write({"skill": RXJS, "bullets": [bullet()]})
        self.assertIn("broken", str(e.exception))
        self.assertEqual(self.snapshot(), before)

    def test_existing_failures_do_not_block(self):
        with mock.patch("jobinthebag.gapwrite.validate_profile_data",
                        side_effect=[[("FAIL", "old problem")], [("FAIL", "old problem")]]):
            self.write({"skill": RXJS})
        self.assertIn("RxJS", self.facts().skills)

    def test_duplicate_roles_in_one_answer_written_once(self):
        self.write({"skill": {"name": "RxJS", "roles": ["Testco", "Testco"], "depth": "strong"}})
        self.assertEqual(self.facts().skills["RxJS"].roles, ["Testco"])
        self.write({"skill": {"name": "Redis", "roles": ["Testco", "Testco"], "depth": "strong"}}, topic="Redis")
        self.assertEqual(self.facts().skills["Redis"].roles, ["Examplecorp", "Testco"])

    def test_duplicate_bullets_in_one_answer_refused(self):
        before = self.snapshot()
        with self.assertRaises(JobInTheBagError):
            self.write({"skill": RXJS, "bullets": [bullet(), bullet()]})
        self.assertEqual(self.snapshot(), before)

    def test_unexpected_error_restores_files(self):
        before = self.snapshot()
        with mock.patch("jobinthebag.gapwrite.validate_profile_data", side_effect=[[], RuntimeError("boom")]):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                self.write({"skill": RXJS, "bullets": [bullet()]})
        self.assertEqual(self.snapshot(), before)

    def add_track_b(self):
        data = json.loads((self.home / "tracks" / "a.json").read_text(encoding="utf-8"))
        data["work"] = [w for w in data["work"] if w["name"] != "Examplecorp"]
        (self.home / "tracks" / "b.json").write_text(json.dumps(data), encoding="utf-8")
        prof = self.home / "profile.toml"
        text = prof.read_text(encoding="utf-8")
        text = text.replace('resume = "tracks/a.json"\n',
                            'resume = "tracks/a.json"\n\n[[tracks]]\nname = "B"\nlabel = "Second"\n'
                            'resume = "tracks/b.json"\n', 1)
        prof.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
