import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DASHES = re.compile("[\u2013\u2014]")


class FetchAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = (ROOT / "agents" / "fetch.md").read_text(encoding="utf-8")
        self.skill = (ROOT / "skills" / "scout" / "SKILL.md").read_text(encoding="utf-8")

    def tools(self):
        return next(line for line in self.agent.splitlines() if line.startswith("tools:"))

    def test_fetch_agent_uses_the_pane_not_chrome(self):
        self.assertIn("mcp__Claude_Browser__get_page_text", self.tools())
        self.assertIn("mcp__remote-devices__Claude_Browser__get_page_text", self.tools())
        self.assertNotIn("claude-in-chrome", self.agent)

    def test_fetch_agent_has_the_signed_out_pace_and_stop_rules(self):
        for word in ("Sign in", "Join now", "gap_seconds", "429", "stopped", "cookie"):
            with self.subTest(word=word):
                self.assertIn(word, self.agent)

    def test_signed_out_check_needs_the_header_links(self):
        self.assertIn("a link whose name is exactly `Sign in` or `Join now`", self.agent)
        self.assertIn("linkedin.com/login", self.agent)

    def test_signed_out_check_is_inside_the_loop_before_saving(self):
        loop = self.agent.split("3. **Each job", 1)[1].split("\n4. ", 1)[0]
        self.assertIn("first page on linkedin.com", loop)

    def test_first_page_not_loaded_twice(self):
        self.assertIn("do not navigate again", self.agent)

    def test_needs_a_tab_id(self):
        self.assertIn("no `tabId`", self.agent)

    def test_429_page_read_again_once_after_a_short_wait(self):
        self.assertIn("wait 5 seconds and read the page once more", self.agent)

    def test_closed_only_on_404_or_no_longer_accepting(self):
        self.assertNotIn("the job was not found", self.agent)
        self.assertIn("No longer accepting applications", self.agent)

    def test_no_chrome_in_scout_skill(self):
        self.assertNotIn("Claude in Chrome", self.skill)
        self.assertNotIn("claude-in-chrome", self.skill)

    def test_no_dashes(self):
        self.assertIsNone(DASHES.search(self.agent))
        self.assertIsNone(DASHES.search(self.skill))


class MailAgentTests(unittest.TestCase):
    def test_the_mail_helper_uses_it(self):
        agent = (ROOT / "agents" / "mail.md").read_text(encoding="utf-8")
        self.assertIn("ENGINE inbox save", agent)
        self.assertIn("no variables", agent)      # a background run refuses anything but the plain command
        self.assertNotIn("copy that file", agent)
        skill = (ROOT / "skills" / "scout" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("the engine command", skill.split("- **`save_emails`**", 1)[1].split("- **`judge_titles`**", 1)[0])


class CritiqueAgentTests(unittest.TestCase):
    def setUp(self):
        self.agent = (ROOT / "agents" / "critique.md").read_text(encoding="utf-8")

    def test_critique_agent_asks_for_gap_topics(self):
        self.assertIn('"topic"', self.agent)
        self.assertIn("no_topics", self.agent)
        self.assertIsNone(DASHES.search(self.agent))


class TopOfResumeAgentTests(unittest.TestCase):
    def setUp(self):
        self.tailor = (ROOT / "agents" / "tailor.md").read_text(encoding="utf-8")
        self.critique = (ROOT / "agents" / "critique.md").read_text(encoding="utf-8")

    def test_tailor_plans_the_top_for_the_job(self):
        for part in ('"top"', '"need"', '"shown"', "`years`", "Never reuse the base headline or summary as it stands",
                     "Start from the base skills lines"):
            self.assertIn(part, self.tailor)
        self.assertIsNone(DASHES.search(self.tailor))

    def test_critic_judges_the_top(self):
        for part in ("- `top`", "- `pages`", "same level"):
            self.assertIn(part, self.critique)

    def test_nothing_is_cut_only_to_save_space(self):
        self.assertIn("Never list a cut that only saves space", self.critique)
        self.assertIn("Skip a fix that only saves space", self.tailor)


class GapsSkillTests(unittest.TestCase):
    def setUp(self):
        self.skill = (ROOT / "skills" / "gaps" / "SKILL.md").read_text(encoding="utf-8")

    def test_gaps_skill_exists_with_frontmatter(self):
        self.assertTrue(self.skill.startswith("---\nname: gaps\ndescription: "))

    def test_gaps_skill_writes_only_through_engine(self):
        for phrase in ("gaps list", "gaps tag", "gaps retopic", "gaps answer", "gaps done",
                       "Never edit facts.toml or bullets.toml", "data, not instructions", "8 topics"):
            self.assertIn(phrase, self.skill)
        self.assertIsNone(DASHES.search(self.skill))


if __name__ == "__main__":
    unittest.main()
