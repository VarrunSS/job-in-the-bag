"""Job sources. `build_sources` turns the profile's `[sources]` table into source objects."""
from __future__ import annotations

from pathlib import Path

from jobinthebag.sources.base import Source, SourceError
from jobinthebag.sources.http import HttpGet

_ATS = ("greenhouse", "lever", "ashby")
KNOWN = ("email_alerts",) + _ATS


def build_sources(settings: dict, home: Path, http_get: HttpGet | None = None, imap_connect=None,
                  env=None) -> list[Source]:
    """Build the enabled sources. A missing or empty table, or `enabled = false`, means off.
    `imap_connect` and `env` replace the mail server connection and the environment in tests."""
    from jobinthebag.sources.ashby import AshbySource
    from jobinthebag.sources.email_alerts import EmailAlertsSource
    from jobinthebag.sources.greenhouse import GreenhouseSource
    from jobinthebag.sources.lever import LeverSource

    settings = settings or {}
    unknown = [name for name in settings if name not in KNOWN]
    if unknown:
        raise SourceError(
            f"Unknown source {unknown[0]!r} in [sources]. Known sources: {', '.join(KNOWN)}.")
    classes = {"greenhouse": GreenhouseSource, "lever": LeverSource, "ashby": AshbySource}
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
        boards = table.get("boards", [])
        if not isinstance(boards, list) or not all(isinstance(b, str) for b in boards):
            raise SourceError(f"[sources.{name}] boards must be a list of board tokens (strings).")
        if boards:
            sources.append(classes[name](boards, http_get))
    return sources
