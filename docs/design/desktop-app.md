# The dashboard as a desktop app

Status: built, not yet released (2026-12-20).

## Why

The dashboard is an offline HTML page. Its buttons can only copy a command for the user to paste in a terminal. The Claude desktop app can install a Claude artifact as an app of its own, and with full access that app can run programs on the user's computer. So the dashboard can live in its own window, show fresh data every time it opens, and run the engine's simple actions from its buttons. The user's data stays on their computer: the artifact holds only a generic page, and the page reads everything from the engine at run time.

## Goals

- The same dashboard (headline, filters, job list, themes) in an installed app window.
- Fresh data on open and on Refresh.
- Buttons that run engine actions: open to apply, mark an outcome, remove, undo, restore a filtered-out job, export, check, open the PDF, its folder and the posting.
- One generic page in the repo that any user can turn into their own private app.

## Non-goals (this phase)

- Profile setup and editing the user's own files. [Preferences](#preferences), [Bullets](#bullets), [Facts](#facts) and [Gaps](#gaps) came next; then the [first-time setup](#first-time-setup).
- Tailoring one chosen job or running the gap interview from the app. Those buttons keep copying a command. The scout came later: see [run the scout](run-scout.md).
- Any copy of the user's data in the artifact, its storage or Claude's servers.

## Anti-goals

- A page that runs any text it is given. It runs a fixed list of engine commands with checked arguments, never a shell command line.
- Anything that needs `--accept-data-change`.

## Approaches considered

1. **Snapshot artifact**: publish the generated dashboard after each run. Rejected: the data would leave the computer, it goes stale between runs, and buttons can still only copy.
2. **Port the renderer to JavaScript** in the app page, fed by `dashboard --json`. Rejected for now: two renderers to keep in step.
3. **Chosen: the engine renders, the app hosts.** `jobinthebag dashboard --app` prints the dashboard, rendered in app mode, as JSON. The app page shows it in a sandboxed frame and runs the actions the frame asks for after checking them. One renderer serves both the file and the app.

## How it works

**Engine.** `jobinthebag dashboard --app` prints `{"version": 1, "html": ..., "out_dir": ...}` and writes no file. In app mode, `render()`:
- turns runnable commands (mark, mark-stale, remove, unremove, restore, export, check) into buttons that carry their arguments as JSON (`data-run`);
- keeps commands that need Claude or a file (tailor, paste a JD, the gap interview) as copy buttons;
- turns Open posting, Open PDF and Open folder into buttons that ask the app to open them;
- turns the status label into a menu of outcomes (applied, replied, interview, offer, rejected, no reply, withdrawn) to ready and applied jobs, leaving out the job's own status, and "applied" once it has an applied date, since marking it again would reset that date;
- sends every request to the parent window with `postMessage`, never acting on its own.

**App page** (`app/dashboard-app.html`):
- Asks once for the Python command and the plugin folder, and remembers them in the window's local storage.
- Runs the engine with `childProcess.spawn` (no shell), so nothing in an argument is ever read as a command.
- Shows the dashboard HTML in an `<iframe sandbox="allow-scripts">`. It accepts messages only from that frame and only in the allowed shapes: a known command, a key that matches the engine's safe-key pattern, a known status, a relative output path with no `..`, an http(s) URL.
- Asks in the page before Mark all as no reply. Remove does not ask, since Undo brings the job back.
- Offers Undo after a mark, a remove or Mark all as no reply. The undo commands are built by the app page from what it ran, never taken from the frame.
- Open to apply (`{type: "apply", key, url, path}`) opens the folder and the posting, then runs `opened KEY`.
- Runs one command or reload at a time, shows its result in a short message over the page (Check shows its full output), then asks the engine for the page again and sends it to the frame (`{type: "page", html}`). The framed page updates its rows in place; it is not loaded afresh, so the list does not jump and nothing goes blank while another window covers the app.
- Opens only PDFs and folders under the output folder, with the app's `shell.openPath`, and http(s) URLs with the system's default browser.
- Outside the installed app it shows an Install button.

### Preferences

The app page has four tabs: Jobs, Resume, Gaps and Preferences. The engine prints each view (`dashboard --app --view NAME`); Resume holds two of them, `bullets` and `facts`, with a switch in the framed page that sends `{type: "tab", view}`. While one half is open the app page keeps the other ready in a second, hidden frame, so the switch is instant and each half keeps its search and place. Every load, and so every save, makes the hidden half again; only the visible frame is listened to. Every view's JSON carries `gaps`, the number on the Gaps tab. A tab that edits something sends its parent `{type: "save", what, data}` or `{type: "undo", what}`.

- **The app page** accepts only the values of `what` it knows, only from the tab that is open, and passes the data to the engine as one JSON argument. On a refusal it sends the reason back, and the framed page keeps what was typed. It asks before a tab switch or refresh would lose unsaved edits.
- **The engine** (`profileedit.py`) changes only the fields in its `FIELDS` list. `tomledit.py` edits the lines of those values, then reads the result back and refuses it unless it is the old data plus exactly those changes. The profile is checked in memory before the file is replaced.
- **No form submit.** The frame is sandboxed without `allow-forms`, so the browser never fires a submit there. The page uses buttons.

### Bullets, Facts and Gaps: long lists

- **More than ten rows scroll in a box** as high as the first ten and a glimpse of the next. Rows differ in height, so `fit()` in `editkit.py` measures them after each redraw and resize.
- **The place in each box** travels in the tab's state (`at=120.0`), next to its filters, so the app page needs no change. A new search starts at the top.

### Bullets

- **One change per save:** `{"add": {...}}`, `{"edit": {"id", ...}}` or `{"delete": "<id>"}`, checked by `bulletedit.py` with the gap interview's checks. `fileedit.py` holds the safe write, backup and undo that every editing tab shares.
- **The role is fixed**, because plans hold bullets by role. New ids are made from the date and time and are not used again, so an old plan cannot pick up a different bullet.
- **Undo asks first** and names the bullet, since text that was just written has no other copy.
- **Comments:** a deleted bullet takes the comments inside it. A comment above it stays, since it is often a heading, unless the engine wrote it.
- **Wordings of one achievement are grouped** by `tracer.wordings`: same role, and the shorter one shares at least 70% of its content words with the fullest of the group. It is only a suggestion; nothing merges by itself. A new plan is refused only when one of two such bullets adds at most one word to the other (`told_twice`), since two similar jobs can read alike.
- **Changes are forward-only.** `picked.keep_all` runs before the file changes, so tailored resumes keep their text and the page needs no warnings about them.
- **Saves wait** while a tailor, critique, fix or recheck step is open, since those rest on the bullet bank.

### Facts

- **One change per save**, named by its key: `add_skill`, `edit_skill`, `delete_skill`, `numbers`, `add_never`, `edit_never`, `delete_never` or `delete_word`, checked by `factsedit.py`.
- **Looser and stricter are treated differently.** A change that would leave a bullet without its skill is refused. A change that makes the facts stricter is always saved, since refusing it would keep a claim the user has just said is not true. The profile check runs before and after, and what is new comes back as a warning.
- **An undo follows the same rules as a save**, in Facts and in Bullets, since the other file may have changed in between. It never leaves a bullet without its skill.
- **Used by bullets** means the bullet lists the skill or its text names it, found the way the tracer finds it.
- **The file keeps its shape.** `tomledit.set_entry` changes one entry of a list and leaves the other lines alone, and refuses a layout it cannot edit safely.
- **Shared page code:** `editkit.py` holds the page, the one-at-a-time editor, the delete question and the place each tab keeps, for Bullets, Facts and Gaps.

### Gaps

- **A missing skill is a question.** When a skill is all that stops a bullet, `skillask.py` says which, and the command line prints it as an `ask:` line after the error. The page asks, then sends the same save again with `learn`. The facts and bullets are written together and undone together.
- **Claude words a bullet, the engine decides.** The app window runs `bullets prompt`, asks Claude, and passes the answer to `bullets drafts`. `bullethelp.py` drops a draft with a number or a tool that is in neither the notes nor the bullet it changes. A draft only fills the form.
- **Sorting is not answering.** In Gaps a quick yes gets the status `used`: no file changes, and the topic still waits, here and in the gap interview, until `gaps.record` has its details. The app saves sorted answers in the background without a reload, and every load or save waits for them. The ticks come from the store after the reload, so a save that failed never shows one.
- **One path for an answer.** The app and the gap interview both go through `gaps.record`. `gapsedit.py` adds what a page needs: a refusal when the topic was answered elsewhere, or when the facts or bullets changed after the page loaded.
- **Both files or neither.** A yes is worked out and checked in memory, then `fileedit.replace_all` writes `facts.toml` and `bullets.toml`. If the second file, or the topic in the database, cannot be written, the files get their old text back.
- **Undo takes back the last answer**, whichever it was, since a no is never asked again. For a yes, both files must be as the answer left them: a bullet added since may rest on the skill the undo would remove. Its backups have names of their own (`gap-...`), so the Facts and Bullets tabs never undo half an answer.
- **The bullet's role is never guessed.** With several roles ticked, the user picks one, since the engine cannot tell a true claim in the wrong job.
- **Skipped topics have their own list**, so a skip never brings the same topic straight back.
- **Going through every topic counts as an interview**, so the "due" notice stops for a week.

**Setup.** The page lives in the repo. The setup skill offers to create the user's private copy with the claude-artifacts tools when they are available, and explains the install. [The dashboard app](../dashboard-app.md) documents it.

## First-time setup

- **Setup is a view, not a tab.** With no profile, every view returns it. `setupedit.done` works out the steps from the files each one writes, so a profile made by hand or by the setup skill counts too. Only the sources step needs a marker, `setup.json`, because its defaults look the same as a choice.
- **Claude sorts, the engine decides.** The app window asks Claude for JSON; the framed page never can. `setupedit.draft` treats the answer as untrusted: it cleans it, and marks what is not in the resume as written. `resumetext.py` makes that check. It ignores line breaks, spaces, letter case and quote styles. A bullet must be a whole sentence or line, so "Assisted in migrating X" does not support "Migrating X", a title must be the whole title, and a number must be the whole number. A job counts as current only when its own start date is followed by "Present" or nothing. The check cannot tell when true details of two jobs are swapped, which is why the user sees every field.
- **The save checks again.** Every field, date and bullet must be in the resume or ticked or typed by the user, and nothing marked "Not true" may be left anywhere in it. It then runs `validate_profile_data` on the new files in a temporary folder before writing the real ones.
- **A date that cannot be read stays as text** and stops the save. It is never taken as "present".
- **Jobs have ids in the page,** so renaming a company cannot move a skill to another job.
- **Nothing is replaced.** Each step refuses when its files exist, and a save that fails removes only what it made. After setup, the tabs are the way to change things.
- **PDFs are read in the app window** with pdf.js, because the engine has no dependencies. The version is fixed.
- **Long data goes through standard input** (`--file -`), since a resume does not fit on a Windows command line.
- **The app finds the engine** in Claude Code's list of installed plugins, and looks again when a plugin update has moved it.

## Clear, restore, delete

- **A backup is a move, not a copy** (`mydata.py`), into `cleared/<time>/data`. It needs no extra space and cannot be a copy with something missing. Only names the engine makes are moved.
- **All or none.** `cleared/moving.json` lists the moves before the first one. A failure puts the files back at once. After a crash, opening the app does it, and so does the next clear, restore, delete or new profile.
- **A move that got everything across is finished, never undone,** since undoing it would take live data away. The database changes just before the last file moves, so "everything moved" means "complete". When something new is in a file's old place, the rest of a clear follows, so the backup is whole and the new file stays.
- **`profile.toml` moves first in a clear and last in a restore,** so a half-done move shows as no profile, never as half of one.
- **One at a time.** A lock on `cleared/lock` covers each clear, restore and delete, also from another window or the command line.
- **The message says what is true.** "Nothing was changed" is said only after the files are back. Otherwise it says where the data is.
- **Gap answers are rows in the jobs database,** so clearing the profile saves them beside the backup and opens the topics again.
- **A restore clears what is there first,** so it can always be taken back.
- **The app asks where the risk is.** The typed word is in the page. A restore or a delete is confirmed in the app window, which the framed page cannot answer. The page sends only a kind or a backup's id, and the app works out the date it shows from the id.
