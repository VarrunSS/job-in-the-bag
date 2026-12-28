"""What a tailored resume was built from, kept beside its plan: the bullets it picks, and the main resume.

A plan names bullets by id, and says nothing about contact details, dates or education. With all of that kept as it was,
a change to bullets.toml or to the main resume counts for new resumes only: it neither rewrites a resume that is waiting
nor stops its export."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from jobinthebag.errors import JobInTheBagError, ResumeError
from jobinthebag.resume.build import write_json
from jobinthebag.resume.model import Bullet, track_problems

NAME = "bullets.json"
BASE = "base.json"

Main = tuple[Path, dict[str, Any]]      # a track file, and the main resume read from it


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


def keep_base(work: Path, main: Main) -> None:
    """Keep the main resume the plan in this work folder is for."""
    track_file, resume = main
    if (work / "plan.json").is_file():
        write_json(work / BASE, {"plan": _sha(work / "plan.json"), "track": _sha(track_file), "resume": resume})


def _kept(work: Path, name: str = NAME) -> dict[str, Any] | None:
    """What was kept for the plan that is there now; None when nothing was, or only for another plan."""
    file = work / name
    if not file.is_file():
        return None
    try:
        kept = json.loads(file.read_text(encoding="utf-8"))
        if name == NAME:
            kept["bullets"] = [Bullet(**b) for b in kept["bullets"]]
        elif track_problems(kept["resume"]) or not isinstance(kept["track"], str):
            raise ValueError("not a resume")
        return kept if kept["plan"] == _sha(work / "plan.json") else None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ResumeError(f"{file} cannot be read; tailor this job again") from e


def keep_all(work_root: Path, bank_file: Path, bank: list[Bullet], main: Callable[[Path], Main | None]) -> None:
    """Before the bank or a main resume changes: the same for every plan that has none kept, such as one from before they
    were. `main` gives the main resume of a work folder's job."""
    for plan in sorted(work_root.glob("*/plan.json")):
        work = plan.parent
        for name in (NAME, BASE):
            try:
                if _kept(work, name) is not None:
                    continue
                if name == NAME:
                    keep(work, bank_file, bank)
                elif found := main(work):
                    keep_base(work, found)
            except ResumeError:
                continue   # that job says so itself; it is no reason to refuse this change
            except OSError as e:
                raise JobInTheBagError(f"a tailored resume could not be kept as it is: {e}") from e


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


def base_for(work: Path) -> dict[str, Any] | None:
    """The main resume this work folder's plan was made from; None when none was kept."""
    kept = _kept(work, BASE)
    return kept["resume"] if kept else None


def track_sha(work: Path, track_file: Path) -> str:
    """The hash of the track file this plan's main resume is from."""
    kept = _kept(work, BASE)
    return kept["track"] if kept else _sha(track_file) if track_file.is_file() else ""
