"""Put an email that Claude Code saved as a tool result into the inbox, so that no model has to copy or retype it.

The scout's mail helper runs this. It takes only files from Claude Code's own tool-results folders, and only emails."""
from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jobinthebag.config import inbox_dir
from jobinthebag.errors import JobInTheBagError

MOST = 20 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")


def results_dir(env: Mapping[str, str]) -> Path:
    """Where Claude Code keeps large tool results."""
    return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def save(home: Path, file: str, mail_id: str, results: Path | None = None) -> str:
    if not _ID.fullmatch(mail_id):
        raise JobInTheBagError("the message id may hold only letters, digits, - and _ (at most 100)")
    root = results or results_dir(os.environ)
    try:
        real, base = Path(file).resolve(strict=True), root.resolve(strict=True)
        if not real.is_file():
            raise FileNotFoundError
    except (OSError, RuntimeError, ValueError) as e:
        raise JobInTheBagError("there is no file at that path") from e
    if not real.is_relative_to(base) or "tool-results" not in real.relative_to(base).parts[:-1]:
        raise JobInTheBagError("only a saved tool result of Claude Code can be taken")
    if real.stat().st_size > MOST:
        raise JobInTheBagError("the file is too large for an email")
    mail = _mail(real)
    if mail is None:
        raise JobInTheBagError("the file is not an email as the mail tool gives it (from, and plaintextBody or htmlBody)")
    folder = inbox_dir(Path(home))
    folder.mkdir(parents=True, exist_ok=True)
    new = folder / f"{mail_id}.tmp"      # the parser reads only .json and .eml
    new.write_text(json.dumps(mail), encoding="utf-8")
    os.replace(new, folder / f"{mail_id}.json")
    return f"saved {mail_id}.json"


def save_all(home: Path, pairs: list[str], results: Path | None = None) -> str:
    """Save several emails: a file and its message id, then the next. One that fails does not stop the others."""
    if len(pairs) % 2:
        raise JobInTheBagError("give a message id after each file")
    failed = []
    for file, mail_id in zip(pairs[::2], pairs[1::2], strict=True):
        try:
            save(home, file, mail_id, results)
        except JobInTheBagError as e:
            failed.append(f"{mail_id[:100]}: {e}")
    many = len(pairs) // 2
    emails = f"{many} email{'' if many == 1 else 's'}"
    if failed:
        raise JobInTheBagError(f"saved {many - len(failed)} of {emails}; " + "; ".join(failed))
    return f"saved {emails}"


def _mail(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) and isinstance(data[0].get("text"), str):
            data = json.loads(data[0]["text"])      # some results are kept as a list of text blocks
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    sender = data.get("from") or data.get("sender") or data.get("From")
    body = data.get("plaintextBody") or data.get("htmlBody")
    return data if isinstance(sender, str) and isinstance(body, str) else None
