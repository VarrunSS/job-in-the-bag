"""The main resume: a track file with its bullets filled in from the bank, and without the sections the user hid.

A job in the track lists its bullets in `bullets`: a bullet's id, or {"text": ...} for a line that is not in the bank. A
track that was never edited in the app has only `highlights`, the text itself."""
from __future__ import annotations

import copy
from typing import Any

from jobinthebag.resume.model import Bullet

SECTION = "section:"      # the key of one of the user's own sections is this and its name


def _plain(text: str) -> str:
    return " ".join(text.split())


def lines(work: dict[str, Any], bank: list[Bullet]) -> list[dict[str, str]]:
    """The bullets a job shows, as {"id", "text"}. The id is "" for a line that is not in the bank."""
    mine = [b for b in bank if b.role == work.get("name")]
    out: list[dict[str, str]] = []
    used: set[str] = set()
    if "bullets" not in work:
        by_text = {_plain(b.text): b.id for b in reversed(mine)}
        for text in filter(str.strip, work.get("highlights", [])):
            found = by_text.get(_plain(text), "")
            out.append({"id": "" if found in used else found, "text": text})
            used.add(found)
        return out
    by_id = {old: b for b in mine for old in b.merged} | {b.id: b for b in mine}
    for entry in work["bullets"]:
        if isinstance(entry, dict):
            out.append({"id": "", "text": entry["text"]})
        elif (b := by_id.get(entry)) and b.id not in used:   # one that is gone from the bank is skipped
            used.add(b.id)
            out.append({"id": b.id, "text": b.text})
    return out


def by_id(track: dict[str, Any], bank: list[Bullet]) -> dict[str, Any]:
    """The track with each job's bullets as ids. A line that is not in the bank stays as text."""
    out = copy.deepcopy(track)
    for w in out["work"]:
        if "bullets" not in w:
            w["bullets"] = [line["id"] or {"text": line["text"]} for line in lines(w, bank)]
        w.pop("highlights", None)
    return out


def fill(track: dict[str, Any], bank: list[Bullet], hidden: bool = False) -> dict[str, Any]:
    """The main resume as it reads now. `hidden` keeps the sections the user hid."""
    resume = copy.deepcopy(track)
    for w in resume["work"]:
        if "bullets" in w:
            w["highlights"] = [line["text"] for line in lines(w, bank)]
            del w["bullets"]
    if hidden:
        return resume
    gone = set((resume.get("meta") or {}).get("hidden", []))
    for key in ("projects", "education"):
        if key in gone:
            resume.pop(key, None)
    if resume.get("sections"):
        resume["sections"] = [s for s in resume["sections"] if SECTION + s["name"] not in gone]
    return resume


WORD_PARTS = {"contact": "contact details", "jobs": "jobs", "education": "education", "sections": "other sections",
              "order": "order of the sections"}      # what a Word file prints by itself, in words


def out_of_step(track: dict[str, Any], imported: str) -> list[str]:
    """What was changed in the app since this import of the Word file (`docx_template.import_id`)."""
    word = (track.get("meta") or {}).get("word") or {}
    return list(word["parts"]) if imported and word.get("import") == imported else []


def edited(track: dict[str, Any]) -> bool:
    """Was it changed in a way only this module knows how to read?"""
    meta = track.get("meta") or {}
    return any("bullets" in w for w in track["work"]) or "order" in meta or "hidden" in meta
