# The dashboard as a desktop app

## Why

The dashboard is an offline HTML page. Its buttons can only copy a command for the user to paste in a terminal. The Claude desktop app can install a Claude artifact as an app of its own, and with full access that app can run programs on the user's computer. So the dashboard can live in its own window, show fresh data every time it opens, and run the engine's simple actions from its buttons. The user's data stays on their computer: the artifact holds only a generic page, and the page reads everything from the engine at run time.

## Goals

- The same dashboard (tiles, to-do, pipeline, job list, themes) in an installed app window.
- Fresh data on open and on Refresh.
- Buttons that run engine actions: mark an outcome, remove and undo, restore a filtered-out job, export, check, open the PDF, its folder and the posting.
- One generic page in the repo that any user can turn into their own private app.

## Non-goals (this phase)

- Profile setup and editing the user's own files (bullet bank, facts, gap answers): the next phase.
- Running Claude's agents (scout, tailor, gaps) from the app. Those buttons keep copying a command.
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
- turns runnable commands (mark, remove, unremove, restore, export, check) into buttons that carry their arguments as JSON (`data-run`);
- keeps commands that need Claude or a file (tailor, paste a JD, the gap interview) as copy buttons;
- turns Open posting, Open PDF and Open folder into buttons that ask the app to open them;
- adds a "Mark as" menu of outcomes (applied, replied, interview, offer, rejected, no reply, withdrawn) to ready and applied jobs, leaving out the job's own status, and "applied" once it has an applied date, since marking it again would reset that date;
- sends every request to the parent window with `postMessage`, never acting on its own.

**App page** (`app/dashboard-app.html`):
- Asks once for the Python command and the plugin folder, and remembers them in the window's local storage.
- Runs the engine with `childProcess.spawn` (no shell), so nothing in an argument is ever read as a command.
- Shows the dashboard HTML in an `<iframe sandbox="allow-scripts">`. It accepts messages only from that frame and only in the allowed shapes: a known command, a key that matches the engine's safe-key pattern, a known status, a relative output path with no `..`, an http(s) URL.
- Asks in the page before Remove ("It stays in your data; Undo brings it back").
- Runs one command or reload at a time, shows its result in one line (Check shows its full output), then reloads the dashboard.
- Opens only PDFs and folders under the output folder, with the app's `shell.openPath`, and http(s) URLs with the system's default browser.
- Outside the installed app it shows an Install button, as the install test did.

**Setup.** The page lives in the repo. The setup skill offers to create the user's private copy with the claude-artifacts tools when they are available, and explains the install. The README documents it.

## Left to the builder

The layout of the settings form, result line and confirm bar; the app icon; error wording.
