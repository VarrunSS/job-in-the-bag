# Contributing

Thanks for helping. A few rules keep this project safe and easy to change.

## Ground rules
- **No personal data, ever.** Fixtures and examples use fictional people and companies (`Sam Example`, `Examplecorp`, `example.com`).
  - Run `python tools/pii_scan.py` before every commit.
  - Put your own name, email and IDs in a private denylist at `~/.jobinthebag/denylist.txt`, one per line; the scan then checks for them too.
- **Never automate actions on job sites.** No applying, messaging, form submission or sign-in. Sources use public APIs or files the user already has. Public job pages are read only through the description chain in [decision 0002](docs/decisions/0002-jd-chain.md), which is slow, capped, signed out, and stops at the first block.
- **No disguises.** No browser User-Agent spoofing, no proxies, no retrying through a block.
- **The engine stays standard-library only.** That way users install nothing beyond Python 3.11+.
- **Rules live in code and tests, not prose.** A behaviour change needs a test that pins it.
- **Plain punctuation:** no en dashes or em dashes in code, docs or output.

## Running tests
```
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```
On Windows PowerShell: `$env:PYTHONPATH="src"; python -m unittest discover -s tests -t . -v`

CI also runs `ruff check .` (the version pinned in `.github/workflows/ci.yml`, with the rules listed in `pyproject.toml`).

## Adding a source
1. Implement `jobinthebag.sources.base.Source` in `src/jobinthebag/sources/<name>.py`:
   - take an injectable `http_get` for tests;
   - isolate per-board errors.
2. Register it in `build_sources` in `src/jobinthebag/sources/__init__.py`.
3. Add hand-written fictional fixtures in `tests/fixtures/sources/` and tests that use no network.
4. Document it in the README's source table and in `src/jobinthebag/data/profile.example.toml`.
