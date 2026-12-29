import json
import tempfile
import unittest
from pathlib import Path

from jobinthebag import config
from jobinthebag.errors import ProfileError, ResumeError
from jobinthebag.resume import model
from jobinthebag.resume.validate import validate_profile_data
from tests.resume_fixtures import EXAMPLE, copy_home


class ModelCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return p

    def track(self):
        return json.loads((EXAMPLE / "tracks" / "a.json").read_text(encoding="utf-8"))

    def assertTrackError(self, data, *parts):
        p = self.write("t.json", json.dumps(data))
        with self.assertRaises(ResumeError) as cm:
            model.load_track(p)
        for part in parts:
            self.assertIn(part, str(cm.exception))


class TrackTests(ModelCase):
    def test_example_loads(self):
        t = model.load_track(EXAMPLE / "tracks" / "a.json")
        self.assertEqual(model.work_names(t), ["Examplecorp", "Testco", "Samplesoft"])
        self.assertTrue(all(4 <= len(w["highlights"]) <= 6 for w in t["work"]))

    def test_missing_and_malformed_files(self):
        with self.assertRaises(ResumeError) as cm:
            model.load_track(self.dir / "nope.json")
        self.assertIn("does not exist", str(cm.exception))
        with self.assertRaises(ResumeError) as cm:
            model.load_track(self.write("bad.json", "{not json"))
        self.assertIn("not valid JSON", str(cm.exception))

    def test_every_problem_is_listed(self):
        t = self.track()
        del t["basics"]["name"]
        t["work"][0]["startDate"] = "March 2022"
        t["work"][1]["highlights"] = "one string"
        t["work"][2]["name"] = "Testco"
        t["skills"] = [{"name": "Backend"}]
        self.assertTrackError(t, "basics.name is required", "work[0].startDate", "work[1].highlights",
                              "must be unique", "skills[0]")

    def test_shape_errors(self):
        self.assertTrackError([], "top level must be an object")
        t = self.track()
        t["work"] = []
        self.assertTrackError(t, "work must be a non-empty list")
        t = self.track()
        t["education"] = [{"area": "x"}]
        self.assertTrackError(t, "education[0].institution")
        t = self.track()
        t["sections"] = {}
        self.assertTrackError(t, "sections must be a list")
        t["sections"] = [{"name": "Awards", "lines": ["x"]}, "x", {"name": "Awards"}, {"name": "Awards", "lines": [" "]}, {"lines": ["x"]}]
        self.assertTrackError(t, *(f"sections[{i}] needs" for i in (1, 2, 3, 4)))


class BulletTests(ModelCase):
    def test_example_loads(self):
        b = model.load_bullets(EXAMPLE / "bullets.toml")
        self.assertEqual(len(b), 15)
        self.assertEqual(len({x.id for x in b}), 15)
        self.assertTrue(any(x.tags for x in b) and any(not x.tags for x in b))

    def test_errors(self):
        p = self.write("b.toml", '[[bullet]]\nid = "a"\nrole = "X"\ntext = "t"\n[[bullet]]\nid = "a"\n'
                                 'role = "X"\ntext = "u"\ntags = "no"\nextra = 1\n[[bullet]]\nrole = "X"\ntext = "v"\n')
        with self.assertRaises(ResumeError) as cm:
            model.load_bullets(p)
        msg = str(cm.exception)
        self.assertIn("the id is used twice", msg)
        self.assertIn("tags must be a list", msg)
        self.assertIn("unknown keys", msg)
        self.assertIn("id is required", msg)

    def test_empty_and_bad_toml(self):
        with self.assertRaises(ResumeError):
            model.load_bullets(self.write("e.toml", "x = 1\n"))
        with self.assertRaises(ResumeError) as cm:
            model.load_bullets(self.write("x.toml", "[[bullet\n"))
        self.assertIn("not valid TOML", str(cm.exception))


class FactsTests(ModelCase):
    def test_example_loads(self):
        f = model.load_facts(EXAMPLE / "facts.toml")
        self.assertEqual(f.skills["Terraform"].depth, "working")
        self.assertTrue(f.skills["CI/CD"].allowed_in("Anything"))
        self.assertFalse(f.skills["Redis"].allowed_in("Testco"))
        self.assertIn(".NET Core", f.skills[".NET"].terms)
        self.assertTrue(f.numbers_allowed and f.banned and f.never_claim)

    def test_errors(self):
        p = self.write("f.toml", '[skills.X]\ndepth = "expert"\nroles = "A"\n[skills.Y]\ndepth = "strong"\n'
                                 'oops = 1\n[numbers]\nallowed = "40%"\n[mystery]\na = 1\n')
        with self.assertRaises(ResumeError) as cm:
            model.load_facts(p)
        msg = str(cm.exception)
        for part in ("depth must be", "roles must be a list", "unknown keys", "numbers.allowed",
                     "unknown sections"):
            self.assertIn(part, msg)


class FactsSchemaTests(ModelCase):
    def facts(self, body):
        return model.load_facts(self.write("f.toml", body))

    def test_plain_lists_still_work(self):
        f = self.facts('[numbers]\nallowed = ["40%"]\n[never_claim]\nitems = ["Kafka", "PhD"]\n')
        self.assertEqual((f.numbers_allowed, f.numbers_by_role), (["40%"], {}))
        self.assertEqual(f.never_claim, ["Kafka", "PhD"])
        self.assertEqual(f.never_claim_terms(), [("Kafka", []), ("PhD", [])])

    def test_words_that_are_not_skills(self):
        self.assertEqual(self.facts('[not_skills]\nitems = ["London", " "]\n').not_skills, ["London"])
        for bad in ('not_skills = "x"\n', '[not_skills]\nitems = "x"\n'):
            with self.assertRaisesRegex(model.ResumeError, "not_skills"):
                self.facts(bad)

    def test_never_claim_entries_may_carry_aliases(self):
        f = self.facts('[never_claim]\nitems = ["Kafka", {name = "Kubernetes", aliases = ["K8s"]}]\n')
        self.assertEqual(f.never_claim, ["Kafka", "Kubernetes"])
        self.assertEqual(f.never_claim_terms(), [("Kafka", []), ("Kubernetes", ["K8s"])])

    def test_numbers_allowed_may_be_a_table_by_role(self):
        f = self.facts('[numbers.allowed]\n"*" = ["9 years"]\nTestco = ["12 engineers"]\n')
        self.assertEqual(f.numbers_allowed, ["9 years"])
        self.assertEqual(f.numbers_by_role, {"Testco": ["12 engineers"]})

    def test_bad_new_forms_are_reported(self):
        p = self.write("f.toml", '[numbers.allowed]\nTestco = "12"\n[never_claim]\n'
                                 'items = [{name = "X", aliases = "K8s"}, 3]\n')
        with self.assertRaises(ResumeError) as cm:
            model.load_facts(p)
        for part in ("numbers.allowed.Testco", "never_claim.items[0]", "never_claim.items[1]"):
            self.assertIn(part, str(cm.exception))


class ProfileExportTests(unittest.TestCase):
    def test_export_defaults_and_values(self):
        p = config.parse_profile({})
        self.assertEqual((p.export.auto_export, p.export.paper, p.export.renderer), (False, "A4", "auto"))
        self.assertEqual(p.export.auto_score, 75)
        p = config.parse_profile({"export": {"auto_export": True, "paper": "Letter", "renderer": "typst"}})
        self.assertEqual((p.export.auto_export, p.export.paper, p.export.renderer), (True, "Letter", "typst"))

    def test_export_validation(self):
        for bad in ({"paper": "A3"}, {"renderer": "word"}, {"auto_export": "yes"}, {"auto_score": 101}, {"auto_score": -1}):
            with self.assertRaises(ProfileError):
                config.parse_profile({"export": bad})

    def test_track_json_path(self):
        h = Path("home")
        self.assertEqual(config.track_json_path(h, config.Track("A", "", "tracks/a.txt")), h / "tracks" / "a.json")
        self.assertEqual(config.track_json_path(h, config.Track("A", "", "tracks/a.json")), h / "tracks" / "a.json")
        self.assertEqual(config.key_safe("mn:abc12"), "mn_abc12")
        self.assertRegex(config.key_safe("mn:abc/12"), r"^mn_abc_12-[0-9a-f]{8}$")   # a changed name gets a hash


class ValidateTests(ModelCase):
    def test_example_is_valid(self):
        home = copy_home(self.dir)
        levels = [lv for lv, _ in validate_profile_data(home)]
        self.assertNotIn("FAIL", levels)
        self.assertNotIn("warn", levels)

    def test_cross_file_problems(self):
        home = copy_home(self.dir)
        b = home / "bullets.toml"
        b.write_text(b.read_text(encoding="utf-8") + '\n[[bullet]]\nid = "zz-1"\nrole = "Nowhere Ltd"\n'
                     'text = "Used Terraform and Kubernetes, passionate about it."\n', encoding="utf-8")
        out = validate_profile_data(home)
        text = "\n".join(f"{lv} {m}" for lv, m in out)
        self.assertIn("FAIL bullet zz-1: role 'Nowhere Ltd'", text)
        self.assertIn("working-knowledge skill", text)
        self.assertIn("forbids", text)

    def test_missing_track_json_is_a_warning(self):
        home = copy_home(self.dir)
        (home / "tracks" / "a.json").unlink()
        out = validate_profile_data(home)
        self.assertTrue(any(lv == "warn" and "tailoring needs" in m for lv, m in out))


if __name__ == "__main__":
    unittest.main()
