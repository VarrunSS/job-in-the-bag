# The dashboard app

If you use the Claude desktop app, the dashboard can run in a window of its own. It shows fresh data each time it opens, and its buttons do the work: open a posting and its resume to apply, mark an outcome, remove a job, export, and open the PDF. Marks and removals can be undone. Steps that need Claude, such as tailoring, still copy a command for you.

It is optional. `jobinthebag dashboard` writes the same page as a file you can open in any browser.

## Install it

1. Ask Claude to set it up (`/jobinthebag:setup` offers it), or create a private artifact from `app/dashboard-app.html` yourself and give it the `desktop` capability, and `sample` with images so its setup can ask Claude to sort your resume.
2. Open it in the Claude desktop app, click the **⋯** menu and choose **Install as app (beta)**.
3. In the app, choose **Start setup** and allow full access when asked. The app needs it to run JobInTheBag on your computer. After an update to the app Claude asks again: choose **Allow and open**. It finds Python and the plugin folder itself; if it cannot, it says what is missing, and you can enter it under **Settings** (for example `py -3`).

## Set up your profile

The first time, the app takes you through three steps. **Finish later** keeps what you have saved, and a checklist on the Jobs tab brings you back until your first jobs arrive.

1. **Your preferences:** where you will work, your lowest salary, and the titles and technologies you want. Saving creates your profile. It never replaces one you have.
2. **Your resume:** choose a PDF or Word file, or paste the text.
   - You see the text first and can correct it. Two columns, for example, can come out mixed together.
   - Claude sorts it into jobs, bullets and skills, on your own account. The app asks before the first time.
   - While Claude reads, the page shows which stage it is at and how long it has been.
   - Then you check what it found in short steps: about you, one screen for each company, skills, numbers, the rest, and length. A bar shows how far you are.
   - Your progress is kept after each step. If you choose **Finish later**, you carry on where you stopped, and Claude does not read the resume again.
   - The engine compares every bullet, name, title and date with your resume. Anything that is not there as written is marked, and is saved only after you confirm, change or remove it.
   - An empty end date means you still work there. If your resume does not say so, you are asked.
   - Tap the skills you know well. The others stay working knowledge: they go on the skills line, never in a bullet. When your resume does not say where you used a skill, one tap says you used it in every job, and only the others ask which jobs. **Not at a job** is for something you learned elsewhere: it goes on the skills line only. Under **Edit skills**, a skill marked **Not true** goes on your never-claim list, and **Remove** only leaves it out.
   - Each number is marked in its sentence, also one written as a word, such as five. Tap one you could not explain, then reword the sentence.
   - Your right to work, personal projects, education and other sections, such as certifications and languages, print on every resume. Turn off what you do not want, or add a project or section of your own. If you use your own Word file as the template, it keeps the sections already in it.
   - A scanned PDF has no text, so Claude reads pictures of its first 5 pages. Nothing can be compared then, and you confirm everything.
   - Then it recommends the most bullets for each company that keep a resume within 2 pages. Keep the numbers, change them, or choose **No limit**.
   - If the app cannot ask Claude, it gives you a command to finish this step in a Claude chat.
3. **Job sources:** job alert emails, company job boards on Greenhouse, Lever, Ashby, Workable, SmartRecruiters or Recruitee, or both. Reed can be added later, in Preferences. How alert emails are read, and reading public job pages, are still set with `/jobinthebag:setup` or in the file.

The last screen has the scout's card, so you can find your first jobs from there.

## Run the scout

The card at the top of **Jobs** starts a full run in the background: read your alerts, get the job descriptions, score them, write and check resumes, finish the report. It shows which step it is on and what it has found.

- **The first time, it asks.** The card lists what a background run may do: search and read your job alert emails, score jobs, and write resumes in your JobInTheBag folder. It never applies, sends mail or signs in anywhere. **Not now** folds the card away.
- **It needs Claude Code's command line,** installed and signed in. The card says so when it is missing, with a link to its guide. The run counts towards your Claude plan, or your API key if that is how the command line is signed in. It uses Sonnet as the main model.
- **See this run** shows what the run did: the jobs it found, scored or wrote a resume for. It picks the filter **This run** in the list below, which stays there until the next run ends. Jobs it found are marked **New**.
- **Look further back** beside **Run scout** picks an earlier day for one run: 7 days, 14 days or a date, 30 days at most. A run normally looks back to a day before the last one, 7 days at most, so after a longer break some days are never read. The card names them. Jobs that were dropped only for their age come back. A posting from over 14 days ago is scored but gets no resume by itself, because it may be closed. If the mail could not be read, the day is kept for the next run.
- **You can close the window.** The run goes on, and the card picks it up when you open the app again. Do not shut the computer down.
- **Stop** ends it at once and keeps every finished resume. A resume that was still being written or checked is done again. **Continue** goes on where it stopped, with the same limits. A run that ended by itself, because your Claude limit was reached for example, says why and has **Continue** too.
- **One run at a time.** While the app's run goes, a Claude chat or a schedule cannot join it. A run that a chat started shows here too. When it has not moved for 30 minutes you can **Take over**; close that chat first.
- **Your edits wait.** Saving in Preferences, Resume or Gaps is refused while a scoring or resume step is open, and works again when you stop the run.
- **Email** needs the Gmail connector in Claude, or the `imap` mode (see [scheduling](scheduling.md#reading-mail-without-a-model)). Without either, the run goes on with your job boards and says that your email was not read. The next run looks back over those days.
- **Job pages that Claude has to read** wait for a Claude chat, because a background run has no browser. This is off unless you turn on **Read job pages in Claude's browser** under **More** in Preferences. When jobs wait for it, **Continue in Claude** opens a chat with the command typed in. Press Enter there: it reads those pages, scores the jobs and writes resumes, and nothing else. LinkedIn sometimes answers with a sign-in page. Claude stops there, and for a week the card says so and offers **Add descriptions** instead.

The job list follows by itself when a resume is ready and when the run ends. macOS and Linux run the same code and the same automatic tests, but nobody has tried a background run there by hand yet.

## Work through your jobs

The **Jobs** tab opens with how many resumes are ready to send. Each job shows its next step as one button:

- **Open to apply** opens the posting and the resume folder. The button then turns into **Mark applied**, and stays that way if you close the app.
- **Open resume** opens the tailored resume in Word, from the moment it is tailored. Change it if you like, and save.
- **Export** makes the PDF from that Word file, with your changes. They are not checked against your facts. If you change the file after the export, **Export** comes back.
- When a job is tailored again, a Word file you had changed is kept in **Earlier versions** in the job's folder.
- With no LibreOffice, and no Word on Windows, the PDF cannot include your changes. Save it as a PDF from the program you changed it in.
- **Paste description** opens a box under a job that came without one. Open the posting in your browser, copy the description, paste it and choose **Save description**. The next scout run scores the job. Until then, **Change description** replaces the text.
- **Tailor it** and **See issues** are there when a job needs them.
- **The status label is a menu.** Use it to record a reply, an interview, an offer or a rejection.
- **...** has **Open folder** and **Remove**. Double-clicking a row opens its folder too.
- **Follow up** lists applications with no reply after 14 days. **Mark all as no reply** asks first.
- **Undo** is in the message after each change to a job, for about 12 seconds. Removed jobs also keep an Undo in their row.

A job you change stays where it is, so you can see its new status. The list is sorted and filtered again when you pick a filter, sort, search or choose Refresh.

To find jobs by outcome, such as rejected or withdrawn, type the word in the search box.

When jobs ask for skills your resume does not show, one line above the list says so. **Answer now** opens the Gaps tab, and **Later** hides the line until a new gap turns up.

## Change your preferences

The **Preferences** tab holds the search settings from `profile.toml`: locations, remote work, minimum salary, title words, blocked companies, what a run does and, under **More**, the rest. You can add to or remove from every list.

**Job sources** says where a run looks, and what the last run got from each place or why it could not be read:
- **Job alert emails:** on or off.
- **Reed:** a UK job site, searched by job title in the places you set. It needs your own free key from reed.co.uk/developers: paste it there and choose **Save key**. **Test searches** says how many jobs each search finds, before you save. A run takes at most 50 new jobs from each search.
- **Company job boards:** paste a link to any job at a company you follow. The app looks the company up and says how many jobs it has open.

The key is saved at once, on this computer only. **Undo last save** does not touch it, **Remove key** deletes it, and so does **Clear everything**, without a backup.

**Runs** shows what happens at each score on one line. Drag a handle, or use the arrow keys, to set from which score a job is shortlisted, gets a resume, and has that resume exported. The marks on the line are your last scored jobs, so you see what a change would do. Two sliders set how many job descriptions and resumes one run handles. More resumes per run means higher cost.

- **Export strong matches automatically** is off until you turn it on. It then exports new resumes that pass their review and score 75 or more. The others wait for **Export**, including one you asked for with **Tailor it** that scores lower. Resumes that were ready before stay as they are.

**Resume look** sets the colour of the headings and links, the font and the spacing of resumes in the built-in layout, with a sample that changes as you pick. It applies to new resumes and to ready ones that you have not exported or changed in Word. When tighter spacing saves a page, the resume gets it by itself. If you use a Word layout from `template import`, it is a third choice here, **My imported layout**. The latest choice counts, and choosing one does not delete the others.

**From a Word file** takes the look of any Word resume or template you like: its fonts, sizes, colours, margins and spacing, and how the name, headings, dates and bullets are set. The card lists what it found and shows a sample, and nothing changes until you save.

- **Only the look is kept.** The file is read on your computer, without Claude, and then forgotten. Its words are never used.
- **Your resumes stay in one column, in your order of sections.** Columns, tables, text boxes and pictures are left out, so that job sites can read them. The card says so when a file has them.
- **Text that is too pale or too small is made readable,** and the card says so.
- **No Word?** In Google Docs, use **File > Download > Microsoft Word**. In Pages, use **File > Export To > Word**. Any template saved as a `.docx`, `.dotx` or `.docm` will do. An old `.doc`, a PDF or a file with a password will not.
- **Fonts come from your computer.** If one is missing, the card names it, and the PDF has another font in its place.

- **Each save is checked first.** If something is wrong, nothing is written, the page says why, and what you typed stays.
- **Your comments in the file stay.** Only the values you changed are rewritten.
- **Undo last save** puts the file back as it was before the last save. It asks first, and is not offered once you have edited the file by hand since.
- **Saving waits for a scout run.** While a run is scoring or tailoring, a save is refused, because the engine rejects results when the profile changes under them.

After the first-time setup, email alerts, job boards and resume tracks are changed in the file, or with `/jobinthebag:setup`.

In Bullets, Facts and Gaps, a list of more than 10 items scrolls in its own box, so the sections below it stay in reach. The app keeps your place in each list after a save or refresh.

## See and edit your main resume

The **Resume** tab opens on **My resume**: the main resume that every tailored one starts from. Fix something here once, and every resume made after that has it. Scoring reads the same version.

- **Edit** and **Remove** appear when you point at a part, or all the time on a touch screen. One part is open at a time, and each is saved on its own.
- **What goes on as it is:** your contact details, jobs, projects, education and other sections, such as languages. **What is a starting point:** the headline, summary, skills, tech stack lines and bullets, which are picked or reworded for each job. Each open part says which it is.
- **Bullets are chosen here and written in Bullets.** **Change bullets** switches, adds, moves or takes off a bullet of that job. Taking one off leaves it in Bullets. A line that is only on the resume says **Not in your Bullets**, and **Add to Bullets** starts a new bullet from it.
- **The headline and summary are checked against your facts.** A skill you have not listed is asked about, as in Bullets, with the companies where you used it. The groups of skills take only skills that are in Facts.
- **Each job's tech stack line has its own Edit,** and a job without one has **Add a tech stack line**. A skill that Facts does not have for that company is asked about: a yes adds it to the line and to Facts, and **No, leave it out** takes it off again. A skill on your never-claim list is refused.
- **A company cannot be renamed,** because your bullets and skills go by its name. Removing a job removes its bullets from Bullets too, and says how many first. Your facts stay.
- **Arrange sections** moves the sections, and hides projects, education or any of your own sections. A hidden section stays here and is left out of new resumes.
- **Your own Word file:** it prints your contact details, jobs and education by itself. When you change one of those here, the page says that the file is behind, and new resumes use the built-in layout until you change the file in Word and import it again. Export resumes that are ready before you import: one checked with the old file has to be tailored again.
- **Resumes you have already tailored stay as they are.** Tailor a job again to use an edit in it.
- **Undo last save** says what it will undo and asks first. Saving waits for a scout run, as in Preferences.

**Start over**, at the foot of the page, clears the resume with its bullets, facts and gap answers, and opens the setup at the step that adds a resume. Your preferences, job sources, jobs and exported resumes stay. Export the resumes that are ready first: they need the old facts. The backup is under **Your data** in Preferences as **Resume only**, and goes back into the profile it came from. Start over is not offered with more than one resume track, or when the resume is outside your profile folder.

## Edit your bullets

**Bullets**, in the **Resume** tab, lists your approved bullets by role, with search. You can add, edit or delete one at a time.

- **Similar bullets are shown as one.** Several wordings of the same achievement in a role become one entry that says how many there are. **Show all** lists them, to edit or delete each. **Merge** turns them into one bullet: it starts from the fullest wording, marks what only the others say, and adds a detail with one click. Nothing is merged until you save, and you can keep the wordings apart.
- **The same checks as the gap interview.** A bullet can only name skills your facts confirm for that role, and nothing from your never-claim list. When you edit a bullet, new text is checked in full; an old problem in a part you did not change gives a warning instead.
- **A skill you have not listed is asked about.** If a bullet names one, the save stops and asks whether you used it at that company. Yes adds it to your facts as a strong skill and saves the bullet, both or neither. No takes you back to the text. It asks the same way when a skill is listed for another company only, or as working knowledge. A skill on your never-claim list is refused, not asked about.
- **Not a skill?** The check goes by how a word looks, so a place or a client's name can be asked about too. **London is not a skill** saves the bullet as you wrote it and remembers the word. Known technologies, such as Kafka, do not have that button.
- **Help me write it** turns rough notes into a bullet; see [Get help with the wording](#get-help-with-the-wording).
- **The wording you changed last is shown first** in its entry.
- **Most on a resume** sets how many bullets a company can have on one resume. It starts at **No limit**. The tailor picks the ones that suit the job best, and a new resume with too many is sent back to be redone. Only bullets count, not the tech stack line. With several resume tracks, each has its own menu.
- **Recommended numbers** keep a resume within 2 pages. When a resume could run longer, the page says so, and **Use recommended** sets them all. Newer jobs get more, and no company gets more than 8. They are an estimate based on your longest bullets and the built-in layout, so your own Word template may fit more or fewer.
- **Changes count for new resumes.** A resume that is already tailored keeps the bullets it was built from.
- **Deleting asks first.**
- **A bullet keeps its role.** To move one, add it to the other role and delete it here.
- **Undo last save** says what it will undo and asks first. If that save added a skill too, both go back, so it is not offered once your facts have changed since. It does not bring back a bullet with a skill you have since taken out of your facts. Saving waits for a scout run, as in Preferences.

### Get help with the wording

**Help me write it** is in the form for a new bullet, the form for an existing one, and a yes in Gaps.

1. Answer up to three questions in rough words: what you did, what got better, and a number you can stand by.
2. Claude compares your notes with your bullets at that company and suggests one place: a bullet you have, shown before and after with the new words marked, or a new bullet. You can choose another place, and it writes it again for that one.
3. Choose one of two drafts. It goes in the form, where you can edit it. Nothing changes until you save.

- **Only what you said.** A draft with a number or a tool that is in neither your notes nor that bullet is left out. The app cannot tell whether a draft makes your part sound bigger than it was, so read it before you choose it.
- **What Claude sees:** your notes, the skill, the company's name and your bullets at that company. It runs on your own account and counts towards your usage.
- **Without Claude** you write the bullet yourself, as before.

## Edit your facts

**Facts**, in the **Resume** tab, holds what every resume is checked against: your skills, your never-claim list and your allowed numbers. You can search all three, and change one thing at a time.

- **A skill** has how well you know it, the roles where you used it, the most years you can claim, and other names for it. A role can differ from the rest, for example strong in one job and working knowledge in another.
- **A skill that bullets use cannot be deleted.** The page names those bullets, so you can change them first. If `bullets.toml` cannot be read, no skill can be deleted until it is fixed.
- **A stricter fact is always saved.** If you lower a skill, take a role away or add to your never-claim list, and a bullet or a resume track no longer fits, the save says which. It also says when a bullet is no longer checked for a skill, because you removed the name it used.
- **A skill cannot be on your never-claim list too.** Delete it from one before you add it to the other.
- **Names are fixed.** To rename a skill, add the new one and delete the old one.
- **Deleting asks first. Undo last save** says what it will undo and asks first. It does not take away a skill that a bullet now uses; the page names the bullet. Saving waits for a scout run, as in Preferences.
- **Not skills** appears when you have marked a word as not a skill. **Remove** takes it off the list. A new bullet with it is then asked about again, unless another bullet still has it. A tailored resume cannot add these words by itself.

Banned wording, and the rule that keeps a skill to tech stack or skills lines, are still set in `facts.toml`.

## Answer your gaps

The **Gaps** tab shows how many topics wait for you: what jobs asked for and your resume did not show. You sort them first, then add details to the yeses.

1. **Answer the ones that matter most.** Topics that more than one job asked for come one at a time, with who asked. Choose **Yes**, **No** or **Later**, or press Y, N or L. **Why this came up** shows what the review said. Each answer is saved as you go, and **Back** takes the last one back.
2. **Tap what else you have used.** Topics that one job asked for are shown together. A tap is a yes, and a second tap takes it back. What you do not tap is not a no: it stays for another time.
3. **Add details to your yeses.** They are asked about one at a time. Each gets a tick when it is saved, and the next one opens.

A bar shows how far you are. A no moves it as far as a yes.

**Show all as a list** puts every topic on one page, each with **Yes**, **No** and **Later**, and **Change** to take an answer back. Use it to say no to a topic that one job asked for. **One at a time** goes back. The app keeps your choice until you close it.

A topic that your facts have already says so, so you can see whether only a bullet is missing.

- **A yes is not on your resume until it has its details.** It waits in **Your yeses**, also after you close the app.
- **The details** ask where you used it and how well, and saves it as a skill in your facts. You can put it in a bullet too: write a few notes and Claude suggests the place and the words, or choose **Write it myself** to update a bullet you have or add a new one. If you ticked more than one company, choose which one it is for. The text gets the same checks as in Bullets, with the same question about a skill you have not listed, and a new bullet joins every resume track that has that role.
- **See it in Bullets** opens the bullet your last answer changed.
- **No** is not asked again. **Later** asks once more after the others. Choose it again and the topic waits under **Put off**.
- **Nothing is tailored again by itself.** To use an answer for a job you have already tailored, run `jobinthebag tailor KEY`.
- **Undo last save** takes back your last answer, and asks first. After a yes it puts back your facts and bullets too, so it is not offered once either file has changed since. Facts and Bullets do not undo a gap answer, since that would take back only part of it.
- **Details wait for a scout run**, as in Preferences. Sorting does not touch your files, so you can do it at any time.

Gaps that have no topic yet are grouped by the gap interview in Claude. The page counts them and has a button that copies the command.

## Clear your data, and bring it back

To clear only your resume, use [Start over](#see-and-edit-your-main-resume) on My resume. **Your data**, at the end of the **Preferences** tab, has two more choices:

- **Clear my profile** takes your preferences, resume, bullets, facts and gap answers. Your jobs stay.
- **Clear everything** takes your jobs, their notes and the resumes made for them too.

Each one first lists what it will take, then asks you to type CLEAR. Nothing is deleted: the files move into a backup on this computer, and the first-time setup opens. If a file cannot be moved, because another program has it open, everything goes back and the app says so. Clearing and restoring wait for a scout run to finish.

- **To restore,** choose **Restore it** at the top of the first-time setup, or **Restore** beside a backup under **Your data**. What you have at that moment goes into a new backup first.
- **Backups stay until you delete them.** **Delete for good** cannot be undone.
- **A resume kept outside your profile folder stays where it is.** The question names it.

After you change profiles, the Jobs tab says when some open jobs were scored against another resume.

## What it can and cannot do

- **The artifact holds only the page, never your data.** The app reads your profile folder on your computer each time.
- **It runs only a fixed set of commands:** mark, open to apply, open the resume, remove, undoing those, hiding the gap line, restore, export, check, saving or undoing preferences, the main resume, bullets, facts and gap answers, clearing your data and its backups, and the first-time setup.
- **It asks Claude for two things only:** to sort your resume, during setup and when you choose **Read my resume**, and to help with a bullet when you choose **Write it for me**, **Try again** or another place for it.
- **It opens only** resumes, their folders and job postings.

The design is in [design/desktop-app.md](design/desktop-app.md).
