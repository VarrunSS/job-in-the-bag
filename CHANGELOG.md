# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project will use [semantic versioning](https://semver.org/) from its first release.

## [Unreleased]

The first public version.

### Added
- **Pipeline:** a resumable `next`/`submit` loop with its state in SQLite, rule-based filters, ranking, per-run limits and a run report.
- **Sources:** LinkedIn and Totaljobs alert emails (through Claude's mail tool, read-only IMAP, or `.eml` files), public Greenhouse, Lever and Ashby boards, and jobs added by hand.
- **Job descriptions:** a configurable chain that tries the company's public board, the public LinkedIn page (opt-in) and a signed-out browser pane.
- **Tailoring:** resumes built from an approved bullet bank, with a headline and summary written for the job's main needs, and checked by an honesty tracer against a facts ledger.
- **Review:** an independent critic, one round of fixes, and an optional recheck.
- **Export:** local PDF rendering with Chrome, Edge, Chromium or typst, or your own DOCX as the template through LibreOffice or Word.
- **Gap interview:** turns what the critics could not find into confirmed facts and approved bullets.
- **Dashboard:** one offline page with your to-do list, pipeline and jobs, in light and dark themes.
- **Dashboard app:** the dashboard as an app installed from the Claude desktop app. It reads your data on your own computer, and its buttons mark outcomes, remove jobs, export and open resumes (`app/dashboard-app.html`, `dashboard --app`).
- **One-line job rows:** each row shows its main step and one other button, with the rest in a ⋯ menu. The job title opens the posting, and double-clicking a row opens its resume folder.
- **Status filter:** a Status menu beside the dashboard filters shows every job with one status, such as Rejected or Withdrawn, with a count for each.
- **Job description in the job folder:** each job's folder keeps a copy of its job description beside the resume, for interview prep. Folders made earlier get one on the next run.
- **Outcomes:** application tracking, status sync from email, and response statistics with threshold suggestions.
- **Costs:** an estimate for each run and an optional budget per run.
- **Demo:** `jobinthebag demo` runs everything offline on a fictional candidate.
