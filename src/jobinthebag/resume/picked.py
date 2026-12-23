"""The bullets a tailored resume was built from, kept beside its plan.

A plan names bullets by id. With their text kept as it was, a change to bullets.toml counts for new resumes only: it
neither rewrites a resume that is waiting nor stops its export."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume.build import write_json
from jobinthebag.resume.model import Bullet

NAME = "bullets.json"


def keep(work: Path, bank: list[Bullet]) -> None:
    """Keep the bullets that the plan in this work folder picks."""
    try:
        plan = json.loads((work / "plan.json").read_text(encoding="utf-8-sig"))
        ids = {e["id"] for entries in plan["roles"].values() for e in entries}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return   # a plan that cannot be read cannot be exported either
    write_json(work / NAME, {"bullets": [asdict(b) for b in bank if b.id in ids]})


def keep_all(work_root: Path, bank: list[Bullet]) -> None:
    """Before the bank changes: the same for every plan that has no kept bullets, from before they were kept."""
    for plan in sorted(work_root.glob("*/plan.json")):
        if not (plan.parent / NAME).exists():
            try:
                keep(plan.parent, bank)
            except OSError as e:
                raise JobInTheBagError(f"the bullets of a tailored resume could not be kept: {e}") from e


def bank_for(work: Path, bank: list[Bullet]) -> list[Bullet]:
    """The bank as this work folder's plan should read it."""
    file = work / NAME
    if not file.is_file():
        return bank
    try:
        kept = [Bullet(**b) for b in json.loads(file.read_text(encoding="utf-8"))["bullets"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ResumeError(f"{file} cannot be read; tailor this job again") from e
    ids = {b.id for b in kept}
    return kept + [b for b in bank if b.id not in ids]
