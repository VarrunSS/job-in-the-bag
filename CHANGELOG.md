# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project will use [semantic versioning](https://semver.org/) from its first release.

## [Unreleased]

The first public version.

### Added
- **Pipeline:** a resumable `next`/`submit` loop with its state in SQLite, rule-based filters, ranking, per-run limits and a run report.
- **Sources:** LinkedIn and Totaljobs alert emails (through Claude's mail tool, read-only IMAP, or `.eml` files), public Greenhouse, Lever and Ashby boards, and jobs added by hand.
- **More job sources:** searches on Reed with your own key, and company boards on Workable, SmartRecruiters and Recruitee. The **Job sources** card in Preferences turns each on or off, looks a company up from a link, tests a search, and says what the last run found. A board that fails no longer makes the next run read your mail again.
- **Job descriptions:** a configurable chain. By default it tries only the company's public board. A signed-out browser pane and the public LinkedIn page are opt-in. Reading public LinkedIn pages is off unless you turn it on.
- **Paste a description:** in the app, a job that came without a description has a box for it, and the next run scores the job. When LinkedIn asks Claude for a sign-in, the scout's card says so and leads to those jobs. The command behind it is `describe`.
- **Tailoring:** resumes built from an approved bullet bank, with a headline and summary written for the job's main needs, and checked by an honesty tracer against a facts ledger.
- **Review:** an independent critic, one round of fixes, and an optional recheck.
- **Word file first:** tailoring saves each resume as a Word file, from your own DOCX or the built-in layout. You can read and change it, and **Open resume** in the app opens it.
- **Export:** makes the PDF from that Word file, your changes included, with LibreOffice or Word. Without them, Chrome, Edge, Chromium or typst makes it from the built-in layout.
- **Resume look:** the built-in layout has coloured headings and links, dates on the right, and bulleted skills. The colour, font and spacing are settings in Preferences, and spacing gets tighter when that saves a page. The PDF has the file name as its title.
- **Look of a Word file:** add a Word resume or template you like in Preferences, and new resumes take its fonts, sizes, colours, margins and spacing, in Word files and PDFs on every system. The words still come from your bullets, and the file is not kept. The command behind it is `profile look`.
- **Gap interview:** turns what the critics could not find into confirmed facts and approved bullets.
- **Dashboard:** one offline page that says how many resumes are ready to send and gives each job its next step, with filters, search, and light and dark themes. It fits narrow windows. It can also run as an app installed from the Claude desktop app, where its buttons mark outcomes, remove jobs, export and open resumes, and marks and removals can be undone.
- **Open to apply:** in the app, one button opens the posting and the resume folder, and then turns into **Mark applied**. The commands behind it and Undo are `opened`, `unmark` and `unremove`.
- **Run the scout from the app:** a card on the Jobs tab, and at the end of the setup, starts a run in the background after you agree to a short list of what it may do. It shows the five steps and what they found, for a run from a chat or a schedule too, and has Stop, Continue and Take over. The commands behind it are `run start`, `run show`, `run stop` and `run pages`.
- **See this run:** the finished card opens the jobs list on what that run found, scored or wrote a resume for, as the filter **This run**. Jobs the last run found are marked **New**, and jobs left for the next run say **Waiting**.
- **Look further back:** one run can look for jobs since an earlier day, up to 30 days ago. The card names days that no run has read, and jobs dropped only for their age come back. The commands behind it are `run since` and `run start --since`.
- **One run at a time:** while the app's run goes, no chat or schedule can join it. A stopped run puts its open step back, so nothing is lost and your files can be edited in between.
- **Preferences in the app:** the dashboard app has a Preferences tab that changes your search settings. Each save is checked, keeps the comments in your file and can be undone. The commands behind it are `profile show`, `profile set` and `profile undo`.
- **Runs in Preferences:** one line with handles sets from which score a job is shortlisted, gets a resume, and has it exported automatically, with your last scored jobs marked on it. Sliders set how many descriptions and resumes a run handles. `export.auto_score` is new: `auto_export` now covers only jobs scoring 75 or more unless you change it.
- **My resume in the app:** the Resume tab opens on your main resume, edited where it stands: contact details, headline, summary, skills, jobs, projects, education and other sections, and which bullets each job shows. Sections can be moved or hidden. New resumes and scoring use the edited version, and resumes already tailored keep the one they were made from. The commands behind it are `resume show`, `resume set` and `resume undo`.
- **Start over with a clean resume:** clears the resume, bullets, facts and gap answers into a backup, and keeps your preferences and jobs. The command is `data clear resume`.
- **Bullets in the app:** the Resume tab has your bullets and your facts. Bullets searches the bullet bank and adds, edits or deletes one bullet at a time, with the same checks as the gap interview and one step of undo. The commands behind it are `bullets show`, `bullets set` and `bullets undo`.
- **One bullet for each achievement:** Bullets groups wordings of the same work and merges them into one bullet you approve; a gap answer can update a bullet you have; and a new plan that uses the same achievement twice is refused.
- **Gaps are sorted first:** the topics that several jobs ask for come one at a time, with Yes, No and Later (or the keys Y, N and L), Back, and a word on what your facts have already. The rest are taps, and **Show all as a list** has every topic in one place. Answers are saved without a reload. Only the yeses then ask for details, one at a time, with a progress bar and a tick for each one saved.
- **Skills asked about when you save:** a bullet that names a skill your facts do not confirm asks whether you used it, and a yes saves the skill and the bullet together, with one undo for both. Everyday short forms (PR, MVP, SME, Q3) are not taken for skills, and any other word can be marked as not a skill.
- **Help with writing a bullet:** in Bullets and Gaps, rough notes become two drafts, with a suggestion of which bullet they belong in. Drafts with a number or a tool you did not mention are left out. The commands behind it are `bullets prompt` and `bullets drafts`.
- **Resumes keep their bullets:** a tailored resume keeps the text it was built from, so changing the bullet bank affects new resumes only.
- **Bullet limits:** you can set the most bullets each company has on a resume, for each track. Setup and the Bullets tab recommend numbers that keep it within 2 pages, and a new plan that goes over a limit is refused. They are kept in `[most.<track>]` in `bullets.toml`.
- **Facts in the app:** Facts, also under Resume, adds, edits or deletes a skill or a never-claim entry, and changes your allowed numbers. A skill your bullets use cannot be deleted, and a change that a bullet or resume track no longer fits says so. The commands behind it are `facts show`, `facts set` and `facts undo`.
- **Gaps in the app:** a Gaps tab, with a count of what is waiting, asks about one topic at a time. Yes saves the skill and, if you like, a bullet; no and skip take one click; and the last answer can be taken back. The commands behind it are `gaps show`, `gaps set` and `gaps undo`.
- **Long lists in the app:** in Bullets, Facts and Gaps, a list of more than 10 items scrolls in its own box and keeps its place.
- **Setup in the app:** a new user can create a profile, add a resume (PDF, Word or pasted text) and choose job sources without leaving the dashboard app. Claude sorts the resume, the engine marks every bullet, title and date that is not in it as written, and nothing is saved before the user confirms it. A checklist on the Jobs tab shows what is left. The commands behind it are `setup show`, `setup docx`, `setup draft` and `setup set`.
- **An opening screen in the app:** it says why Claude asks for access and what the app uses it for, and what to do when access is off or JobInTheBag or Python is not found.
- **A guided resume review:** setup checks your resume in short steps with a progress bar, keeps your place, asks once which skills you used in every job, and prints your right to work, personal projects and other sections, such as certifications.
- **Clear your data in the app:** clear your profile, or everything, from the Preferences tab. The data moves into a backup you can restore or delete for good. The commands behind it are `data show`, `data clear`, `data restore` and `data delete`.
- **Permanent roles only:** `contracts_ok = false` now drops jobs whose title or pay clearly says contract, fixed term or day rate. Unclear titles are left to scoring.
- **Job folders:** each job's folder keeps a copy of its job description beside the resume, for interview prep.
- **Outcomes:** application tracking, status sync from email, and response statistics with threshold suggestions.
- **Costs:** an estimate for each run and an optional budget per run.
- **Demo:** `jobinthebag demo` runs everything offline on a fictional candidate.
