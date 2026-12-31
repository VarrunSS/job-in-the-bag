# More places for jobs to come from

**Why:** jobs came only from alert emails and three kinds of company board, and the choices could be changed only during setup or by editing the file.

## What there is
- **Reed**, a UK job site: searches by title, with your own free key.
- **Workable, SmartRecruiters and Recruitee**, next to Greenhouse, Lever and Ashby. No key.
- A **Job sources** card in Preferences: alert emails, Reed and company boards, each with what the last run found or why it could not be read.

Not built: Adzuna (only the start of each description, and rules on showing its name) and Indeed (no sample of its alert emails yet).

## Rules
- **Key:** kept in `reed.key` in the profile folder, sent only to Reed, over https, and never on to another address. It is not in `profile.toml`, a backup, an error or a page. A background run may not read the file. **Clear everything** deletes it.
- **Reed searches:** each title in each place you set. Places such as "Remote" are not sent. With remote allowed, one more search per title looks across the UK and keeps the jobs whose text says remote.
- **Salary is not sent to Reed**, because that could hide day rates and jobs that state no pay. Your own rules check pay afterwards.
- **Nearby towns:** a job that Reed finds near your place counts as being there.
- **Limits:** 50 new jobs per search, 60 requests per run, one a second. Too many requests or a refused key stops Reed for that run.
- **Descriptions** are fetched only for jobs that pass the filters. A search's snippet is never scored.
- **Failures stay apart:** a board or Reed that fails does not make the next run read your mail again. Boards and Reed always look back as far as **Oldest job**, and known jobs are skipped, so nothing is missed.
- **The same job twice:** company, title and place must agree. A LinkedIn job that waits for its description takes it from its double.
- **Boards found by name:** on the three new kinds the board must also have the company's name. Companies with no board found before are looked up again.
