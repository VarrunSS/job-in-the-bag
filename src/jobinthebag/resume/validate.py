"""validate-profile-data: check the tracks JSON, bullets.toml and facts.toml, and how they fit together."""
from __future__ import annotations

from pathlib import Path

from jobinthebag.config import bullets_path, facts_path, load_profile, track_json_path
from jobinthebag.errors import ResumeError
from jobinthebag.resume import model
from jobinthebag.resume.tracer import DASHES, SkillMatcher, claim_hit, resolve_item, skill_lookup


def validate_profile_data(home: Path, new_facts: model.Facts | None = None,
                          new_bullets: list[model.Bullet] | None = None) -> list[tuple[str, str]]:
    """(level, message) lines; level is "ok", "warn" or "FAIL". `new_facts` and
    `new_bullets` stand in for the files, to see what they would change."""
    home = Path(home)
    out: list[tuple[str, str]] = []
    profile = load_profile(home)
    roles: set[str] = set()
    stacks: list[tuple[str, str, list[str]]] = []      # (track, role, items)
    lines: list[tuple[str, str, list[str]]] = []       # (track, skills category, items)
    for t in profile.tracks:
        path = track_json_path(home, t)
        try:
            data = model.load_track(path)
        except ResumeError as e:
            level = "warn" if not path.exists() else "FAIL"
            out.append((level, f"track {t.name}: {e}" + (" (tailoring needs the JSON Resume form)"
                                                           if level == "warn" else "")))
            continue
        names = model.work_names(data)
        roles.update(names)
        out.append(("ok", f"track {t.name}: {path.name}, {len(names)} roles"))
        lines += [(t.name, s["name"], s["keywords"]) for s in data.get("skills", [])]
        for w in data["work"]:
            if w.get("techStack"):
                stacks.append((t.name, w["name"], w["techStack"]))
            if any(d in h for h in w.get("highlights", []) for d in DASHES):
                out.append(("warn", f"track {t.name}: {w['name']} highlights contain an en or em dash"))

    bullets: list[model.Bullet] = []
    facts = model.Facts()
    try:
        bullets = new_bullets if new_bullets is not None else model.load_bullets(bullets_path(home))
        out.append(("ok", f"bullets.toml: {len(bullets)} bullets"))
    except ResumeError as e:
        out.append(("FAIL", str(e)))
    try:
        for tname, limits in model.load_most(bullets_path(home)).items() if bullets_path(home).is_file() else ():
            if tname not in {t.name for t in profile.tracks}:
                out.append(("warn", f"bullets.toml: most.{tname} is not one of your tracks"))
            out += [("warn", f"bullets.toml: most.{tname} names {r!r}, which is not a work[].name in any track")
                    for r in limits if roles and r not in roles]
    except ResumeError as e:
        if bullets:   # otherwise the file has been reported already
            out.append(("FAIL", str(e)))
    try:
        facts = new_facts or model.load_facts(facts_path(home))
        strong = sum(s.depth == "strong" for s in facts.skills.values())
        extra = sum(bool(s.placement or s.depth_by_role) for s in facts.skills.values())
        out.append(("ok", f"facts.toml: {len(facts.skills)} skills ({strong} strong), "
                          f"{len(facts.numbers_allowed)} allowed numbers"
                          + (f", {extra} with a placement or per-role depth" if extra else "")))
    except ResumeError as e:
        out.append(("FAIL", str(e)))

    if facts.skills:
        lookup = skill_lookup(facts)
        for tname, role, items in stacks:
            for item in items:
                found, problems = resolve_item(item, lookup)
                for p in problems:
                    out.append(("warn", f"track {tname}: {role} tech stack item {item!r} {p}"))
                for t in found:
                    sk = t.skill
                    if not sk.allowed_in(role):
                        out.append(("warn", f"track {tname}: {role} tech stack names {sk.name}, "
                                            f"not confirmed for {role} in facts.toml"))
                    elif sk.placement and "tech_stack" not in sk.placement:
                        out.append(("warn", f"track {tname}: {role} tech stack names {sk.name}, "
                                            "which its placement rule keeps off tech stack lines"))
        for tname, cat, items in lines:
            for item in items:
                found, problems = resolve_item(item, lookup)
                for p in problems:
                    out.append(("warn", f"track {tname}: skills line {cat!r} item {item!r} {p}"))
                for t in found:
                    if t.skill.placement and "skills" not in t.skill.placement:
                        out.append(("warn", f"track {tname}: skills line {cat!r} names {t.skill.name}, "
                                            "which its placement rule keeps off skills lines"))
    if roles:
        for b in bullets:
            if b.role not in roles:
                out.append(("FAIL", f"bullet {b.id}: role {b.role!r} is not a work[].name in any track"))
        for s in facts.skills.values():
            for r in s.roles:
                if r != "*" and r not in roles:
                    out.append(("warn", f"skill {s.name}: role {r!r} is not a work[].name in any track"))
    if bullets:
        matcher = SkillMatcher(facts)
        for b in bullets:
            for sk in matcher.skills_in(b.text):
                if sk.depth_in(b.role) == "working":
                    out.append(("warn", f"bullet {b.id} names {sk.name}, a working-knowledge skill in {b.role}; "
                                        "the tracer will fail any plan that uses it"))
                elif sk.placement:
                    out.append(("warn", f"bullet {b.id} names {sk.name}, which facts.toml limits to "
                                        f"{', '.join(sk.placement)}"))
                elif not sk.allowed_in(b.role):
                    out.append(("warn", f"bullet {b.id} names {sk.name}, not confirmed for {b.role} in facts.toml"))
            for phrase, aliases in [(p, []) for p in facts.banned] + facts.never_claim_terms():
                if claim_hit(b.text, phrase, aliases):
                    out.append(("warn", f"bullet {b.id} contains {phrase!r}, which facts.toml forbids"))
            if any(d in b.text for d in DASHES):
                out.append(("warn", f"bullet {b.id} contains an en or em dash"))
    return out
