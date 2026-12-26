import unittest
from datetime import UTC, datetime, timedelta

from jobinthebag import triage
from jobinthebag.errors import ProfileError
from jobinthebag.models import RawJob
from tests.profiles import uk_profile

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def job(role="Senior .NET Developer", company="Examplecorp", location="London, United Kingdom", **kw):
    return RawJob(key="x:1", source="t", company=company, role=role, location=location, **kw)


class SalaryTests(unittest.TestCase):
    def test_cases(self):
        p = triage.parse_salary
        self.assertEqual(p("£80K/yr - £95K/yr"), (80000.0, 95000.0, "GBP", "year"))
        self.assertEqual(p("£600/day"), (600.0, 600.0, "GBP", "day"))
        self.assertEqual(p("£500 - £650 per day"), (500.0, 650.0, "GBP", "day"))
        self.assertEqual(p("£45/hour")[3], "hour")
        self.assertEqual(p("£50,000 - £60,000")[:2], (50000.0, 60000.0))
        self.assertEqual(p("80-95k")[:2], (80000.0, 95000.0))
        self.assertEqual(p("£5,000 per month")[:2], (60000.0, 60000.0))
        self.assertEqual(p("£600/day (5 days)")[:2], (600.0, 600.0))

    def test_unknown(self):
        self.assertEqual(triage.parse_salary(""), (None, None, "", ""))
        self.assertEqual(triage.parse_salary("Competitive")[:2], (None, None))
        self.assertEqual(triage.parse_salary("£600")[:2], (None, None))


class NormalizeTests(unittest.TestCase):
    def test_company(self):
        n = triage.normalize_company
        self.assertEqual(n("Examplecorp Ltd."), n("EXAMPLECORP"))
        self.assertEqual(n("Example & Sons Limited"), n("Example and Sons"))
        self.assertNotEqual(n("Examplecorp"), n("Examplecorp Labs"))

    def test_title(self):
        n = triage.normalize_title
        self.assertEqual(n("Senior .NET Developer"), n("Sr. .Net developer"))
        self.assertNotEqual(n("C# Developer"), n("C++ Developer"))
        self.assertTrue(triage.same_job("Acme Inc", "Lead Engineer", "ACME", "lead  engineer"))
        self.assertFalse(triage.same_job("Acme", "Lead Engineer", "Beta", "Lead Engineer"))


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.p = uk_profile()

    def rules(self, j):
        return triage.apply_rules(j, self.p)

    def test_plain_job_queued(self):
        self.assertEqual(self.rules(job()), ("queued", ""))

    def test_blocked_company(self):
        self.p.search.blocked_companies = ["Some Agency"]
        self.assertEqual(self.rules(job(company="Some Agency Ltd")), ("dropped", "blocked company"))

    def test_applied_flag(self):
        self.assertEqual(self.rules(job(flags=["applied"])), ("dropped", "already applied"))

    def test_salary_floor_annual_only(self):
        s, r = self.rules(job(salary_text="£50K/yr - £60K/yr"))
        self.assertEqual(s, "dropped")
        self.assertIn("salary below floor", r)
        self.assertEqual(self.rules(job(salary_text="£60K - £90K"))[0], "queued")  # top of range counts
        self.assertEqual(self.rules(job(salary_text=""))[0], "queued")  # missing passes

    def test_day_rate_never_compared(self):
        self.assertEqual(self.rules(job(salary_text="£400/day"))[0], "queued")
        self.assertEqual(self.rules(job(salary_min=30, salary_max=40, salary_period="hour",
                                        currency="GBP"))[0], "queued")

    def test_structured_salary_and_currency(self):
        j = job(salary_min=40000, salary_max=50000, currency="GBP", salary_period="year")
        self.assertEqual(self.rules(j)[0], "dropped")
        j = job(salary_min=40000, salary_max=50000, currency="USD", salary_period="year")
        self.assertEqual(self.rules(j)[0], "queued")  # other currency is not compared

    def test_contract_kept(self):
        self.assertEqual(self.rules(job(role="Contract Senior C# Developer"))[0], "queued")

    def test_contract_dropped_when_not_wanted(self):
        self.p.search.contracts_ok = False
        for j in (job(role="Contract Senior C# Developer"), job(role="Senior .NET Developer (Contract)"),
                  job(role="C# Developer - 12 month FTC"), job(role="Fixed-term .NET Engineer"),
                  job(role=".NET Contractor"), job(role="Lead Engineer, outside IR35"),
                  job(salary_text="£600/day"), job(salary_min=550.0, salary_period="day")):
            with self.subTest(role=j.role, pay=j.salary_text):
                status, reason = self.rules(j)
                self.assertEqual((status, reason), ("dropped", "contract roles not wanted"))
                self.assertTrue(triage.is_rule_drop(status, reason))

    def test_the_work_is_not_the_terms(self):
        """Clear terms are dropped; anything else is left to scoring, which reads the whole description."""
        self.p.search.contracts_ok = False
        for role in ("FTC Compliance Analyst", "Contractor Portal Engineer", "Freelance Marketplace Engineer", "Smart-Contract Engineer",
                     "Contract Lifecycle Engineer", "Data Contract Engineer", "Backend Engineer (No contractors)",
                     "Engineer - Permanent or Contract", "Engineer (Perm / Contract)", "Contract/Vendor Manager",
                     "Contract, Commercial and Procurement Lead", "Fixed Term Deposits Developer", "IR35 Product Engineer",
                     "Freelance Software Platform Lead", "Developer (Contract Management)"):
            with self.subTest(role=role):
                self.assertNotEqual(self.rules(job(role=role))[1], "contract roles not wanted")
        self.assertEqual(self.rules(job(salary_text="up to \u00a3600pd"))[1], "contract roles not wanted")
        for role in ("Senior C# Engineer - Contract", "Contract: Java Developer", "Java Developer | 6 month contract", "Engineer (12-month FTC)",
                     "Java Developer Contract", "Freelance Java Developer", "Senior Contract Java Developer", "Developer up to \u00a3600pd",
                     "Contract Java Engineer", "Developer (Contract, Inside IR35)", "Fixed Term Contract Developer",
                     "Developer (Contract Role)", "Developer (Remote Contract)", "Developer (Contract, not permanent)",
                     "Developer - Contract Outside", "Developer (Fixed Term)", "Developer, IR35"):
            with self.subTest(role=role):
                self.assertEqual(self.rules(job(role=role))[1], "contract roles not wanted")

    def test_permanent_kept_when_contracts_are_not_wanted(self):
        self.p.search.contracts_ok = False
        for j in (job(), job(role="Smart Contract .NET Developer"), job(role="Contract Testing Lead, C#"),
                  job(role="Contracts Platform .NET Engineer"), job(salary_text="£80K/yr - £95K/yr"),
                  job(salary_text="£45/hour")):
            with self.subTest(role=j.role, pay=j.salary_text):
                self.assertNotEqual(self.rules(j)[1], "contract roles not wanted")

    def test_location(self):
        self.assertEqual(self.rules(job(location="Berlin, Germany"))[0], "dropped")
        self.assertEqual(self.rules(job(location="Manchester, UK"))[0], "queued")
        self.assertEqual(self.rules(job(location=""))[0], "queued")
        self.assertEqual(self.rules(job(location="Remote"))[0], "queued")
        self.assertEqual(self.rules(job(location="Remote - Germany"))[0], "dropped")
        self.assertEqual(self.rules(job(location="Remote - United Kingdom"))[0], "queued")
        self.assertEqual(self.rules(job(location="Remote - EMEA"))[0], "queued")
        self.assertEqual(self.rules(job(location="Germany", remote=True))[0], "dropped")
        self.assertEqual(self.rules(job(location="Ukraine"))[0], "dropped")  # "uk" is a word match

    def test_places_come_from_profile(self):
        self.p.search.locations = ["Berlin", "Germany"]
        self.p.search.remote_countries = ["Germany"]
        self.assertEqual(self.rules(job(location="Berlin"))[0], "queued")
        self.assertEqual(self.rules(job(location="London, UK"))[0], "dropped")

    def test_empty_remote_countries_means_any(self):
        self.p.search.locations = ["Berlin"]
        self.p.search.remote_countries = []
        self.assertEqual(self.rules(job(location="Remote - Germany"))[0], "queued")
        self.assertEqual(self.rules(job(location="Germany", remote=True))[0], "queued")
        self.assertEqual(self.rules(job(location="Paris, France"))[0], "dropped")   # not remote: still outside
        self.p.search.remote_ok = False
        self.assertEqual(self.rules(job(location="Remote - Germany"))[0], "dropped")

    def test_remote_not_ok(self):
        self.p.search.remote_ok = False
        self.assertEqual(self.rules(job(location="Remote - France"))[0], "dropped")
        self.assertEqual(self.rules(job(location="London (remote)"))[0], "queued")

    def test_every_rule_drop_is_known_as_one(self):
        """A job a rule dropped must not hide a later posting, so each reason has to be in RULE_REASONS."""
        self.p.search.remote_ok = False
        self.p.search.blocked_companies = ["Blockedco"]
        self.p.search.contracts_ok = False
        drops = [self.rules(j) for j in (
            job(company="Blockedco"), job(flags=["applied"]), job(location="Remote - France"),
            job(location="Paris, France"), job(salary_text="£20,000 per year"),
            job(role=".NET Contractor"),
            job(role="Graduate Software Engineer"), job(role="Senior Java Developer"))]
        self.assertEqual(len({triage.reason_category(reason) for _, reason in drops}), len(triage.RULE_REASONS))
        for status, reason in drops:
            self.assertTrue(triage.is_rule_drop(status, reason), (status, reason))

    def test_titles(self):
        self.assertEqual(self.rules(job(role="Graduate Software Engineer"))[0], "dropped")
        self.assertEqual(self.rules(job(role="Senior Java Developer"))[0], "dropped")
        self.assertEqual(self.rules(job(role="Senior Javascript Developer"))[0], "queued")
        self.assertEqual(self.rules(job(role="Java and Angular Engineer"))[0], "judge")
        s, r = self.rules(job(role="QA Engineer"))
        self.assertEqual(s, "judge")
        self.assertIn("qa", r)

    def test_reason_category(self):
        self.assertEqual(triage.reason_category("salary below floor (50,000)"), "salary below floor")
        self.assertEqual(triage.reason_category("blocked company"), "blocked company")


class RankTests(unittest.TestCase):
    def test_star_then_strong_then_newest(self):
        p = uk_profile()
        jobs = [
            dict(key="a", role="Software Engineer", posted_at="2026-12-14T08:00:00Z"),
            dict(key="b", role="Senior Full Stack Engineer", posted_at="2026-12-10T08:00:00Z"),
            dict(key="c", role="Backend Engineer", posted_at="2026-12-12T08:00:00Z", flags="[\"strong\"]"),
            dict(key="d", role="Senior Engineer", found_at="2026-12-13T08:00:00Z"),
            dict(key="e", role="Lead C# Developer", posted_at="2026-12-13T08:00:00Z"),
        ]
        self.assertEqual([j["key"] for j in triage.rank(jobs, p)], ["e", "b", "c", "a", "d"])

    def pay_jobs(self):
        return [
            dict(key="star", role="Senior Full Stack Engineer", posted_at="2026-12-14T08:00:00Z"),
            dict(key="plain", role="Software Engineer", posted_at="2026-12-14T07:00:00Z"),
            dict(key="paid", role="Software Engineer", posted_at="2026-12-10T08:00:00Z",
                 salary_text="£85K/yr - £95K/yr"),
            dict(key="low", role="Software Engineer", posted_at="2026-12-13T08:00:00Z",
                 salary_text="£40K/yr - £50K/yr"),
            dict(key="day", role="Software Engineer", posted_at="2026-12-09T08:00:00Z", salary_text="£600/day"),
            dict(key="usd", role="Software Engineer", posted_at="2026-12-08T08:00:00Z", salary_text="$120K/yr"),
            dict(key="coded", role="Software Engineer", posted_at="2026-12-07T08:00:00Z",
                 salary_min=90000, salary_max=100000, currency="GBP", salary_period="year"),
        ]

    def keys(self, jobs, profile):
        return [j["key"] for j in triage.rank(jobs, profile)]

    def test_salary_first_is_off_by_default(self):
        p = uk_profile()
        self.assertFalse(p.search.rank_salary_first)
        self.assertFalse(p.search.rank_day_rate_first)
        self.assertEqual(self.keys(self.pay_jobs(), p),
                         ["star", "plain", "low", "paid", "day", "usd", "coded"])

    def test_salary_first_puts_stated_pay_at_or_above_the_floor_first(self):
        p = uk_profile()
        p.search.rank_salary_first = True
        # paid and coded are annual and at or above 70000; the rest keep the existing order
        self.assertEqual(self.keys(self.pay_jobs(), p),
                         ["paid", "coded", "star", "plain", "low", "day", "usd"])

    def test_floor_is_inclusive_and_uses_the_top_of_the_range(self):
        p = uk_profile()
        p.search.rank_salary_first = True
        jobs = [dict(key="a", role="Software Engineer", posted_at="2026-12-14T08:00:00Z"),
                dict(key="at", role="Software Engineer", posted_at="2026-12-01T08:00:00Z",
                     salary_text="£70,000"),
                dict(key="range", role="Software Engineer", posted_at="2026-12-02T08:00:00Z",
                     salary_text="£60K/yr - £75K/yr")]
        self.assertEqual(self.keys(jobs, p), ["range", "at", "a"])

    def test_day_rates_rank_first_only_when_asked(self):
        p = uk_profile()
        p.search.rank_day_rate_first = True
        self.assertEqual(self.keys(self.pay_jobs(), p),                   # alone it changes nothing
                         ["star", "plain", "low", "paid", "day", "usd", "coded"])
        p.search.rank_salary_first = True
        self.assertEqual(self.keys(self.pay_jobs(), p),
                         ["paid", "day", "coded", "star", "plain", "low", "usd"])

    def test_without_a_floor_any_stated_annual_salary_counts(self):
        p = uk_profile()
        p.search.salary_floor = 0.0
        p.search.rank_salary_first = True
        self.assertEqual(self.keys(self.pay_jobs(), p)[:3], ["low", "paid", "coded"])

    def test_profile_keys_are_read_and_validated(self):
        from jobinthebag import config
        p = config.parse_profile({"search": {"rank_salary_first": True, "rank_day_rate_first": True}})
        self.assertTrue(p.search.rank_salary_first and p.search.rank_day_rate_first)
        with self.assertRaises(ProfileError):
            config.parse_profile({"search": {"rank_salary_first": "yes"}})

    def test_examples_state_the_setting(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        f = root / "src" / "jobinthebag" / "data" / "profile.example.toml"
        self.assertRegex(f.read_text(encoding="utf-8"), r"(?m)^rank_salary_first = false")

    def test_star_needs_both_words(self):
        p = uk_profile()
        self.assertTrue(triage.is_star(dict(role="Principal AI Engineer"), p))
        self.assertFalse(triage.is_star(dict(role="Senior Plumber"), p))
        self.assertFalse(triage.is_star(dict(role="Said Engineer"), p))  # "ai" inside a word


class AgeTests(unittest.TestCase):
    def test_aged_out(self):
        p = uk_profile()
        old = dict(posted_at=(NOW - timedelta(hours=100)).isoformat())
        new = dict(posted_at=(NOW - timedelta(hours=10)).isoformat())
        self.assertTrue(triage.is_aged_out(old, p, NOW))
        self.assertFalse(triage.is_aged_out(new, p, NOW))
        self.assertTrue(triage.is_aged_out(dict(found_at="2026-12-01T00:00:00Z"), p, NOW))
        self.assertFalse(triage.is_aged_out({}, p, NOW))


if __name__ == "__main__":
    unittest.main()
