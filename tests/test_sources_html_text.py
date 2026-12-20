import unittest

from jobinthebag.sources.html_text import html_to_text
from jobinthebag.sources.salary import parse_salary


class HtmlTextTests(unittest.TestCase):
    def test_paragraphs_and_lists_survive(self):
        text = html_to_text("<h2>Role</h2><p>One</p><p>Two &amp; three</p><ul><li>A</li><li>B</li></ul>")
        self.assertEqual(text, "Role\n\nOne\n\nTwo & three\n\n- A\n- B")

    def test_scripts_and_styles_dropped(self):
        text = html_to_text("<style>p{color:red}</style><p>Keep</p><script>var x = 1;</script>")
        self.assertEqual(text, "Keep")

    def test_escaped_markup_is_unescaped_first(self):
        self.assertEqual(html_to_text("&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;"), "Hi & bye")

    def test_bullet_with_nested_paragraph(self):
        self.assertEqual(html_to_text("<ul><li><p>Nested</p></li></ul>"), "- Nested")

    def test_three_bullets_stay_together(self):
        self.assertEqual(html_to_text("<ul><li>A</li><li>B</li><li>C</li></ul>"), "- A\n- B\n- C")

    def test_empty(self):
        self.assertEqual(html_to_text(None), "")
        self.assertEqual(html_to_text(""), "")

    def test_br_and_nbsp(self):
        self.assertEqual(html_to_text("a<br>b&nbsp;c"), "a\nb c")


class SalaryTests(unittest.TestCase):
    def test_year_range(self):
        self.assertEqual(parse_salary("£80K/yr - £95K/yr"), (80000.0, 95000.0, "GBP", "year"))

    def test_day_rate(self):
        self.assertEqual(parse_salary("£600/day"), (600.0, 600.0, "GBP", "day"))

    def test_commas_and_annum(self):
        self.assertEqual(parse_salary("£70,000 - £85,000 per annum"), (70000.0, 85000.0, "GBP", "year"))

    def test_none(self):
        self.assertEqual(parse_salary("Competitive"), (None, None, "", ""))


if __name__ == "__main__":
    unittest.main()
