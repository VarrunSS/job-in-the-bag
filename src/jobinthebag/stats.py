"""`jobinthebag stats`: response and interview rates of applied jobs, the pipeline funnel and
threshold suggestions. It reads the database and never changes the profile."""
from __future__ import annotations

import json
import sqlite3
from bisect import bisect_right
from datetime import date
from pathlib import Path
from typing import Any

from jobinthebag import db, triage
from jobinthebag.config import Profile, db_path, load_profile
from jobinthebag.errors import WorkflowError

RESPONSES = {"replied", "interview", "offer"}
INTERVIEWS = {"interview", "offer"}
PATHS = ("send first time", "after a fix round", "needs_review, sent anyway", "not tailored here")
SLICE = 5   # points of score a suggestion moves a threshold by, when the data allows it


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _pct(r: float | None) -> str:
    return "-" if r is None else f"{r * 100:.0f}%"


def _group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    resp = sum(1 for r in rows if r["responded"])
    intv = sum(1 for r in rows if r["interview"])
    return {"applied": n, "responded": resp, "response_rate": _rate(resp, n),
            "interviews": intv, "interview_rate": _rate(intv, n)}


def _band_edges(profile: Profile) -> list[int]:
    return sorted({profile.thresholds.shortlist, profile.thresholds.tailor, 85})


def _band_label(edges: list[int], i: int) -> str:
    if i == 0:
        return f"under {edges[0]}"
    if i == len(edges):
        return f"{edges[-1]} and up"
    return f"{edges[i - 1]} to {edges[i] - 1}"


def _applications(conn: sqlite3.Connection, since: date | None) -> list[dict[str, Any]]:
    history: dict[str, set[str]] = {}
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'outcome' ORDER BY id"):
        history.setdefault(ev["key"], set()).add(json.loads(ev["data"]).get("status", ""))
    status_seen: dict[str, set[str]] = {}
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'status' ORDER BY id"):
        status_seen.setdefault(ev["key"], set()).add(json.loads(ev["data"]).get("to", ""))
    fixed = set()
    for a in conn.execute("SELECT payload FROM actions WHERE kind = 'fix'"):
        try:
            fixed.add(json.loads(a["payload"]).get("key"))
        except ValueError:
            pass
    out = []
    rows = conn.execute("SELECT a.key, a.applied_at, a.outcome, j.score, j.track, j.source "
                        "FROM applications a JOIN jobs j ON j.key = a.key "
                        f"WHERE a.applied_at IS NOT NULL AND j.{db.NOT_REMOVED} ORDER BY a.applied_at, a.key")
    for r in rows:
        if since is not None and r["applied_at"][:10] < since.isoformat():
            continue
        seen = history.get(r["key"], set()) | {r["outcome"]}
        ever = status_seen.get(r["key"], set())
        if "needs_review" in ever:
            path = PATHS[2]
        elif r["key"] in fixed:
            path = PATHS[1]
        elif ever & {"tailored", "ready", "exported"}:
            path = PATHS[0]
        else:
            path = PATHS[3]
        out.append({"key": r["key"], "score": r["score"], "track": r["track"] or "none",
                    "source": r["source"], "path": path, "responded": bool(seen & RESPONSES),
                    "interview": bool(seen & INTERVIEWS)})
    return out


def _funnel(conn: sqlite3.Connection, since: date | None) -> dict[str, Any]:
    jobs = [r for r in conn.execute(f"SELECT * FROM jobs WHERE {db.NOT_REMOVED}")
            if since is None or r["found_at"][:10] >= since.isoformat()]
    keys = {r["key"] for r in jobs}
    ever: dict[str, set[str]] = {}
    by_judge: set[str] = set()
    for ev in conn.execute("SELECT key, data FROM events WHERE kind = 'status'"):
        if ev["key"] in keys:
            d = json.loads(ev["data"])
            ever.setdefault(d.get("to", ""), set()).add(ev["key"])
            if d.get("to") == "dropped" and d.get("from") == "judge":
                by_judge.add(ev["key"])
    dropped: dict[str, int] = {}
    for r in jobs:
        if r["status"] == "dropped":
            cat = "judge" if r["key"] in by_judge else "duplicate" if r["reason"].startswith("duplicate of") \
                else triage.reason_category(r["reason"])
            dropped[cat] = dropped.get(cat, 0) + 1
    applied = {r["key"] for r in conn.execute("SELECT key FROM applications WHERE applied_at IS NOT NULL")}
    return {"collected": len(jobs), "dropped": dict(sorted(dropped.items(), key=lambda kv: -kv[1])),
            "dropped_total": sum(dropped.values()),
            "scored": sum(1 for r in jobs if r["score"] is not None),
            "shortlisted": len(ever.get("shortlisted", set())), "tailored": len(ever.get("tailored", set())),
            "ready": len(ever.get("ready", set())), "exported": len(ever.get("exported", set())),
            "applied": len(keys & applied)}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _suggestions(profile: Profile, bands: list[dict[str, Any]], apps: list[dict[str, Any]]) -> tuple[list[str], str]:
    """(suggestion lines, a plain note about the data)."""
    need = profile.stats.min_sample
    ready = [b for b in bands if b["applied"] >= need and b["name"] != "unscored"]
    total = sum(b["applied"] for b in bands)
    if not ready:
        biggest = max((b["applied"] for b in bands), default=0)
        return [], (f"Too little data to suggest threshold changes: no score band has {need} applications "
                    f"yet (largest has {biggest}, {total} in all). Keep marking outcomes and check again.")
    if len(ready) < 2:
        return [], (f"Only one score band has {need} applications ({ready[0]['label']}), so there is "
                    f"nothing to compare it with yet.")
    best = max(b["response_rate"] or 0.0 for b in ready)
    if best <= 0:
        return [], "No band has had a reply yet, so there is nothing to compare. Check again after some replies."
    th = profile.thresholds
    out = []
    for b in ready:
        rate = b["response_rate"] or 0.0
        if b["lo"] is None or b["hi"] is None or rate >= best / 2:
            continue
        name = "tailor" if b["lo"] == th.tailor else "shortlist" if b["lo"] == th.shortlist else ""
        if not name:
            continue
        lo, hi = b["lo"], b["hi"]
        new, applied, replied = hi, b["applied"], b["responded"]
        if hi - lo > SLICE:
            part = [a for a in apps if a["score"] is not None and lo <= a["score"] < lo + SLICE]
            p_resp = sum(1 for a in part if a["responded"])
            if len(part) >= need and p_resp / len(part) < best / 2:
                new, applied, replied = lo + SLICE, len(part), p_resp
        out.append(f"Consider raising thresholds.{name} from {lo} to {new}: jobs scoring {lo} to {new - 1} "
                   f"got {_plural(replied, 'reply', 'replies')} from {_plural(applied, 'application', 'applications')}.")
    if out:
        return out, ""
    return [], (f"No threshold change suggested: no band with {need}+ applications replies at under half "
                f"the best band's rate ({_pct(best)}).")


def compute(home: Path, since: date | None = None) -> dict[str, Any]:
    profile = load_profile(home)
    conn = db.connect(db_path(Path(home)))
    try:
        return compute_from(conn, profile, since)
    finally:
        conn.close()


def compute_from(conn: sqlite3.Connection, profile: Profile, since: date | None = None) -> dict[str, Any]:
    apps = _applications(conn, since)
    funnel = _funnel(conn, since)
    edges = _band_edges(profile)
    buckets: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(edges) + 1)}
    unscored = []
    for a in apps:
        (unscored if a["score"] is None else buckets[bisect_right(edges, a["score"])]).append(a)
    bands = []
    for i, rows in buckets.items():
        bands.append({"name": _band_label(edges, i), "label": _band_label(edges, i),
                      "lo": edges[i - 1] if i > 0 else None, "hi": edges[i] if i < len(edges) else None,
                      **_group(rows)})
    if unscored:
        bands.append({"name": "unscored", "label": "unscored", "lo": None, "hi": None, **_group(unscored)})

    def by(field: str, order: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        names = sorted({a[field] for a in apps}) if order is None else [n for n in order if any(a[field] == n for a in apps)]
        return [{"name": n, **_group([a for a in apps if a[field] == n])} for n in names]

    lines, note = _suggestions(profile, bands, apps)
    return {"since": since.isoformat() if since else None, "totals": _group(apps), "by_band": bands,
            "by_track": by("track"), "by_source": by("source"), "by_path": by("path", PATHS),
            "funnel": funnel, "suggestions": lines, "suggestion_note": note,
            "min_sample": profile.stats.min_sample}


def _table(title: str, rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    width = max(len(r["name"]) for r in rows + [{"name": title}])
    out = ["", f"{title:<{width}}  applied  replied  reply rate  interviews  interview rate"]
    for r in rows:
        out.append(f"{r['name']:<{width}}  {r['applied']:>7}  {r['responded']:>7}  {_pct(r['response_rate']):>10}  "
                   f"{r['interviews']:>10}  {_pct(r['interview_rate']):>14}")
    return out


def render_text(data: dict[str, Any]) -> str:
    t, f = data["totals"], data["funnel"]
    lines = [f"JobInTheBag stats ({'applications since ' + data['since'] if data['since'] else 'all time'})",
             f"Applications: {t['applied']}, replied {t['responded']} ({_pct(t['response_rate'])}), "
             f"interviews {t['interviews']} ({_pct(t['interview_rate'])})",
             "A reply means replied, interview or offer. A rejection alone is not counted as a reply."]
    if not t["applied"]:
        lines.append("No applications are recorded yet. Use `jobinthebag mark KEY applied` after you apply.")
    else:
        lines += _table("Score band", data["by_band"]) + _table("Track", data["by_track"]) \
            + _table("Source", data["by_source"]) + _table("Verdict path", data["by_path"])
    drops = ", ".join(f"{k} {v}" for k, v in f["dropped"].items())
    lines += ["", "Funnel" + (f" (jobs found since {data['since']})" if data["since"] else ""),
              f"collected {f['collected']}, dropped {f['dropped_total']}" + (f" ({drops})" if drops else "")
              + f", scored {f['scored']}, shortlisted {f['shortlisted']}, tailored {f['tailored']}, "
              f"ready {f['ready']}, exported {f['exported']}, applied {f['applied']}", ""]
    lines.append("Suggestions")
    lines += [f"- {s}" for s in data["suggestions"]] or [f"- {data['suggestion_note']}"]
    lines.append("JobInTheBag never changes your profile; edit profile.toml yourself if you agree.")
    return "\n".join(lines)


def parse_since(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as e:
        raise WorkflowError(f"--since must be YYYY-MM-DD, got {text!r}") from e
