<p align="center">
  <img src=".claude-plugin/icon.png" alt="" width="96">
</p>

<h1 align="center">JobInTheBag</h1>

<p align="center">
  <strong>Your daily job search, done for you in Claude Code. Applying stays with you.</strong><br>
  It finds new jobs, scores them against your resume, and writes an honest, tailored resume for the best ones.
</p>

<p align="center">
  <a href="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml"><img src="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/dependencies-none-brightgreen" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/status-alpha-orange" alt="Status: alpha">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#install">Install</a> ·
  <a href="#daily-use">Daily use</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#faq">FAQ</a>
</p>

![The dashboard, showing the fictional demo data](docs/images/dashboard.png)

## Why JobInTheBag

Searching for a job means doing the same things every day: reading alert emails, opening dozens of postings, deciding which are worth your time, and adjusting your resume for each one. JobInTheBag does that routine work and leaves you a short list of good matches, each with a resume ready to check and send.

- **Honest by design.** The model never writes your resume freely. It picks and rewords bullets you approved, and code rejects any skill, number or title you have not confirmed.
- **You stay in control.** It never applies to a job, sends a message or submits a form. There is no code for any of these.
- **Private.** Your resume and history live in a folder on your machine. There is no server, no account and no telemetry.
- **Cheap and predictable.** Plain code does everything that has a right answer, so the model is used only for judgment. Every run ends with a cost estimate, and you can set a limit.
- **Nothing to install but Python.** The engine uses only the Python standard library.

## Quick start

See the whole pipeline in under a minute. The demo is offline, makes no model calls and needs only Python 3.11 or newer:

```bash
git clone https://github.com/VarrunSS/job-in-the-bag.git
cd job-in-the-bag
python scripts/jobinthebag.py demo
```

It takes a fictional candidate, Sam Example, through every step with recorded answers. The end of the run looks like this:

```text
Collected: 8 (duplicates: 2)
Dropped: 4 (excluded title word 1, salary below floor 1, location outside search area 1, judge 1)
Scored: 2, shortlisted: 2, skipped: 0

Shortlisted:
- Examplecorp | Senior .NET Engineer | score 84 | track A | C#, ASP.NET Core, Azure Functions and Angular all match the JD; Kafka is a gap.
- Samplesoft | Senior Backend Engineer | score 63 | track A | Backend role, but it wants Python and PostgreSQL as the main stack.

Ready to send (render with `jobinthebag export KEY`):
- li:2000000101 | Examplecorp | Senior .NET Engineer | score 84

Estimated model cost this run: $1.31
```

Add `--keep` to keep the tailored PDF and the dashboard it makes.

## Install

### Requirements

| You need | Why |
|---|---|
| [Claude Code](https://claude.com/claude-code) | Runs the pipeline and makes the judgment calls |
| Python 3.11 or newer | Runs the engine. There are no packages to install |
| Chrome, Edge, Chromium or [typst](https://typst.app) (optional) | Makes PDFs. Without one, resumes are saved as HTML |
| LibreOffice, or Word on Windows (optional) | Only to use your own DOCX resume as the template |

### Set up

In Claude Code:

```text
/plugin marketplace add VarrunSS/job-in-the-bag
/plugin install jobinthebag@jobinthebag
/jobinthebag:setup
```

Setup is a short conversation. It:

1. asks where you want to work, your minimum salary, and the titles you want and never want;
2. imports your resume (a PDF, a DOCX or pasted text), word for word;
3. asks, one skill at a time, where you used each skill and how well you know it, and saves only what you confirm;
4. connects your job sources: alert emails and the job boards of companies you follow;
5. checks everything with `doctor`.

Everything it saves goes into your private profile folder, `~/.jobinthebag`, never into this repository.

## Daily use

Run `/jobinthebag:scout` once a day, by hand or [on a schedule](docs/scheduling.md). Then:

1. **Read the report** or open the dashboard. It lists the shortlist, with a score and a reason for each job, and the resumes that are ready.
2. **Check each ready resume.** Export the ones you like with `export KEY`, which saves an ATS-friendly PDF named `<YourName>_Resume.pdf`.
3. **Apply yourself,** then record it with `mark KEY applied`. `/jobinthebag:sync-status` can find receipts, replies and rejections in your email for you.
4. **Now and then, run `/jobinthebag:gaps`.** It asks about skills that jobs wanted and your resume did not show, so future resumes can include them if they are true.

### The dashboard as an app (optional)

If you use the Claude desktop app, the dashboard can run as an app of its own. It shows fresh data each time it opens, and its buttons do the work: mark an outcome, remove a job (after you confirm), export, and open the PDF, its folder or the posting. Steps that need Claude, such as tailoring, still copy a command for you.

1. Ask Claude to set it up (`/jobinthebag:setup` offers it), or create a private artifact from `app/dashboard-app.html` yourself and give it the `desktop` capability.
2. Open it in the Claude desktop app, click the **⋯** menu and choose **Install as app (beta)**.
3. In the app, enter your Python command (for example `py -3`) and the plugin folder, then allow full access when asked. The app needs it to run JobInTheBag on your computer.

The artifact holds only the page, never your data: the app reads your profile folder on your computer each time. It runs only a fixed set of JobInTheBag commands (mark, remove and undo, restore, export and check) and opens only resumes, their folders and job postings. The design is in [docs/design/desktop-app.md](docs/design/desktop-app.md).

### In Claude Code

| Command | What it does |
|---|---|
| `/jobinthebag:scout` | A full run: collect, filter, score, tailor, critique and report |
| `/jobinthebag:gaps` | Asks about skills jobs wanted that your resume did not show |
| `/jobinthebag:sync-status` | Finds application receipts, replies and rejections in your email |
| `/jobinthebag:setup` | Creates or changes your profile |

### In a terminal

Run these from the plugin folder as `python scripts/jobinthebag.py <command>`, or run `pip install .` once and use `jobinthebag <command>`.

| Command | What it does |
|---|---|
| `status` | Lists your jobs and their state |
| `dashboard` | Writes the dashboard, a single offline HTML page, and prints its path (`--app` prints it for the dashboard app instead) |
| `export KEY` | Makes the PDF for a job that is ready |
| `tailor KEY` | Tailors a job in the next run, outside the per-run limit and even below the threshold |
| `mark KEY applied` | Records that you applied, or an outcome such as `interview` or `rejected` |
| `add --url URL --jd-file FILE` | Adds a job you found yourself |
| `remove KEY` / `restore KEY` | Hides a job / brings back one the filters dropped |
| `stats` | Shows your reply and interview rates, with suggestions |
| `doctor` | Checks your setup and says what to fix |

`KEY` is a job's id, such as `li:4012345678`, as shown by `status`. Run any command with `--help` for its options.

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

JobInTheBag splits the work in two:

- **A Python engine does everything that has a right answer:** collecting jobs, filtering, removing duplicates, limits, honesty checks, rendering and reports.
- **Claude does only the judgment:** borderline titles, fit scores, tailoring plans and critiques. Scoring, tailoring and critiques each run in a separate agent that gets only the files it needs, and the critic is never the agent that did the tailoring.

The engine asks Claude for one step at a time and saves every result in a local SQLite database, so an interrupted run carries on where it stopped.

### Key ideas

| Term | Meaning |
|---|---|
| **Track** | A version of your resume for one kind of role, for example backend or full stack. Most people need one or two |
| **Facts** | What is true about you, per role: skills, how well you know them, years, and numbers you can claim. Also a never-claim list |
| **Bullets** | Your approved resume bullets. Tailoring can choose, order and lightly reword them, but not invent new ones |
| **Plan** | What the tailor writes: which bullets to use, in what order and with what wording. The engine builds the resume from it |
| **Critic** | A separate agent that reads each tailored resume against the job and either approves it or asks for fixes |

### Honest tailoring

Before a resume is marked ready, code checks its plan against your facts and rejects:

- a skill in a role where you did not use it, or anything on your never-claim list;
- a number that is not in your facts or in the original bullet;
- a change to your name, dates or job titles;
- a bullet reworded so far that it no longer matches its source;
- hidden characters and look-alike letters.

When a check fails, the tailor gets the reason and tries again, up to 3 times. After that the job waits for you as `needs review`. The check can't tell whether your own facts are true, so read every resume before you send it. More in [Tailoring design](docs/design/tailoring.md).

### Where jobs come from

| Source | What it reads |
|---|---|
| Alert emails | LinkedIn and Totaljobs alerts you already get, saved by Claude's mail tool, read from your mailbox (read-only IMAP), or dropped in as `.eml` files |
| Greenhouse, Lever, Ashby | The public job boards of companies you list |
| By hand | Any job you add with `add` |

Alert emails don't include the job description, so the engine looks for it in this order:

1. The company's own public job board.
2. The public job page, read slowly in the Claude app's browser pane, signed out of LinkedIn. Your LinkedIn account is never used.
3. You, by pasting it.

> [!NOTE]
> LinkedIn's terms forbid automated access, including to public pages. Step 2 is on by default. To turn it off, set `chain = ["boards"]` under `[jd]` in your profile. See [decision 0002](docs/decisions/0002-jd-chain.md).

## Configuration

Your settings are in `~/.jobinthebag/profile.toml`. The [example profile](src/jobinthebag/data/profile.example.toml) explains every one. The ones you are most likely to change:

| Setting | Default | Meaning |
|---|---|---|
| `[search] locations` | `["Remote"]` | Where you would work |
| `[search] remote_ok` | `true` | Keeps remote roles. Set to `false` to keep only roles in your locations |
| `[search] salary_floor` | `0` (off) | Drops jobs whose stated salary is below this, in `currency` |
| `[thresholds] shortlist` | `55` | Jobs scoring this or higher are shortlisted |
| `[thresholds] tailor` | `70` | Shortlisted jobs scoring this or higher get a tailored resume |
| `[limits] tailor_per_run` | `3` | Most resumes tailored automatically in one run |
| `[costs] max_per_run` | `0` (no limit) | Stops starting new model work at this estimated cost, in US dollars |

To keep your profile somewhere else, set the `JOBINTHEBAG_HOME` environment variable to that folder.

### What a run costs

The engine filters jobs before any model sees them, so you pay only for the jobs that pass. Scoring a job is cheap. Tailoring is the expensive step, because it includes the critic and any fixes, which is why only the top few jobs are tailored per run. Each report ends with an estimate based on figures you can adjust under `[costs]`. It is an estimate, not a bill.

## Privacy and safety

- **Your data stays on your machine.** Your resume, facts, jobs and history are in `~/.jobinthebag`. Nothing is uploaded except what Claude reads during a step.
- **What Claude sees:** your resume, facts and bullets, the job descriptions and, unless you use IMAP mode, your alert emails. This is covered by your own Claude account's data settings.
- **Job text is treated as data, not instructions.** Agents are told never to follow text inside a posting or an email, job details are cleaned and shortened before a model sees them, and every result is checked by code before it is used.
- **It never acts for you.** No applications, messages or form submissions.

See [Privacy](docs/privacy.md) and [Security](SECURITY.md).

## FAQ

**Will it apply to jobs for me?**
No. It prepares the shortlist and the resumes. You decide and you apply.

**Does it use my LinkedIn account?**
No. It reads public job pages signed out, slowly and with a limit per run, and you can turn that off completely.

**Does it work outside the UK?**
Yes. Locations, currency and salary floor are your settings. Alert emails are parsed for LinkedIn and Totaljobs today. Indeed is on the [roadmap](docs/roadmap.md).

**Can I use it without Claude Code?**
The demo and the terminal commands work on their own. Scoring, tailoring and critiques need Claude.

**I got HTML instead of a PDF.**
Install Chrome, Edge, Chromium or typst, then run `doctor` to confirm it is found.

**A resume says `needs review`.**
The honesty check failed 3 times, usually because a job asks for something your facts don't show. Check the job, add the true facts with `/jobinthebag:gaps`, and run `tailor KEY` again.

**Can my resume keep its own design?**
Yes. Setup can import your DOCX as the template for a track, so tailored resumes keep its fonts and layout. This needs LibreOffice, or Word on Windows.

## Project status

JobInTheBag is alpha software (0.1.0-dev). Its tests run on Windows, macOS and Linux with Python 3.11 to 3.13, but settings and file formats may still change before the first release. See the [roadmap](docs/roadmap.md) and the [changelog](CHANGELOG.md).

## Documentation

| Read | For |
|---|---|
| [Architecture](docs/architecture.md) | The engine, its data, every command and every status |
| [Tailoring design](docs/design/tailoring.md) | Facts, plans and the honesty checks |
| [Scheduling](docs/scheduling.md) | Daily runs on Windows, macOS and Linux |
| [Decisions](docs/decisions) | Why it is built this way |
| [Privacy](docs/privacy.md) and [Security](SECURITY.md) | What is stored, what is shared, how to report a problem |

## Contributing

Contributions are welcome. New job sources are a good place to start. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

```text
.claude-plugin/   plugin manifest
skills/           the /jobinthebag commands Claude follows
agents/           the score, tailor, critique, fetch and mail agents
src/jobinthebag/  the Python engine
tests/            unit tests (standard library only)
examples/         Sam Example, the fictional profile used by the demo
docs/             architecture, design and decisions
```

To run the tests:

```bash
PYTHONPATH=src python -m unittest discover -s tests -t .
```

## License

[MIT](LICENSE)
