# Run the scout in the app

Status: built. [What came out differently](#what-came-out-differently) is at the end.

## Why
Finding jobs is the main thing the user still has to leave the dashboard app for. **Run scout** only copies a command to paste in a Claude chat, and nothing shows how the run is going. The user wants a daily check they can start, watch and stop in the app, and trust while they are not watching.

## Goals
- One click on the Jobs tab, or at the end of setup, starts a full run in the background.
- The app shows which step the run is on and what it has found, for any run: from the app, a Claude chat or a schedule.
- **Stop** ends it at once and keeps every finished resume. A resume still being written or checked is done again. A stopped or broken run can be continued.
- A background run can do only what the user allowed once, on a card that says so in plain words.
- A run that ends early says so, with the reason when it is known.

## Non-goals
- Starting runs on a timer. [Scheduling](../scheduling.md) covers that.
- Answering a question from Claude during a run. A background run asks nothing.
- Reading job pages in a background run. Claude's browser pane exists only in a Claude chat.
- Tailoring one chosen job, or the gap interview, from the app. Those buttons keep copying a command.

## Anti-goals
- Two Claudes working on the same step, which pays twice.
- A run that looks alive when it is dead, or looks finished when it stopped.
- A stopped run that keeps the user from editing their resume.
- A permission wider than the card says.
- A search window that skips days because a run was stopped.

## Approaches considered
1. **A background run started by the engine (chosen by the user).** One click, progress and Stop in the app. It cannot use the browser pane, so jobs that need a page read wait for a chat.
2. **Open a Claude chat with the command typed in** (`claude://code/new?q=...`). It has the browser pane, but the user leaves the app, presses Enter and stops it there. Kept for one case: **Continue in Claude**.
3. **Claude's own background sessions** (`claude --bg`). Rejected: it refuses a folder the user has not trusted by hand, and cannot be combined with the output the app reads.

## The page
A card at the top of the Jobs tab, above the headline, replaces the **Run scout** button. The last step of setup shows the same card. It has these states:

| State | Shows | Buttons |
|---|---|---|
| First time | "Let the scout run from this app?" and the permission list | **Allow and run**, **Not now** |
| Ready | when the last run was and what it found | **Run scout** |
| Running | the five steps, when it started | **Stop** |
| Quiet | the same, and "Nothing has moved for 20 minutes. It may be stuck." | **Stop** |
| Running elsewhere | the same steps, "Started in a Claude chat", when it last moved | none; **Take over** after 30 quiet minutes |
| Stopped early | which step, and why when known | **Continue** |
| Finished | what is ready, how long it took, anything it could not do | **See this run**, and **Continue in Claude** when jobs wait for a page read. **Add descriptions** instead when page reading is off or a site blocked it |
| Cannot start | what is missing and how to fix it | **Try again**, or a link to the setup step |

**Not now** closes the list and leaves **Run scout** in place. **Finished** goes back to **Ready** when the user closes it or a new run starts.

The five steps, from the engine's own records:

| Step | Covers | Detail |
|---|---|---|
| Read job alerts | `save_emails`, collecting, `judge_titles` | "31 new jobs" |
| Get job descriptions | fetching, `fetch_pages` | "12 ready, 9 waiting" |
| Score them | `score` | "5 shortlisted" |
| Write and check resumes | `tailor`, `critique`, `fix`, `recheck` | "2 of 3, Northwind" |
| Finish the report | `report` | |

The total in "2 of 3" is the smaller of the per-run cap and the jobs that qualify, plus the ones the user asked for. A step with nothing to do is ticked with "nothing new".

## How a run works
**The app** calls three engine commands and never builds a Claude command line:
- `jobinthebag run start` checks, starts the watcher and returns.
- `jobinthebag run show` prints the card's state as JSON. It only reads.
- `jobinthebag run stop` stops the app's own run.

`run start --allow <version>` records the user's yes. `run start --take-over` is the only way past an open run of a chat.

**The watcher** (`jobinthebag run watch`, started by `run start`, not for people) is a program of its own, cut loose from the app window. It holds a lock file for as long as it lives, starts `claude -p`, reads its output, and writes `<home>/run/state.json`. The system drops the lock when the watcher dies, so "is it running?" never rests on a process number that may have been used again. The lock follows the one in `mydata.py`.

**Claude** runs the same scout skill with Sonnet as the main model, no terminal window, the folder `<home>/run/` as its place, and no question ever asked: whatever is not allowed is refused.

**Which Claude.** The watcher uses `claude` from the PATH, then the usual install folder. Before starting, it checks that Claude is signed in. It starts Claude without the user's own Claude settings (`--setting-sources ""`) and loads the plugin from the engine's own folder (`--plugin-dir`), so the plugin and the engine are always the same version. After starting, it reads Claude's opening message and stops the run if the scout skill is not in it.

## One driver at a time
- The watcher makes a random key for its run and hands it to Claude in the environment, which passes it to every engine command.
- While the lock is held, `next`, `submit` and `skip` from anyone without that key are refused: "a scout run is going in the dashboard app; stop it there first". So a chat or a schedule cannot join an app run.
- `run start` is refused while the lock is held, so a double click or a second window starts nothing.
- The database records who drives the open run and whether it is paused. A command without the key makes it a chat's run, also when a chat picks up a run the app had paused. So **Continue** never joins a run that a chat has taken.
- An open, unpaused run without a watcher belongs to a chat or a schedule, and the engine cannot see whether that is alive. It goes by the last thing that moved: an action issued or submitted. Under 30 minutes, the app only shows it. After that, **Take over** asks: "Close the Claude chat that started this run first. Otherwise both may work on it."
- Taking over releases the open step (below), so a late result from the chat is refused.
- `mark`, `remove` and the editing tabs work during a run as they do today. Saves wait while a scoring or resume step is open.

## Stop, crash and continue
Stop, a crash, a shutdown and a used-up Claude limit all end in one state: **the run is paused**. It stays open, so **Continue** goes on with the same counts, the same limits and the same report.

Pausing **releases** the open step:
- A resume that was being written or checked goes back to where that job's cycle began, even when a draft exists, and the place it took in the per-run cap is given back. The user can edit their facts and resume during the pause, so an old draft may no longer be true. The card says "The resume for Northwind will be written again."
- Jobs being judged or scored stay as they are.
- The email, page-reading and report steps are marked as not done.
- The step is closed as released, not as skipped. Skipping would set jobs being scored to skipped and lose them.
- With no step open, the editing tabs can save again at once.

**Stop** ends Claude and every program it started, waits until they are gone, then releases the step. If it cannot end them, it says so and does not claim to have stopped.

**When the watcher itself was killed,** Claude may still be going. The next `run show` finds the lock free but the state "running". `run show` only reads, so the app then calls `run stop` once by itself. That ends what is left and releases the step, and the card shows "Stopped early". Without it, a restart of the computer in the middle of a resume would keep the editing tabs from saving. A process is ended only if its number and its start time both match what the watcher wrote.

**Finished means the report is in.** That is when the engine closes the run. If Claude ends between the report and the last `done`, the run is still finished, and the watcher uses up that `done` so that the next **Run scout** starts a real run.

**Clear, restore and delete** are refused during a run, and allowed when it is paused. The paused run is closed first, so a backup does not bring it back.

**A paused run after `stale_hours`** is closed by the next run, as today. The new run must look back from the last run that read every source that is switched on, not from the paused one, and still at most 7 days. Today's `_since` uses any closed run, so a run stopped before the mail was read would hide those days. So would a run that went on without Gmail: "no mail tool" and "no new mail" are both `{"saved": 0}` today. The mail step gets a result of its own for "could not read". This is a fix to the engine and also helps runs from a chat.

## What a background run may do
The card says:
- Search and read your job alert emails.
- Score jobs and write resumes in your JobInTheBag folder.
- Never applies, sends mail or signs in anywhere.

It also says "It uses your Claude plan", or "It uses your API key, which is billed" when that is how Claude's command line is signed in.

Behind it, a fixed list in the engine, passed on the command line:
- the engine's `doctor`, `next`, `submit`, `skip` and the new `inbox save`, with this Python and this script path;
- reading in the plugin folder and the profile folder; writing in `work/` and `inbox/` only;
- the plugin's own helpers;
- the search and read tools of the Gmail connector.

Everything else that could change something is refused. The user's own Claude settings are left out, so nothing they allowed elsewhere widens the list. The tools that send, reply, forward, draft, delete or label mail, the web tools and the browser tools are also denied by name, as a second lock. Claude Code always lets harmless look-only commands through, such as the one that prints the user's name; [Privacy](../privacy.md) says so. Rules set by a company for its computers still apply.

Tried on Windows on 2026-12-29 with the command-line version 2.1.341: started this way, Claude found the plugin and the Gmail search tool, and refused a program that was not on the list. No mail was read.

**`inbox save FILE ID`** replaces the mail helper's copy command. Large emails arrive as a file that Claude Code saved. The command takes only a file in Claude Code's own results folder, checks that it reads as an email, and writes it to `inbox/<ID>.json`. Without it a background run would need a general copy permission. The mail helper uses it in a chat too.

The list has a version. A new version that allows more shows the card again. The yes is kept in `<home>/run/allowed.json`.

**Mail.** With the Gmail connector missing or signed out, the email step saves nothing, the run goes on with the job boards, and the result says "Your email was not read". Other mail connectors are not on the list; the result then points to the `imap` mode, which needs no connector.

## Jobs that need their page read
- In a background run the engine does not issue `fetch_pages`. Those jobs keep waiting, and the result says how many.
- **Continue in Claude** shows only when page reading is on and jobs wait for it. It opens a fixed link, `claude://code/new` with `/jobinthebag:scout` as the text. The user presses Enter there. If the link does not open, the app copies the command, as today.
- **It reads the waiting pages and nothing else.** The button first leaves a request with the engine. The next run from a chat within an hour takes it and becomes a pages run: read the pages, score, write resumes, report. It reads no mail and no boards, and has what is left of the first run's caps. An unused request lapses, and the next scout is a normal one.
- A background run never sees that request, so jobs waiting for a page cannot make it start over.
- Page reading is off by default. Preferences gets a switch: **Read job pages in Claude's browser**, with the line "Slowly, signed out of LinkedIn, and only in a Claude chat." It adds or removes `"browser"` in `[jd] chain` and leaves the rest of the list alone.

## Edge cases
| What happens | Result |
|---|---|
| Two clicks, two windows | One run |
| Claude's command line is missing | "Install Claude Code's command line", with a link to its guide |
| Signed out | "Open a terminal, run `claude` and sign in", then **Try again** |
| No resume or job source | A link to that setup step |
| The window closes | The run goes on. If the test below shows it cannot, the card says so before the start |
| The app artifact is updated or reloaded | The run goes on; the page picks it up |
| The plugin is updated during a run | The run may fail; it shows as stopped early, and **Continue** uses the new version |
| A paused run is picked up in a chat | It becomes the chat's run, and the 30-minute rule applies |
| The profile is cleared, restored or deleted | Refused during a run: "stop the scout first". Allowed when paused |
| The computer sleeps | The quiet time counts only while the computer is awake, as far as the watcher's own clock shows it |
| Claude's limit runs out | "Your Claude limit was reached", with the time it resets when Claude gives one |
| No internet | Stopped early, with that reason |
| A step is refused by the permission list | The run goes on without it, and the result names it in plain words |
| The profile data changed while a step was open | The scout stops, as today. Never `--accept-data-change` |
| The run's own cost cap is reached | Finished, with the jobs left for next time |
| Nothing new | "No new jobs since yesterday", not an error |
| Claude ends before the report is in | Stopped early, whatever Claude's last words say. Only the engine's records decide |

## Privacy
- `state.json` holds times, counts, the step, process numbers and the reason a run ended. No email or job text.
- Claude's raw output is read and not kept. When a run fails, the last lines of its error output are kept in `run/last-error.txt`, replaced each time.
- Text from Claude, a job or an email is shown as plain text, never as page code. The reason for an early end is chosen from a fixed list; Claude's own words are never shown as the reason.
- Claude Code keeps its own record of the session, as for any chat.

## Parts of the code
| Part | Job |
|---|---|
| `runner.py` (new) | start, watch, show, stop, the lock, the permission list |
| `runpage.py` (new) | the card, for the Jobs tab and the last step of setup |
| `workflow.py`, `db.py` | release a step, record the driver and the pause, refuse a second driver, leave out page reading in a background run, the pages run, look back from the last run that read its sources |
| `mydata.py` | allow a clear, restore or delete while a run is paused |
| `cli.py` | `run start`, `show`, `stop`, `watch`; `inbox save` |
| `app/dashboard-app.html` | starts, stops and polls; opens the fixed Claude link |
| `profileedit.py`, `prefspage.py` | the page-reading switch |
| `agents/mail.md`, `skills/scout/SKILL.md` | `inbox save`; what to do when the engine says another run is going |

The app polls `run show` every 3 seconds while a run goes and the window is visible, and once when the window comes back into view. Polling only reads, so it runs beside other steps. The Jobs list is updated in place when a resume gets ready and at the end, never while the user has a menu or an edit open.

## Prove first
Two things could change this design, so they come before any screen, with a made-up profile and made-up emails:
1. **The watcher outlives the app window** on Windows, tried in the installed test app. If not, the card says "Keep this window open while it runs", closing pauses the run, and **Continue** picks it up.
2. **A full run finishes** with only the permission list above, helpers included. It costs about as much as a normal small run, so it is limited to one job and asked for first.

macOS and Linux get the same code and automatic tests, but nobody has tried them by hand. The docs say so.

## Tests that matter most
- Two `run start` at the same moment start one watcher.
- A command without the key is refused while a run goes, and works after it.
- Stop during each kind of step: no job is lost, the cap is given back, the editing tabs save, and **Continue** issues that step again.
- A killed watcher shows as stopped early, and what is left of Claude is ended; a process with the same number and another start time is not touched.
- A run stopped before the mail was read, or that could not read it, does not shorten the next look-back.
- A chat that picks up a paused run cannot be joined by **Continue**.
- A background run never issues `fetch_pages`, and a pages run right after it does, without reading mail or boards.
- `inbox save` refuses a path outside the results folder, a link that leads out of it, an ID with a path in it, and a file that is not an email.
- The permission list has no mail tool that writes and denies those by name, and the user's own settings are left out.
- `run show` gives every state of the card, and writes nothing.

Tests use a stand-in program in place of `claude`, so they cost nothing and run on all three systems.

## Left to the builder
The exact wording of small messages, how the watcher is cut loose on each system, the layout of `state.json`, and how the card is drawn within the look of the app.

## Order of work
1. The two proofs above.
2. The engine: release, one driver, look-back, `inbox save`.
3. The watcher and its commands.
4. The card, and the app's part.
5. Page reading: the switch and **Continue in Claude**.
6. Docs, then one full try in the app.

## What came out differently
- **Proof 2, a full run with this list, worked** on 2026-12-29 on Windows, with a made-up profile and one job: the report was in after about 2 minutes, one resume was ready, nothing was refused, and it cost about 50 cents. The first try stopped early because Claude did not know where the profile folder was, so the command now says so.
- **What the card shows is worked out in `runshow.py`,** beside `runner.py`.
- **Not now** is remembered: the card stays folded, with **Run scout** in it.
- **Without the command line, or signed out,** the card also offers to copy the command for a Claude chat, so nobody loses what they had before.
- **The engine tells the app which version of the permission list the card shows,** and the app sends that number back with the yes.
- **An open run without a watcher counts as lost** when the database says the app drives it, also when `state.json` is gone.
- **The permission list goes to Claude as JSON** (`--settings`). Tried on 2026-12-29: `--allowedTools` breaks at a bracket in a folder name, such as `Program Files (x86)`, and then refuses everything.
- **A mailbox that could not be read in the `imap` mode counts as unread mail too,** so the next run looks back past it and the card says so.
- **On macOS and Linux, Stop holds every program that came from Claude still before it ends them,** also one with a group of its own. The engine refuses a step or a result that was on its way when the run stopped.
- **When Claude cannot be ended, no end is written,** so the card never says stopped for a Claude that goes on.
- **The app remembers a closed result by when its run started,** because run numbers begin again after **Clear everything**.
- **A real run was stopped and continued** on 2026-12-29 with a made-up profile and one job, in folders with a space, a quote, an accent and brackets in their names. It was stopped while the resume was being written, went on with the same run, and ended with one resume ready and nothing refused.
- **`inbox save` takes many emails at once.** In the first run with a real mailbox (2026-12-29) the mail helper read 33 alerts and then tried to save them with one script, which the permission list refused. The helper is now told the exact form of the command, and the card gives the real reason when email was not read.

## See this run
Added on 2026-12-29. **See ready jobs** opened the whole **Send** list, so after a run you could not tell what that run had done.

- **What it shows:** the jobs the last finished run found, scored or wrote a resume for. Jobs that were filtered out stay under **Filtered out**. The database already has all of it: when a job was found, and an event with the run's number for each change of status.
- **Where:** in the jobs table that is already there, as one more filter, **This run**. A second table was ruled out, because a job would be on the page twice and both copies would have to change together. Headings inside the table were ruled out, because they mean nothing once the table is sorted or on its second page.
- **The button** clears the search and picks the filter. The filter opens with the next step first, and the sort the user had comes back with another filter. It lasts until the next run ends, and is hidden, like the button, when a run did nothing.
- **New** marks a job the last run found, in every filter. A job that waits for the next run now says **Waiting**, so that "New" has one meaning.

## Look further back
Added on 2026-12-29. A run looks back to a day before the last complete one, 7 days at most. After 9 days without a run, the alerts of the first days were never read, and nothing said so. Moving the date alone does not help: older jobs are dropped for their age, and a job that was dropped is known, so its email does not bring it back.

- **A date for one run,** picked on the card beside **Run scout**: since the last run, 7 days, 14 days or a date, 30 days at most, from midnight local time. The card always says since when it looks, and names days that no run has read. Changing the stored date of the last run was ruled out because it would make the history wrong. A lasting setting was ruled out because every run would read the same mail again.
- **The date is kept until the mail was read.** It is stored apart from the run, so a run that fails, or that is stopped and never continued, does not lose it. The card then says so and can cancel it. It cannot be set while a run is open.
- **Age.** In that run, waiting jobs posted since the date are marked, and jobs that were dropped only for their age come back with the same mark, unless the same job is in the list already. A marked job waits up to 44 days after its posting, so at least two weeks. Jobs dropped for another reason, removed or applied to are left alone.
- **Old postings may be closed,** so a marked job posted over 14 days ago gets no resume by itself. It is scored and shortlisted, and the user can ask for one.
- **Mail one week at a time,** newest first, each week a step of its own, so that one helper never has to read a month and one bad week does not lose the others. In the `imap` mode the marker of the last mail read is ignored for this run and never goes back.
- **An app that does not know the choice** does not show it: the page needs `data-back` on its root.
