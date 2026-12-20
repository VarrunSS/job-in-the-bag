# 0001: Foundations

Status: accepted (2026-12-14). The "never scrape" consequence is replaced by [0002](0002-jd-chain.md).

## Context
A job search assistant can be written as a prompt alone, but that has several problems:
- rules written in prose are followed differently from run to run, and cannot be tested;
- state kept in a conversation is lost when the session ends;
- reading job pages through the user's own signed-in browser puts their account at risk;
- state kept in two places drifts apart;
- connector tool names differ between accounts.

JobInTheBag needs a design that anyone can install, and that has none of those problems.

## Decisions
1. **Distribution:** a Claude Code plugin with the Python engine inside it, run from `${CLAUDE_PLUGIN_ROOT}`, so there is no pip install. It is also installable with pip for people who use the CLI alone.
2. **Engine dependencies:** standard library only (Python 3.11+). The profile is TOML, read with `tomllib`. Tests use `unittest`.
3. **System of record:** SQLite in the user's profile folder. A Google Sheet, if wanted, could be added later as an optional view.
4. **Process ownership:** the engine sequences every step through `next`/`submit`. The skills contain no pipeline rules.
5. **Sources:** alert emails the user already receives, public ATS board APIs, and manual add. No source automates browsing of a job site.
6. **Resume format:** JSON Resume tracks plus a facts ledger and a bullet bank, rendered to PDF locally. No Google account is needed.
7. **Auto-export:** off by default. When it is enabled, a PDF is exported only after the honesty check and the critic's review.
8. **License:** MIT.
9. **Name:** the plugin, command and Python package are all `jobinthebag`. The plugin needs no PyPI release.

## Consequences
- Users need only Python and Claude Code. Google is optional.
- Jobs that are known only from an email, and that are not on a public board, need the user to paste the description. This was accepted in exchange for never scraping; see 0002 for what replaced it.
