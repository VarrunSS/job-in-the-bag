"""Is this text in the resume, as written? The check behind the first-time setup."""
import unittest

from jobinthebag.resumetext import Source, clean, date


class SentenceTest(unittest.TestCase):
    def yes(self, source, text):
        self.assertTrue(Source(source).says(text), (source, text))

    def no(self, source, text):
        self.assertFalse(Source(source).says(text), (source, text))

    def test_whole_bullets(self):
        self.yes("\u2022 Led 14 upgrades to Java 21 \u2013 on time.\n\u2022 Next", "Led 14 upgrades to Java 21 - on time.")
        self.yes("- Cut order time by 40% with\nKotlin and event-\ndriven code\n- Next", "Cut order time by 40% with Kotlin and event-driven code")
        self.yes("Built it. Ran the team. Left.", "Ran the team.")
        self.yes("\u2022 Built A \u2022 Built B", "Built A")
        self.yes("schema-diff: A tool that compares schemas.", "A tool that compares schemas.")
        self.yes("\uf0b7 De\ufb01ned the \u201cone\u201d plan", 'Defined the "one" plan')

    def test_parts_of_a_sentence_are_not_the_sentence(self):
        self.no("Assisted in migrating the payments platform to Go.", "Migrating the payments platform to Go.")
        self.no("Assisted in\nmigrating the payments platform to Go.", "Migrating the payments platform to Go.")
        self.no("Helped Lead 14 upgrades.", "Lead 14 upgrades.")
        self.no("Led 14 upgrades under supervision.", "Led 14 upgrades")
        self.no("Led 14 upgrades\nunder supervision.", "Led 14 upgrades")

    def test_numbers_must_be_whole(self):
        self.no("Cut cost by 45%.", "Cut cost by 40%.")
        self.no("1.5% cost cut", "5% cost cut")
        self.no("-5% cost change", "5% cost change")
        self.no("Saved 10-20 hours", "Saved 1020 hours")


class WordsTest(unittest.TestCase):
    def test_names(self):
        s = Source("Unmanaged servers. Jos\u00e9 N\u00fa\u00f1ez, Senior Engineer at Examplecorp")
        self.assertTrue(s.names("Senior Engineer") and s.names("jos\u00e9 n\u00fa\u00f1ez") and s.names("Examplecorp"))
        self.assertFalse(s.names("managed servers") or s.names("Example") or s.names(""))

    def test_skills(self):
        s = Source("JavaScript, MySQL, C++, REST\nAPIs and research")
        self.assertTrue(s.skill("JavaScript") and s.skill("C++") and s.skill("REST APIs"))
        self.assertFalse(s.skill("Java") or s.skill("SQL") or s.skill("R"))


class DateTest(unittest.TestCase):
    def test_forms(self):
        for text, want in (("2022-03", "2022-03"), ("2022", "2022"), ("Dec 2022", "2022-12"), ("december 2022", "2022-12"),
                           ("Sept. 2019", "2019-09"), ("12/2022", "2022-12"), ("2022/12", "2022-12"), ("03.2021", "2021-03"),
                           ("31/12/2022", "2022-12"), ("Present", ""), ("now", ""), ("", ""), ("2022-03-15", "2022-03")):
            self.assertEqual(date(text), want, text)

    def test_what_cannot_be_read_is_kept(self):
        for text in ("Summer 2019", "13/2022", "soon", "2016 - 2019"):
            self.assertEqual(date(text), text)

    def test_in_the_resume(self):
        s = Source("Mar 2021 - Present\n06/2016 to Dec 2019, 2015-2016")
        for d in ("2021-03", "2021", "2016-06", "2019-12", "2015"):
            self.assertTrue(s.dated(d), d)
        for d in ("2021-04", "2005", "2020", "Summer 2019"):
            self.assertFalse(s.dated(d), d)
        self.assertEqual(s.current, 1)


class CleanTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(clean("\u2022  Led\u00a0a\nteam \u2013 well\x00"), "Led a team - well")
        self.assertEqual(clean("- Led a team"), "Led a team")
        self.assertEqual(clean("-5% cost"), "-5% cost")
        self.assertEqual(clean("a\ud800b"), "ab")
        self.assertEqual(clean(None), "")


if __name__ == "__main__":
    unittest.main()
