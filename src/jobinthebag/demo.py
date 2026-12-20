"""`jobinthebag demo`: a full offline run in a temporary profile folder.

Alert emails go into the inbox, a stand-in job board supplies the job descriptions, and the
answers that Claude would give (judge, score, tailor, critique, fix, recheck) are recorded files in
`examples/sam-example/demo/`. Nothing is sent, nothing needs the network and nothing costs money.
It needs a source checkout of the repository, because the example profile is not part of the package.
"""
from __future__ import annotations

import email.utils
import json
import shutil
import tempfile
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from jobinthebag import db, workflow
from jobinthebag.config import db_path
from jobinthebag.errors import JobInTheBagError
from jobinthebag.models import READY, JDResult, RawJob
from jobinthebag.sources.email_alerts import EmailAlertsSource

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "sam-example"
MAX_STEPS = 60
SENDERS = ["jobalerts-noreply@linkedin.com"]


class DemoBoard:
    """Stands in for a watched job board: returns fixture postings with their descriptions."""

    name = "demo_board"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def collect(self, since: Any) -> list[RawJob]:
        jobs = []
        for e in json.loads((self.folder / "board.json").read_text(encoding="utf-8")):
            text = (self.folder / e["jd_file"]).resolve().read_text(encoding="utf-8")
            if text.startswith("Key:"):          # drop the header the example JD files carry
                text = text.split("\n\n", 1)[-1]
            jobs.append(RawJob(key=e["key"], source=self.name, company=e["company"], role=e["role"],
                               location=e["location"], url=e["url"], jd_text=text))
        return jobs

    def fetch_jd(self, job: RawJob) -> JDResult | None:
        return None


def _recorded(table: Any, key: str, what: str) -> Any:
    if key not in table:
        raise JobInTheBagError(f"demo has no recorded {what} for {key}")
    return table[key]


def _answer(action: dict[str, Any], rec: dict[str, Any], demo: Path) -> Any:
    """The recorded result for one action."""
    kind = action["action"]
    if kind == "judge_titles":
        keys = {j["key"] for j in action["jobs"]}
        return {"decisions": [d for d in rec["judge"]["decisions"] if d["key"] in keys]}
    if kind == "score":
        keys = {j["key"] for j in action["jobs"]}
        return [s for s in rec["score"] if s["key"] in keys]
    if kind in ("tailor", "fix"):
        src = EXAMPLE / "plan.json" if kind == "tailor" else demo / "plan-fix.json"
        out = Path(action["plan_out"])
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        return {"plan": str(out)}
    if kind in ("critique", "recheck"):
        return _recorded(rec[kind], action["key"], kind)
    if kind == "report":
        return {}
    raise JobInTheBagError(f"demo cannot answer an action of kind {kind}")


def _describe(action: dict[str, Any]) -> str:
    kind = action["action"]
    if kind in ("judge_titles", "score"):
        return f"{len(action['jobs'])} job(s)"
    if "key" in action:
        return f"{action.get('company', '')} | {action.get('role', '')} ({action['key']})"
    return ""


def run(keep: bool = False, out: Callable[[str], None] = print,
        render_kw: dict[str, Any] | None = None) -> Path | None:
    """Run the demo. Returns the temporary folder when `keep` is true, else None."""
    demo = EXAMPLE / "demo"
    if not demo.is_dir():
        raise JobInTheBagError(f"demo files not found at {demo}; run the demo from a source checkout")
    tmp = Path(tempfile.mkdtemp(prefix="jobinthebag-demo-"))
    home = tmp / "home"
    try:
        shutil.copytree(EXAMPLE, home, ignore=shutil.ignore_patterns("demo", "__pycache__"))
        profile = (home / "profile.toml").read_text(encoding="utf-8")
        profile = profile.replace("[sources.email_alerts]\nenabled = false",
                                  '[sources.email_alerts]\nenabled = true\nmode = "dir"\n'
                                  f"senders = {json.dumps(SENDERS)}")
        (home / "profile.toml").write_text(profile, encoding="utf-8")
        (home / "inbox").mkdir(exist_ok=True)
        stamp = email.utils.format_datetime(db.utcnow() - timedelta(hours=2))
        eml = (demo / "alert.eml").read_text(encoding="utf-8").replace("{{DATE}}", stamp)
        (home / "inbox" / "demo-alert.eml").write_text(eml, encoding="utf-8")
        rec = json.loads((demo / "results.json").read_text(encoding="utf-8"))
        sources = [EmailAlertsSource(home, SENDERS, "dir"), DemoBoard(demo)]

        out("JobInTheBag demo: offline, recorded answers, nothing is sent or applied.")
        out(f"Temporary profile folder: {home}")
        for step in range(1, MAX_STEPS + 1):
            action = workflow.next_action(home, sources=sources)
            if action["action"] == "done":
                break
            detail = _describe(action)
            out("")
            out(f"[{step}] action {action['action']}" + (f": {detail}" if detail else ""))
            if action["action"] == "report":
                out("")
                out(action["text"])
                out("")
            result = _answer(action, rec, demo)
            out("    -> " + workflow.submit(home, action["id"], result, render_kw=render_kw))
        else:
            raise JobInTheBagError("demo did not finish within the step limit")

        conn = db.connect(db_path(home))
        try:
            ready = [r["key"] for r in db.jobs_by_status(conn, READY)]
        finally:
            conn.close()
        out("Rendering the ready resume (needs Chrome, Edge, Chromium or typst; otherwise HTML only):")
        for key in ready:
            out("    " + workflow.export_job(home, key, render_kw=render_kw))
        if not ready:
            out("    no job reached ready")
        if keep:
            out(f"Kept {home}. Try it: JOBINTHEBAG_HOME={home} jobinthebag status")
            return home
        out("The temporary folder is deleted now (run `jobinthebag demo --keep` to keep it and the PDF).")
        return None
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)
