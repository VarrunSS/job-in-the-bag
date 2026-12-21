# Contributing

Thanks for helping. A few steps get you started, and a few rules keep this project safe and easy to change.

## Get started
1. Clone the repository.
2. Run the demo: `python scripts/jobinthebag.py demo` (it is offline and needs only Python 3.11 or newer).
3. Run the tests (see "Running tests" below).
4. Run `python tools/pii_scan.py`. It must be clean.
5. Open a pull request. The template lists what to check.

Use `python3` on macOS and Linux, or `py -3` on Windows, if `python` is not found.

## Ground rules
- **No personal data, ever.** Fixtures and examples use fictional people and companies (`Sam Example`, `Examplecorp`, `example.com`).
  - Run `python tools/pii_scan.py` before every commit.
  - Put your own name, email and IDs in a private denylist at `~/.jobinthebag/denylist.txt`, one per line; the scan then checks for them too.
- **Never automate actions on job sites.** No applying, messaging, form submission or sign-in. Sources use public APIs or files the user already has. Public job pages are read only through the description chain in [decision 0002](docs/decisions/0002-jd-chain.md), which is off unless the user turns it on, and is slow, capped, signed out, and stops at the first block.
- **No disguises.** No browser User-Agent spoofing, no proxies, no retrying through a block.
- **The engine stays standard-library only.** That way users install nothing beyond Python 3.11+.
- **Rules live in code and tests, not prose.** A behaviour change needs a test that pins it.
- **Plain punctuation:** no en dashes or em dashes in code, docs or output.

By taking part you agree to the [code of conduct](CODE_OF_CONDUCT.md).

## Folder layout
```text
.claude-plugin/   plugin manifest, marketplace entry and icon
skills/           the /jobinthebag commands Claude follows
agents/           the score, tailor, critique, fetch and mail agents
src/jobinthebag/  the Python engine
app/              the dashboard page for the Claude desktop app
scripts/          jobinthebag.py, which runs the engine from a checkout without installing it
tools/            pii_scan.py (the personal-data scan), make_sample_docx.py (the sample DOCX) and
                  make_images.py (the README images and the icon, from fictional data)
tests/            unit tests (standard library only)
examples/         Sam Example, the fictional profile used by the demo
docs/             architecture, design and decisions
.github/          CI, issue forms and the pull request template
```

## Running tests
```bash
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```
On Windows PowerShell:
```powershell
$env:PYTHONPATH="src"; py -3 -m unittest discover -s tests -t .
```

CI also runs the linter, pinned to one version:
```bash
pipx run ruff==0.17.8 check .
```
The rules are listed in `pyproject.toml`.

## Adding a source
1. Implement `jobinthebag.sources.base.Source` in `src/jobinthebag/sources/<name>.py`:
   - take an injectable `http_get` for tests;
   - isolate per-board errors.
2. Register it in `build_sources` in `src/jobinthebag/sources/__init__.py`.
3. Add hand-written fictional fixtures in `tests/fixtures/sources/` and tests that use no network.
4. Document it in the README's source table and in `src/jobinthebag/data/profile.example.toml`.
