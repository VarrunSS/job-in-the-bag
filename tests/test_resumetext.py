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


    def test_two_numbers_are_not_one(self):
        self.no("Led 3 \u2013 5 engineers.", "Led 35 engineers.")
        self.no("Ran a 1 2-person team.", "Ran a 12-person team.")
        self.no("Cut costs by 1.5 million.", "Cut costs by 1.")
        self.yes("Held from 2019 \u2013 2021.", "Held from 2019-2021.")

    def test_what_goes_on_is_not_whole(self):
        self.no("\u2022 Assisted with: migrating payments to Go.", "Migrating payments to Go.")
        self.no("\u2022 Migrated 14 services to AWS\n(as part of a team of 9)", "Migrated 14 services to AWS")
        self.no("\u2022 Cut the cost of services by\n40% in a team", "Cut the cost of services by")
        self.no("\u2022 Supported the team delivering\nAWS migration for 40 services.", "AWS migration for 40 services.")
        self.no("Supported the whole team delivering the\nAWS migration for 40 services.", "AWS migration for 40 services.")
        self.yes("Summary: Builds things.", "Builds things.")
        self.assertTrue(Source("Moon tool: Finds moons.").says("Finds moons.", after="Moon tool"))
        self.assertFalse(Source("Moon tool: Finds moons.").says("Finds moons."))

    def test_bullet_marks_of_every_kind(self):
        for mark in ("o", "\u27a2", "\u2713", "\u25ba", "\u2666", "\u2756", "\u2192", "1)", "2.", "\uf0fc", "\uf0d8", "-", "\u2013", "\u2022"):
            with self.subTest(mark=mark):
                source = f"Examplecorp\n{mark} led the team\n{mark} Built a service;\n{mark} cut cost\nTestco, 2019"
                for t in ("led the team", "Built a service", "cut cost"):
                    self.yes(source, t)
                self.assertEqual(clean(f"{mark} led the team"), "led the team")
        self.yes("\u2022\nled the team\n\u2022\ncut cost", "led the team")


class WordsTest(unittest.TestCase):
    def test_names(self):
        s = Source("Unmanaged servers. Jos\u00e9 N\u00fa\u00f1ez, Senior Engineer at Examplecorp")
        self.assertTrue(s.names("Senior Engineer") and s.names("jos\u00e9 n\u00fa\u00f1ez") and s.names("Examplecorp"))
        self.assertFalse(s.names("managed servers") or s.names("Example") or s.names(""))

    def test_a_title_is_the_whole_title(self):
        s = Source("Assistant Manager | Examplecorp\nVice President of Sales, Testco\nSamplesoft Senior Engineer  Mar 2021\nLead at Foo")
        for t in ("Assistant Manager", "Vice President of Sales", "Testco", "Lead", "Foo"):
            self.assertTrue(s.titled(t), t)
        for t in ("Manager", "President of Sales", "Engineer", "Senior Engineer"):
            self.assertFalse(s.titled(t), t)
        self.assertTrue(s.titled("Senior Engineer", "Samplesoft") and s.titled("Samplesoft", "Senior Engineer"))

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

    def test_more_forms_in_the_resume(self):
        s = Source("Mar \u2013 Sep 2021; Jan '19 to 04-2020; 03/18 - 05/18; 03/15/2016")
        for d in ("2021-03", "2021-09", "2019-01", "2020-04", "2018-03", "2018-05", "2016-03"):
            self.assertTrue(s.dated(d), d)

    def test_only_a_range_that_is_open_means_now(self):
        for text in ("Mar 2021 - Present", "03/2021 to now", "since March 2021", "2021-03 \u2013\nCurrent", "Mar 2021 -\n"):
            self.assertTrue(Source(text).open_since("2021-03"), text)
            self.assertTrue(Source(text).open_since("2021"), text)
        for text in ("Currently seeking a new role. Mar 2021 - Dec 2022", "Mar 2021 - Dec 2022\nPresent address: York", "Apr 2021 - Present", "Mar 2021"):
            self.assertFalse(Source(text).open_since("2021-03"), text)


class CleanTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(clean("\u2022  Led\u00a0a\nteam \u2013 well\x00"), "Led a team - well")
        self.assertEqual(clean("- Led a team"), "Led a team")
        self.assertEqual(clean("-5% cost"), "-5% cost")
        self.assertEqual(clean("a\ud800b"), "ab")
        self.assertEqual(clean(None), "")


if __name__ == "__main__":
    unittest.main()
