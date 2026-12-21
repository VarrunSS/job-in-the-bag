"""Make the images in docs/images and the plugin icon, from fictional data only.

    python tools/make_images.py

Needs Chrome, Edge or Chromium. The dashboard is the real page, filled with the made-up jobs below.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from jobinthebag import dashboard, db, outcomes  # noqa: E402
from jobinthebag.config import db_path, load_profile  # noqa: E402
from jobinthebag.resume import build  # noqa: E402
from jobinthebag.resume import render as rrender  # noqa: E402
from tests.resume_fixtures import copy_home, load_example  # noqa: E402

IMAGES = ROOT / "docs" / "images"
NOW = datetime(2026, 3, 12, 8, 30, tzinfo=UTC)
PATH = ["new", "shortlisted", "tailored"]

# company, role, location, salary, score, statuses it went through, outcome, days since applying
JOBS = [
    ("Examplecorp", "Senior .NET Engineer", "London", "£85K/yr - £95K/yr", 91, [*PATH, "ready"], "", 0),
    ("Northwind Labs", "Full Stack Engineer", "Remote, UK", "£80K/yr - £90K/yr", 86, [*PATH, "ready"], "", 0),
    ("Orbit Data", "Lead Backend Engineer", "Manchester", "£90K/yr", 83, [*PATH, "needs_review"], "", 0),
    ("Samplesoft", "Senior Backend Engineer", "London (Hybrid)", "£75K/yr - £85K/yr", None, ["new", "needs_jd"], "", 0),
    ("Harbor Fintech", "Senior Software Engineer", "London", "£95K/yr", 88, [*PATH, "exported"], "interview", 9),
    ("Testco", "Senior Full Stack Developer", "Leeds", "£78K/yr", 81, [*PATH, "exported"], "applied", 3),
    ("Bluebird Health", "Senior C# Developer", "Bristol (Hybrid)", "£76K/yr", 79, [*PATH, "exported"], "applied", 4),
    ("Copperline", "Backend Engineer", "Remote, UK", "£72K/yr", 74, [*PATH, "exported"], "rejected", 12),
    ("Paper Lantern", "Platform Engineer", "London", "£82K/yr", 64, ["new", "shortlisted"], "", 0),
]
DROPPED = 37

PAPER = "html{background:#fff}body{box-sizing:border-box;width:718px;max-width:none;margin:0;padding:48px 56px}"
SOCIAL = """<!DOCTYPE html><meta charset="utf-8"><style>
body{margin:0;width:1280px;height:640px;overflow:hidden;position:relative;color:#eceefb;
 font-family:"Segoe UI",system-ui,sans-serif;background:linear-gradient(135deg,#0e1020,#26285a)}
.text{position:absolute;left:72px;top:112px;width:520px}
svg{width:104px;height:104px}
h1{font-size:64px;margin:20px 0 12px;letter-spacing:-.02em}
p{font-size:32px;line-height:1.3;margin:0 0 20px}
p+p{font-size:22px;color:#a3a7c2}
b{color:#ff8f78}
img{position:absolute;left:640px;top:84px;width:900px;border-radius:16px;box-shadow:0 20px 60px rgba(0,0,0,.6)}
</style><div class="text">@ICON@<h1>JobInTheBag</h1><p>Wake up to a shortlist,<br><b>not an inbox.</b></p>
<p>Finds jobs, scores them against your resume and drafts honest, tailored resumes, in Claude Code.</p></div>
<img src="@SHOT@">"""


def _home(tmp: Path) -> Path:
    home = copy_home(tmp)
    conn = db.connect(db_path(home))
    for i, (company, role, location, salary, score, steps, _, days) in enumerate(JOBS, 1):
        key, found = f"mn:{i}", NOW - timedelta(days=days + 1)
        db.insert_job(conn, dict(key=key, source="manual", company=company, role=role, location=location,
                                 salary_text=salary, score=score, url=f"https://jobs.example.com/{i}"), found)
        for step in steps:
            db.set_status(conn, key, step, "", None, found)
    for i in range(DROPPED):
        key = f"mn:{100 + i}"
        db.insert_job(conn, dict(key=key, source="manual", company=f"Other {i}", role="Engineer"), NOW)
        db.set_status(conn, key, "dropped", "salary below floor", None, NOW)
    conn.commit()
    conn.close()
    for i, (*_, outcome, days) in enumerate(JOBS, 1):
        if outcome:
            applied = NOW - timedelta(days=days)
            outcomes.mark(home, f"mn:{i}", "applied", applied.date().isoformat(), now=applied)
            if outcome != "applied":
                outcomes.mark(home, f"mn:{i}", outcome, NOW.date().isoformat(), now=NOW)
    return home


def _shot(browser: str, html: str, out: Path, size: tuple[int, int], scale: float, tmp: Path) -> None:
    page = tmp / f"{out.stem}.html"
    page.write_text(html, encoding="utf-8")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                    f"--user-data-dir={tmp / 'browser'}", "--default-background-color=00000000",
                    f"--force-device-scale-factor={scale}", f"--window-size={size[0]},{size[1]}",
                    f"--screenshot={out}", page.as_uri()], check=True, capture_output=True, timeout=60)
    print(out.relative_to(ROOT).as_posix())


def main() -> int:
    browser = rrender.find_chromium()
    if not browser:
        print("Chrome, Edge or Chromium is needed", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        home = _home(tmp)
        conn = db.connect(db_path(home))
        with mock.patch.object(dashboard, "command_prefix", return_value="jobinthebag"):   # never this computer's path
            html = dashboard.render(dashboard.collect(conn, home, load_profile(home), NOW))
        conn.close()
        for theme in ("light", "dark"):
            _shot(browser, html.replace("<html", f'<html data-theme="{theme}"', 1),
                  IMAGES / f"dashboard-{theme}.png", (1180, 987), 1.5, tmp)

        track, bullets, _, plan, _ = load_example()
        resume = rrender.render_html(build.build_resume(track, plan, bullets))
        _shot(browser, resume.replace("</head>", f"<style>{PAPER}</style></head>", 1), IMAGES / "resume.png",
              (718, 1180), 1.5, tmp)

        icon = (ROOT / ".claude-plugin" / "icon.svg").read_text(encoding="utf-8")
        _shot(browser, f"<style>body{{margin:0}}svg{{display:block}}</style>{icon}",
              ROOT / ".claude-plugin" / "icon.png", (512, 512), 1, tmp)
        shot = (IMAGES / "dashboard-dark.png").as_uri()
        _shot(browser, SOCIAL.replace("@ICON@", icon).replace("@SHOT@", shot),
              IMAGES / "social-preview.png", (1280, 640), 1, tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
