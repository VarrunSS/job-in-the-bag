"""JD chain: resolvers tried in [jd] chain order to find a job's description."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from jobinthebag.config import Profile
from jobinthebag.jd.base import ENGINE_RESOLVERS, Blocked, Resolver
from jobinthebag.sources.http import HttpGet

__all__ = ["Blocked", "Resolver", "ENGINE_RESOLVERS", "build_chain"]


def build_chain(profile: Profile, home: Path, conn: sqlite3.Connection,
                http_get: HttpGet | None = None, now: datetime | None = None) -> list[Resolver]:
    """The engine resolvers in chain order. `browser` is a Claude action, so it is not built here."""
    from jobinthebag import db
    from jobinthebag.jd.boards import BoardsResolver
    from jobinthebag.jd.linkedin import LinkedInResolver
    from jobinthebag.sources.http import PoliteHttp

    now = now or db.utcnow()
    chain: list[Resolver] = []
    for name in profile.jd.chain:
        if name == "boards":
            chain.append(BoardsResolver(conn, http_get or PoliteHttp(), now))
        elif name == "linkedin":
            li = profile.jd.linkedin
            chain.append(LinkedInResolver(http_get or PoliteHttp(gap=li["gap_seconds"], accept="text/html"),
                                          li["max_per_run"]))
    return chain
