"""A main resume that was edited in the app is what jobs are scored against, and what the length is worked out from."""
import json
import unittest
from pathlib import Path

from jobinthebag import bulletedit, workflow
from jobinthebag.errors import WorkflowError
from jobinthebag.resume import base, model, render
from tests.test_tailoring_workflow import NOW, TailorCase


class ScoringTest(TailorCase):
    def setUp(self):
        super().setUp()
        self.track = self.home / "tracks" / "a.json"
        text = self.home / "tracks" / "a.txt"
        text.write_text("my own words", encoding="utf-8")
        profile = self.home / "profile.toml"
        profile.write_text(profile.read_text(encoding="utf-8").replace("tracks/a.json", "tracks/a.txt"), encoding="utf-8")
        self.text = text
        self.key = self.add_job(status="fetched")

    def edit(self, **meta):
        data = json.loads(self.track.read_text(encoding="utf-8"))
        data["work"][0]["bullets"] = ["ex-3"]
        data["meta"] = {**data.get("meta", {}), **meta}
        self.track.write_text(json.dumps(data), encoding="utf-8")

    def score(self):
        a = self.nxt()
        self.assertEqual(a["action"], "score", a)
        return a, Path(a["tracks"][0]["resume_path"])

    def test_an_unedited_resume_is_scored_as_before(self):
        self.assertEqual(self.score()[1], self.text)

    def test_an_edited_resume_is_what_gets_scored(self):
        self.edit(hidden=["education"])
        a, path = self.score()
        want = render.render_text(base.fill(model.load_track(self.track), model.load_bullets(self.home / "bullets.toml")))
        self.assertEqual(path.read_text(encoding="utf-8"), want)
        self.assertIn("Led the move", want)
        self.assertNotIn("EDUCATION", want)
        self.assertEqual(path.parent, Path(a["out_path"]).parent)
        self.assertEqual(self.text.read_text(encoding="utf-8"), "my own words")

    def test_a_change_while_scoring_is_caught(self):
        self.edit()
        a, _ = self.score()
        self.edit(hidden=["education"])
        with self.assertRaisesRegex(WorkflowError, "changed"):
            workflow.submit(self.home, a["id"], [{"key": self.key, "score": 50, "band": "weak", "track": "A", "reason": "Few matches.", "flags": []}], now=NOW)

    def test_a_resume_that_cannot_be_read_is_scored_as_before(self):
        self.track.write_text("{", encoding="utf-8")
        self.assertEqual(self.score()[1], self.text)


class LengthTest(TailorCase):
    def test_hidden_sections_do_not_count_in_the_length(self):
        file = self.home / "tracks" / "a.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        data["sections"] = [{"name": "Talks", "lines": ["One line."] * 40}]
        file.write_text(json.dumps(data), encoding="utf-8")

        def pages():
            return bulletedit.limits(self.home, model.load_bullets(self.home / "bullets.toml"))["A"]["pages"]
        long = pages()
        data["meta"] = {**data.get("meta", {}), "hidden": ["section:Talks"]}
        file.write_text(json.dumps(data), encoding="utf-8")
        self.assertLess(pages(), long)


if __name__ == "__main__":
    unittest.main()
