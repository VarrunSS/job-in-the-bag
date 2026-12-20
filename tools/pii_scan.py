#!/usr/bin/env python3
"""Fail if personal data is about to be published.

Two layers:
1. Generic patterns that should never appear in this repo (real-looking emails, Google file IDs,
   personal Windows/Drive paths, phone numbers).
2. A private denylist of exact strings (your name, email, sheet IDs, employers...), read from the
   file named by JOBINTHEBAG_DENYLIST, or ~/.jobinthebag/denylist.txt. The denylist itself is never
   in the repo, so the scan can protect you without publishing what it protects.

Word files are read too: their text, author, comments and links. Images and PDFs are not; check those by eye.

Usage: python tools/pii_scan.py [PATH ...]   (default: the repo root)
Exit 0 when clean, 1 when anything is found.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", ".venv", "build", "dist"}
SKIP_SUFFIXES = {".pyc", ".png", ".jpg", ".pdf", ".zip"}
WORD_SUFFIXES = {".docx", ".dotx"}

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
ALLOWED_EMAIL_DOMAINS = (
    "example.com", "example.org", "example.net", "users.noreply.github.com",
    # Public alert senders that the parsers must recognise.
    "linkedin.com", "totaljobs.com", "totaljobsmail.com", "indeed.com",
)
PATTERNS = {
    "Google file id": re.compile(r"(?<![A-Za-z0-9_-])1[A-Za-z0-9_-]{42,43}(?![A-Za-z0-9_-])"),
    "personal Windows path": re.compile(r"[A-Za-z]:\\\\?Users\\\\?(?!Public|Default|<)[A-Za-z0-9._-]+", re.I),
    "Google Drive path": re.compile(r"[A-Z]:\\\\?My Drive", re.I),
    "phone number": re.compile(r"(?<!\d)(\+44\s?7\d{3}|\+91[\s-]?\d{5}|07\d{3})[\s-]?\d{3}[\s-]?\d{3,4}(?!\d)"),
}


def denylist() -> list[str]:
    path = os.environ.get("JOBINTHEBAG_DENYLIST") or str(Path.home() / ".jobinthebag" / "denylist.txt")
    p = Path(path)
    if not p.is_file():
        return []
    items = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            items.append(line.lower())
    return items


def own_repository() -> str:
    """This project's own "owner/name", from the plugin manifest. Its GitHub address has to be public,
    so a denylisted account name is allowed there and nowhere else."""
    try:
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(manifest.get("repository", "")).removeprefix("https://github.com/").strip("/")


def files(paths: list[Path]):
    for base in paths:
        if base.is_file():
            yield base
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for name in filenames:
                p = Path(dirpath) / name
                if p.suffix.lower() not in SKIP_SUFFIXES:
                    yield p


def allowed_email(address: str) -> bool:
    domain = address.rsplit("@", 1)[1].lower()
    return any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS)


def word_texts(path: Path):
    """(part name, text) for each part of a Word file: one line per paragraph, with a word that Word split
    into several runs joined again. For .rels parts, the link targets."""
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.endswith((".xml", ".rels")):
                continue
            xml = z.read(name).decode("utf-8", errors="replace")
            if name.endswith(".rels"):
                text = "\n".join(re.findall(r'Target="([^"]*)"', xml))
            else:
                # Paragraphs, line breaks and the fields of docProps/core.xml each end a line.
                text = re.sub(r"</w:p>|<w:br\b[^>]*>|</(?:dc|cp|dcterms):\w+>", "\n", re.sub(r"[\r\n]+", " ", xml))
                text = re.sub(r"<[^>]+>", "", text)
            yield name, html.unescape(text)


def texts(path: Path):
    """(label, text) to scan for one file. Binary files give nothing."""
    label = str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)
    if path.suffix.lower() in WORD_SUFFIXES:
        for name, text in word_texts(path):
            yield f"{label}!{name}", text
        return
    try:
        yield label, path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return


def scan(paths: list[Path]) -> list[str]:
    deny = denylist()
    own = own_repository().lower()
    found = []
    for p in files(paths):
        try:
            for label, text in texts(p):
                found += scan_text(label, text, deny, own)
        except (zipfile.BadZipFile, OSError, RuntimeError):     # RuntimeError: password protected
            found.append(f"{p.name}: Word file that cannot be read, so it cannot be checked")
    return found


def scan_text(label: str, text: str, deny: list[str], own: str) -> list[str]:
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        found += [f"{label}:{n}: email address" for m in EMAIL.finditer(line) if not allowed_email(m.group(0))]
        found += [f"{label}:{n}: {what}" for what, rx in PATTERNS.items() if rx.search(line)]
        low = line.lower().replace(own, "") if own else line.lower()
        found += [f"{label}:{n}: denylisted text" for item in deny if item in low]
    return found


def main(argv: list[str]) -> int:
    paths = [Path(a).resolve() for a in argv] or [ROOT]
    found = scan(paths)
    for f in found:
        print(f)
    if found:
        print(f"pii_scan: {len(found)} finding(s). Remove them before committing.")
        return 1
    print("pii_scan: clean" + ("" if denylist() else " (generic patterns only; no private denylist found)"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
