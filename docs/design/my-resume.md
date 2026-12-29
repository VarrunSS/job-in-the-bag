# My resume: see and edit the main resume in the app

Status: built.

## Why
Every tailored resume starts as a copy of the user's main resume (`tracks/<name>.json`), but the app never shows it, and after the first-time setup the app cannot change most of it. A wrong date or a new project means editing JSON by hand. The user should fix something once, and have every resume made after that carry it.

## Goals
- The **Resume** tab opens on **My resume**, the whole main resume as one page.
- Each part is edited where it stands, and saved on its own.
- Every resume made after a save starts from the edited version. Scoring reads the same version.
- A clean start for a resume that has strayed too far, without losing the old one.
- Bullets are written in one place, the Bullets view. My resume only chooses which of them it shows.

## Non-goals
- Choosing projects for each job. Every project that is shown goes on every resume. A setting for this belongs with more tracks.
- Several saved versions. More resume tracks are a later step on the roadmap. With several tracks in `profile.toml`, the page shows the first and says so.
- Changing fonts or layout, or loading an edited Word file back in.
- A PDF of the main resume.
- Renaming a company. Its name ties bullets, skills and numbers together, so it stays fixed, as a skill's name does in Facts. The job title, place and dates can change.

## Anti-goals
- An edit that looks saved but does not reach the next resume.
- An edit that changes a resume that is already tailored.
- A second place to write bullets, which would have to be kept in step with the first.
- A way round the honesty checks.

## Approaches considered
1. **Edit on the resume (chosen).** The page is the resume, and a part opens in place. Small saves, one undo, and it fits a narrow window. Many changes at once take more clicks.
2. **A form beside a preview.** Faster for a full rewrite, but a long form, cramped in a small window, and one mistake holds up the whole save.
3. **Edit in Word and load it back.** Rejected: the engine would have to guess what changed.

## The page
The Resume tab has three views: **My resume**, **Bullets**, **Facts**. My resume is a white sheet in light and dark, with the headings and the order of the built-in layout. Above it: the estimated length in pages, and **Undo last save**.

Pointing at a part, or reaching it with Tab, shows **Edit**. On a touch screen the button is always there. One part is open at a time; leaving with unsaved text asks first, as in Bullets.

| Part | What can change | How it is reused |
|---|---|---|
| Name and contact | name, email, phone, link, city, right to work | copied as it is |
| Headline, summary | the text | starting point, reworded for each job |
| Skills | groups, their order, and the skills in them, picked from Facts | starting point, chosen for each job |
| A job | title, place, dates, context lines | copied as it is |
| A job's tech stack line | its skills, with its own Edit; one that Facts does not have for that company is asked about | starting point, chosen for each job |
| A job's bullets | which are shown, and their order; not their text | starting point: picked and reworded for each job |
| Projects, education, other sections | everything; add, remove, reorder | copied as it is |

The open part says which kind it is in one line. Jobs, projects, education entries and sections can be added and removed. Removing asks first, and at least one job stays.

- **Jobs keep date order**, newest first. They cannot be moved by hand.
- **Removing a job** also removes its bullets from Bullets, unless another track has that company, because a bullet without a job is an error to the engine. The question says how many. Facts stay as they are.
- **A new job** can be saved without bullets. The page then links to Bullets, to write its first one.

## Arrange sections
**Arrange sections**, at the top of the page, lists the sections in order. Each can be moved, by dragging or with the keyboard, and some have a **Show** switch. The resume below follows at once; one **Save** keeps it.

| Section | Move | Hide |
|---|---|---|
| Name, headline and contact | no, always first | no |
| Summary, skills, experience | yes | no: tailoring writes them for each job, and its checks need them |
| Projects, education, other sections | yes | yes |

- **Hidden is not deleted.** The text stays, and the page shows the section as one grey line with **Show**. To delete for good, remove the entries in the section itself.
- **A hidden section is left out everywhere:** the resume, its length, the honesty checks, the critic's copy and the text for scoring. It is taken out where the main resume is filled in, so nothing after that has to know.
- **Every new resume uses this order,** in the PDF, the HTML and the plain text. The order today is the default, so a resume that was never arranged does not change. It is kept in `meta`, and a section the order does not name goes last.
- **A Word file has its own order.** Moving or hiding a section counts as a part that is out of step; see [A Word file as the design](#a-word-file-as-the-design).

## Bullets come from Bullets
- A job on the main resume lists bullets by id (`work[].bullets`), and the text always comes from `bullets.toml`. A change made in Bullets shows here.
- Each bullet has **Switch**, which lists the other bullets of that company, with search. Choosing one puts it in the same place. A job also has **Add from Bullets**, and each bullet can be moved or taken off.
- The list leaves out bullets that are already shown. Wordings of the same achievement are one entry that opens, as in Bullets, and one that is similar to a bullet already on the resume says so.
- These changes are made to the job as a whole and saved together.
- Taking a bullet off the main resume leaves it in Bullets. Deleting it in Bullets takes it off the main resume too: an id with no bullet is skipped, so undoing the delete brings it back in its place. Merging puts the merged bullet where the first of its wordings was.
- A bullet's text cannot be edited here. **Edit in Bullets** opens that bullet there, and **New bullet** opens an empty form there for that company. A new bullet is not put on the main resume by itself.
- A main resume from before this has only text (`highlights`). A line that matches a bullet of that company counts as that bullet. A line that matches none is shown with "Not in your Bullets". It can be switched for one that is, taken off, or added to Bullets, which opens the form there with the text filled in. Until then it stays as it is. The ids are written at the first save on this page, or in Bullets or Gaps just before one of those bullets changes, so that the change shows here. That waits for a scout run which is scoring.

## Checks on a save
- **Everywhere:** nothing from the never-claim list, and no broken or hidden characters.
- **Headline and summary** also get the word checks of a bullet. An unknown word is asked about: where the user used it, or **not a skill**. The answer and the text are saved together.
- **A number that is not in Facts** is saved, with a message that tailored resumes cannot use it until it is added there.
- **Text that did not change** never blocks a save. An old problem in it is a warning.
- Saves use the shared file editing: checked in memory first, refused when the file changed since the page loaded or while a run is scoring or tailoring, and written all or none when several files change. A new name also changes `[candidate] name` in `profile.toml`.
- **Undo last save** takes back the last save made here. A change to a bullet's text is undone in Bullets.

## Start over
**Start over**, at the foot of My resume, clears the resume and opens the first-time setup at the step that adds one. It is a third kind of clear in `mydata.py`, beside the profile and everything, so moving, restoring and recovering from a failure work as they do there.

- **It takes** the main resume, an imported Word file, Bullets, Facts, the gap answers and the undo steps of those files. They go together, because setup builds all three from the new resume, and old bullets or skills would bring back what the user wants to leave behind.
- **It keeps** the preferences, the job sources, the jobs with their statuses, and the resumes already exported.
- **The question** lists what goes, with counts, and asks for the word CLEAR, like the other clears. If resumes are ready but not exported, it says how many, and that they should be exported first or tailored again afterwards, because their check needs the old facts.
- **Nothing is deleted.** The files go into a backup, listed under **Your data** as "Resume only". **Restore** brings them back, and what is there at that moment goes into a new backup first.
- **Restoring needs a profile** with the same track. Without one, the message says what to restore first.
- It waits for a scout run to finish. Until a new resume is added, the Resume and Gaps tabs offer **Add my resume**, and a scout run says that one is needed.
- The gap topics are open again afterwards, and the Jobs tab says when jobs were scored against the earlier resume, as after a profile clear.

## Resumes that are already tailored stay as they are
Today `export` builds a ready resume from the main resume as it is at that moment, so an edit would change a resume the critic has already approved, and removing a job would stop its export. So the main resume is kept beside each plan, as the picked bullets already are (`resume/picked.py`). Before the first change, every plan without a kept copy gets the version from before it. Export, render, check and fix read the kept copy, and the warning that the resume changed since the approval goes by it too. This is forward only, like bullets, and the page does not list older resumes.

To use an edit in a resume that is waiting, the user tailors that job again.

## Scoring
A track may point at a plain text file, which setup fills with the text of the original resume. That file would not follow an edit. Once a main resume has been edited here, the engine writes the text for a scoring step from the main resume and Bullets into that step's work folder, and the scorer reads that. The user's text file is not touched. Jobs that already have a score keep it.

## A Word file as the design
An imported Word file has its own name, contact lines, job headings, education and other sections. It also has its own order of sections. An edit to those in the app does not change the file.

- The save goes through, and the page then says which parts were changed here since the file was imported, and how to fix it: change the file, then `template import`. Each import counts, also of a file that already had the change. A resume that is ready was checked with the old file, so the page says to export those first. The engine remembers those parts at the save, since the file's own wording may have differed from the start.
- Until then, new resumes use the built-in layout. A resume in a plainer design is better than one with an old phone number.
- Headline, summary, skills, bullets, tech stack lines and projects reach the Word file as they do now, so they never cause this.

## Parts of the code
- `resumeedit.py`: `current`, `save` and `undo` for the main resume, on top of `fileedit.py`. Its backups must keep the `.json` ending apart from the `.toml` ones.
- `resumepage.py`: the page, using `editkit.py`.
- `render.py`: sections in the chosen order, in all three outputs.
- `resume/`: one function that gives the main resume with its bullets filled in, used by the page, the scorer, the length estimate and the build; and the kept copy beside a plan.
- `bulletedit.py`: a merge that keeps the bullet's place on the main resume.
- `cli.py`: `resume show`, `resume set`, `resume undo`, and `dashboard --app --view resume`.
- `app/dashboard-app.html`: the third view. The app itself has to be updated, so it asks for access again.
- `mydata.py`: the third kind, which leaves `profile.toml` and the setup marker in place, and its restore. A profile clear already takes the track files, and needs a test that the new field survives.

## Tests that matter most
1. Edit each kind of part, build a new resume, and find the new text in it.
2. With a ready job: change a date, remove a job, then export. The file has the old content.
3. The same for a job that was tailored before this feature.
4. Switching a bullet leaves `bullets.toml` as it was, byte for byte. A bullet edited in Bullets shows its new text here.
5. A main resume with lines that are not in Bullets opens, saves and loses nothing.
6. After an edit, the scorer's text has the new words.
7. With a Word file: a new phone number gives the built-in layout and the notice, and importing again ends both.
8. Start over, add a different resume, then restore: every file and gap answer is as it was, and the preferences, sources and jobs never changed. The same with a failure at each move.
9. With skills moved below projects and education hidden, the PDF, the plain text and the scorer's text agree, and showing education again brings its text back.
10. A failure halfway through a save of several files leaves all of them as they were.

## Left to the builder
Wording of the messages, the spacing of the sheet, how reordering looks (it must work from the keyboard), and whether the kept copy is its own file or part of the kept bullets.

## Order of work
1. Kept copies, filled-in bullets and scoring text in the engine.
2. The page, read only.
3. Editing the text parts: contact, headline, summary, skills, projects, education, sections. Then arranging them.
4. Jobs, and choosing their bullets.
5. Start over, and its restore.
6. The Word file notice, docs and the app update.
