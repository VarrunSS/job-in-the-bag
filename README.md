<p align="center">
  <img src=".claude-plugin/icon.png" alt="" width="96">
</p>

<h1 align="center">JobInTheBag</h1>

<p align="center">
  A local-first job search pipeline for <a href="https://claude.com/claude-code">Claude Code</a>.<br>
  It finds jobs, scores them against your resume, and tailors an honest resume for the best ones.
</p>

<p align="center">
  <a href="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml"><img src="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: alpha">
</p>

![The dashboard, showing the fictional demo data](docs/images/dashboard.png)

Run it once a day. It:

1. **Collects** new jobs from your alert emails and the public job boards of companies you follow.
2. **Filters** out the wrong locations, salaries, titles and companies, using plain rules.
3. **Scores** the rest against your resume, with reasons.
4. **Tailors** a resume for the strongest matches, using only facts and bullets you have confirmed.
5. **Reviews** each one with a separate critic and applies its fixes.
6. **Exports** an ATS-friendly PDF on your machine when you ask for it.

**It never applies to a job, sends a message or submits a form.** You stay the one who applies.

## Try the demo

The demo runs offline and makes no model calls. You need only Python 3.11 or newer:

```
git clone https://github.com/VarrunSS/job-in-the-bag.git
cd job-in-the-bag
python scripts/jobinthebag.py demo
```

It takes a fictional candidate, Sam Example, through the full pipeline with recorded answers, and prints each step. Add `--keep` to keep the resume and dashboard it makes.

## Install

You need:

- [Claude Code](https://claude.com/claude-code).
- Python 3.11 or newer. There are no packages to install.
- For PDFs: Chrome, Edge, Chromium or [typst](https://typst.app). Without one you get HTML. To use your own DOCX as the template, you also need LibreOffice, or Word on Windows.

In Claude Code:

```
/plugin marketplace add VarrunSS/job-in-the-bag
/plugin install jobinthebag@jobinthebag
/jobinthebag:setup
```

Setup asks about your search, imports your resume, and builds your facts and bullets in a short interview. Everything it saves goes into a private folder outside this repo, `~/.jobinthebag`.

## Use it

In Claude Code:

| Command | What it does |
|---|---|
| `/jobinthebag:scout` | Does a full run, from collecting jobs to the report |
| `/jobinthebag:gaps` | Asks about skills that jobs wanted and your resume did not show |
| `/jobinthebag:sync-status` | Finds application receipts, replies and rejections in your email |
| `/jobinthebag:setup` | Creates or changes your profile |

In a terminal, from this folder, as `python scripts/jobinthebag.py <command>` (or run `pip install .` once and use `jobinthebag <command>`):

| Command | What it does |
|---|---|
| `status` | Lists your jobs and their state |
| `dashboard` | Writes the dashboard page and prints its path |
| `export KEY` | Makes the PDF for a job that is `ready` |
| `tailor KEY` | Queues a job for tailoring in the next run, outside the per-run limit |
| `mark KEY applied` | Records an application, or an outcome such as `interview` or `rejected` |
| `add --url URL --jd-file FILE` | Adds a job by hand |
| `remove KEY` / `restore KEY` | Hides a job / brings back one the filters dropped |
| `stats` | Shows response and interview rates, with suggestions |
| `doctor` | Checks your setup |

`KEY` is the job's id, as shown by `status`. Use `--help` for the full list. To run it every day, see [Scheduling](docs/scheduling.md).

## How it works

```mermaid
flowchart LR
    A[Alert emails<br>Job boards] --> B[Filter]
    B --> C[Score]
    C --> D[Tailor]
    D --> E[Honesty check]
    E --> F[Critic]
    F -- fixes --> D
    F --> G[Ready]
    G --> H[You export<br>and apply]
```

- **A Python engine does everything that has a right answer:** collecting, filtering, limits, checks, rendering and reports. It uses only the standard library.
- **Claude does only the judgment:** borderline titles, fit scores, tailoring plans and critiques.
- **Every step is saved in SQLite,** so an interrupted run carries on where it stopped.

## Honest tailoring

The model never writes your resume directly. It writes a plan that picks, orders and rewords bullets from your approved list, and the engine builds the resume from that plan. Before anything is marked ready, code checks the plan against your facts and rejects:

- a skill in a role where you did not use it, or anything on your never-claim list;
- a number that is not in your facts or the original bullet;
- a change to your name, dates or job titles;
- a bullet reworded so far that it no longer matches its source;
- hidden characters and look-alike letters.

The check is strict, so it sometimes rejects an honest phrase and the model tries again. It can't tell whether your own facts are true, so read every resume before you send it.

## Where jobs come from

| Source | What it reads |
|---|---|
| Alert emails | LinkedIn and Totaljobs alerts you already receive, through Claude's mail tool, read-only IMAP, or `.eml` files you save |
| Greenhouse, Lever, Ashby | The public job boards of companies you list |
| By hand | Any job you add with `add` |

Alert emails don't include the job description, so the engine looks for it in this order:

1. The company's own public job board.
2. The public job page, read slowly in the Claude app's browser pane, which must be signed out of LinkedIn. Your LinkedIn account is never used.
3. You, by pasting it.

> [!NOTE]
> LinkedIn's terms forbid automated access, including to public pages. Step 2 is on by default. To turn it off, set `chain = ["boards"]` under `[jd]` in your profile. A direct LinkedIn request is also available and is off by default. See [decision 0002](docs/decisions/0002-jd-chain.md).

## Settings and cost

Your settings are in `~/.jobinthebag/profile.toml`. The [example profile](src/jobinthebag/data/profile.example.toml) explains every one. These are the ones you are most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `[search] locations` | `["Remote"]` | Where you would work |
| `[search] salary_floor` | `0` (off) | Drops jobs whose stated salary is below this |
| `[thresholds] tailor` | `70` | Tailors jobs that score this or higher |
| `[limits] tailor_per_run` | `3` | Most resumes tailored automatically in a run |
| `[costs] max_per_run` | `0` (no limit) | Stops new model work at this estimated cost, in US dollars |

Tailoring uses by far the most model time. Each report ends with a rough cost estimate, based on figures you can adjust under `[costs]`. It is not a bill.

## Privacy

Your resume, jobs and history stay in `~/.jobinthebag`. There is no server and no telemetry. Claude processes your resume, the job descriptions and, unless you use IMAP mode, your alert emails, under your own Claude account's data settings. See [Privacy](docs/privacy.md) and [Security](SECURITY.md).

## Documentation

- [Architecture](docs/architecture.md): the engine, its data and every command in detail
- [Tailoring design](docs/design/tailoring.md): facts, plans and the honesty checks
- [Scheduling](docs/scheduling.md): daily runs on Windows, macOS and Linux
- [Decisions](docs/decisions): why it is built this way
- [Roadmap](docs/roadmap.md) and [Changelog](CHANGELOG.md)

## Contributing

Contributions are welcome, and new job sources are a good place to start. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. To run the tests:

```
PYTHONPATH=src python -m unittest discover -s tests -t .
```

## License

[MIT](LICENSE)
