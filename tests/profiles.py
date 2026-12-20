"""Search settings for tests that need a concrete place, salary floor and stack.

The shipped defaults are neutral (remote, no salary floor, generic stack words), so a test that
depends on a London search sets these values itself instead of leaning on a default.
"""
import tomllib

from jobinthebag import config

UK_SEARCH_TOML = """
[search]
locations = ["London", "United Kingdom", "UK"]
remote_ok = true
remote_countries = ["United Kingdom", "UK"]
salary_floor = 70000
currency = "GBP"
stack_words = ["full-stack", "full stack", ".net", "c#", "backend", "angular", "react", "ai", "llm"]
exclude_languages = ["java", "golang", "c++", "rust", "php", "ruby", "scala", "kotlin", "swift"]
"""

TRACKS_AB_TOML = """
[[tracks]]
name = "A"
label = "Hands-on full-stack engineer"
resume = "tracks/a.txt"

[[tracks]]
name = "B"
label = "Second track"
resume = "tracks/b.txt"
"""


def uk_profile() -> config.Profile:
    """A Profile with an explicit London search and two tracks, A and B."""
    return config.parse_profile(tomllib.loads(UK_SEARCH_TOML + TRACKS_AB_TOML))
