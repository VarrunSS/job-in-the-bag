# 0002: The JD chain

Status: accepted (2026-12-14, updated 2026-12-21). Replaces the "never scrape" consequence of 0001.

## Context
Alert emails carry no job description. Under 0001 the only automatic source of one is a company board that the user lists by hand, so most jobs from alerts wait for the user to paste a description, and cannot be scored until then. The fix has to be reliable, scale to many jobs, and stay simple and configurable.

## Decision
A job's description comes from a chain of resolvers, tried in the order of `[jd] chain` in `profile.toml`. The first one that finds it wins.
1. `boards`: finds the company's public board by name, on the job board sites that JobInTheBag knows, and takes the posting with the same title. Found boards and misses are cached, and misses are retried after 14 days. A cached board that no longer exists is looked up again.
2. `linkedin`: reads the public LinkedIn job page for jobs from LinkedIn alerts. It sends JobInTheBag's own User-Agent and spaces its requests. It stops for the run at the first block (HTTP 429, a login wall, or three empty pages in a row), and never retries, disguises itself or uses proxies.
3. `browser`: the `jobinthebag:fetch` agent reads the remaining public pages in the Claude app's built-in browser pane, which must not be signed in to LinkedIn. It reads at most `max_per_run` pages (15), `gap_seconds` apart (20), doubles the wait after an HTTP 429, and stops for the run at a sign-in wall or security check. It never clicks, types, signs in or out, or applies.
4. Paste: **Paste description** in the dashboard app, or `jobinthebag add --key KEY --jd-file FILE`, as before.

A job still waiting for a description is retried once a day until it ages out. `linkedin` and `browser` are off unless the user lists them. The default chain is `["boards"]` (see the update of 2026-12-21).

Rejected: the JobSpy library or its MCP server. It needs pandas, pydantic and curl_cffi (which impersonates a browser), it is built for search rather than one description per job id, and its LinkedIn path uses the guest address, which is blocked readily.

## Consequences
- With `browser` or `linkedin` on, most alert jobs get a description with no paste, and a block on one source hands its jobs to the next.
- LinkedIn's terms forbid automated access, including to public pages. Both steps that read them are opt-in, and the README and the example profile say so. The user carries that choice.
- LinkedIn can change its page or start walling it at any time. The resolver then stops for the run and the chain carries on, so a change costs coverage, not a failed run.
- The browser step needs the Claude app's browser pane and costs a few cents of model use per run. Without it, the step is skipped and the jobs wait.

## Update 2026-12-16: the browser step reads signed out
The first design of the browser step used the user's own Chrome. It was dropped, because a user's LinkedIn account should never be involved. Searching the web for the same job on another site was also considered, but it finds few of the jobs and almost no recruitment agency ads. The Claude app's browser pane can read most public job pages while signed out, when the pages are spaced out. So the step reads in the signed-out pane, slowly and with a cap, and the Chrome path is removed. Proxies were considered and rejected: they exist only to get around LinkedIn's limits.

## Update 2026-12-21: reading public pages is opt-in
The `browser` step used to be on by default. LinkedIn's terms forbid automated access even to public pages, so a new user should choose it, not find it already on. The default chain is now `["boards"]`, and setup asks about the browser step. The cost is that, until the user turns it on, more jobs from alert emails wait for a pasted description. A profile that already lists its own chain is not affected.
