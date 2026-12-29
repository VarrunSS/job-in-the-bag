"""How many bullets each company can have on a resume of 2 pages."""
from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any

from jobinthebag.resume.look import DEFAULT, Look
from jobinthebag.resume.model import Bullet
from jobinthebag.resume.tracer import LINES_PER_PAGE, estimate_pages, wordings

PAGES = 2
SPARE_LINES = 4      # a tailored summary or skills line can be longer than the one on the base resume
MAX_MOST = 20        # the highest limit that can be set
ENOUGH = 8           # the highest that is recommended, however much room there is
_SHARES = (6, 5, 4, 3, 2)     # how the room is shared, newest job first; every older job gets 1


def _texts(track: dict[str, Any], bank: list[Bullet], track_name: str) -> dict[str, list[str]]:
    """What each company can say on this track, longest first, with each achievement once in its longest wording."""
    out: dict[str, list[str]] = {}
    names = {w["name"] for w in track["work"]}
    for group in wordings([b for b in bank if b.role in names and (not b.tracks or track_name in b.tracks)]):
        out.setdefault(group[0].role, []).append(max((b.text for b in group), key=len))
    return {role: sorted(texts, key=len, reverse=True) for role, texts in out.items()}


def _pages(track: dict[str, Any], texts: dict[str, list[str]], most: dict[str, int], paper: str, look: Look) -> float:
    resume = copy.deepcopy(track)
    for w in resume["work"]:
        if w["name"] in texts:
            w["highlights"] = texts[w["name"]][:most.get(w["name"])]
    return estimate_pages(resume, paper, look) + SPARE_LINES / LINES_PER_PAGE.get(paper, 72.0)


def longest_pages(track: dict[str, Any], bank: list[Bullet], track_name: str, most: dict[str, int], paper: str = "A4", look: Look = DEFAULT) -> float:
    """The estimated length when every company uses its limit, with its longest bullets. No limit means all of them."""
    return _pages(track, _texts(track, bank, track_name), most, paper, replace(look, spacing="compact"))


def recommend(track: dict[str, Any], bank: list[Bullet], track_name: str, paper: str = "A4", look: Look = DEFAULT) -> dict[str, int]:
    """The most bullets of each company that keep the resume within 2 pages, even when the longest ones are picked.
    Newer jobs get more. Room that is left over goes to bullets a company does not have yet, up to its share. Each
    company keeps at least one, also when that is already too long."""
    look = replace(look, spacing="compact")     # what the longest resume gets, see tracer.settled
    texts = _texts(track, bank, track_name)
    newest = sorted((w for w in track["work"] if w["name"] in texts), key=lambda w: w.get("startDate") or "", reverse=True)
    share = {w["name"]: _SHARES[i] if i < len(_SHARES) else 1 for i, w in enumerate(newest)}
    most = dict.fromkeys(share, 1)
    later = {role: found + found[:1] * (share[role] - len(found)) for role, found in texts.items()}
    for able, top in ((texts, ENOUGH), (later, max(_SHARES))):
        room = {role for role in share if most[role] < min(len(able[role]), top)}
        while room:
            role = min((r for r in share if r in room), key=lambda r: most[r] / share[r])
            more = {**most, role: most[role] + 1}
            if _pages(track, able, more, paper, look) > PAGES:
                room.discard(role)
                continue
            most = more
            if most[role] >= min(len(able[role]), top):
                room.discard(role)
    return {w["name"]: most[w["name"]] for w in track["work"] if w["name"] in most}
