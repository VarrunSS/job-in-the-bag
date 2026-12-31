"""Job sources. `build_sources` turns the profile's `[sources]` table into source objects."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from jobinthebag.sources.base import Source, SourceError
from jobinthebag.sources.http import HttpGet

if TYPE_CHECKING:
    from jobinthebag.config import Search
    from jobinthebag.sources._ats import AtsSource
    from jobinthebag.sources.reed import ReedSource

BOARDS = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workable": "Workable", "smartrecruiters": "SmartRecruiters",
          "recruitee": "Recruitee"}       # the kinds of company board, and what people call them
LABELS = {**BOARDS, "reed": "Reed"}       # every source that is read over the web
KNOWN = ("email_alerts", *LABELS)


def board_classes() -> dict[str, type[AtsSource]]:
    from jobinthebag.sources.ashby import AshbySource
    from jobinthebag.sources.greenhouse import GreenhouseSource
    from jobinthebag.sources.lever import LeverSource
    from jobinthebag.sources.recruitee import RecruiteeSource
    from jobinthebag.sources.smartrecruiters import SmartRecruitersSource
    from jobinthebag.sources.workable import WorkableSource
    return {c.name: c for c in (GreenhouseSource, LeverSource, AshbySource, WorkableSource, SmartRecruitersSource, RecruiteeSource)}


def reed_source(table: dict[str, Any], home: Path, search: Search | None = None, http_get: HttpGet | None = None) -> ReedSource:
    """Reed's searches for the [sources.reed] table and the [search] settings, with the key saved in the profile folder."""
    from jobinthebag.config import Search
    from jobinthebag.sources.reed import ReedSource, read_key
    s = search or Search()
    return ReedSource(table.get("searches", []), read_key(home), s.locations, remote=s.remote_ok, contracts=s.contracts_ok,
                      agencies=table.get("agencies", True), http_get=http_get)


def build_sources(settings: dict, home: Path, http_get: HttpGet | None = None, imap_connect=None,
                  env=None, search: Search | None = None) -> list[Source]:
    """Build the enabled sources. A missing or empty table, or `enabled = false`, means off.
    `imap_connect` and `env` replace the mail server connection and the environment in tests."""
    from jobinthebag.sources.email_alerts import EmailAlertsSource

    settings = settings or {}
    unknown = [name for name in settings if name not in KNOWN]
    if unknown:
        raise SourceError(
            f"Unknown source {unknown[0]!r} in [sources]. Known sources: {', '.join(KNOWN)}.")
    classes = board_classes()
    sources: list[Source] = []
    for name in KNOWN:
        table = settings.get(name)
        if not table or not isinstance(table, dict) or table.get("enabled") is False:
            continue
        if name == "email_alerts":
            mode = table.get("mode", "agent")
            if mode not in ("agent", "imap", "dir"):
                raise SourceError(f"[sources.email_alerts] mode must be 'agent', 'imap' or 'dir', got {mode!r}.")
            senders = table.get("senders", [])
            if not isinstance(senders, list) or not all(isinstance(s, str) for s in senders):
                raise SourceError("[sources.email_alerts] senders must be a list of strings.")
            imap = {k: v for k, v in table.items() if k.startswith("imap_") and k != "imap_password"}
            sources.append(EmailAlertsSource(Path(home), senders, mode, imap=imap, imap_connect=imap_connect,
                                             env=env))
            continue
        if name == "reed":
            if table.get("searches"):
                sources.append(reed_source(table, home, search, http_get))
            continue
        boards = table.get("boards", [])
        if not isinstance(boards, list) or not all(isinstance(b, str) for b in boards):
            raise SourceError(f"[sources.{name}] boards must be a list of board tokens (strings).")
        if boards:
            sources.append(classes[name](boards, http_get))
    return sources
