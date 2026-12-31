<p align="center">
  <img src=".claude-plugin/icon.png" alt="" width="96">
</p>

<h1 align="center">JobInTheBag</h1>

<p align="center">
  <strong>Wake up to a shortlist, not an inbox.</strong><br>
  A Claude Code plugin that finds new jobs, scores them against your resume, and drafts a tailored resume<br>
  for the best ones, using only what you have confirmed is true. You review and apply.
</p>

<p align="center">
  <a href="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml"><img src="https://github.com/VarrunSS/job-in-the-bag/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="#requirements"><img src="https://img.shields.io/badge/python-3.11%2B-4f46e5" alt="Python 3.11+"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/dependencies-none-4f46e5" alt="No dependencies"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4f46e5" alt="MIT license"></a>
  <a href="#project-status"><img src="https://img.shields.io/badge/status-alpha-ff8f78" alt="Status: alpha"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#install">Install</a> ·
  <a href="#daily-use">Daily use</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#privacy-and-safety">Privacy</a> ·
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
    <img src="docs/images/dashboard-light.png" alt="The JobInTheBag dashboard with fictional data: how many resumes are ready to send, filters and a scored job list" width="900">
  </picture>
</p>

## Why JobInTheBag

Searching for a job means doing the same things every day: reading alert emails, opening dozens of postings, deciding which are worth your time, and adjusting your resume for each one. JobInTheBag does that routine work and leaves you a short list of good matches, each with a resume ready to check and send.

- **Honest by design.** The model never writes your resume freely. It picks and rewords bullets you approved, and code rejects any skill, number or title you have not confirmed.
- **You stay in control.** It never applies to a job, sends a message or submits a form. There is no code for any of these.
- **Private.** Your resume and history live in a folder on your machine. There is no server, no account and no telemetry.
- **Predictable cost.** Plain code does everything that has a right answer, so the model is used only for judgment. Every run ends with a cost estimate, and you can set a limit.
- **Nothing to install but Python.** The engine uses only the Python standard library.

## It says no to a dishonest resume

Give it a plan that stretches the truth, and code, not a prompt, refuses it. This is part of the real output for [a plan that is wrong on purpose](examples/sam-example/plan-bad.json):

```text
FAIL skills-by-role: RabbitMQ in Examplecorp bullet ex-3 is not confirmed for Examplecorp
FAIL numbers: 60% in Examplecorp bullet ex-1 is not in the source bullet or numbers.allowed
FAIL never-claim: 'Kubernetes' in Examplecorp bullet ex-3
FAIL banned-wording: 'passionate' in the summary; 'results-driven' in the summary
RESULT: FAIL (11 fail, 1 warn)
```

An honest plan passes, goes to a separate critic, and becomes a clean one-page resume:

<p align="center">
  <img src="docs/images/resume.png" alt="A tailored resume for the fictional candidate Sam Example" width="480">
</p>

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

Add `--keep` to keep the dashboard and the tailored resume (a Word file, and a PDF if you have a program that makes one).

> [!TIP]
> If `python` is not found, use `python3` on macOS and Linux, or `py -3` on Windows. The same goes for every command below.

## Install

### Requirements

| You need | Why |
|---|---|
| [Claude Code](https://claude.com/claude-code) | Runs the pipeline and makes the judgment calls |
| Python 3.11 or newer | Runs the engine. There are no packages to install |
| LibreOffice, or Word on Windows (optional) | Makes the PDF from the Word file of a resume, with the changes you made in it |
| Chrome, Edge, Chromium or [typst](https://typst.app) (optional) | Makes the PDF when there is no LibreOffice or Word. It cannot include changes you made in the Word file |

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
2. **Check each ready resume.** Tailoring saves it as a Word file, `<YourName>_Resume.docx`, in the job's folder. Read it, and change it in Word if you like. Then `export KEY` makes the PDF from that file.
3. **Apply yourself,** then record it with `mark KEY applied`. `/jobinthebag:sync-status` can find receipts, replies and rejections in your email for you.
4. **Now and then, run `/jobinthebag:gaps`**, or open the Gaps tab in the dashboard app. It asks about skills that jobs wanted and your resume did not show, so future resumes can include them if they are true.

> [!TIP]
> **Prefer an app?** The dashboard can also run in its own window from the Claude desktop app, with buttons that do the work, and it can set up your profile and resume there too. See [The dashboard app](docs/dashboard-app.md).

### In Claude Code

| Command | What it does |
|---|---|
| `/jobinthebag:scout` | A full run: collect, filter, score, tailor, critique and report |
| `/jobinthebag:gaps` | Asks about skills jobs wanted that your resume did not show |
| `/jobinthebag:sync-status` | Finds application receipts, replies and rejections in your email |
| `/jobinthebag:setup` | Creates or changes your profile |

### In a terminal

<details>
<summary>The commands you are most likely to use</summary>

Run these from the plugin folder as `python scripts/jobinthebag.py <command>`, or run `pip install .` once and use `jobinthebag <command>`.

| Command | What it does |
|---|---|
| `status` | Lists your jobs and their state |
| `dashboard` | Writes the dashboard, a single offline HTML page, and prints its path (`--app` prints it for the dashboard app instead) |
| `run since DATE` | Lets the next run look further back than the last one, at most 30 days |
| `run start`, `show`, `stop`, `pages` | Starts, shows and stops a scout run in the background, as the dashboard app does |
| `setup show`, `docx`, `draft`, `keep`, `set` | The steps of the first-time setup, as the dashboard app does them |
| `profile show`, `set`, `undo` | Reads, changes and restores your search preferences, as the dashboard app does |
| `profile look --file FILE` | Prints the look of a Word file, sent as JSON, without keeping it |
| `resume show`, `set`, `undo` | Reads your main resume, changes one part of it, and restores it |
| `bullets show`, `set`, `undo` | Reads your bullet bank, adds, edits or deletes one bullet, and restores it |
| `facts show`, `set`, `undo` | Reads your facts, changes one skill, never-claim entry or list of numbers, and restores them |
| `data show`, `clear`, `restore`, `delete` | Clears your profile, your resume alone, or everything into a backup, and restores or deletes a backup |
| `gaps show`, `set`, `undo`, `later` | Reads the gap topics that wait for you, stores one answer, takes back the last one, and hides the gap prompt on the dashboard until a new gap turns up |
| `word KEY` | Shows where the Word file of a tailored resume is |
| `export KEY` | Makes the PDF from that Word file, with your changes |
| `tailor KEY` | Tailors a job in the next run, outside the per-run limit and even below the threshold |
| `mark KEY applied` | Records that you applied, or an outcome such as `interview` or `rejected` |
| `unmark KEY` | Takes back your last `mark` |
| `add --url URL --jd-file FILE` | Adds a job you found yourself |
| `remove KEY` / `restore KEY` | Hides a job / brings back one the filters dropped |
| `report` | Shows the last run's report again |
| `stats` | Shows your reply and interview rates, with suggestions |
| `template import FILE --track NAME` | Uses your own DOCX resume as the design for a track |
| `forget KEY` | Lists the data and files kept for a job. With `--yes`, deletes them |
| `doctor` | Checks your setup and says what to fix |

`KEY` is a job's id, such as `li:4012345678`, as shown by `status`. Run any command with `--help` for its options, or see [every command](docs/architecture.md#commands).

</details>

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
| Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee | The public job boards of companies you list |
| Reed | A UK job site, searched by job title with your own free key |
| By hand | Any job you add with `add` |

Alert emails don't include the job description, so the engine looks for it in this order:

1. The company's own public job board.
2. The public job page, **only if you turn it on.** Claude reads it slowly in the Claude app's browser pane, signed out of LinkedIn. Your LinkedIn account is never used.
3. You, by pasting it.

> [!NOTE]
> LinkedIn's terms forbid automated access, including to public pages, so reading them is off by default. Setup asks whether you want it. See [decision 0002](docs/decisions/0002-jd-chain.md).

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
| `[limits] fetch_per_run` | `15` | Most job descriptions read in one run. The other jobs wait for the next one |
| `[export] auto_export` | `false` | Exports a resume as soon as it is ready, when the job scores `auto_score` (`75`) or more |
| `[jd] chain` | `["boards"]` | Where job descriptions come from. Add `"browser"` to let Claude read public job pages |
| `[costs] max_per_run` | `0` (no limit) | Stops starting new model work at this estimated cost, in US dollars |

To keep your profile somewhere else, set the `JOBINTHEBAG_HOME` environment variable to that folder.

### What a run costs

The engine filters jobs before any model sees them, so you pay only for the jobs that pass. Scoring a job is cheap. Tailoring is the expensive step, because it includes the critic and any fixes, which is why only the top few jobs are tailored per run. Each report ends with an estimate based on figures you can adjust under `[costs]`. It is an estimate, not a bill: with a Claude subscription, runs use your plan's allowance, and with an API key you pay for the tokens used.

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
No, never. If you turn on reading public job pages, it reads them signed out, slowly and with a limit per run.

**Does it work outside the UK?**
Yes. Locations, currency and salary floor are your settings. Alert emails are parsed for LinkedIn and Totaljobs today. Indeed is on the [roadmap](docs/roadmap.md).

**Can I use it without Claude Code?**
The demo and the terminal commands work on their own. Scoring, tailoring and critiques need Claude.

**There is no PDF.**
Making one needs LibreOffice, Word on Windows, Chrome, Edge, Chromium or typst. Without them, open the Word file in the program you use and save it as a PDF there.

**A resume says `needs review`.**
The honesty check failed 3 times, usually because a job asks for something your facts don't show. Check the job, add the true facts with `/jobinthebag:gaps`, and run `tailor KEY` again.

**Can my resume keep its own design?**
Yes, in two ways. In the dashboard app, add a Word file under **Resume look** in **Preferences**: new resumes take its fonts, colours, margins and spacing, in one column, on Windows, Mac and Linux. Or import your own DOCX with `template import` to keep its whole layout. That needs LibreOffice, or Word on Windows.

**How do I update or remove it?**
Update with `/plugin marketplace update jobinthebag`, and remove it with `/plugin uninstall jobinthebag@jobinthebag`. Removing the plugin leaves your data in `~/.jobinthebag`. Delete that folder yourself if you want it gone, or use **Your data** in the dashboard app to clear it with a backup.

## Project status

JobInTheBag is alpha software (0.1.0-dev). Its tests run on Windows, macOS and Linux with Python 3.11 to 3.14, but settings and file formats may still change before the first release. See the [roadmap](docs/roadmap.md) and the [changelog](CHANGELOG.md).

## Documentation

Start at the [docs index](docs/README.md): [architecture](docs/architecture.md), [tailoring design](docs/design/tailoring.md), [the dashboard app](docs/dashboard-app.md), [scheduling](docs/scheduling.md), [decisions](docs/decisions), [privacy](docs/privacy.md) and [security](SECURITY.md).

## Contributing

Contributions are welcome. New job sources are a good place to start. [CONTRIBUTING.md](CONTRIBUTING.md) has the first steps, the folder layout and how to run the tests.

## License

[MIT](LICENSE)
