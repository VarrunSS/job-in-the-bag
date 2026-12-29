"""Shared helpers for the tailoring tests: the Sam Example data, a fake PDF and a fake browser runner."""
import copy
import shutil
import subprocess
from pathlib import Path

from jobinthebag.resume import build, model

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "sam-example"


def load_example():
    """(track, bullets, facts, plan, bad_plan) from examples/sam-example, as fresh copies."""
    track = model.load_track(EXAMPLE / "tracks" / "a.json")
    bullets = model.load_bullets(EXAMPLE / "bullets.toml")
    facts = model.load_facts(EXAMPLE / "facts.toml")
    plan = build.load_plan(EXAMPLE / "plan.json")
    return track, bullets, facts, plan, model.read_json(EXAMPLE / "plan-bad.json")


def copy_home(tmp: Path, renderer: str = "html", auto_export: bool = False, extra: str = "") -> Path:
    """A profile folder copied from the example, with the renderer and auto_export set for the test."""
    home = Path(tmp) / "home"
    shutil.copytree(EXAMPLE, home)
    prof = (home / "profile.toml").read_text(encoding="utf-8")
    prof = prof.replace('renderer = "auto"', f'renderer = "{renderer}"')
    prof = prof.replace("auto_export = false", f"auto_export = {str(auto_export).lower()}")
    (home / "profile.toml").write_text(prof + extra, encoding="utf-8")
    return home


def tiny_pdf(pages: int = 1) -> bytes:
    """A hand-made PDF with `pages` page objects (enough for the page counter, not for a viewer)."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"] * pages
    body = "%PDF-1.4\n" + "".join(f"{i + 1} 0 obj\n{o}\nendobj\n" for i, o in enumerate(objs))
    return (body + "trailer\n<< /Root 1 0 R >>\n%%EOF\n").encode("latin-1")


class FakeRunner:
    """Stands in for subprocess.run: records the command and writes a PDF where the program would."""

    def __init__(self, pages: int = 1, returncode: int = 0, write: bool = True):
        self.calls: list[list[str]] = []
        self.pages, self.returncode, self.write = pages, returncode, write

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        if self.write and self.returncode == 0:
            for a in cmd:
                if a.startswith("--print-to-pdf="):
                    Path(a.split("=", 1)[1]).write_bytes(tiny_pdf(self.pages))
            if len(cmd) > 3 and cmd[1] == "compile":
                Path(cmd[3]).write_bytes(tiny_pdf(self.pages))
        return subprocess.CompletedProcess(cmd, self.returncode, "", "")


def browser_found(name):
    return "/usr/bin/chromium" if name == "chromium" else None


def nothing_found(name):
    return None


def render_kw(runner, which=browser_found):
    """Keyword arguments that keep a test away from real programs."""
    return {"runner": runner, "which": which, "exists": lambda p: False, "env": {}, "docx_which": nothing_found,
            "docx_exists": lambda p: False, "docx_env": {}, "docx_word_probe": lambda: False}


def mutated(plan: dict, **changes) -> dict:
    out = copy.deepcopy(plan)
    out.update(changes)
    return out


def long_resume(bullets_per_role: int = 8, roles: int = 3) -> dict:
    """A fictional resume with many long bullets (about 24 with the defaults), for page-break tests."""
    track, bullets, facts, plan, _ = load_example()
    resume = build.build_resume(track, plan, bullets)
    base = ("Built and ran a reporting service for the booking team, moving the slowest screens to cached "
            "queries and adding tests around each change so releases stayed small and safe.")
    resume["work"] = resume["work"][:roles]
    for i, w in enumerate(resume["work"]):
        w["highlights"] = [f"{base} Item {i}-{j}." for j in range(bullets_per_role)]
    return resume


EXAMPLE_DOCX = EXAMPLE / "tracks" / "a.docx"


def base_plan(track: dict, bullets: list) -> dict:
    """A plan that keeps the track as it is: the base headline, summary, skills, bullets (in order) and tech stacks."""
    ids = {(b.role, b.text): b.id for b in bullets}
    return {"track": "A", "headline": track["basics"]["label"], "summary": track["basics"]["summary"],
            "skills": {s["name"]: list(s["keywords"]) for s in track["skills"]},
            "roles": {w["name"]: [{"id": ids[(w["name"], h)]} for h in w["highlights"]] for w in track["work"]},
            "tech_stack": {w["name"]: list(w["techStack"]) for w in track["work"] if w.get("techStack")}}


def edit_docx(src: Path, dst: Path, replacements: list[tuple[str, str]], part: str = "word/document.xml") -> Path:
    """Copy a DOCX with text replaced in one of its parts (a string must be found, so a typo fails the test)."""
    import zipfile
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == part:
                text = data.decode("utf-8")
                for old, new in replacements:
                    assert old in text, f"{old!r} not found in {part}"
                    text = text.replace(old, new)
                data = text.encode("utf-8")
            zout.writestr(info, data)
    return dst
