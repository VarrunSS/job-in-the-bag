---
name: setup
description: Set up JobInTheBag for a new user. Creates the private profile folder, fills profile.toml from a short conversation, and saves the user's resume as track text. Use for "set up JobInTheBag", "configure JobInTheBag", or when the scout skill reports that there is no profile.
---

# JobInTheBag setup

`ENGINE` means `<python> "${CLAUDE_PLUGIN_ROOT}/scripts/jobinthebag.py"`. For `<python>`, use the first of `python3`, `python` and `py -3` that reports version 3.11 or newer. If none does, tell the user to install Python 3.11 or newer and stop.

1. **Create the folder.** Run `ENGINE init`.
   - It creates the profile folder: `$JOBINTHEBAG_HOME`, or `~/.jobinthebag` when that is unset.
   - It writes `profile.toml` from the example.
   - If a profile already exists, ask before changing anything in it. The dashboard app may have made it: run `ENGINE setup show`, whose `done` lists the steps that are finished. Keep those as they are and do only the rest.
2. **Fill in `profile.toml`.** Skip this if `preferences` was already done. Ask these one at a time, and offer the example's value as the default:
   - where you will work (cities or countries, and whether remote is fine);
   - the minimum annual salary and its currency (a day rate is never compared with it);
   - whether contract roles are fine;
   - the job titles and stack words you want, and titles you never want;
   - any companies to block.
   Write the answers into `profile.toml`. Keep its comments.
3. **Add the resume tracks.**
   - Ask for the user's resume as a file path or pasted text. If they target two kinds of role, ask for one resume per kind.
   - Save each as plain text in `tracks/<name>.txt`, and set `[[tracks]]` to match.
   - Read a PDF or DOCX with your own tools and save its text. Do not change any wording.
   Then build the tailoring files from that resume. `examples/sam-example/` in the plugin folder shows a complete set.
   - **`tracks/<name>.json`:** convert the resume to JSON Resume.
     - Copy names, dates, positions, education and projects exactly.
     - Put the headline in `basics.label` and each role's bullets in `highlights`.
   - **`bullets.toml`:** one `[[bullet]]` per resume bullet, with an `id` (a role prefix plus a number), `role` (the company name exactly as in the track), and `text` copied word for word. Add any extra true bullets the user gives you.
   - **`facts.toml`:** run a **gap interview**, one question at a time.
     - Go through the skills on the resume, and the skills the user's target jobs often ask for.
     - For each one, ask: which roles did you use it in, and is it strong or working knowledge?
     - For their main skills, ask how many years they can honestly claim and write it as `years`. A resume that claims more fails the check.
     - Record only what the user confirms. Anything they deny goes into `[never_claim]`.
     - List every number from the bullets in `[numbers].allowed`, after the user confirms it is true.
   - Run `ENGINE validate-profile-data` and fix what it reports.
4. **Choose sources.**
   - **Email alerts:** add the user's alert senders, then pick how the mail reaches JobInTheBag:
     - `imap` (best for scheduled runs): the engine reads the mailbox itself, read-only, so no model handles the mail. It needs `imap_user` and `imap_password_env`, the NAME of an environment variable that holds an app password. Walk the user through "A Gmail app password" in `docs/architecture.md`. Never ask for the password in chat and never write it into any file.
     - `agent`: if the user has a mail tool in Claude, Claude saves the alert emails with it.
     - `dir`: the user drops `.eml` files into `inbox/` themselves.
   - **Job descriptions** (`[jd] chain`, default `["boards"]`): alert emails carry no description, and many jobs are not on a company board. Tell the user that JobInTheBag can read the public job page for those, and that LinkedIn's terms forbid automated access, even to public pages, so it is off unless they choose it. Without it, those jobs wait for a pasted description. Then ask:
     - If they use the Claude desktop app: "Should Claude read those pages in the app's built-in browser pane, slowly and signed out of LinkedIn?" If yes, add `"browser"` after `"boards"`.
     - "Should the engine request the public LinkedIn page itself?" If yes, add `"linkedin"` after `"boards"`.
   - **ATS boards:** ask for companies they follow. Find each one's Greenhouse, Lever, Ashby, Workable, SmartRecruiters or Recruitee board token from its careers page URL, for example `boards.greenhouse.io/<token>`, and add it to `[sources.<name>] boards`.
   - **Reed** (UK): it needs the user's own key. Never ask for the key in the chat or write it to a file. Tell them to add it in the dashboard app, under Preferences, Job sources.
5. **Optional: use my own resume's look.** Offer this once the tracks exist. It makes the user's own DOCX the template of a track, so resumes keep their fonts, spacing and layout.
   - Ask for the DOCX. If the resume is a Google Doc: File, Download, Microsoft Word (.docx).
   - Tell them what works best: one column, no tables, text boxes or images, and one paragraph per line. Also tell them the paper size in `[export] paper` ("A4" or "Letter") should match the DOCX.
   - Run `ENGINE template import "<file.docx>" --track <name>`. Show the report: the class of each paragraph, the fixed lines, and every warning or error. Never edit the user's DOCX or their track data to make the import pass; report each mismatch and let the user decide (an error means nothing was imported).
   - If they want to see it, add a job (or use a shortlisted one) and run `ENGINE render KEY`. Ask them to open the PDF (and the DOCX) and compare it with their original.
   - The PDF is made with LibreOffice, or Word on Windows (`[render] docx_converter`). With neither, the DOCX is kept and the PDF has the built-in look. `ENGINE doctor` shows the converter found and any missing template fonts.
   - If they change the DOCX later, run `template import` again with `--yes`; exports of jobs approved before the change are refused until those jobs are tailored again.
   - Contact details, jobs or education changed in the dashboard app are not in the DOCX. Until the user changes the DOCX too and you import it again, resumes use the built-in layout.
6. **Optional: the dashboard app.** Offer this only if the user uses the Claude desktop app and you have the claude-artifacts tools.
   - Explain: the dashboard opens as an app of its own, reads their data on this computer each time, and its buttons run simple actions. The artifact holds only the page, never their data, and starts private to them.
   - If they want it, create a new artifact from `${CLAUDE_PLUGIN_ROOT}/app/dashboard-app.html` exactly as it is, titled "JobInTheBag". Never add anything from the profile folder to it. Then declare its capabilities: `{"desktop": {}, "sample": {"images": true}}`. The second lets its setup ask Claude to sort a resume.
   - Tell them to open it in the Claude desktop app, click the ⋯ menu and choose Install as app (beta), then choose Start setup. It asks for full access, which it needs to run the engine, and finds Python and the plugin folder itself. If it cannot, they enter the Python command you found and this plugin folder (`${CLAUDE_PLUGIN_ROOT}`).
7. **Check.** Run `ENGINE doctor` and fix anything it reports.
8. **Tell the user:**
   - The profile folder is stored only on their machine and is never uploaded as a whole. During a run Claude reads what a step needs from it (their resume, facts and bullets, and the job descriptions) and, unless they use IMAP mode, their alert emails, under their own Claude account's data settings. `docs/privacy.md` has the details.
   - They can run `/jobinthebag:scout` now, or schedule it once a day.

Never put the user's personal details anywhere except the profile folder.
