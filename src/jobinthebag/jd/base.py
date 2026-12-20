"""The resolver protocol: one small class per place a job description (JD) can come from."""
from __future__ import annotations

import sqlite3
from typing import Any, Protocol

from jobinthebag.models import JDResult

# Resolvers the engine runs itself. Others in [jd] chain (browser) are Claude actions.
ENGINE_RESOLVERS = ("boards", "linkedin")

Job = sqlite3.Row | dict[str, Any]


class Blocked(Exception):
    """The site refused us (429, login wall). The resolver is done for this run."""


class Resolver(Protocol):
    name: str

    def applies(self, job: Job) -> bool:
        """Whether this resolver can try this job at all."""

    def resolve(self, job: Job) -> JDResult | None:
        """The JD, a closed result, or None when not found here. May raise Blocked."""
