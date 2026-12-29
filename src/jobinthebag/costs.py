"""Estimated model cost of a run, and the per-run budget stop.

The numbers come from the profile's `[costs]` table. They are the user's own estimates, not a bill.
Cost is counted from the actions a run issued (skipped actions are not counted).
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from jobinthebag import db
from jobinthebag.config import Profile

EPS = 1e-9
BEFORE = "_cost_before"       # run count: what the run that a pages run goes on from had used


FORGOTTEN = "_forgotten"      # payload count of jobs taken out of a batch by `forget`; they were still paid for


def action_cost(profile: Profile, kind: str, payload: dict[str, Any]) -> float:
    """Estimated dollars for one action. Only model actions cost anything."""
    c = profile.costs
    if kind == "score":
        return c.score * (len(payload.get("jobs", [])) + payload.get(FORGOTTEN, 0))
    return {"judge_titles": c.judge_titles, "tailor": c.tailor, "critique": c.critique,
            "fix": c.fix, "recheck": c.recheck}.get(kind, 0.0)


def run_estimate(conn: sqlite3.Connection, run_id: int, profile: Profile) -> float:
    """Estimated dollars for the actions issued in this run, skipped ones excluded."""
    total = 0.0
    for a in conn.execute("SELECT kind, payload, result FROM actions WHERE run_id = ?", (run_id,)):
        try:
            if a["result"] and json.loads(a["result"]) == {"skipped": True}:
                continue
            total += action_cost(profile, a["kind"], json.loads(a["payload"]))
        except ValueError:
            continue
    return total


def spent(conn: sqlite3.Connection, run_id: int, profile: Profile) -> float:
    """What counts against max_per_run: this run, and for a pages run also the run it goes on from."""
    return run_estimate(conn, run_id, profile) + db.get_counts(conn, run_id).get(BEFORE, 0.0)


def money(value: float) -> str:
    return f"${value:.2f}"


def affordable(conn: sqlite3.Connection, run_id: int, profile: Profile, unit_cost: float,
               wanted: int) -> int:
    """How many of `wanted` units (each costing `unit_cost`) fit in what is left of max_per_run.
    With no limit (max_per_run = 0), or free units, all of them."""
    cap = profile.costs.max_per_run
    if cap <= 0 or unit_cost <= 0:
        return wanted
    left = cap - spent(conn, run_id, profile)
    return max(0, min(wanted, int((left + EPS) / unit_cost)))
