# Privacy

## What is stored, and where
Everything personal lives in your profile folder: `$JOBINTHEBAG_HOME`, or `~/.jobinthebag` by default.

| File | Holds |
|---|---|
| `profile.toml` | Your search settings. If you took the look of a Word file, its fonts, sizes and colours and the name of the file, but not the file or its words |
| `tracks/` | Your resumes, one per track, and your DOCX templates |
| `facts.toml`, `bullets.toml` | Your facts ledger and approved bullets |
| `jobinthebag.db` | Jobs, scores, run history, your application outcomes |
| `cache/jd/` | Saved job descriptions |
| `work/`, `out/` | Tailoring plans and critiques, finished resumes with a copy of each job description, the dashboard |
| `backups/` | Your `profile.toml`, `bullets.toml` and `facts.toml` as they were before the last save in the dashboard app, or the last gap answer |
| `setup.json` | The date you chose your job sources |
| `reed.key` | Your Reed key, if you added one. It is not in a backup or in `profile.toml`, a background run may not read it, and **Clear everything** deletes it |
| `run/` | The scout's run in the background: when it started and ended, why, process numbers, your yes to what it may do, and the last error lines of a run that failed. No email or job text is put there |
| `cleared/` | Backups of what you cleared, each a full copy of that data, until you delete it in the dashboard app or with `jobinthebag data delete` |
| `inbox/` | Alert emails saved for parsing (moved to `inbox/done/` after parsing) |

Delete the folder to remove everything, backups included. **Clear everything** in the dashboard app only moves your data into a backup, so delete that backup too if you want the data gone.

## What leaves your machine
- **Requests to public job board APIs** (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee): the boards you list, and, for jobs from alert emails, boards guessed from the company's name. Each one carries only a board name, and sometimes a job title.
- **Searches on Reed,** only when you turn it on: your search titles and places, with your key, over https to www.reed.co.uk and nowhere else.
- **Requests for public job pages.** Off unless you turn it on. The `browser` step opens them in the Claude app's browser pane, signed out of LinkedIn, and the `linkedin` step requests them directly. The sites then see your IP address and which job was opened, as with any visit. The default, `[jd] chain = ["boards"]`, uses neither.
- **A connection to your own mail server, only in `imap` mode.** The engine logs in over TLS with an app password it reads from an environment variable (never from a file), opens one folder read-only, and reads the alert emails from the senders you list. It parses them in memory and writes nothing to disk; no model sees them.
- **Whatever Claude processes during a run:** your resume text, the job descriptions and the alert emails it saves. This follows your Claude account's data settings.

- **A run in the background,** when you start the scout in the dashboard app, sends Claude the same things as a run in a chat. See below for what it may do.
- **Your resume, when you set up in the dashboard app.** When you choose **Read my resume**, its text goes to Claude on your own account, or pictures of its pages if it is a scan. For a PDF, the app first downloads a reader (pdf.js) from cdnjs.cloudflare.com; the PDF itself is read on your computer and is not sent there.

## What a background run may do
A run that you start in the dashboard app asks nothing on the way, so it works from a fixed list that you agree to once:
- five commands of the JobInTheBag engine: `doctor`, `next`, `submit`, `skip` and `inbox save`;
- reading in the plugin folder and your profile folder, and writing only in its `work/` and `inbox/`;
- the plugin's own helpers;
- the search and read tools of the Gmail connector.

Everything else that could change something is refused. Your own Claude settings are left out, so nothing you allowed elsewhere widens the list. The tools that send, draft, delete or label mail, the web tools and the browser tools are also refused by name. Claude Code itself always lets harmless look-only commands through, such as the one that prints your user name. Rules that a company sets for its computers still apply.

A longer list in a later version asks again. Claude Code keeps its own record of the session, as for any chat.

JobInTheBag has no telemetry, no analytics and no server of its own.

## For contributors
`tools/pii_scan.py` runs in CI and should run before each commit. It reads text files and Word files (not images or PDFs) and checks two things:
- **Generic patterns:** emails outside example domains, Google file IDs, personal Windows paths and phone numbers.
- **Your private denylist,** at `~/.jobinthebag/denylist.txt`. It is never committed.
