# Architecture

JobInTheBag has two halves:

- **The engine** (`src/jobinthebag`, Python 3.11+, standard library only) owns everything deterministic: state, sources, de-duplication, filters, ranking, limits, checks and reports.
- **The Claude Code plugin** (`.claude-plugin`, `skills`, `agents`) does only what needs judgment: judging titles, scoring fit, tailoring and critique.

The engine drives and Claude executes. The skill runs one loop:

```
loop:
  jobinthebag next --json          -> one action (JSON) or {"action": "done"}
  do the action (with the agent it names, if any)
  jobinthebag submit <action id> --file <result.json>
```

Every step is saved to SQLite before the next one starts. A run that is killed or paused continues from the same place on the next `jobinthebag next`.

## Contents

- [Profile folder](#profile-folder)
- [Commands](#commands)
- [State (SQLite)](#state-sqlite)
- [Job statuses](#job-statuses)
- [Actions](#actions)
- [Your own resume as the template](#your-own-resume-as-the-template)
- [What the critic approved](#what-the-critic-approved)
- [Data that changes while an action is open](#data-that-changes-while-an-action-is-open)
- [Stale runs](#stale-runs)
- [Budget](#budget)
- [Outcomes, status sync and stats](#outcomes-status-sync-and-stats)
- [Gap interview](#gap-interview)
- [Dashboard](#dashboard)
- [Statistics](#statistics)
- [Mail mode: IMAP](#mail-mode-imap), with [A Gmail app password](#a-gmail-app-password)
- [Demo](#demo)
- [Sources](#sources)
- [Ranking](#ranking-before-the-fetch-limit)
- [Forgetting a job](#forgetting-a-job)
- [What the engine never does](#what-the-engine-never-does)

## Profile folder

`$JOBINTHEBAG_HOME`, or `~/.jobinthebag` when that is unset. It is never in git.

```
profile.toml          settings (see src/jobinthebag/data/profile.example.toml)
tracks/*.json         one resume per track (JSON Resume format)
facts.toml            what is true per role
bullets.toml          approved bullets, and the most of each company on one resume
jobinthebag.db        SQLite state
cache/jd/<name>.txt   saved job descriptions (<name> is the job key as a safe file name, see below)
inbox/                alert emails saved for parsing (.eml or Gmail JSON)
backups/              profile.toml, bullets.toml and facts.toml as they were before the last save in the desktop app or gap answer
work/<action id>/     files exchanged with Claude for one action
out/<YYYY-MM>/<Company> - <Role> (<name>)/   the job's resume files and a copy of its job description
```

**File names from job keys.** One function (`config.key_safe`) turns a key into a file or folder name, wherever a key becomes a path (`cache/jd`, `work/<key>`, `out/<key>`). `:` becomes `_`, so `li:123` is `li_123`. Only `A-Z a-z 0-9 . _ -` survive: any other character is replaced by `_`, `..` is collapsed, leading dots and dashes are dropped, and the name is cut at 80 characters. When anything beyond the `:` changed, an 8 character hash of the original key is appended, so two odd keys never share a name (`gh:b:12?34` is `gh_b_12_34-<hash>`). A name can never leave its folder.

**The job description beside the resume.** Whenever the engine writes a resume into a job's folder, it copies the cached job description there as `Job description.txt`, for interview prep. A run also adds the copy to any job folder that lacks one. The cache copy stays, because scoring and tailoring read it.

## Commands

Run `jobinthebag --help`, or `jobinthebag COMMAND --help`, for every option. When the plugin is not installed as a command, use `python scripts/jobinthebag.py` in the same place (`py -3 scripts/jobinthebag.py` on Windows).

| Command | What it does |
|---|---|
| `init` | Creates the profile folder from the example profile. It never overwrites an existing `profile.toml`. |
| `doctor` | Checks the setup: Python, the profile folder, profile, tracks and database, the PDF and DOCX renderers, the job description chain and the mail settings. |
| `validate-profile-data` | Checks the tracks JSON, `bullets.toml` and `facts.toml`. |
| `demo [--keep]` | Runs the whole pipeline offline on a fictional candidate (see "Demo"). |
| `next [--json]` | Does every automatic step, then prints the next action for Claude, or `done`. |
| `submit ID (--file F or --json J)` | Submits the result of an action. `--accept-data-change` is for you only (see "Data that changes while an action is open"). |
| `skip ID` | Closes an action without a result. |
| `report` | Shows the last run report. |
| `status [--status S] [--limit N]` | Lists jobs, optionally of one status. |
| `add` | Adds a job by hand (`--url`, `--company`, `--role`, `--location`), or pastes a description for a `needs_jd` job (`--key`, with `--jd-file` or `--jd-text`). |
| `describe KEY` | Saves the description of a waiting job from stdin, for the app's **Paste description**. Refuses a link, a sign-in page and a text that is too short, and a job that has been scored. |
| `tailor KEY` | Queues a manual tailor for a job, outside the per-run cap. |
| `check KEY [--plan F] [--track T]` | Runs the honesty, keyword and length checks on a job's plan. |
| `render KEY [--plan F] [--track T]` | Writes the job's resume as a Word file and a PDF into its output folder. |
| `word KEY [--json]` | Says where a tailored job's Word file is, and makes it if it is not there yet. |
| `export KEY [--force]` | Makes the PDF of a ready job from its Word file and sets it to `exported`. An exported job can be exported again after a change in Word. |
| `template import FILE --track T [--yes]` | Keeps your own DOCX resume as the look of a track's resumes. |
| `mark KEY STATUS [--date D] [--note T]` | Records an outcome you report. |
| `unmark KEY...` | Takes back the last outcome you marked on each job, all or none. |
| `inbox save FILE ID [FILE ID ...]` | Puts emails that Claude Code kept as tool results into the inbox, many with one command. It takes nothing else, so the mail helper needs no copy command. |
| `run since DATE` | Lets the next run look back to that day, at most 30 days ago, until everything since then was read. `off` takes it back. `run start --since DATE` does it for the run it starts. See "Look further back" in `docs/design/run-scout.md`. |
| `run start [--allow N] [--take-over] [--since DATE]`, `show`, `stop`, `pages` | Runs the scout in the background, as the desktop app does. `show` prints how any run is going and only reads. `pages` lets the next run from a chat read the waiting job pages and nothing else. See [Runs in the background](#runs-in-the-background). |
| `opened KEY` | Remembers that you opened a posting to apply, so the dashboard offers Mark applied next. |
| `mark-stale [--days N]` | Sets `no-reply` on `applied` jobs older than N days with no outcome. |
| `sync-plan [--days N]` | Prints JSON for Claude: a mail query and the open applications. |
| `sync-apply --file F [--force]` | Applies the status updates and receipts Claude found in mail. |
| `restore KEY` | Brings back a filtered-out job. |
| `remove KEY` and `unremove KEY` | Soft delete a job, and undo that. |
| `forget KEY [--yes]` | Deletes a job and the data and files kept for it. |
| `dashboard [--app [--view V]]` | Writes the offline dashboard page to `out/dashboard.html`. `--app` prints a page for the desktop app as JSON instead: `jobs` (the default), `resume`, `bullets`, `facts`, `gaps`, `preferences` or `setup`. |
| `profile show`, `set`, `undo` | Reads, changes and restores the search preferences, as the desktop app does. |
| `profile look --file FILE` | Prints the look of a Word file, sent as JSON with its bytes, for the desktop app. Keeps nothing. |
| `resume show`, `set`, `undo` | Reads the main resume in parts, changes one of them, and restores it, as the desktop app does. |
| `bullets show`, `set`, `undo` | Reads the bullet bank, adds, edits or deletes one bullet or merges several wordings into one, and restores them, as the desktop app does. |
| `facts show`, `set`, `undo` | Reads the facts, changes one skill, never-claim entry or list of numbers, and restores them, as the desktop app does. |
| `stats [--since D] [--json]` | Response and interview rates, funnel counts and threshold suggestions. |
| `gaps list`, `tag`, `retopic`, `answer`, `done`, `due` | The gap interview (see "Gap interview"). |
| `data show`, `clear`, `restore`, `delete` | Moves the profile (`clear profile`), the resume with its bullets, facts and gap answers (`clear resume`) or everything (`clear all`) into a backup, puts one back, and deletes one for good. `clear` and `delete` change nothing without `--yes`. |
| `gaps show`, `set`, `undo`, `later` | Reads the waiting topics, stores one answer, and takes back the last one, as the desktop app does. `later` hides the dashboard's gap prompt until a new topic turns up. |

## State (SQLite)

- `jobs`: key (PK, e.g. `li:1000000001`, `gh:examplecorp:12345`), source, company, role, location, salary_text, salary_min, salary_max, currency, salary_period (`year`, `day`, `hour` or empty), url, posted_at, found_at, status, reason, score, band, track, notes, jd_path, flags (JSON), updated_at.
- `events`: id, key, at, kind, data (JSON). Append-only history of every status change.
- `runs`: id, started_at, finished_at, since, counts (JSON), notes (`closed as stale` for a run closed by the stale rule below).
- `actions`: id, run_id, kind, payload (JSON), created_at, submitted_at, result (JSON). One row per action handed to Claude.
- `mail_state`: account (`host|user|folder`), uidvalidity, last_uid, updated_at. The highest message UID the IMAP mode has read, so it never parses a message twice.
- `gaps`: id, key (the job), text (cleaned, at most 300 characters), topic_key (empty until tagged), seen_at. Unique on (key, text). The critic's gaps, collected when a critique is submitted and backfilled from saved `critique.json` files by `jobinthebag gaps list`.
- `gap_topics`: key (the folded topic name, or the facts skill it names), name, status (`open`, `skipped`, `no`, `yes`), answered_at, note (what was written).
- `meta`: name, value. `other_resume` lists the periods when another profile was in place, for the note on the Jobs tab. `last_gap_interview` is the time of the last `jobinthebag gaps done`. `gap_topics_all_asked` is when the app was last left with nothing new to ask. `last_gap_answer` is what `gaps undo` needs: the topic as it was, and the hashes of the files after the answer.
- `applications`: key, applied_at (`YYYY-MM-DD`), outcome (the latest user-owned status), updated_at. Filled by `jobinthebag mark`, `mark-stale` and `sync-apply`. The full history of outcomes is in `events` (kind `outcome`, with date, note and any sync evidence).

## Job statuses

Internal pipeline statuses:
`new`, `dropped`, `judge`, `queued`, `needs_jd`, `fetched`, `shortlisted`, `skipped`, `closed`,
and for tailoring: `tailoring`, `tailored`, `ready`, `needs_review`, `exported`.
User-owned statuses: `applied`, `replied`, `interview`, `offer`, `rejected`, `no-reply`, `withdrawn`.

```
new --rules--> dropped (reason)
    --rules--> judge (title needs Claude) --judge_titles--> queued | dropped
    --rules--> queued
queued --rank, top N--> (JD fetch) --> fetched | needs_jd | closed
         over the fetch limit: stays queued for the next run until max_age_hours, then dropped "aged out"
needs_jd: waits for a pasted JD until max_age_hours, then dropped "aged out, no JD"
fetched --score--> shortlisted (>= thresholds.shortlist) | skipped | closed (the scorer says the posting is closed)
shortlisted (>= thresholds.tailor, within limits.tailor_per_run) or `jobinthebag tailor KEY`
  --> tailoring --check passes--> tailored --critique send--> ready --export--> exported
        |  check FAILs: back on the same action, 3 tries, then needs_review
        +--critique fix (or send with fixes)--> tailoring (one fix round) --> tailored --recheck send--> ready
                                                                          --recheck fix--> needs_review
        (with [review] recheck = low_score or never, a passing fix may go straight to ready: no recheck)
```

A key is never inserted twice. A new job is a duplicate, and is dropped with reason `duplicate of <key>`, only when an earlier job has the same normalized company and title **and**:
- the same place: the normalized locations are equal, or their first parts are (`London, England` and `London`), or either location is empty;
- it was found within the last 60 days;
- it was not dropped by one of the user's own filters. These come from `[search]` in `profile.toml` (for example, remote roles are dropped only with `remote_ok = false`), so a new posting is checked against the settings as they are now. The same goes for a job dropped as `already applied`. The full list of reasons is `RULE_REASONS` in `triage.py`. A job the judge dropped, or one that was dropped as a duplicate, still counts.

The same title in two cities is therefore two jobs.

## Actions

`jobinthebag next --json` first does every deterministic step it can, without Claude:
- collect from HTTP sources;
- parse the inbox;
- run the triage rules;
- fetch JDs from sources that can;
- rank.

It then returns the first action that needs Claude.

| action | When | Payload | Claude does | Result file |
|---|---|---|---|---|
| `save_emails` | Email source mode is `agent` and this run has not saved emails yet | `query` (Gmail search string), `since_epoch`, `inbox_dir` | Searches mail with whatever mail tool it has; saves each matching message as `<message id>.json` (Gmail FULL_CONTENT result) or `.eml` in `inbox_dir`, with no reading or retyping | `{"saved": <n>, "unread": "<reason>" (optional)}`. `unread` says the mail could not be read; the next run then looks back past this one, up to 7 days |
| `judge_titles` | Jobs in status `judge` | `jobs: [{key, title, company, location}]` (title, company and location are cut to 150 characters and stripped of control and format characters, because they come from outside), `rules` (the profile's title guidance) | Decides keep or drop for each job | `{"decisions": [{"key", "keep": bool, "reason", "strong": bool (optional)}]}`. `"strong": true` ranks the job higher |
| `fetch_pages` | `browser` is in `[jd] chain` (it is not by default) and jobs still need a JD (once per run, up to `[jd.browser] max_per_run`) | `jobs: [{key, company, role, url, out_path}]`, `gap_seconds` | The `fetch` agent reads each public page in the Claude app's browser pane, signed out of LinkedIn, and writes its text to `out_path` | `{"saved": [keys], "closed": [keys], "failed": [{"key", "reason"}], "stopped": "<reason>" (optional)}`. A saved page must look like a job description; otherwise the job stays `needs_jd` |
| `score` | Jobs in status `fetched` | `jobs: [{key, jd_path, company, role}]`, `tracks: [{name, label, resume_path}]`, `out_path` | The `score` agent writes `out_path` | `[{"key", "score": 0-100, "band", "track", "reason", "flags": [], "closed": bool (optional)}]`. `"closed": true`, or `"closed"` in `flags`, sets the job to `closed` |
| `tailor` | A job is `shortlisted` at or above `thresholds.tailor` (up to `limits.tailor_per_run` per run), or `jobinthebag tailor KEY` was run (no cap) | `key`, `company`, `role`, `track`, `jd_path`, `track_path`, `bullets_path`, `facts_path`, `most` (the most bullets of each company), `plan_out`, `attempt`, `max_attempts`, `check_fails` | The `tailor` agent writes the plan (see docs/design/tailoring.md) to `plan_out`. The engine builds and checks it; check FAILs reject the submit and come back in `check_fails` on the same action, at most 3 tries in all (then `needs_review`) | `{"plan": "<path>"}` |
| `critique` | After a passing check | `key`, `company`, `role`, `jd_path`, `resume_path` (text of the resume), `facts_path`, `critique_out`, `reworded: [{id, role, source, text}]` (every bullet whose text differs from its bank source), `no_topics` (gap topics the user answered no), `top` (the needs the headline and summary answer), `pages` | A fresh `critique` agent writes `critique_out` | `{"score": 0-100, "verdict": "send" or "fix", "fixes": [], "gaps": []}` |
| `fix` | Critique verdict `fix`, or `send` with fixes listed | `key`, `company`, `role`, `track`, `jd_path`, `track_path`, `bullets_path`, `facts_path`, `most`, `plan_path`, `critique_path`, `fixes`, `gaps`, `pages`, `plan_out`, `attempt`, `max_attempts`, `check_fails` | A tailor agent applies the fixes to the plan | `{"plan": "<path>"}` |
| `recheck` | After the fix passes the check, unless `[review] recheck` skips it | as `critique` (including `reworded`), plus `previous_critique_path`, `fixes_applied` | A fresh critique agent | as `critique` |
| `report` | Nothing else to do (or the budget stop below) | `text` (the run report, already written by the engine) | Shows the report to the user | `{}` |
| `done` | Run finished | none | Stops | none |

After the report is submitted the next `jobinthebag next` returns `done` once. A `jobinthebag tailor` request that is still waiting does not start another run when the finished run ended on the budget stop (it would stop again at once); only a request made after that run finished does.

There is exactly one fix round. Whether a recheck follows it is set by `[review] recheck`: `always`, `low_score` (the default: only when the first critique scored below `thresholds.tailor`) or `never`. When it is skipped, the job goes through the same `_make_ready` step as a `send` verdict, the status reason says `recheck skipped: ...`, and the report counts `recheck skipped` and shows a `note:` line. After a `send` from the first critique with no fixes, from the recheck, or a skipped recheck, the engine checks once more and sets the job `ready`; with `[export] auto_export = true` it then renders the PDF and sets `exported`. Anything else ends in `needs_review`, with the open issues in `work/<key>/issues.json` and in the report. Per-job files live in `work/<key>/` (`plan.json`, `resume.json`, `resume.txt`, `check.json`, `critique.json`, `recheck.json`, `ready-notes.json`); rendered files in the job's output folder, `out/<YYYY-MM>/<Company> - <Role> (<key>)/` (`config.job_out_dir`). The month is when the folder is first made; a folder once made is found again by its `(<key>)` ending and reused in later months, so a re-export never makes a second copy. Company and role lose path characters and are cut at 40 characters each, and a company name the board appended to the role is dropped. With neither, the name is the key alone. An old flat `out/<key>/` folder is moved into this layout the next time the job renders. The files inside never name the company or role.

A recheck `send` that still lists fixes sets the job `ready`, and the report shows those fixes as `note:` lines under the job. The report's "Shortlisted" list keeps the reason the scorer gave. `needs_jd` jobs found in this run are listed; older ones still waiting are only counted.

A submit with a missing or malformed result is rejected with a clear message, and the action stays open. `jobinthebag next` returns the same open action again until it is submitted or `jobinthebag skip <id>` is run.

## Your own resume as the template

A track can carry a DOCX template (`tracks/<name>.docx` plus `<name>.docx.map.json`, made by `jobinthebag template import`); see "Your own resume as the template" in `docs/design/tailoring.md`. With one, the job's Word file is filled from it, and `check.json` gains `template-text` and `docx-text` results. `[render] docx_converter` and `[render] template` control it.

## The Word file and the PDF

`wordfile.ensure` puts `<Name>_Resume.docx` (or `[export] file_name`) and the job description into the job's output folder when a job becomes `ready` or `needs_review`. It comes from the track's DOCX template, or from the built-in layout in `resume/word.py`, which looks like `data/templates/resume.html`. Its look comes from `resume/look.py`: the choices in `[render]`, or the values in `[look]` that `resume/lookfile.py` read from a Word file. Every new file is read back and must say what the built resume says. A file that cannot be written is an error in the report, never a failed job.

`work/<key>/word.json` records the file's SHA-256 and the plan it was made from:
- **A file the user changed** is kept as it is for as long as the job has the same plan, and `export` converts it. The message says that the changes were not checked against the facts.
- **A new plan** gives a new file. A changed old one, and the old PDF, move to `Earlier versions` in the same folder.
- **An unchanged file** is made again when the data it comes from changed.

`export` converts a copy of the file with LibreOffice or Word, so a document that the user has open is never touched. With neither program, or with `[export] renderer = "html"`, the built-in layout makes the PDF or a web page, without the user's changes, and says so. When a program is there but fails on a changed file, the export stops: a PDF that silently misses the changes is worse than none.

## What the critic approved

`jobinthebag check KEY --plan FILE` and `jobinthebag render KEY --plan FILE` try a plan without adopting it: the plan is copied to `work/<key>/plan-adhoc.json`, results go to `check-adhoc.json`, `resume-adhoc.json` and `resume-adhoc.txt`, and a render goes to its own output folder, keyed `<key>-adhoc`. The job's own `plan.json`, `resume.*` and `check.json` (the ones the critic saw) are never touched by these commands.

When a job becomes `ready`, the engine records the SHA-256 of `plan.json`, `bullets.json`, `base.json`, the track JSON and `facts.toml` in a `ready` event. `bullets.json` holds the bullets the plan picked, as they were (`resume/picked.py`), so a later change to `bullets.toml` counts for new resumes only: it neither rewrites this one nor stops its export. A plan from before that file existed gets one just before the bank first changes in the app or through a gap answer. `base.json` keeps the main resume the same way, with its bullets filled in (`resume/base.py`), so editing, arranging or removing part of it later changes new resumes only. Each copy names the plan it is for, and one for another plan is not used. `jobinthebag export KEY` then:
- **refuses**, even with `--force`, when `plan.json` or `bullets.json` differs from the recorded hash: a resume the critic never saw is not exported (run `jobinthebag tailor KEY` to review it again);
- **warns** (a `warning:` line after the result) when the track or `facts.toml` changed since, and still exports if the check passes.

## Data that changes while an action is open

A `tailor`, `fix` or `score` action is a window in which a model reads job descriptions, which are outside text. When the engine issues one, it stores the SHA-256 of the files the result depends on: `facts.toml`, `bullets.toml`, the track JSON and `profile.toml` for `tailor` and `fix`; `profile.toml` and every track file for `score`. (The hashes live in the action's stored payload and are not shown to Claude.) On `submit`, if any file changed, the result is rejected and the action stays open:

```
profile data changed while the action was open; check it and resubmit with --accept-data-change
```

Only the user should pass `jobinthebag submit ID --file F --accept-data-change`, after checking the files. The scout skill never passes it.

## Stale runs

A run left open (a closed laptop, a killed session) is not resumed days later. When the open run's `started_at` is more than `[run] stale_hours` old (default 12), the next `jobinthebag next`:
- closes the run's open actions as skipped, without settling their jobs into final statuses;
- puts jobs that were in `tailoring` or `tailored` back to the status they had before the tailor cycle began (a manual `jobinthebag tailor` request is queued again), so they are redone. Jobs in `judge` or `fetched` keep their status; the fresh run issues their actions again;
- finishes the run with the note `closed as stale`;
- starts a fresh run.

## Budget

Every model action has an estimated cost from the profile's `[costs]` table (US dollars, tuned by the user): `judge_titles` per action, `score` per job, and `tailor`, `critique`, `fix` and `recheck` per action. Skipped actions are not counted. The run report ends with `Estimated model cost this run: $X.XX (estimates from [costs]; tune them in profile.toml)`.

With `max_per_run` above 0, the engine checks the cap before it starts new model work: a `judge_titles` action, a `score` batch (trimmed to the jobs that fit), or the `tailor` action of a job. When the next one would push the estimate over the cap, it is not issued. Actions already open, and the `critique`, `fix` and `recheck` steps of a job whose tailor already started, still finish (so the run can end a little over the cap). The jobs that did not get their turn keep their status (`judge`, `fetched`, or `shortlisted` and requested-tailor jobs), so the next run picks them up, and the report says `Budget reached: N jobs left for the next run`. `max_per_run = 0` means no limit.

## Outcomes, status sync and stats

The user owns the outcome statuses. `jobinthebag mark KEY STATUS [--date YYYY-MM-DD] [--note TEXT]` sets one of `applied`, `replied`, `interview`, `offer`, `rejected`, `no-reply` or `withdrawn`. It sets `applications.applied_at` when the status is `applied` (otherwise the earlier date is kept), sets `outcome` to the latest status, changes the job status, and writes a `status` event and an `outcome` event. Marking `applied` on a job that is not `ready` or `exported` works and prints a warning line. A status the user sets is never overwritten by a run (see below). `jobinthebag mark-stale [--days 21]` sets `no-reply` on `applied` jobs older than N days that have no later outcome, and lists them.

`jobinthebag unmark KEY...` takes back the last outcome the user marked. Each `outcome` event keeps what the job was before (`before`: status, reason, requested flag and application row), and `unmark` puts that back, turns the event into `outcome-undone`, which `stats` does not count, and writes `unmarked`. A job that was in a tailoring step which has closed since goes back to the status it had before the tailor cycle began, and a manual request is queued again. It changes all the named jobs or none, and refuses a mark that came from email, was made by an older version, or was followed by another change.

`jobinthebag restore KEY` brings back a filtered-out job (not a duplicate). With its JD saved it goes to `fetched` and is scored in the next run; without one it goes to `needs_jd`. It sets the `restored` flag, which keeps `needs_jd` aging from dropping it again, and writes a `restored` event.

`jobinthebag remove KEY` is a soft delete for any job that is not already filtered out. It keeps the job and its status, adds the `removed` flag and writes a `removed` event; `jobinthebag unremove KEY` takes the flag off and writes `unremoved`. `db.jobs_by_status` leaves removed jobs out, so no run step scores, fetches, tailors or exports them, and `_requested_jobs` skips them too. `stats` leaves them out of the funnel and the application totals (`db.NOT_REMOVED` is the SQL condition), and `mark-stale` and `sync-plan` do not touch them.

**The user's decision wins over an open step.** When a job is marked or removed while its `tailor`, `critique`, `fix` or `recheck` action is open, the next `next`, `submit` or `skip` closes that action with `{"set_aside": <why>}`, and a result that arrives later is answered with the same reason instead of an error. A removed job goes back to the status it had before the tailor cycle began, so `unremove` does not bring back a job stuck mid-step. The action still counts in the cost estimate. A batch result (`judge_titles`, `score`, `fetch_pages`) leaves out the jobs the user removed or marked.

Status sync is an action loop for Claude, without a queue in the database:

- `jobinthebag sync-plan [--days 30]` prints `{"days", "query", "jobs": [{"key", "company", "role", "applied_at", "status"}], "statuses", "result_shape"}`. `query` is a Gmail-style search for mail in the last N days that names the companies of open applications (`applied`, `no-reply`, `replied`, `interview`).
- Claude reads the matching mail and writes the replies as `[{"key", "status": "rejected|replied|interview|offer", "evidence": "<short quote or subject>"}]`, plus the receipts (below). The file is `{"updates": [...], "receipts": [...]}`.
- `jobinthebag sync-apply --file F [--force]` checks the shape (nothing changes if any item is malformed), then applies each item. A job never moves backwards (`offer` > `interview` > `replied` > `rejected` or `no-reply`; a rejection after a reply or an interview is allowed) unless `--force`; such items are listed as skipped. The evidence is stored in the `outcome` event.

### Applied receipts

`sync-plan` also prints `receipts: {"query", "result_shape"}`. The query searches for the automatic receipt emails LinkedIn Easy Apply and company career sites send (phrases in `outcomes.RECEIPT_PHRASES`), so it stays short however many jobs there are. Claude writes one `{"company", "role", "date", "evidence"}` per receipt and does not match it to a job. `sync-apply --file F` takes `{"updates": [...], "receipts": [...]}` (a bare list is still read as updates), validates both parts first, then applies receipts, then updates, in one transaction.

The engine matches a receipt (`outcomes._match_receipts`): company names are compared after `norm_company` (lower case, no punctuation, no trailing `ltd`, `inc`, `group` and similar). Candidates are same-company jobs with no `applied_at`; live jobs are tried first and `dropped` ones only when there is no live candidate. One candidate needs a matching role (`role_matches`: equal or contained, ignoring seniority words) unless the receipt has no role; several candidates need the role to pick exactly one. Otherwise nothing is recorded and the line is `unmatched`, `ambiguous`, `mismatch`, `duplicate` or `already applied`. A match is recorded as `applied` with the receipt's date and an `outcome` event with `source: sync-receipt`. An `applied_at` already set is never overwritten.

## Gap interview

`gaps.py` keeps the store above. Topics merge on a folded key (case, spaces, dots, hyphens and underscores ignored, and a facts alias counts as its skill). `list_topics` gives open topics first, then skipped ones, each by how many jobs asked and then by the most recent gap; `yes` and `no` topics are never listed again, whatever new gaps join them. The interview is due when a topic is waiting and no `jobinthebag gaps done` ran in the last 7 days (answering or skipping every topic in the app counts as one); the run report and the dashboard say so, and nothing runs it unattended.

The critic writes gaps as `{"topic", "text"}` objects (plain strings are still accepted, stored untagged, and tagged by the `jobinthebag:gaps` skill with `jobinthebag gaps tag`). Its brief carries `no_topics`, the topics the user said no to. A gap on a `yes` topic adds a report line: the tailor did not use the answer there. Downstream of the critique (the fix action, the tailor) gaps are plain text.

`gapwrite.write_yes` writes a yes into the user's facts and bullets. It checks the answer (roles are work names of a track, a bullet's tracks hold its role, its skills are strong in that role, and `tracer.source_text_problems`: no dash, banned wording, never_claim item, invisible character or unknown technology word). Then it adds a `[skills.X]` table, or the new roles to a skill that is there, and `[[bullet]]` tables with ids `gap-<date>-<time>`. A bullet sent with the `id` of one in the bank changes that bullet instead, and its skills gain the new one; such an answer waits while a tailor, critique, fix or recheck step is open. A main resume that still holds that bullet as text gets the ids of its bullets first (`bulletedit.follow`), which also waits for scoring. `tomledit` keeps the comments and line endings. Both files are worked out in memory and checked with `validate_profile_data`; a load error or a new FAIL writes nothing. They are then replaced together, and the old ones are kept for one undo. After a write, `workflow.refresh_open_hashes` takes the new files as the state open tailor and fix actions rest on (facts only grew, so their results still pass). Ready and exported jobs keep their approval hashes, so `jobinthebag export` warns that facts changed since the critic approved.

## Dashboard

`dashboard.py` has three steps: `collect` reads the database, `render` makes the page, and `write` saves it.

### Layout

`collect(conn, home, profile, now)` reads the database into a plain dict: the headline counts, the filter counts, the gap prompt, and every job with its status label, note, PDF path, location, salary, posting age, the day it was found and the commands its buttons copy. `render(data)` turns the dict into one HTML string with inline CSS and script. `write(home)` saves it to `out/dashboard.html` through a temp file and `os.replace`.

- **The headline is the next thing to do:** how many resumes are ready to send. Applied, replies, interviews and the last run follow in one line.
- **The gap prompt** says how many skills jobs ask for that the resume does not show. Later hides it until a new topic turns up (`gaps.prompt`).
- **A job row has one main button at most,** the step that moves the job on (`_main_step`), then Open resume, or PDF once there is one. A More actions menu holds Open resume after the export, Open folder and Remove. The menu is a `details` element, placed by the script so that no box can clip it.
- **The status label is a menu** in the app: choosing another outcome marks the job.
- **Opening things.** The job title links the posting (new tab). Double-clicking a row that has a resume folder opens it.
- **Filters.** All, Send, Review, Paste description, Follow up, Applied and Filtered out, each with its count. Follow up has one button for the whole list, Mark all as no reply.
- **The list.** The page script pages it 10, 25 or 50 rows at a time (10 by default), sorts it (next step, fit, newest, company) and searches it by job, company and status label.
- **A change keeps the list still.** In the app, a job that was marked, removed or undone is updated where it is. It stays in the list and at the place it was until the user picks a filter, sorts, searches or refreshes. The counts change at once.
- **The score** is green at `thresholds.tailor` or above, amber at `thresholds.shortlist` or above, and grey below that.
- **Narrow windows.** Rows stack below 900px, and nothing scrolls sideways. Animations are off when the system asks for reduced motion.
- **Themes.** A Theme button cycles Auto (follows the system), Light and Dark. A small script in the page head applies the choice before the page draws.
- **Removed jobs** stay in their list, struck out and faded, with Undo as their only action. They are left out of the headline and the filter counts.
- **App mode.** `jobinthebag dashboard --app` prints the page for the desktop app as JSON, and `--view` prints another page (see `APP_VIEWS`). See [the desktop app design](design/desktop-app.md).

### Buttons

- **Buttons copy commands that run as they are.** `command_prefix` gives `jobinthebag` when it is installed, else this copy's `scripts/jobinthebag.py` with the Python that wrote the page.
- **Follow-ups and restores.** Applications still `applied` after 14 days are listed under Follow up. Filtered-out jobs other than duplicates offer `jobinthebag restore KEY`.
- **Remove and Undo.** Every other row offers `jobinthebag remove KEY`. Undo is `jobinthebag unremove KEY`.
- **Refresh.** `refresh` is the best-effort wrapper that `mark`, `mark-stale`, `restore`, `remove`, `unremove`, `sync-apply` and the run report call. A failure prints one warning and never fails the command.
- **Odd keys.** A job key with characters outside a plain safe set gets no copy buttons, so an odd key is never put in a command.

### Saved preferences

- The theme is kept in the browser's local storage under `jobinthebag-theme`.
- The page size is kept in local storage under `jobinthebag-page-size`, and in the address as `n=`.
- The filter, sort, search and page are kept in the address `#` part, so a reload keeps the user's place.

### Safety

- The page makes no network loads and carries a Content-Security-Policy.
- Job text is HTML-escaped, and the embedded JSON escapes `<`, `>` and `&`.
- Only `http(s)` URLs become links.

## Runs in the background

`runner.py` starts, watches and stops a run for the desktop app, `runlock.py` holds what says that it is alive, `procs.py` looks at and ends programs on each system, `runshow.py` works out what to show and `runpage.py` draws it. The reasons are in [the design](design/run-scout.md).

- **The watcher** (`run watch`) is a program of its own. It holds `run/lock` for as long as it lives, starts `claude -p` with the fixed permission list of `runner.permissions`, and writes `run/state.json`. The system drops the lock when the watcher dies.
- **One driver.** The watcher gives Claude a random key in `JOBINTHEBAG_RUN_KEY`. While the lock is held, `next`, `submit` and `skip` without that key are refused.
- **A pause** (`workflow.pause`) releases the open step: a resume goes back to where its cycle began and its place under the cap is given back, and the other steps are marked as not done. The run stays open, and the next `next` goes on with it.
- **The database decides** whether a run is finished, not what Claude says.
- **`run show` only reads.** It opens the database read-only. When the watcher is gone without a word it says `watcher_lost`, and the app calls `run stop` once.
- **`JOBINTHEBAG_CLAUDE`** names another program to use as Claude's command line, for an unusual install and for the tests.

## Statistics

`jobinthebag stats [--since YYYY-MM-DD] [--json]` reads the database only. For applied jobs it gives the reply rate (`replied`, `interview` or `offer` at any time, so an interview later rejected still counts) and the interview rate (`interview` or `offer`), by score band (edges at `thresholds.shortlist`, `thresholds.tailor` and 85), track, source and verdict path (send first time, after a fix round, needs_review then sent anyway, or not tailored here). It also prints funnel counts. When a score band has at least `[stats] min_sample` applications (default 15) and a reply rate under half of the best band's, it prints a suggestion to raise the threshold at the bottom of that band, by 5 points when the bottom 5 points are themselves weak, otherwise to the top of the band. With too little data it says so. It never edits the profile.

## Mail mode: IMAP

`[sources.email_alerts] mode` is one of:
- `agent` (default): Claude saves the alert emails into `inbox/` with its own mail tool, as a `save_emails` action. A model handles the mail.
- `imap`: the engine reads the alert emails itself with the standard library `imaplib`, so no model ever handles an email body. Best for scheduled runs. There is no `save_emails` action in this mode.
- `dir`: you drop `.eml` files into `inbox/` yourself.

Settings for `imap`:

```toml
[sources.email_alerts]
enabled = true
mode = "imap"
senders = ["jobalerts-noreply@linkedin.com"]
imap_host = "imap.gmail.com"                   # default
imap_user = "you@example.com"
imap_password_env = "JOBINTHEBAG_IMAP_PASSWORD"   # the NAME of an environment variable. Never the password.
imap_folder = "INBOX"                          # default
```

`profile.toml` refuses an `imap_password` key, and `imap_password_env` must look like a variable name (not a password). `jobinthebag doctor` checks that the variable is set and never prints its value.

What the engine does, and nothing else:
1. Opens a TLS connection (`IMAP4_SSL`, certificate checked) and logs in.
2. Selects the folder **read-only** (`EXAMINE`), so the mailbox cannot be changed.
3. For each sender, searches `FROM <sender> SINCE <date> UID <last+1>:*`.
4. Fetches each new message with `BODY.PEEK[]`, so nothing is marked as read.
5. Parses the raw message in memory with the same code as an `.eml` file. Nothing is written to disk.
6. Logs out. It never stores, deletes, moves or flags a message.

The highest UID read goes into the `mail_state` table after the run's jobs are saved, so a message is parsed once. If the server's `UIDVALIDITY` changes, the saved position is dropped and the folder is read again (jobs already known are duplicates by key). A fetch that fails stops the read there, so that message is tried again next run. A missing password variable, a login failure or a network error is reported under "Source errors" in the run report, and the run goes on with the other sources.

### A Gmail app password
Gmail does not accept your normal password over IMAP for a script. Make an app password:
1. Turn on 2-Step Verification for the Google account (Google Account, Security).
2. Open <https://myaccount.google.com/apppasswords>, name it `jobinthebag`, and create it. Google shows 16 characters once. (If the page is not offered, the account is a work or school account that does not allow app passwords, or 2-Step Verification is off.)
3. Check that IMAP is on in Gmail (Settings, See all settings, Forwarding and POP/IMAP).
4. Put the app password in an environment variable named in `imap_password_env`, never in `profile.toml`:
   - macOS or Linux: `export JOBINTHEBAG_IMAP_PASSWORD='xxxx xxxx xxxx xxxx'` in the shell profile the scheduler uses;
   - Windows (PowerShell): `[Environment]::SetEnvironmentVariable("JOBINTHEBAG_IMAP_PASSWORD", "xxxxxxxxxxxxxxxx", "User")`, then open a new terminal.
5. Run `jobinthebag doctor`. A scheduled job must see the same variable (cron and Task Scheduler start with their own environment).

An app password can read the whole mailbox, so treat it like one. Revoke it at the same Google page if it leaks. Other providers work too: set `imap_host` to theirs and use an app-specific password if they offer one.

## Demo

`jobinthebag demo [--keep]` runs the whole pipeline offline in a temporary profile folder copied from `examples/sam-example`. The fixture alert email goes into `inbox/`, a stand-in board supplies the job descriptions, and the answers Claude would give are read from `examples/sam-example/demo/` and submitted through the same `submit` path as real results. It prints every action and the report, renders the PDF when a renderer exists, and deletes the folder unless `--keep` is given. It needs a source checkout.

## Sources

Each source implements `jobinthebag.sources.base.Source`:

- `collect(since: datetime) -> list[RawJob]`: new postings.
- `fetch_jd(job: RawJob) -> JDResult | None`: the full description, or None when this source cannot fetch it.

Sources in core:

| Source | Key prefix | Collect | JD |
|---|---|---|---|
| `email_alerts` | `li:` (LinkedIn), `tj:` (Totaljobs) | Parses alert emails: saved in `inbox/` (`agent` and `dir` modes), or read from the mailbox (`imap` mode, below) | None: the JD is found by `enrich` (below), then the JD chain (`[jd] chain`: `boards`, `linkedin`, `browser`; the default is `["boards"]`, see `docs/decisions/0002-jd-chain.md`), or left `needs_jd` |
| `greenhouse` | `gh:<board>:<id>` | `https://boards-api.greenhouse.io/v1/boards/<board>/jobs?content=true` | Included in collect |
| `lever` | `lv:<board>:<id>` | `https://api.lever.co/v0/postings/<board>?mode=json` | Included |
| `ashby` | `ab:<board>:<id>` | `https://api.ashbyhq.com/posting-api/job-board/<board>?includeCompensation=true` | Included |
| `workable` | `wk:<board>:<id>` | `https://apply.workable.com/api/v1/widget/accounts/<board>?details=true` | Included |
| `smartrecruiters` | `sr:<board>:<id>` | `https://api.smartrecruiters.com/v1/companies/<board>/postings`, in pages of 100 | A request for each job that passes the filters |
| `recruitee` | `rc:<board>:<id>` | `https://<board>.recruitee.com/api/offers/` | Included |
| `reed` | `rd:<id>` | `https://www.reed.co.uk/api/1.0/search`, with the key in `reed.key` (see `docs/design/job-sources.md`) | A request for each job that passes the filters |
| `manual` | `mn:<sha1 of url or text>[:10]` | `jobinthebag add --url URL [--jd-file F]` | From the file or stdin |

**Enrich:** for a job with no JD, the engine looks for the same company in the profile's ATS watchlist and matches the title (normalized). A match copies the JD. When the same job was also found on a site that gives descriptions, such as Reed, it takes that one. Otherwise the job is `needs_jd`, listed in the report so the user can paste it with `jobinthebag add --key <key> --jd-file F`.

What the last run got from each source is kept in the `meta` table, for the Job sources card. Boards and Reed are read as far back as `search.max_age_hours`, and one that fails does not make the next run read the mail again.

The sources never browse a job site. HTTP sources send a descriptive User-Agent, honour a 1 second gap between requests to one host, and time out after 20 seconds.

## Ranking (before the fetch limit)

0. Only with `search.rank_salary_first = true`: jobs that state an annual salary at or above `search.salary_floor` (any stated annual salary when there is no floor), or a day rate when `search.rank_day_rate_first = true`. A salary in another currency than `search.currency` does not count. The rest keep the order below.
1. Title matches `search.include_titles` together with a stack word (a `*` match).
2. Jobs the judge marked as strong.
3. Newest posting first.

The top `limits.fetch_per_run` are processed this run.

## Forgetting a job

`jobinthebag forget KEY [--yes]` (`forget.py`) deletes one job and what is kept for it:

- its `jobs` row, `events`, `applications` row and `gaps`, and open gap topics only it asked for;
- its cached JD, its `work/<key>/` folder and its output folders (the job's and its `-adhoc` one);
- its details in stored actions, its entries in `work/<action id>/` files, and run errors that name it.

An open action for the job alone is closed; an open batch (`judge_titles`, `score`, `fetch_pages`) goes on with its other jobs. Action rows stay and still count in the cost estimate, so forgetting a job never frees budget that was already used. It keeps, and says so: run reports already written, saved alert emails, "duplicate of" notes on other jobs, and a JD file another job shares. A posting that is still advertised can be collected again; use `remove` to keep a job out of future runs.

Files go first and the database last, so when a file cannot be deleted (a resume open in Word), the job stays, the file is listed, and the command can be run again. Folder names come from the same safe-key function as everywhere else, and a path is deleted only if it resolves inside the profile folder. Without `--yes` it lists what it would delete and exits 1. The dashboard is refreshed.

## What the engine never does

It never applies to a job, sends a message or submits a form. There is no code path for any of these. Job pages are read only by the `linkedin` resolver (a plain GET of the public page) and the `fetch_pages` action (read-only, in the Claude app's browser pane, signed out of LinkedIn). Both are off by default: they run only when you add `linkedin` or `browser` to `[jd] chain`.
