"""Errors the user can fix. The CLI prints them as one line and exits 1."""
from __future__ import annotations


class JobInTheBagError(Exception):
    """Base class for user-facing errors."""


class ProfileError(JobInTheBagError):
    """The profile file is missing or invalid."""


class WorkflowError(JobInTheBagError):
    """An action or command could not be applied."""


class DBError(JobInTheBagError):
    """The state database cannot be used."""


class ResumeError(JobInTheBagError):
    """Resume data (track JSON, bullets.toml, facts.toml) or a tailoring plan is invalid."""
