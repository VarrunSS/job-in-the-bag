import unittest

from jobinthebag.jd.base import ENGINE_RESOLVERS, Blocked
from jobinthebag.jd.check import looks_like_jd

PROSE = "We build payment services in C# and Angular for retail clients across the UK. "


class LooksLikeJdTests(unittest.TestCase):
    def text(self, n):
        return (PROSE * 20)[:n - 1] + "."   # ends in a letter, so trimming keeps n characters

    def test_short_text_rejected(self):
        self.assertEqual(looks_like_jd(self.text(399)), "too short (399 characters)")

    def test_long_enough_text_passes(self):
        self.assertEqual(looks_like_jd(self.text(400)), "")

    def test_length_ignores_surrounding_space(self):
        self.assertEqual(looks_like_jd("   " + self.text(399) + "\n\n"), "too short (399 characters)")

    def test_login_markers_near_the_top_rejected(self):
        for marker in ("Sign in", "Join now", "authwall"):
            with self.subTest(marker=marker):
                self.assertEqual(looks_like_jd(f"LinkedIn {marker} to see more. " + self.text(2000)),
                                 "looks like a login page")

    def test_login_marker_with_about_the_job_passes(self):
        self.assertEqual(looks_like_jd("Sign in to apply. About the job " + self.text(2000)), "")

    def test_marker_after_the_first_300_characters_passes(self):
        self.assertEqual(looks_like_jd(self.text(400) + " Sign in"), "")


class BaseTests(unittest.TestCase):
    def test_engine_resolvers_and_blocked(self):
        self.assertEqual(ENGINE_RESOLVERS, ("boards", "linkedin"))
        self.assertTrue(issubclass(Blocked, Exception))


if __name__ == "__main__":
    unittest.main()
