"""The bullets a tailored resume was built from, kept beside its plan.

A plan names bullets by id. With their text kept as it was, a change to bullets.toml counts for new resumes only: it
neither rewrites a resume that is waiting nor stops its export."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume.build import write_json
from jobinthebag.resume.model import Bullet

NAME = "bullets.json"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def keep(work: Path, bank_file: Path, bank: list[Bullet]) -> None:
    """Keep the bullets that the plan in this work folder picks, and which plan and bank they are from."""
    try:
        plan = json.loads((work / "plan.json").read_text(encoding="utf-8-sig"))
        ids = {e["id"] for entries in plan["roles"].values() for e in entries}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return   # a plan that cannot be read cannot be exported either
    write_json(work / NAME, {"plan": _sha(work / "plan.json"), "bank": _sha(bank_file),
                             "bullets": [asdict(b) for b in bank if b.id in ids]})


def _kept(work: Path) -> dict[str, Any] | None:
    """What was kept for the plan that is there now; None when nothing was, or only for another plan."""
    file = work / NAME
    if not file.is_file():
        return None
    try:
        kept = json.loads(file.read_text(encoding="utf-8"))
        kept["bullets"] = [Bullet(**b) for b in kept["bullets"]]
        return kept if kept["plan"] == _sha(work / "plan.json") else None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ResumeError(f"{file} cannot be read; tailor this job again") from e


def keep_all(work_root: Path, bank_file: Path, bank: list[Bullet]) -> None:
    """Before the bank changes: the same for every plan that has no kept bullets, such as one from before they were kept."""
    for plan in sorted(work_root.glob("*/plan.json")):
        try:
            if _kept(plan.parent) is None:
                keep(plan.parent, bank_file, bank)
        except ResumeError:
            continue   # that job says so itself; it is no reason to refuse this change
        except OSError as e:
            raise JobInTheBagError(f"the bullets of a tailored resume could not be kept: {e}") from e


def bank_for(work: Path, bank: list[Bullet]) -> list[Bullet]:
    """The bank as this work folder's plan should read it."""
    kept = _kept(work)
    if kept is None:
        return bank
    ids = {b.id for b in kept["bullets"]}
    return kept["bullets"] + [b for b in bank if b.id not in ids]


def bank_sha(work: Path, bank_file: Path) -> str:
    """The hash of the bank this plan's bullets are from."""
    kept = _kept(work)
    return kept["bank"] if kept else _sha(bank_file)
