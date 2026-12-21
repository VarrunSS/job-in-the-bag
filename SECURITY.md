# Security

## Threat model
JobInTheBag reads untrusted text: alert emails, job board postings and job descriptions. Any of it may contain prompt-injection attempts. The design limits what such text can reach.

- **No dangerous capability exists anywhere in the engine.** It never applies for a job, sends a message, submits a form or signs in to a job site. Its one login is optional: your own mailbox, read-only, in `imap` mode. It parses untrusted text with the standard library and never executes or evaluates it.
  - The PDF renderer runs a local browser headless, on a local `file://` HTML page only, with a temporary profile.
  - The rendered HTML escapes every value.
- **Email bodies never reach the main session.**
  - In `imap` mode the engine reads alert emails itself: read-only, nothing marked as read, and no model involved.
  - In `agent` mode a separate `mail` agent saves them to files. Its instructions allow only search and read tools, and it replies with a count.
- **The judgment agents (`score`, `tailor`, `critique`) have only Read and Write.**
  - The engine hashes `facts.toml`, `bullets.toml`, the track files and `profile.toml` when it hands out an action, and rejects the result if any of them changed while the action was open. A job description that talks an agent into rewriting your facts therefore cannot get a claim past the honesty tracer.
  - Accepting such a change needs `--accept-data-change`, which only you should pass.
- **The `fetch` agent can open web pages, and nothing else of yours.** It reads public job pages in the Claude app's browser pane, which must be signed out of LinkedIn, and can only write files. It is told never to click, type, sign in or apply. It is off by default: it runs only if you add `browser` to `[jd] chain`.
- **The honesty tracer is code, not a prompt.**
  - It checks every tailored resume against your facts ledger and bullet bank. It normalizes Unicode and rejects hidden characters, mixed scripts and number words that are not in your sources.
  - A separate critic also sees each reworded bullet next to its source.
- **Text from outside sources is truncated.** Job titles and company names handed to Claude for judging are limited to 150 characters, with control characters stripped.
- **Personal data stays in your profile folder.** It is never in the repository. CI runs a personal-data scan.

## Known limits
- In `agent` mode the mail agent inherits your mail tools, because their names differ between accounts. Its instructions restrict it to search and read. Use `imap` mode if you want no model near your mailbox at all.
- The tracer is conservative and deterministic. It cannot judge whether a fact in your own `facts.toml` is true: that ledger is your word.

## Supported versions
Only the latest release gets fixes while the project is in alpha.

## Reporting a vulnerability
Please report privately through GitHub's "Report a vulnerability" (Security Advisories) on this repository. Do not open a public issue. We aim to reply within 7 days.
