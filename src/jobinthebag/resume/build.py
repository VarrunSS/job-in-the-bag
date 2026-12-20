"""Plan + track gives a tailored resume.json. The fixed fields always come from the track."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from jobinthebag.errors import ResumeError
from jobinthebag.resume.model import Bullet, read_json

HOMES = ("bullet", "skills", "gap")
TOP_SIZE = (2, 4)      # how many of the job's needs the top of the resume plans for


def _list_of_text(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def _has_text(entry: dict[str, Any], key: str) -> bool:
    return isinstance(entry.get(key), str) and bool(entry[key].strip())


def _top_problems(top: Any) -> list[str]:
    if not isinstance(top, list):
        return ["top must be a list of the job's biggest needs"]
    out = []
    lo, hi = TOP_SIZE
    if not lo <= len(top) <= hi:
        out.append(f"top must have {lo} to {hi} entries, it has {len(top)}")
    for i, e in enumerate(top):
        if not isinstance(e, dict) or not _has_text(e, "need"):
            out.append(f'top[{i}] must be an object with a "need"')
        elif not (e.get("gap") is True or (_has_text(e, "bullet") and _has_text(e, "shown"))):
            out.append(f'top[{i}] needs "bullet" and "shown", or "gap": true')
    return out


def plan_problems(plan: Any) -> list[str]:
    """Shape problems in a plan, as short messages. An empty list means the plan can be built."""
    if not isinstance(plan, dict):
        return ["the plan must be a JSON object"]
    out: list[str] = []
    for k in ("track", "headline", "summary"):
        if not (isinstance(plan.get(k), str) and plan[k].strip()):
            out.append(f"{k} is required text")
    skills = plan.get("skills")
    if not isinstance(skills, dict) or not skills:
        out.append('skills must be an object like {"Backend": ["C#", ".NET 8"]}')
    else:
        for cat, kws in skills.items():
            if not _list_of_text(kws) or not kws:
                out.append(f"skills.{cat} must be a non-empty list of text values")
    roles = plan.get("roles")
    if not isinstance(roles, dict):
        out.append('roles must be an object like {"Examplecorp": [{"id": "ex-1"}]}')
    else:
        seen: set[str] = set()
        for role, entries in roles.items():
            if not isinstance(entries, list) or not entries:
                out.append(f"roles.{role} must be a non-empty list of bullets")
                continue
            for i, e in enumerate(entries):
                where = f"roles.{role}[{i}]"
                if not isinstance(e, dict) or not (isinstance(e.get("id"), str) and e["id"].strip()):
                    out.append(f'{where} must be an object with an "id"')
                    continue
                extra = sorted(set(e) - {"id", "text"})
                if extra:
                    out.append(f"{where} has unknown keys {extra}")
                if "text" in e and not (isinstance(e["text"], str) and e["text"].strip()):
                    out.append(f"{where}.text must be non-empty text when given")
                if e["id"] in seen:
                    out.append(f"bullet id {e['id']} is used twice")
                seen.add(e["id"])
    stacks = plan.get("tech_stack", {})
    if not isinstance(stacks, dict):
        out.append('tech_stack must be an object like {"Examplecorp": ["C#", ".NET 8"]}')
    else:
        for role, items in stacks.items():
            if not _list_of_text(items) or not items:
                out.append(f"tech_stack.{role} must be a non-empty list of text values")
    if "top" in plan:
        out += _top_problems(plan["top"])
    kws = plan.get("keywords", [])
    if not isinstance(kws, list):
        out.append("keywords must be a list")
    else:
        for i, k in enumerate(kws):
            if not (isinstance(k, dict) and isinstance(k.get("phrase"), str) and k["phrase"].strip()):
                out.append(f'keywords[{i}] needs a "phrase"')
            elif k.get("home", "skills") not in HOMES:
                out.append(f'keywords[{i}].home must be one of {list(HOMES)}')
    return out


def load_plan(path: Path) -> dict[str, Any]:
    plan = read_json(Path(path))
    problems = plan_problems(plan)
    if problems:
        raise ResumeError("plan is invalid: " + "; ".join(problems[:8]))
    return plan


def bullet_index(bullets: list[Bullet]) -> dict[str, Bullet]:
    return {b.id: b for b in bullets}


def build_resume(track: dict[str, Any], plan: dict[str, Any], bullets: list[Bullet],
                 track_name: str | None = None) -> dict[str, Any]:
    """The tailored resume. Only headline, summary, skills, and the highlights and tech stack of planned roles change."""
    problems = plan_problems(plan)
    if problems:
        raise ResumeError("plan is invalid: " + "; ".join(problems[:8]))
    if track_name and plan["track"].strip().lower() != track_name.strip().lower():
        raise ResumeError(f"the plan is for track {plan['track']!r} but this job uses track {track_name!r}")
    index = bullet_index(bullets)
    work_names = [w["name"] for w in track["work"]]
    problems = []
    for role, entries in plan["roles"].items():
        if role not in work_names:
            problems.append(f"role {role!r} is not in the track (roles: {work_names})")
        for e in entries:
            if e["id"] not in index:
                problems.append(f"bullet id {e['id']!r} is not in bullets.toml")
    for role in plan.get("tech_stack", {}):
        if role not in work_names:
            problems.append(f"tech_stack role {role!r} is not in the track (roles: {work_names})")
    if problems:
        raise ResumeError("build failed: " + "; ".join(problems))

    resume = copy.deepcopy(track)
    resume["basics"]["label"] = plan["headline"].strip()
    resume["basics"]["summary"] = plan["summary"].strip()
    resume["skills"] = [{"name": cat, "keywords": [k.strip() for k in kws]}
                        for cat, kws in plan["skills"].items()]
    for w in resume["work"]:
        entries = plan["roles"].get(w["name"])
        if entries:
            w["highlights"] = [(e.get("text") or index[e["id"]].text).strip() for e in entries]
        stack = plan.get("tech_stack", {}).get(w["name"])
        if stack:
            w["techStack"] = [x.strip() for x in stack]
    return resume


def generated_parts(resume: dict[str, Any]) -> dict[str, Any]:
    """The fields a plan may change."""
    return {"label": resume["basics"].get("label"), "summary": resume["basics"].get("summary"),
            "skills": resume.get("skills", []),
            "highlights": [w.get("highlights", []) for w in resume.get("work", [])],
            "techStack": [w.get("techStack", []) for w in resume.get("work", [])]}


def fixed_parts(resume: dict[str, Any]) -> dict[str, Any]:
    """Everything a plan may not change: the resume without its generated parts."""
    out = copy.deepcopy(resume)
    out.get("basics", {}).pop("label", None)
    out.get("basics", {}).pop("summary", None)
    out.pop("skills", None)
    for w in out.get("work", []):
        w.pop("highlights", None)
        w.pop("techStack", None)
    return out


def write_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
