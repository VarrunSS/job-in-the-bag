"""The Word file of a tailored resume, in the job's output folder. Tailoring makes it, the user may change it, and an
export makes the PDF from it. `word.json` in the job's work folder tells a file the user changed from one they did not."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jobinthebag.errors import WorkflowError
from jobinthebag.resume import docx_template as rtemplate
from jobinthebag.resume import tracer, word
from jobinthebag.resume.build import write_json
from jobinthebag.resume.look import DEFAULT, Look

EARLIER = "Earlier versions"      # in the job's folder: what a newly tailored resume took the place of


@dataclass
class WordFile:
    path: Path
    edited: bool = False          # the user saved it in Word since it was made
    made: bool = False            # it was written just now
    checks: list[Any] = field(default_factory=list)     # tracer Results of reading it back


def _record(wd: Path, suffix: str = "") -> Path:
    return wd / f"word{suffix}.json"


def _read(file: Path) -> dict[str, Any]:
    try:
        rec = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return rec if isinstance(rec, dict) else {}


def _source(resume: dict[str, Any], template: rtemplate.Template | None, paper: str, look: Look) -> str:
    """What the file is made from. The same source gives the same file."""
    made = rtemplate.sha256_file(template.path) if template else f"built-in {word.LAYOUT} {paper} {look}{look.own or ''}"
    return hashlib.sha256((made + json.dumps(resume, sort_keys=True)).encode("utf-8")).hexdigest()


def _check(path: Path, resume: dict[str, Any], template: rtemplate.Template | None, paper: str, look: Look) -> tracer.Result:
    if template:
        return tracer.docx_text_result(path, template, resume)
    wrong = word.problems(path, resume, paper, look)
    return tracer.Result("FAIL", "docx-text", wrong[0]) if wrong else \
        tracer.Result("PASS", "docx-text", "every paragraph is the built resume's text")


def _set_aside(path: Path) -> None:
    """Keep a file that a new one replaces, under the time it was last saved."""
    folder = path.parent / EARLIER
    folder.mkdir(exist_ok=True)
    stem = f"{path.stem} {datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H%M}"
    to, n = folder / (stem + path.suffix), 2
    while to.exists():
        to, n = folder / f"{stem} ({n}){path.suffix}", n + 1
    os.rename(path, to)


def made_from(wd: Path) -> dict[str, Any]:
    """The record of the Word file, when it is of the plan the job has now."""
    rec, plan = _read(_record(wd)), wd / "plan.json"
    return rec if plan.is_file() and rec.get("plan") == rtemplate.sha256_file(plan) else {}


def ensure(folder: Path, wd: Path, stem: str, resume: dict[str, Any], template: rtemplate.Template | None, paper: str,
           fresh: bool = False, suffix: str = "", look: Look = DEFAULT) -> WordFile:
    """The Word file of this resume: the one in the folder when it is of this plan and the user changed it, or when it is
    of this very resume, else a new one. What the user changed in the file of another plan is kept in EARLIER, and so is
    its PDF: it says something else. `fresh` says that the job was tailored just now, for files from before the record."""
    path, pdf, file = folder / (stem + ".docx"), folder / (stem + ".pdf"), _record(wd, suffix)
    rec, source = _read(file), _source(resume, template, paper, look)
    there, same_plan = path.is_file(), not suffix and bool(made_from(wd))
    sha = rtemplate.sha256_file(path) if there else ""
    edited = there and sha != rec.get("sha")
    if there and rec.get("name") == path.name and (rec.get("source") == source or same_plan and edited):
        return WordFile(path, edited, checks=[] if edited else [_check(path, resume, template, paper, look)])
    folder.mkdir(parents=True, exist_ok=True)
    wd.mkdir(parents=True, exist_ok=True)
    new = wd / f"word{suffix}-new.docx"
    if template:
        rtemplate.fill(template.path, template.map, resume, new)
    else:
        word.write(resume, new, paper, look)
    check = _check(new, resume, template, paper, look)
    if check.level == "FAIL":
        new.unlink()
        raise WorkflowError("the DOCX did not pass the docx-text check, so nothing was exported: " + check.detail)
    try:
        if edited:
            _set_aside(path)
        if (fresh or rec.get("plan")) and not same_plan and pdf.is_file():
            _set_aside(pdf)
        os.replace(new, path)
    except PermissionError as e:
        raise WorkflowError(f"{path.name} is open in another program. Close it there, then try again") from e
    plan = "" if suffix or not (wd / "plan.json").is_file() else rtemplate.sha256_file(wd / "plan.json")
    write_json(file, {"name": path.name, "source": source, "plan": plan, "sha": rtemplate.sha256_file(path)})
    return WordFile(path, made=True, checks=[check])


def is_changed(wd: Path, path: Path) -> bool:
    """Whether the user saved the Word file since it was made."""
    return rtemplate.sha256_file(path) != _read(_record(wd)).get("sha")


def is_open(path: Path) -> bool:
    """Word and LibreOffice keep a small hidden file beside a document that is open. Word leaves out up to two letters."""
    names = [f"~${path.name[n:]}" for n in range(3)] + [f".~lock.{path.name}#"]
    return any((path.parent / n).exists() for n in names)


def exported(wd: Path, path: Path, suffix: str = "") -> None:
    """Note which file the PDF was made from."""
    file = _record(wd, suffix)
    write_json(file, {**_read(file), "pdf_of": rtemplate.sha256_file(path)})


def changed_since_export(wd: Path, pdf: Path) -> bool:
    """Whether the user saved the Word file after its PDF was made. Cheap: it reads the file only when its date is later."""
    rec = _read(_record(wd))
    path = pdf.parent / str(rec.get("name") or "")
    try:
        return bool(rec.get("pdf_of")) and path.stat().st_mtime > pdf.stat().st_mtime and rtemplate.sha256_file(path) != rec["pdf_of"]
    except OSError:
        return False
