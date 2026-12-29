"""DOCX to PDF: LibreOffice, Word (Windows, through PowerShell COM) or nothing.

Order with `auto`: LibreOffice, then Word, then none. Nothing here sends the document anywhere. Word is the user's
own program with possibly unsaved documents open, so the script that drives it follows strict rules:
read-only open, no recent-files entry, close only its own document without saving, quit Word only if it was not
running before and has no documents open, and on a timeout stop only a Word process this run started, by its PID.
The programs get a copy under another name, never the file itself: a file the user has open would otherwise be their own
window, and closing it would lose what they had not saved.
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

CONVERTERS = ("auto", "libreoffice", "word", "none")
LIBREOFFICE_TIMEOUT = 180
WORD_TIMEOUT = 120

# The PowerShell script. Paths arrive as parameters, never inside this text.
WORD_SCRIPT = r'''param(
    [Parameter(Mandatory = $true)][string]$InPath,
    [Parameter(Mandatory = $true)][string]$OutPath,
    [string]$PidFile = ""
)
# Converts one DOCX to PDF with Word and leaves the user's Word as it was found.
$ErrorActionPreference = 'Stop'
$word = $null
$doc = $null
$alerts = $null
$weStarted = $false
$code = 0
# One start at a time on this computer: two at once would each see two new Words, and neither would know its own.
$gate = New-Object System.Threading.Mutex($false, 'Local\JobInTheBag.StartWord')
$held = $false
try {
    try { $held = $gate.WaitOne(60000) } catch { $held = $true }    # a run that was stopped had it: it is ours now
    $before = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    $word = New-Object -ComObject Word.Application
    # A WINWORD process that was not there before is one this run started. If Word handed us the user's running
    # instance there is no new process, and nothing here may quit it.
    $now = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
    $mine = @($now | Where-Object { $before -notcontains $_ })
    if ($mine.Count -gt 1) {    # the user opened Word in this same second: theirs was not started for automation
        $mine = @($mine | Where-Object { (Get-CimInstance Win32_Process -Filter "ProcessId=$_").CommandLine -like '*/Automation*' })
    }
    $weStarted = ($mine.Count -eq 1)
    if ($weStarted -and $PidFile) { Set-Content -LiteralPath $PidFile -Value $mine[0] -Encoding ascii }
    if ($held) { $gate.ReleaseMutex(); $held = $false }
    $alerts = $word.DisplayAlerts
    $word.DisplayAlerts = 0
    $m = [Type]::Missing
    $doc = $word.Documents.Open($InPath, $false, $true, $false, $m, $m, $false, $m, $m, $m, $m, $false)
    $doc.ExportAsFixedFormat($OutPath, 17, $false, 0, 0, 1, 1, 0, $true)     # $true: with the title
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    $code = 1
}
finally {
    if ($held) { $gate.ReleaseMutex() }
    if ($doc -ne $null) { try { $doc.Close([ref]0) } catch { } }
    if ($word -ne $null) {
        try {
            if ($alerts -ne $null) { $word.DisplayAlerts = $alerts }
            if ($weStarted -and $word.Documents.Count -eq 0) { $word.Quit([ref]0) }
        } catch { }
        [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    }
}
exit $code
'''


@dataclass
class Conversion:
    converter: str                      # "libreoffice", "word" or "none"
    pdf: Path | None = None
    note: str = ""
    tried: list[str] = field(default_factory=list)
    failed: bool = False                # a program was there, and could not do it


# ---------------------------------------------------------------- finding the programs

def find_libreoffice(which: Callable[[str], str | None] | None = None,
                     exists: Callable[[str], bool] | None = None,
                     env: dict[str, str] | None = None, platform: str | None = None) -> str | None:
    """soffice on PATH, or in the standard install folders of Windows, macOS and Linux."""
    which = which or shutil.which
    exists = exists or os.path.isfile
    env = os.environ if env is None else env
    platform = platform or sys.platform
    for name in ("soffice", "libreoffice"):
        found = which(name)
        if found:
            return found
    if platform == "win32":
        cands = [root.rstrip("\\") + "\\LibreOffice\\program\\soffice.exe"
                 for root in (env.get("ProgramFiles"), env.get("ProgramFiles(x86)"), env.get("LocalAppData")) if root]
    elif platform == "darwin":
        cands = ["/Applications/LibreOffice.app/Contents/MacOS/soffice"]
    else:
        cands = ["/usr/bin/soffice", "/usr/bin/libreoffice", "/usr/local/bin/soffice", "/usr/lib/libreoffice/program/soffice",
                 "/opt/libreoffice/program/soffice", "/snap/bin/libreoffice"]
    return next((c for c in cands if exists(c)), None)


def word_installed() -> bool:
    """Is Word registered as a COM server on this Windows machine?"""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            return True
    except OSError:
        return False


def find_word(which: Callable[[str], str | None] | None = None, platform: str | None = None,
              word_probe: Callable[[], bool] | None = None) -> str | None:
    """The PowerShell program that can drive Word, or None. Windows only: on a Mac use LibreOffice."""
    if (platform or sys.platform) != "win32":
        return None
    if not (word_probe or word_installed)():
        return None
    which = which or shutil.which
    return which("powershell") or which("powershell.exe")


def word_pids() -> set[int]:
    """PIDs of every running WINWORD process (Windows)."""
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq WINWORD.EXE", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {int(m.group(1)) for m in re.finditer(r'"WINWORD\.EXE","(\d+)"', out)}


# ---------------------------------------------------------------- converting

def _usable(pdf: Path) -> bool:
    return pdf.is_file() and pdf.stat().st_size > 0


def _libreoffice(exe: str, docx: Path, pdf: Path, runner: Callable[..., Any]) -> str:
    """Convert with a private, temporary LibreOffice profile. Returns "" on success, else why not."""
    with tempfile.TemporaryDirectory(prefix="jobinthebag-lo-", ignore_cleanup_errors=True) as profile:
        cmd = [exe, "--headless", "--norestore", "--nolockcheck", f"-env:UserInstallation={Path(profile).as_uri()}",
               "--convert-to", "pdf", "--outdir", str(pdf.parent), str(docx)]
        made = pdf.parent / (docx.stem + ".pdf")
        try:
            proc = runner(cmd, capture_output=True, text=True, timeout=LIBREOFFICE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return f"LibreOffice timed out after {LIBREOFFICE_TIMEOUT}s"
        except OSError as e:
            return f"could not start LibreOffice: {e}"
    if made != pdf and made.is_file():
        made.replace(pdf)
    if _usable(pdf):
        return ""
    return f"LibreOffice exited with code {getattr(proc, 'returncode', '?')} and wrote no PDF"


def _stop_started_word(pidfile: Path, runner: Callable[..., Any]) -> str:
    """After a timeout: stop the Word this run started, found by the PID the script saved. Never by name."""
    try:
        pid = int(pidfile.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return ""
    try:
        listing = runner(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         timeout=30)
        if "WINWORD.EXE" not in (getattr(listing, "stdout", "") or "").upper():
            return ""                                   # the PID is gone or reused by something else
        runner(["taskkill", "/PID", str(pid), "/F"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return f"; stopped the Word it had started (PID {pid})"


def _word(powershell: str, docx: Path, pdf: Path, runner: Callable[..., Any], timeout: int = WORD_TIMEOUT) -> str:
    with tempfile.TemporaryDirectory(prefix="jobinthebag-word-", ignore_cleanup_errors=True) as tmp:
        script, pidfile = Path(tmp) / "convert.ps1", Path(tmp) / "word.pid"
        script.write_text(WORD_SCRIPT, encoding="ascii")
        cmd = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
               "-InPath", str(docx), "-OutPath", str(pdf), "-PidFile", str(pidfile)]
        try:
            proc = runner(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"Word timed out after {timeout}s" + _stop_started_word(pidfile, runner)
        except OSError as e:
            return f"could not start PowerShell: {e}"
    if _usable(pdf):
        return ""
    err = (getattr(proc, "stderr", "") or "").strip().splitlines()
    return f"Word exited with code {getattr(proc, 'returncode', '?')} and wrote no PDF" + (f" ({err[0][:120]})" if err else "")


def _titled(docx: Path, copy: Path, title: str) -> None:
    """A copy with this title. A PDF without one, or with an old one, shows the wrong name at the top of a PDF viewer."""
    try:
        with zipfile.ZipFile(docx) as old, zipfile.ZipFile(copy, "w", zipfile.ZIP_DEFLATED) as new:
            for part in old.infolist():
                data = old.read(part)
                if part.filename == "docProps/core.xml":
                    text = re.sub(r"<dc:title\b[^>]*?(/>|>.*?</dc:title>)", "", data.decode("utf-8"), flags=re.S)
                    data = text.replace("</cp:coreProperties>", f"<dc:title>{escape(title)}</dc:title></cp:coreProperties>").encode("utf-8")
                new.writestr(part, data)
    except (zipfile.BadZipFile, UnicodeDecodeError):
        shutil.copyfile(docx, copy)


def _of_a_copy(program: Callable[..., str], exe: str, docx: Path, pdf: Path, runner: Callable[..., Any]) -> str:
    with tempfile.TemporaryDirectory(prefix="jobinthebag-docx-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp).resolve() / f"resume-{os.getpid()}-{secrets.token_hex(3)}.docx"
        try:
            _titled(docx, copy, pdf.stem)
        except OSError as e:
            return f"could not read {docx.name}: {e.strerror or e}"
        return program(exe, copy, pdf, runner)


def convert(docx: Path | str, pdf: Path | str, mode: str = "auto", runner: Callable[..., Any] | None = None,
            which: Callable[[str], str | None] | None = None, exists: Callable[[str], bool] | None = None,
            env: dict[str, str] | None = None, platform: str | None = None,
            word_probe: Callable[[], bool] | None = None) -> Conversion:
    """Make `pdf` from `docx`. `mode` is auto, libreoffice, word or none. Never raises for a missing program: the
    result's `converter` is "none", with the reasons in `tried` and `note`. `runner` replaces subprocess.run."""
    runner = runner or subprocess.run
    docx, pdf = Path(docx).resolve(), Path(pdf).resolve()
    res = Conversion("none")
    if mode == "none":
        res.note = "docx_converter is none"
        return res
    if pdf.exists():
        pdf.unlink()
    order = {"auto": ["libreoffice", "word"], "libreoffice": ["libreoffice"], "word": ["word"]}.get(mode, [])
    for name in order:
        if name == "libreoffice":
            exe = find_libreoffice(which, exists, env, platform)
            why = "LibreOffice not found" if not exe else _of_a_copy(_libreoffice, exe, docx, pdf, runner)
        else:
            exe = find_word(which, platform, word_probe)
            why = ("Word is not available (Windows with Word installed is needed)" if not exe
                   else _of_a_copy(_word, exe, docx, pdf, runner))
        if not why:
            res.converter, res.pdf = name, pdf
            return res
        res.tried.append(f"{name}: {why}")
        res.failed = res.failed or bool(exe)
    res.note = ("no DOCX converter worked (" + "; ".join(res.tried) + "). Install LibreOffice, or use Windows with Word.") \
        if res.tried else "no converter was tried"
    return res


# ---------------------------------------------------------------- fonts

def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def font_installed(name: str, installed: set[str]) -> bool:
    """Is a font family among the installed names? Style suffixes and file-name forms (DejaVuSans) still match."""
    want = _squash(name)
    return bool(want) and any(_squash(i).startswith(want) for i in installed)


def missing_fonts(names: list[str], embedded: set[str], installed: set[str]) -> list[str]:
    """Fonts the template names that are neither installed nor embedded in the file."""
    return [n for n in dict.fromkeys(names) if n not in embedded and not font_installed(n, installed)]


def parse_registry_font_names(value_names: list[str]) -> set[str]:
    return {re.sub(r"\s*\((?:TrueType|OpenType|All res)[^)]*\)\s*$", "", v, flags=re.I).strip().lower()
            for v in value_names}


def installed_fonts(platform: str | None = None, env: dict[str, str] | None = None,
                    runner: Callable[..., Any] | None = None) -> set[str]:
    """Names of installed fonts: the registry on Windows; fc-list, then the font folders, elsewhere."""
    platform = platform or sys.platform
    env = os.environ if env is None else env
    runner = runner or subprocess.run
    names: set[str] = set()
    if platform == "win32":
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                        count = winreg.QueryInfoKey(k)[1]
                        names |= parse_registry_font_names([winreg.EnumValue(k, i)[0] for i in range(count)])
                except OSError:
                    continue
        except ImportError:
            pass
        return names
    try:
        out = runner(["fc-list", ":", "family"], capture_output=True, text=True, timeout=30).stdout or ""
        for line in out.splitlines():
            names |= {f.strip().lower() for f in line.split(",") if f.strip()}
    except (OSError, subprocess.SubprocessError):
        pass
    home = Path(env.get("HOME") or Path.home())
    folders = [Path("/Library/Fonts"), Path("/System/Library/Fonts"), home / "Library" / "Fonts", Path("/usr/share/fonts"),
               Path("/usr/local/share/fonts"), home / ".fonts", home / ".local" / "share" / "fonts"]
    for folder in folders:
        if folder.is_dir():
            for _, _, files in os.walk(folder):
                names |= {Path(f).stem.lower() for f in files if f.lower().endswith((".ttf", ".otf", ".ttc"))}
    return names
