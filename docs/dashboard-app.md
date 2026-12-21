# The dashboard app

If you use the Claude desktop app, the dashboard can run in a window of its own. It shows fresh data each time it opens, and its buttons do the work: mark an outcome, remove a job (after you confirm), export, and open the PDF, its folder or the posting. Steps that need Claude, such as tailoring, still copy a command for you.

It is optional. `jobinthebag dashboard` writes the same page as a file you can open in any browser.

## Install it

1. Ask Claude to set it up (`/jobinthebag:setup` offers it), or create a private artifact from `app/dashboard-app.html` yourself and give it the `desktop` capability.
2. Open it in the Claude desktop app, click the **⋯** menu and choose **Install as app (beta)**.
3. In the app, enter your Python command (for example `py -3`) and the plugin folder, then allow full access when asked. The app needs it to run JobInTheBag on your computer.

## What it can and cannot do

- **The artifact holds only the page, never your data.** The app reads your profile folder on your computer each time.
- **It runs only a fixed set of commands:** mark, remove and undo, restore, export and check.
- **It opens only** resumes, their folders and job postings.

The design is in [design/desktop-app.md](design/desktop-app.md).
