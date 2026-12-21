# Sam Example

Sam Example is fictional. These files are a complete profile: use them to see what `/jobinthebag:setup` creates. Everything in them is made up (Sam Example, Examplecorp, Testco, Samplesoft, example.com).

Try it without touching your own data:

```
jobinthebag demo
```

The demo copies this folder to a temporary place and runs the whole pipeline offline. See the [README](../../README.md#quick-start).

| Path | What it is |
|---|---|
| `profile.toml` | The settings: search, thresholds, limits, sources and tracks. |
| `facts.toml` | What is true per role. The honesty check reads it. |
| `bullets.toml` | The approved bullets that tailored resumes are built from. |
| `tracks/a.json` | Sam's resume for track A, in JSON Resume format. |
| `tracks/a.docx` | The same resume as a Word file, to show how your own DOCX can be the template. Made by `tools/make_sample_docx.py`. |
| `plan.json` | An honest tailoring plan for the Examplecorp job. The demo submits it as the tailor's answer. |
| `plan-bad.json` | A tailoring plan that is wrong on purpose: it claims things Sam never confirmed. The check rejects it, and the tests use it. Do not copy it. |
| `jd/` | A fictional job description. |
| `demo/alert.eml` | A fictional job alert email. |
| `demo/board.json` | A stand-in company board, with its own job descriptions in `demo/jd/`. |
| `demo/results.json` | The answers Claude would give during the demo: judging titles, scoring, and the critic's review and recheck. |
| `demo/plan-fix.json` | The plan after the critic's one round of fixes. |
