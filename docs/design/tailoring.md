# Design: honest tailoring, critique and export

## Aim
For each strong job, produce a tailored resume that:
- carries the job's language;
- claims nothing the user has not confirmed;
- has been checked by an independent critic;
- is rendered to PDF locally, with no Google account and no model involved in rendering.

## User data (profile folder)
| File | Format | Holds |
|---|---|---|
| `tracks/<name>.json` | [JSON Resume](https://jsonresume.org/schema) | One base resume per track: `basics` (name, label = headline, summary, contact, `rightToWork`), `work[]` (name, position, startDate, endDate, `summary`, highlights[], `techStack[]`), `skills[]` (name = category, keywords[]), `projects[]`, `education[]`, `sections[]` (a JobInTheBag extension: name, lines[]), `meta.labels`. The dashboard app adds `work[].bullets[]`, `meta.order`, `meta.hidden` and `meta.word` (see below) |
| `bullets.toml` | TOML | The approved bullet bank: `[[bullet]]` with `id`, `role` (company name as in `work[].name`), `text`, optional `tags`, `skills`, `tracks`. An optional `[most.<track>]` table gives the most bullets of each company on one resume, such as `Examplecorp = 6`; a new plan over it fails the check `bullet-limit` |
| `facts.toml` | TOML | What is true: `[skills.<name>]` with `depth = "strong" or "working"`, `roles = [...]`, optional `aliases`, `placement`, `depth_by_role` and `years`; `[numbers]` with `allowed = ["40%", "12s to 4s", ...]`; `[wording]` with `banned = [...]`; `[never_claim]` with `items = [...]`; `[not_skills]` with `items = [...]`, words such as a place name that the user's own bullets may use though they look like skills |

Two facts forms are richer, and the plain forms keep working:
- `numbers.allowed` is a list (global), or a table keyed by role name for per-role scope, where `"*"` is the global list:
  ```toml
  [numbers.allowed]
  "*" = ["9 years"]
  Examplecorp = ["40%", "12s to 4s"]
  ```
  A role's numbers reach only the bullets of that role, never the headline or summary.
- A `never_claim` item is text, or `{ name = "Kubernetes", aliases = ["K8s"] }`. Matching ignores case, dots, hyphens and spaces ("Ph.D." is "PhD") and accepts inflections, but a short form such as "K8s" counts only when it is listed as an alias.

The app's fields in a track (`resume/base.py` reads them; the design is in [my-resume.md](my-resume.md)):
- `work[].bullets[]` lists the bullets the main resume shows: an id from `bullets.toml`, or `{"text": ...}` for a line that is not in the bank. The words come from the bank, so an edited bullet is current here too. Without this field, `highlights` is used as it is. A merge of wordings keeps the merged bullet's place.
- `meta.order` and `meta.hidden` name sections: `summary`, `skills`, `experience`, `projects`, `education`, or `section:<name>`. Summary, skills and experience cannot be hidden.
- `meta.word` is `{"import", "parts"}`: what was changed in the app since that import of the DOCX (its hash and the `imported` value of its map, which is new for each import). While it matches the present one, resumes use the built-in layout.

Fixed context lines, all copied from the track and never changed by a plan (`fixed-fields` fails any difference):
- `basics.rightToWork` (a jsonresume extension, text) is rendered as its own line under the contact line.
- `work[].summary` (standard JSON Resume) is one string, or a list of strings for several lines. It is rendered under the role heading and dates, before the bullets: client, team or context.
- `sections[]` holds anything else, such as certifications and languages. The built-in templates print each one after education, a heading with its lines. In a DOCX template these stay as the file has them.
- `meta.labels` renames section headings. Keys: `summary`, `skills`, `experience`, `projects`, `education`. A missing key keeps the default (`Summary`, `Skills`, `Experience`, `Projects`, `Education`). Both templates use it.

`work[].techStack` (a JobInTheBag extension) is a list of strings, rendered as `Tech stack: a, b, c` after the role's bullets. It is a generated part: a plan may replace it, and the tracer checks it (below).

Three optional facts keys on a skill:
- `years = 9` is the most years the user can claim for it. A count such as "9 years" in the headline, summary or a skills line fails when any skill it covers has fewer, or none stated.
- `placement = ["tech_stack", "skills"]` limits where the skill may appear. `"tech_stack"` is a tech stack line and `"skills"` is a skills line. Any other place (headline, summary, bullet) fails, as does a listed place left out. With no `placement`, the skill follows the other rules everywhere.
- `depth_by_role = { Examplecorp = "strong", Testco = "working" }` overrides `depth` for those roles. Every role named must be in `roles`.

Plain text tracks (`tracks/<name>.txt`) work for scoring only. Tailoring needs the JSON form; `/jobinthebag:setup` creates it.

## The plan (the only thing a model writes)
The tailor agent writes `plan.json`; the engine does everything else.

```json
{
  "track": "A",
  "top": [{"need": "Event-driven services", "bullet": "ex-3", "shown": "event-driven order processing"}, {"need": "Kafka", "gap": true}],
  "headline": "Senior Software Engineer | .NET | Azure | Angular",
  "summary": "...",
  "skills": {"Backend": ["C#", ".NET 8", "ASP.NET Core"], "Frontend": ["Angular", "TypeScript"]},
  "roles": {"Examplecorp": [{"id": "ex-3"}, {"id": "ex-1", "text": "reworded bullet carrying the JD's terms"}]},
  "tech_stack": {"Examplecorp": ["C#", ".NET 8", "ASP.NET Core", "Azure Functions"]},
  "keywords": [{"phrase": "Azure Functions", "home": "bullet"}, {"phrase": "Kafka", "home": "gap"}]
}
```

- A bullet is always an `id` from the bank. Rewording is allowed. The tracer judges the facts, not the words.
- `tech_stack` is optional. A role named in it gets that line in place of the track's; a role left out keeps its base line.
- The role order and the fixed fields (name, contact, right to work, dates, positions, role summaries, section labels, education, projects) come from the track and cannot be changed by a plan.

## Engine steps (deterministic)
1. **`build`**: track + plan gives `work/<key>/resume.json`. An unknown bullet id or role fails the build with a clear message.
2. **`check`**: writes `check.json` and prints `PASS`, `WARN` and `FAIL` lines plus a `RESULT` line.
   - **Honesty tracer:**
     - every bullet id exists, and its role matches;
     - `characters`: no invisible format character (zero-width space, soft hyphen, bidi marks) and no word that mixes scripts (Latin with Cyrillic or Greek). All text is NFKC-normalized before every check, and look-alike letters are folded to Latin so the other checks still see the word;
     - every skill named anywhere (found through `facts.toml` names, aliases and close variants such as `AngularJS` or `Dockerized`) is allowed for that role. A name of 3 characters or fewer needs an exact token, so `Go` never matches `good`;
     - a `working` skill appears only in a skills line or a tech stack line, never in the headline, summary or bullets. With `depth_by_role` the rule is per role: a skill that is only working-level in a role may not appear in that role's bullets, and in the headline and summary a skill needs `strong` in at least one role (or a global `depth = "strong"`);
     - `placement`: a skill with a `placement` list appears only in the places it names;
     - tech stack lines: each item is read like a skills-line item (below), and every skill it names must be allowed for that role in `roles`. The base line in the track is checked too. Items also go through the number, wording, never-claim, character and dash checks;
     - **grouped items** (skills lines, tech stack lines, and `validate-profile-data` use one resolver, `tracer.resolve_item`). Resumes often write `Azure (Functions, Storage, Key Vault)`, `concurrency (threads, async/await)` or `.NET 8 / .NET Core`, and the DOCX template must print that as written. An item resolves in this order:
       1. the whole string is a facts name or alias (optionally followed by a version): one term. So an alias that contains brackets, like `C# and .NET (8+ years)`, still works and wins over group parsing;
       2. alternatives `a / b`, split on a slash with a space on both sides (`async/await` is one item). Each side resolves on its own, as a term or as a group;
       3. a group `Parent (a, b, c)`, one level. The parent must resolve to a term. Each child, split on commas inside the bracket, resolves as written or as `Parent child` (`Functions` is `Azure Functions`, `SQL` is `Azure SQL`). A child may be `x / y`. When both readings are facts skills, both are checked;
       4. anything else fails and names the item and the group: an unknown child or parent, nested brackets, unbalanced brackets, text after the closing bracket, an empty child or an empty alternative.
       Every resolved term, the parent included, then gets the checks of a flat item: role (tech stack lines), `placement`, working depth, number, banned wording, never-claim, character and dash checks. Keyword coverage counts the resolved terms as well as the printed text (`Azure (Functions)` covers `Azure Functions`). Rendering (HTML, Typst, text and the DOCX fill) prints the item string verbatim, so `docx-text` is unchanged. The DOCX import compares a template line with the track's base line as text, so a track that uses the same grouping as the DOCX gives no "template shows ... track's base is ..." note;
     - `skills-known`:
       - a skills-line keyword must be a facts name or alias, optionally followed by a version (`.NET 8`, `Angular 17`), or a group or alternatives of them (above); containing one is not enough (`Azure / AWS / GCP` fails unless every side is a facts skill);
       - a category name must equal a category of the track's `skills[].name`, or be a neutral label (Backend, Frontend, Cloud, Data, Tools, Testing, Languages, Frameworks, Working knowledge, and similar). Category names also go through the number, wording and never-claim checks;
       - a technology-like word in the headline, summary or a bullet must be in facts.toml or in the source text (the source bullet for a bullet; the track, the chosen bullets and facts for the headline and summary). The detector is deterministic: a word counts as technology-like if it has a digit, `#`, `+` or an inner dot, is camelCase or an acronym, is capitalised beyond a sentence start (outside a small list of ordinary title words), or is in a built-in list of common technology words. To use a new technology, add it to facts.toml, and only if it is true. `[not_skills]` counts when the user saves a bullet, not here;
     - every number in the resume is in the source bullet or in `[numbers].allowed`, in digit or word form (`fifteen` is `15`; `twice` is `2x`; `dozen`, `hundred`, `thousand`, `million` count). A skill version is not a number only when the digits directly follow a known skill and are not a count or a unit: `.NET 8` is a version, while `C# 15 years`, `Docker 300 containers` and `Redis 40%` are numbers;
     - `years`: a year count covers the skills after it, up to the next count or a phrase such as "most recently" (in brackets, the skills before it). Each needs `years` in facts.toml at least that high. With no `years` in facts.toml at all it is a WARN;
     - `top` (required in a new tailor or fix result; a plan made before it existed skips this and the next check): 2 to 4 of the job's needs, each answered by a picked bullet and by exact words of the headline or summary, or marked as a gap. Words that share nothing with the bullet are a WARN, and the critic judges them. The first answer is in the headline or the first two sentences, and the summary has at most 3 sentences;
     - `headline-tags`: at most 3 tags after the title, and every skill in a tag is in a role's bullet or tech stack line;
     - no `never_claim` item and no banned wording appears. Both match inflections (`leverage` matches `leveraged`) and spelling variants;
     - `rewording`: a reworded bullet shares at least 0.35 of its content words (Jaccard, stopwords removed) with its source bullet, or is a shortened form of it (at least 3 shared words, and 80% of its own content words come from the source). The overlap is in the report;
     - the fixed fields are unchanged from the track (this includes `rightToWork`, `work[].summary` and `meta.labels`).
   - **Keywords:** coverage of the plan's keywords, exact and normalized, reported as `exact n/total`. Any `home: "bullet"` keyword missing from the bullets fails the check.
   - **Length:** an estimated page count from the rendered HTML. It warns over 2 pages. The estimate was calibrated against Chrome's output: the browser moves from N to N+1 pages at an estimate within 0.1 of N, and the real count replaces the estimate once a PDF exists.
3. **`render`**: `resume.json` goes through an HTML template (`templates/resume.html`, stdlib `string.Template`, ATS-friendly single column, real text, no tables for layout) to `resume.html`, then to `<Name>_Resume.pdf` (or `[export] file_name`; never the company or role) with the first renderer found:
   1. a local Chromium-based browser in headless mode (`--headless --print-to-pdf`: Chrome, Edge or Chromium, found on most machines);
   2. `typst`, if installed (with `templates/resume.typ`);
   3. otherwise the HTML file is kept and the report says how to print it to PDF.
   The renderer is also used to count pages for the length check.
   The template keeps a page break from stranding a heading: headings, role dates, role summary lines and project descriptions never end a page, each bullet stays whole, and the tech stack line stays with the last bullet.

### Your own resume as the template (DOCX)
`jobinthebag template import FILE.docx --track NAME` makes the user's own DOCX the look of a track. The engine copies it to `tracks/<name>.docx`, classifies every paragraph against the track JSON and `bullets.toml` (headline, summary, skills lines, role headings, dates, bullets, tech stack lines, projects, education, everything else fixed), and writes `tracks/<name>.docx.map.json` with the file's SHA-256. The report lists each paragraph's class, all fixed lines, warnings (fixed text that differs from the track, bullets not in the bank, shown next to the closest bank bullet) and errors (a DOCX role the track lacks, a missing role, roles in another order). An error writes no map. The user's original file is only read. The map holds structure and offsets, never resume text.

At render time the engine fills a copy of the template: it clones the prototype paragraphs (so `pPr`, `numPr` and `rPr` keep every style), writes plain lines as one run and labelled lines (skills, projects) as a bold label run plus a body run, escapes XML, keeps role order, and follows the template's tech stack prefix and trailing period. A Word or LibreOffice conversion makes the PDF. `[render] docx_converter` is `auto` (LibreOffice, then Word on Windows), `libreoffice`, `word` or `none`; `[render] template = "builtin"` ignores templates. With no working converter the DOCX is kept and the built-in HTML and PDF are made too, and the message says so. The page count is read from the PDF's page tree with the standard library; if it cannot be read, the estimate stays and is marked estimated.

Honesty checks for a templated render:
- `template-text`: the template's fixed text (everything outside the tailored regions, plus header and footer text) goes through the numbers, banned wording, never-claim, characters and dashes checks and a placeholder scan on every render. A fixed line the plan never wrote is still the user's claim to the reader.
- `docx-text`: the filled DOCX is read back, and every paragraph (body, headers, footers), hyperlink text and target, and every other package part must equal the template's fixed text plus the built resume's tailored text. A mismatch blocks the export.
- The `ready` approval hash includes the template file's SHA-256. If the template changes, `export` refuses (even with `--force`) until the job is tailored and reviewed again.

Word safety (Windows): the converter checks which WINWORD processes exist before it starts, opens the file read-only without a recent-files entry, calls `ExportAsFixedFormat`, closes only its own document, and quits Word only when this run started it and no documents are open. Paths are passed as arguments, never put into script text. On a timeout it ends only a Word process it started, by process id, never by name. Mac Word is not driven; use LibreOffice there.

## Workflow actions
The main fields of each action. The full payloads are in [architecture.md](../architecture.md#actions).

| action | When | Payload | Claude does | Result |
|---|---|---|---|---|
| `tailor` | A job is `shortlisted` with a score at or above `thresholds.tailor`, within `limits.tailor_per_run`; or the user ran `jobinthebag tailor <key>` | `key`, `jd_path`, `track_path`, `bullets_path`, `facts_path`, `plan_out` | A `jobinthebag:tailor` agent writes `plan_out`. The engine then runs build and check, and returns check FAILs to the same action until they are fixed (at most 3 tries, then `needs_review`) | `{"plan": "<path>"}` |
| `critique` | After a passing check | `key`, `jd_path`, `resume_path` (rendered text), `facts_path`, `critique_out`, `reworded` (`[{id, role, source, text}]` for every bullet whose text differs from its bank source, so the critic can judge drift in meaning) | A fresh `jobinthebag:critique` agent (never the tailor) writes `critique_out` | `{"score", "verdict": "send" or "fix", "fixes": [...], "gaps": [...]}` |
| `fix` | Verdict `fix`, or `send` with fixes listed | `key`, `plan_path`, `critique_path`, `plan_out`, `pages` (so a cut that only saves space is skipped when the resume already fits) | A tailor agent applies the fixes to the plan | `{"plan": "<path>"}` |
| `recheck` | After a fix round, unless `[review] recheck` skips it (see below) | as `critique` (including `reworded`), plus the previous critique | A fresh critique agent | as `critique` |

There is one fix round. Whether a recheck follows is the profile setting `[review] recheck`:
- `always`: every fix round is rechecked.
- `low_score` (the default): the recheck runs only when the first critique scored below `thresholds.tailor`. A fix after a higher first score, once it passes the check, goes straight to `ready`.
- `never`: a fix that passes the check goes straight to `ready`.

The recheck is a quality re-score, not a safety net: every fixed plan goes through the full honesty check (build, check and the final tracer in `_make_ready`) whatever the setting, and that costs no tokens. When the recheck is skipped, the job's status reason and a `note:` line in the report say `recheck skipped: first critique score N ...`, and the run report counts `recheck skipped`.

After that the engine decides alone:
- **`ready`:** the recheck says `send` (or it was skipped by `[review] recheck`) and the check passes (fixes it still lists are kept as notes in the report). The engine records hashes of the plan and the data; `export` refuses a changed plan and warns about changed data. Then:
  - with `auto_export = true` and a score of `export.auto_score` or more (never below `thresholds.tailor`), it renders the PDF and sets `exported`;
  - otherwise the job stays `ready`, and `jobinthebag export <key>` renders it.
- **`needs_review`:** anything else, with the open issues in the report.

Statuses used: `tailoring`, `tailored`, `ready`, `needs_review`, `exported`.

## What this design gives
- **Local, repeatable rendering.** It is deterministic and costs no model use.
- **The critic never shares a context with the tailor, and every fix passes the honesty check.** A PDF reaches `ready` only through a passing tracer, and through a passing recheck unless `[review] recheck` skips it.
- **The rules are executable.** The honesty rules are code with tests, not a prompt.
