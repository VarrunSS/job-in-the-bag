# Roadmap

JobInTheBag is in alpha. The whole pipeline works end to end: collecting, filtering, scoring, tailoring, review, export, the dashboard, outcome tracking and the gap interview.

## Next (0.1.0)
- More than one resume track in the dashboard app: setup makes one for now. `profile.toml` already takes several.
- With more tracks: a setting on each project, **Every resume** or **Only when it suits the job**. Today every project goes on every resume.
- Start the scout from the dashboard app: **Run scout** starts it and shows how far it has got, both after setup and on the Jobs tab. Today the button only copies the command, to paste in a Claude chat. To settle first: how the app starts a run that can also use the user's email and browser, and how the user sees and stops one.
- Wider testing, then the first tagged release.

## Later
- An Indeed alert-email parser.
- More company job boards: Workable and SmartRecruiters.

## Ideas
- Preferred companies: list the companies you would most like to work for, and rank their jobs higher in the shortlist.
- Visa sponsorship: an option in Preferences for people who need it. Each job shows whether its description offers sponsorship, rules it out or does not say. Jobs that rule it out can be dropped, and those that offer it can rank higher. To settle first: what to do with the many that do not say, and whether to check the employer against a public list, such as the UK register of licensed sponsors.
- Interview prep: for a job you applied to, likely questions, your matching stories from your facts, and the gaps to get ready for, from the job description kept in its folder and the resume you sent.
- Evals for score calibration, tailoring honesty and prompt-injection resistance.
- A Google Docs export backend: copy a template Doc and write the tailored text into it. It would need your own Google OAuth client, so it would not be on by default.

Ideas and requests are welcome as GitHub issues.
