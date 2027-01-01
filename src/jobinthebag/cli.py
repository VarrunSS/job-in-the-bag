"""Command line: init, next, submit, skip, add, status, report, doctor, tailor, check, render, export,
template import, mark, unmark, opened, mark-stale, sync-plan, sync-apply, dashboard, profile, bullets, facts, stats, forget, demo, gaps."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from jobinthebag import (
    __version__,
    bulletedit,
    bullethelp,
    dashboard,
    db,
    demo,
    factsedit,
    forget,
    gaps,
    gapsedit,
    inboxsave,
    mydata,
    outcomes,
    profileedit,
    resumeedit,
    runlock,
    runner,
    runpage,
    runshow,
    setupedit,
    skillask,
    sourceedit,
    stats,
    workflow,
)
from jobinthebag.config import (
    bullets_path,
    db_path,
    get_home,
    inbox_dir,
    jd_dir,
    load_profile,
    out_dir,
    profile_path,
    track_docx_path,
    track_json_path,
    track_path,
    work_dir,
)
from jobinthebag.errors import JobInTheBagError
from jobinthebag.models import USER_STATUSES
from jobinthebag.resume import base as rbase
from jobinthebag.resume import docx_convert as rconvert
from jobinthebag.resume import docx_template as rtemplate
from jobinthebag.resume import model as rmodel
from jobinthebag.resume import render as rrender
from jobinthebag.resume.validate import validate_profile_data
from jobinthebag.sources.reed import read_key


def _read_text(path: str) -> str:
    """The text of a file, or of standard input for "-", which has no length limit as a command line has."""
    try:
        if path == "-":
            return sys.stdin.buffer.read().decode("utf-8-sig")
        return Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise JobInTheBagError(f"cannot read {path}: {e.strerror or e}") from e


def cmd_init(args: argparse.Namespace) -> int:
    home = get_home()
    setupedit.create(home)
    print(f"created {home}")
    print(f"edit {profile_path(home)} and the files in {home / 'tracks'}, then run `jobinthebag doctor`")
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    home = get_home()
    action = workflow.next_action(home, driver=runlock.check_driver(home, os.environ))
    if args.json:
        print(json.dumps(action, ensure_ascii=False))
    elif action["action"] == "done":
        print("done")
    else:
        print(f"action: {action['action']} (id {action['id']})")
        print(json.dumps(action, ensure_ascii=False, indent=2))
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    runlock.check_driver(get_home(), os.environ)
    raw = _read_text(args.file) if args.file else args.json
    try:
        result = json.loads(raw)
    except ValueError as e:
        raise JobInTheBagError(f"result is not valid JSON: {e}") from e
    print(workflow.submit(get_home(), args.action_id, result, accept_data_change=args.accept_data_change))
    return 0


def cmd_skip(args: argparse.Namespace) -> int:
    runlock.check_driver(get_home(), os.environ)
    print(workflow.skip(get_home(), args.action_id))
    return 0


def cmd_inbox_save(args: argparse.Namespace) -> int:
    print(inboxsave.save_all(get_home(), args.pairs))
    return 0


def cmd_run_start(args: argparse.Namespace) -> int:
    print(runner.start(get_home(), args.allow, args.take_over, since=args.since))
    return 0


def cmd_run_since(args: argparse.Namespace) -> int:
    print(workflow.set_look_back(get_home(), args.date, db.utcnow()))
    return 0


def cmd_run_stop(args: argparse.Namespace) -> int:
    print(runner.stop(get_home()))
    return 0


def cmd_run_show(args: argparse.Namespace) -> int:
    info = runshow.show(get_home(), db.utcnow(), args.seen, args.check)
    if args.app:
        info = {"version": 1, "allow": runner.ALLOW_VERSION, **{k: info[k] for k in ("state", "run", "started", "moved", "ready", "watcher_lost")}, "html": runpage.card(info)}
    print(json.dumps(info))
    return 0


def cmd_run_pages(args: argparse.Namespace) -> int:
    print(workflow.request_pages(get_home()))
    return 0


def cmd_run_watch(args: argparse.Namespace) -> int:
    return runner.watch(get_home())


def cmd_add(args: argparse.Namespace) -> int:
    jd = None
    if args.jd_file:
        jd = _read_text(args.jd_file)
    elif args.jd_text is not None:
        jd = sys.stdin.read() if args.jd_text == "-" else args.jd_text
    if jd is not None and not jd.strip():
        raise JobInTheBagError("the JD is empty")
    print(workflow.add_manual(get_home(), url=args.url or "", company=args.company or "",
                              role=args.role or "", location=args.location or "", jd_text=jd,
                              key=args.key or ""))
    return 0


def cmd_describe(args: argparse.Namespace) -> int:
    home = get_home()
    print(workflow.describe(home, args.key, sys.stdin.read()))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    conn = db.connect(db_path(get_home()))
    try:
        sql, params = "SELECT * FROM jobs", []
        if args.status:
            sql += " WHERE status = ?"
            params.append(args.status)
        rows = conn.execute(sql + " ORDER BY updated_at DESC, key LIMIT ?", [*params, args.limit]).fetchall()
        if not rows:
            print("no jobs")
            return 0
        width = max(len(r["key"]) for r in rows)      # never cut: other commands need the whole key
        print(f"{'key':<{width}} {'status':<12} {'score':>5}  {'company':<22} {'role':<40} reason")
        for r in rows:
            score = "" if r["score"] is None else f"{r['score']:g}"
            print(f"{r['key']:<{width}} {r['status']:<12} {score:>5}  {r['company'][:22]:<22} "
                  f"{r['role'][:40]:<40} {r['reason'][:60]}")
        if not args.status:
            counts = conn.execute("SELECT status, COUNT(*) n FROM jobs GROUP BY status ORDER BY n DESC")
            print("\n" + ", ".join(f"{c['status']} {c['n']}" for c in counts))
    finally:
        conn.close()
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    text = workflow.last_report(get_home())
    print(text if text else "no report yet; run `jobinthebag next` first")
    return 0


def cmd_tailor(args: argparse.Namespace) -> int:
    print(workflow.request_tailor(get_home(), args.key))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    rep = workflow.check_job(get_home(), args.key, plan_file=args.plan, track_name=args.track)
    print("\n".join(rep.lines()))
    return 0 if rep.passed else 1


def cmd_render(args: argparse.Namespace) -> int:
    res, rep = workflow.render_job(get_home(), args.key, plan_file=args.plan, track_name=args.track)
    if res.html_path:
        print(f"html: {res.html_path}")
    if res.docx_path:
        print(f"docx: {res.docx_path}")
    if res.pdf_path:
        print(f"pdf: {res.pdf_path} (renderer {res.renderer}, {res.pages or '?'} page(s)"
              + ("" if res.pages or not res.docx_path else ", page count not readable: the length check is an estimate")
              + ")")
        if res.note:
            print(f"note: {res.note}")
    else:
        print(f"pdf: none. {res.note}")
    if not rep.passed:
        print(f"note: the check has {len(rep.fails)} FAIL(s); run `jobinthebag check {args.key}` before sending this")
    for w in rep.warns:
        print(f"warn: {w.as_text()}")
    for line in res.says:
        print(line)
    return 0


def cmd_word(args: argparse.Namespace) -> int:
    home = get_home()
    path, made = workflow.word_file(home, args.key)
    print(json.dumps({"path": path.relative_to(out_dir(home)).as_posix(), "made": made}) if args.json else str(path))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    print(workflow.export_job(get_home(), args.key, force=args.force))
    return 0


def cmd_template_import(args: argparse.Namespace) -> int:
    home = get_home()
    profile = load_profile(home)
    wanted = args.track.strip().lower()
    tr = next((t for t in profile.tracks if t.name.lower() == wanted), None)
    if tr is None:
        raise JobInTheBagError(f"no track {args.track!r}; the tracks are " + ", ".join(t.name for t in profile.tracks))
    source = Path(args.file)
    if not source.is_file():
        raise JobInTheBagError(f"cannot read {source}: no such file")
    dest = track_docx_path(home, tr)
    if dest.is_file() and rtemplate.sha256_file(dest) != rtemplate.sha256_file(source) and not args.yes:
        print(f"track {tr.name} already has a template ({dest}). Add --yes to replace it.")
        return 1
    bank = rmodel.load_bullets(bullets_path(home))
    track = rbase.fill(rmodel.load_track(track_json_path(home, tr)), bank, hidden=True)
    analysis = rtemplate.import_template(source, dest, track, bank, tr.name)
    print(f"template import: {source.name} for track {tr.name}")
    print("\n".join(analysis.lines()))
    if analysis.errors:
        print("Nothing was imported and no map was written. Fix the DOCX (or the track) and run it again.")
        return 1
    print(f"imported: {dest}\nmap: {rtemplate.map_path(dest)}\nYour original file was not touched. "
          f"Run `jobinthebag render KEY` on a job to see the result.")
    if profile.render.template != "auto":
        print("To use it, choose My imported layout under Resume look in Preferences, or set `template = \"auto\"` in [render].")
    return 0


def _refresh_dashboard(home: Path) -> None:
    """Best effort: a failure prints one warning and never fails the command that called it."""
    warning = dashboard.refresh(home)
    if warning:
        print(warning)


def cmd_dashboard(args: argparse.Namespace) -> int:
    if args.app:   # for the desktop app: the page as JSON on stdout, no file written
        print(json.dumps(dashboard.app_payload(get_home(), view=args.view), ensure_ascii=True))
        return 0
    if args.view != "jobs":
        raise JobInTheBagError("--view works only with --app")
    print(f"dashboard: {dashboard.write(get_home())}")
    return 0


def _base_and_changes(args: argparse.Namespace, command: str) -> tuple:
    data = _json_arg(args)
    if not isinstance(data, dict) or set(data) != {"base", "changes"}:
        raise JobInTheBagError(f'expected {{"base": "...", "changes": {{...}}}}; `jobinthebag {command} show` prints the base')
    return data["base"], data["changes"]


def cmd_profile_show(args: argparse.Namespace) -> int:
    print(json.dumps(profileedit.current(get_home()), ensure_ascii=True))
    return 0


def cmd_profile_set(args: argparse.Namespace) -> int:
    home = get_home()
    print(profileedit.save(home, *_base_and_changes(args, "profile"), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_profile_look(args: argparse.Namespace) -> int:
    print(json.dumps(profileedit.read_look(get_home(), _json_arg(args)), ensure_ascii=True))
    return 0


def cmd_profile_source(args: argparse.Namespace) -> int:
    print(json.dumps(sourceedit.ask(get_home(), _json_arg(args)), ensure_ascii=True))
    return 0


def cmd_profile_undo(args: argparse.Namespace) -> int:
    home = get_home()
    print(profileedit.undo(home, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_setup_show(args: argparse.Namespace) -> int:
    print(json.dumps(setupedit.current(get_home()), ensure_ascii=True))
    return 0


def cmd_setup_docx(args: argparse.Namespace) -> int:
    print(json.dumps(setupedit.read_docx(_json_arg(args)), ensure_ascii=True))
    return 0


def cmd_setup_draft(args: argparse.Namespace) -> int:
    print(json.dumps(setupedit.draft(_json_arg(args)), ensure_ascii=True))
    return 0


def cmd_setup_keep(args: argparse.Namespace) -> int:
    setupedit.keep(get_home(), _json_arg(args))
    return 0


def cmd_setup_set(args: argparse.Namespace) -> int:
    home = get_home()
    print(setupedit.save(home, *_base_and_changes(args, "setup"), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_data_show(args: argparse.Namespace) -> int:
    print(json.dumps(mydata.current(get_home(), db.utcnow()), ensure_ascii=True))
    return 0


def cmd_data_clear(args: argparse.Namespace) -> int:
    home = get_home()
    if not args.yes:
        now = mydata.current(home, db.utcnow())
        alone = mydata.start_over(home) if args.what == "resume" else None
        print("would move to a backup: " + (", ".join(alone["holds"] if alone else now["clear"][args.what]) or "nothing"))
        if alone and alone["ready"]:
            print(f"{alone['ready']} tailored {'resume is' if alone['ready'] == 1 else 'resumes are'} ready but not exported; export first, or tailor again afterwards")
        if alone and alone["why"]:
            print(f"cannot do it: {alone['why']}")
        for path in now["outside"]:
            print(f"stays, as it is outside the profile folder: {path}")
        print("nothing was changed; run again with --yes to clear it")
        return 1
    print(mydata.clear(home, args.what, db.utcnow()))
    return 0


def cmd_data_restore(args: argparse.Namespace) -> int:
    home = get_home()
    print(mydata.restore(home, args.id, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_data_delete(args: argparse.Namespace) -> int:
    if not args.yes:
        print("this cannot be undone; run again with --yes to delete the backup")
        return 1
    print(mydata.delete(get_home(), args.id))
    return 0


def cmd_facts_show(args: argparse.Namespace) -> int:
    print(json.dumps(factsedit.current(get_home()), ensure_ascii=True))
    return 0


def cmd_facts_set(args: argparse.Namespace) -> int:
    print(factsedit.save(get_home(), *_base_and_changes(args, "facts"), db.utcnow()))
    return 0


def cmd_facts_undo(args: argparse.Namespace) -> int:
    print(factsedit.undo(get_home(), db.utcnow()))
    return 0


def cmd_resume_show(args: argparse.Namespace) -> int:
    print(json.dumps(resumeedit.current(get_home()), ensure_ascii=True))
    return 0


def cmd_resume_set(args: argparse.Namespace) -> int:
    home = get_home()
    print(resumeedit.save(home, *_base_and_changes(args, "resume"), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_resume_undo(args: argparse.Namespace) -> int:
    home = get_home()
    print(resumeedit.undo(home, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_bullets_show(args: argparse.Namespace) -> int:
    print(json.dumps(bulletedit.current(get_home()), ensure_ascii=True))
    return 0


def cmd_bullets_set(args: argparse.Namespace) -> int:
    print(bulletedit.save(get_home(), *_base_and_changes(args, "bullets"), db.utcnow()))
    return 0


def cmd_bullets_prompt(args: argparse.Namespace) -> int:
    print(json.dumps({"prompt": bullethelp.prompt(get_home(), _json_arg(args))}, ensure_ascii=True))
    return 0


def cmd_bullets_drafts(args: argparse.Namespace) -> int:
    print(json.dumps(bullethelp.drafts(get_home(), _json_arg(args)), ensure_ascii=True))
    return 0


def cmd_bullets_undo(args: argparse.Namespace) -> int:
    print(bulletedit.undo(get_home(), db.utcnow()))
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    home = get_home()
    print("\n".join(outcomes.mark(home, args.key, args.status, args.date, args.note or "")))
    _refresh_dashboard(home)
    return 0


def cmd_unmark(args: argparse.Namespace) -> int:
    home = get_home()
    print("\n".join(outcomes.unmark(home, args.keys)))
    _refresh_dashboard(home)
    return 0


def cmd_opened(args: argparse.Namespace) -> int:
    home = get_home()
    print(outcomes.opened(home, args.key))
    _refresh_dashboard(home)
    return 0


def cmd_mark_stale(args: argparse.Namespace) -> int:
    home = get_home()
    print("\n".join(outcomes.mark_stale(home, args.days)))
    _refresh_dashboard(home)
    return 0


def cmd_sync_plan(args: argparse.Namespace) -> int:
    print(json.dumps(outcomes.sync_plan(get_home(), args.days), ensure_ascii=False, indent=2))
    return 0


def cmd_sync_apply(args: argparse.Namespace) -> int:
    try:
        items = json.loads(_read_text(args.file))
    except ValueError as e:
        raise JobInTheBagError(f"{args.file} is not valid JSON: {e}") from e
    home = get_home()
    print("\n".join(outcomes.sync_apply(home, items, force=args.force)))
    _refresh_dashboard(home)
    return 0


def _json_arg(args: argparse.Namespace):
    text = args.json if args.json is not None else _read_text(args.file)
    try:
        return json.loads(text)
    except ValueError as e:
        raise JobInTheBagError(f"not valid JSON: {e}") from e


def cmd_gaps_list(args: argparse.Namespace) -> int:
    data = gaps.overview(get_home(), db.utcnow(), args.all)
    print(json.dumps(data, ensure_ascii=False, indent=2) if args.as_json else gaps.render_overview(data))
    return 0


def cmd_gaps_tag(args: argparse.Namespace) -> int:
    home = get_home()
    print(gaps.tag_now(home, _json_arg(args), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_retopic(args: argparse.Namespace) -> int:
    home = get_home()
    print(gaps.retopic_now(home, args.old, args.new, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_answer(args: argparse.Namespace) -> int:
    home = get_home()
    print(gaps.answer(home, args.topic, _json_arg(args), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_show(args: argparse.Namespace) -> int:
    print(json.dumps(gapsedit.current(get_home(), db.utcnow()), ensure_ascii=True))
    return 0


def cmd_gaps_set(args: argparse.Namespace) -> int:
    home = get_home()
    print(gapsedit.save(home, *_base_and_changes(args, "gaps"), db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_undo(args: argparse.Namespace) -> int:
    home = get_home()
    print(gapsedit.undo(home, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_done(args: argparse.Namespace) -> int:
    home = get_home()
    print(gaps.done(home, db.utcnow()))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_later(args: argparse.Namespace) -> int:
    home = get_home()
    print(gaps.later(home))
    _refresh_dashboard(home)
    return 0


def cmd_gaps_due(args: argparse.Namespace) -> int:
    d = gaps.due_now(get_home(), db.utcnow())
    print(json.dumps(d) if args.as_json else
          (f"due: {d['topics']} topic(s) from {d['jobs']} job(s)" if d["due"] else
           f"not due ({d['topics']} topic(s) open)"))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    data = stats.compute(get_home(), stats.parse_since(args.since))
    print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else stats.render_text(data))
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    home = get_home()
    print(workflow.restore(home, args.key))
    _refresh_dashboard(home)
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    home = get_home()
    print(workflow.remove(home, args.key))
    _refresh_dashboard(home)
    return 0


def cmd_unremove(args: argparse.Namespace) -> int:
    home = get_home()
    print(workflow.unremove(home, args.key))
    _refresh_dashboard(home)
    return 0


def cmd_forget(args: argparse.Namespace) -> int:
    home = get_home()
    done, lines = forget.forget_job(home, args.key, yes=args.yes)
    print("\n".join(lines))
    if args.yes:
        _refresh_dashboard(home)
    return 0 if done else 1


def cmd_demo(args: argparse.Namespace) -> int:
    demo.run(keep=args.keep)
    return 0


def cmd_validate_profile_data(args: argparse.Namespace) -> int:
    bad = 0
    for level, msg in validate_profile_data(get_home()):
        bad += level == "FAIL"
        print(f"{level:<4} {msg}")
    print("RESULT: " + ("FAIL" if bad else "PASS"))
    return 1 if bad else 0


def cmd_doctor(args: argparse.Namespace) -> int:
    home = get_home()
    bad = 0

    def line(level: str, msg: str) -> None:
        nonlocal bad
        bad += level == "FAIL"
        print(f"{level:<4} {msg}")

    v = sys.version_info
    line("ok" if v >= (3, 11) else "FAIL", f"Python {v.major}.{v.minor}.{v.micro} (3.11 or newer needed)")
    line("ok" if home.is_dir() else "FAIL", f"home folder {home}")
    profile = None
    try:
        profile = load_profile(home)
        line("ok", f"profile {profile_path(home)}")
        for w in profile.warnings:
            line("warn", w)
    except JobInTheBagError as e:
        line("FAIL", str(e))
    if profile:
        for t in profile.tracks:
            p = track_path(home, t)
            empty = p.is_file() and p.read_bytes().strip() == setupedit.placeholder(t.name).strip().encode()
            line("ok" if p.is_file() and not empty else "warn",
                 f"track {t.name} resume {p}" + (" still holds only the example line; add your resume" if empty else ""))
    try:
        conn = db.connect(db_path(home)) if home.is_dir() else None
        if conn:
            line("ok", f"database {db_path(home)} (schema version {db.schema_version(conn)})")
            conn.close()
    except Exception as e:
        line("FAIL", f"database: {e}")
    chromium, typst = rrender.find_chromium(), rrender.find_typst()
    line("ok" if chromium or typst else "warn",
         "PDF renderer: " + (f"browser {chromium}" if chromium else f"typst {typst}" if typst
                             else "none found (resumes stay HTML; install Chrome, Edge or typst)"))
    _doctor_docx(home, profile, line)
    if profile:
        chain = profile.jd.chain
        line("ok" if chain else "warn", "JD chain: " + (", ".join(chain) if chain
                                                        else "empty (every email-only job needs a pasted JD)"))
    for d in (jd_dir(home), inbox_dir(home), work_dir(home)):
        line("ok" if d.is_dir() else "warn", f"folder {d}")
    em = profile.sources.get("email_alerts") if profile else None
    if em and em.get("enabled", True) and em.get("mode") == "imap":
        env = em.get("imap_password_env", "")
        host, folder = em.get("imap_host", "imap.gmail.com"), em.get("imap_folder", "INBOX")
        line("ok", f"mail: read-only IMAP, host {host}, folder {folder}")
        line("ok" if os.environ.get(env) else "FAIL",
             f"IMAP password variable {env} is " + ("set" if os.environ.get(env) else "not set"))
    if profile and sourceedit.value(profile, "reed_on"):
        line("ok" if read_key(home) else "warn", "Reed key " + ("saved" if read_key(home) else "missing: add it in the app under Preferences, Job sources"))
    try:
        import jobinthebag.sources  # noqa: F401
        line("ok", "sources available")
    except ImportError as e:
        line("warn", f"sources not importable: {e}")
    return 1 if bad else 0


def _doctor_docx(home: Path, profile, line) -> None:
    """DOCX converter, and for each track with a template: that it still matches its map and its fonts are installed."""
    lo, word = rconvert.find_libreoffice(), rconvert.find_word()
    found = f"LibreOffice {lo}" if lo else "Word (Windows PowerShell)" if word else ""
    line("ok" if found else "warn",
         "DOCX converter: " + (found if found else "none found (a PDF cannot include changes you make in a resume's "
                                                    "Word file; install LibreOffice, or use Windows with Word)"))
    if not profile:
        return
    installed = None
    for t in profile.tracks:
        docx = track_docx_path(home, t)
        if not rtemplate.map_path(docx).is_file():
            continue
        try:
            tpl = rtemplate.load_template(docx)
        except JobInTheBagError as e:
            line("warn", f"template track {t.name}: {e}")
            continue
        line("ok", f"template track {t.name}: {docx.name} ({len(tpl.fixed_lines())} fixed lines)")
        names, embedded = rtemplate.docx_fonts(docx)
        installed = rconvert.installed_fonts() if installed is None else installed
        if not installed:
            continue
        for font in rconvert.missing_fonts(names, embedded, installed):
            line("warn", f"template track {t.name}: font {font} is not installed on this computer, so the PDF will "
                         f"use another font")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jobinthebag", description="Job-search pipeline. It never applies for you.")
    p.add_argument("--version", action="version", version=f"JobInTheBag {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create the profile folder from the example profile").set_defaults(func=cmd_init)
    s = sub.add_parser("next", help="do the automatic steps and print the next action")
    s.add_argument("--json", action="store_true", help="print the action as one line of JSON")
    s.set_defaults(func=cmd_next)
    s = sub.add_parser("submit", help="submit the result of an action", allow_abbrev=False)
    s.add_argument("action_id", type=int)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--file", help="JSON file with the result")
    g.add_argument("--json", help="the result as a JSON string")
    s.add_argument("--accept-data-change", action="store_true",
                   help="take facts.toml, bullets.toml, the track or profile.toml as they are now, when they "
                        "changed while the action was open (check them first; only you should use this)")
    s.set_defaults(func=cmd_submit)
    s = sub.add_parser("skip", help="close an action without a result")
    s.add_argument("action_id", type=int)
    s.set_defaults(func=cmd_skip)
    g = sub.add_parser("inbox", help="save an alert email for the next step to read, as the scout's mail helper does")
    isub = g.add_subparsers(dest="inbox_command", required=True)
    s = isub.add_parser("save", help="save emails that Claude Code kept as tool results")
    s.add_argument("pairs", nargs="+", metavar="FILE ID", help="a file and the email's message id, then the next file and id")
    s.set_defaults(func=cmd_inbox_save)
    g = sub.add_parser("run", help="run the scout in the background, as the desktop app does")
    rusub = g.add_subparsers(dest="run_command", required=True)
    s = rusub.add_parser("start", help="start the scout, or go on with the run that was stopped")
    s.add_argument("--allow", type=int, metavar="N", help="you agree to what version N of the permission list lets the scout do")
    s.add_argument("--take-over", action="store_true", help="go on with a run that a Claude chat left")
    s.add_argument("--since", default="", metavar="DATE", help="look back to this day, YYYY-MM-DD, for this run")
    s.set_defaults(func=cmd_run_start)
    s = rusub.add_parser("since", help="let the next run look further back than the last one, 30 days at most")
    s.add_argument("date", help="YYYY-MM-DD, or off to look back as usual")
    s.set_defaults(func=cmd_run_since)
    rusub.add_parser("stop", help="stop the scout; it can go on later").set_defaults(func=cmd_run_stop)
    s = rusub.add_parser("show", help="print how the run is going as JSON; changes nothing")
    s.add_argument("--app", action="store_true", help="print the card of the dashboard app")
    s.add_argument("--seen", default="", metavar="WHEN", help="when the run started whose result you closed")
    s.add_argument("--check", action="store_true", help="also ask Claude whether it is signed in")
    s.set_defaults(func=cmd_run_show)
    rusub.add_parser("pages", help="let the next scout in a Claude chat read the waiting job pages, and nothing else").set_defaults(func=cmd_run_pages)
    rusub.add_parser("watch", help="for `run start` only").set_defaults(func=cmd_run_watch)
    s = sub.add_parser("add", help="add a job by hand, or paste a JD for a needs_jd job")
    s.add_argument("--url")
    s.add_argument("--company")
    s.add_argument("--role")
    s.add_argument("--location")
    s.add_argument("--key", help="an existing job key (for pasting a JD)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--jd-file")
    g.add_argument("--jd-text", help="the JD text, or - to read it from stdin")
    s.set_defaults(func=cmd_add)
    s = sub.add_parser("describe", help="save the description of a waiting job, read from stdin")
    s.add_argument("key")
    s.set_defaults(func=cmd_describe)
    s = sub.add_parser("status", help="list jobs")
    s.add_argument("--status")
    s.add_argument("--limit", type=int, default=100)
    s.set_defaults(func=cmd_status)
    s = sub.add_parser("tailor", help="queue a manual tailor for a job (outside the per-run cap)")
    s.add_argument("key")
    s.set_defaults(func=cmd_tailor)
    s = sub.add_parser("check", help="run the honesty, keyword and length checks on a job's plan")
    s.add_argument("key")
    s.add_argument("--plan", help="use this plan file (copied to the job's work folder)")
    s.add_argument("--track", help="track name, when the job has none")
    s.set_defaults(func=cmd_check)
    s = sub.add_parser("render", help="write a job's resume as a Word file and a PDF into <home>/out/<YYYY-MM>/<Company> - <Role> (<key>)/")
    s.add_argument("key")
    s.add_argument("--plan")
    s.add_argument("--track")
    s.set_defaults(func=cmd_render)
    s = sub.add_parser("word", help="say where a tailored job's Word file is, and make it if it is not there yet")
    s.add_argument("key")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_word)
    s = sub.add_parser("export", help="make the PDF of a ready job from its Word file, with your changes, and set it to exported")
    s.add_argument("key")
    s.add_argument("--force", action="store_true", help="export a job that is not ready, if its check passes")
    s.set_defaults(func=cmd_export)
    s = sub.add_parser("template", help="use your own DOCX resume as the look of a track's resumes")
    tsub = s.add_subparsers(dest="template_command", required=True)
    s = tsub.add_parser("import", help="read a DOCX resume, report how its lines map to a track, and keep it as the template")
    s.add_argument("file", help="your resume as a .docx (Google Docs: File, Download, Microsoft Word)")
    s.add_argument("--track", required=True, help="the track this DOCX is the look of")
    s.add_argument("--yes", action="store_true", help="replace an existing template of this track")
    s.set_defaults(func=cmd_template_import)
    s = sub.add_parser("mark", help="record an outcome you report (applied, replied, interview, ...)")
    s.add_argument("key")
    s.add_argument("status", choices=USER_STATUSES)
    s.add_argument("--date", help="YYYY-MM-DD (default today); for applied this is the applied date")
    s.add_argument("--note", help="free text kept in the job's history")
    s.set_defaults(func=cmd_mark)
    s = sub.add_parser("unmark", help="take back the last mark on one or more jobs")
    s.add_argument("keys", nargs="+", metavar="KEY")
    s.set_defaults(func=cmd_unmark)
    s = sub.add_parser("opened", help="remember that you opened a posting to apply (the app does this)")
    s.add_argument("key")
    s.set_defaults(func=cmd_opened)
    s = sub.add_parser("mark-stale", help="set no-reply on applied jobs older than N days with no outcome")
    s.add_argument("--days", type=int, default=21)
    s.set_defaults(func=cmd_mark_stale)
    s = sub.add_parser("sync-plan", help="print JSON for Claude: a mail query and the open applications")
    s.add_argument("--days", type=int, default=30)
    s.set_defaults(func=cmd_sync_plan)
    s = sub.add_parser("sync-apply", help="apply status updates Claude found in mail")
    s.add_argument("--file", required=True, help='JSON: {"updates": [{"key","status","evidence"}], "receipts": [{"company","role","date","evidence"}]} (a bare list means updates)')
    s.add_argument("--force", action="store_true", help="allow a job to move backwards")
    s.set_defaults(func=cmd_sync_apply)
    s = sub.add_parser("dashboard", help="write one offline HTML page of every job and what needs you (out/dashboard.html)")
    s.add_argument("--app", action="store_true", help="print the page for the desktop app as JSON instead")
    s.add_argument("--view", choices=(*dashboard.APP_VIEWS, "setup"), default="jobs", help="with --app: which tab to print")
    s.set_defaults(func=cmd_dashboard)
    g = sub.add_parser("profile", help="read or change your search preferences, as the desktop app does")
    psub = g.add_subparsers(dest="profile_command", required=True)
    psub.add_parser("show", help="print the preferences as JSON").set_defaults(func=cmd_profile_show)
    s = psub.add_parser("set", help='change some: {"base": "<from show>", "changes": {"tailor": 75}}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_profile_set)
    s = psub.add_parser("look", help='print the look of a Word file, without keeping either: {"docx": "<base64>", "name": "CV.docx"}')
    s.add_argument("--file", required=True)
    s.set_defaults(func=cmd_profile_look, json=None)
    s = psub.add_parser("source", help='look at a company board {"board": "<link>"}, save or remove the Reed key {"key": ""}, or test searches {"try": {...}}')
    s.add_argument("--file", required=True)      # never as an argument: a key would show in the list of processes
    s.set_defaults(func=cmd_profile_source, json=None)
    psub.add_parser("undo", help="put back the profile as it was before the last save").set_defaults(func=cmd_profile_undo)
    g = sub.add_parser("setup", help="the first-time setup steps, as the desktop app does them")
    ssub = g.add_subparsers(dest="setup_command", required=True)
    ssub.add_parser("show", help="print which steps are done as JSON").set_defaults(func=cmd_setup_show)
    for name, func, about in (
            ("docx", cmd_setup_docx, 'print the text of a Word file: {"docx": "<base64>"}'),
            ("draft", cmd_setup_draft, 'check what Claude read against the resume: {"text": "...", "answer": {...}}'),
            ("keep", cmd_setup_keep, "remember how far the review of the resume is"),
            ("set", cmd_setup_set, 'finish one step: {"base": "", "changes": {"create": {...}}}, or "resume" or "sources"')):
        s = ssub.add_parser(name, help=about)
        x = s.add_mutually_exclusive_group(required=True)
        x.add_argument("--json")
        x.add_argument("--file", help="a file, or - for standard input")
        s.set_defaults(func=func)
    g = sub.add_parser("data", help="clear your profile or everything, and the backups that bring it back")
    dsub = g.add_subparsers(dest="data_command", required=True)
    dsub.add_parser("show", help="print what a clear would take, and the backups, as JSON").set_defaults(func=cmd_data_show)
    s = dsub.add_parser("clear", help="move your profile, your resume alone, or everything, into a backup")
    s.add_argument("what", choices=tuple(mydata.KINDS))
    s.add_argument("--yes", action="store_true", help="do it; without this nothing changes")
    s.set_defaults(func=cmd_data_clear)
    s = dsub.add_parser("restore", help="put a backup back; what is there now goes into a new backup")
    s.add_argument("id")
    s.set_defaults(func=cmd_data_restore)
    s = dsub.add_parser("delete", help="delete a backup for good")
    s.add_argument("id")
    s.add_argument("--yes", action="store_true", help="do it; without this nothing changes")
    s.set_defaults(func=cmd_data_delete)
    g = sub.add_parser("resume", help="read or change your main resume, as the desktop app does")
    rsub = g.add_subparsers(dest="resume_command", required=True)
    rsub.add_parser("show", help="print the main resume as JSON").set_defaults(func=cmd_resume_show)
    s = rsub.add_parser("set", help='make one change: {"base": "<from show>", "changes": {"headline": "<text>"}}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_resume_set)
    rsub.add_parser("undo", help="put the main resume back as it was before the last save").set_defaults(func=cmd_resume_undo)
    g = sub.add_parser("bullets", help="read or change your bullet bank, as the desktop app does")
    bsub = g.add_subparsers(dest="bullets_command", required=True)
    bsub.add_parser("show", help="print the bullets as JSON").set_defaults(func=cmd_bullets_show)
    s = bsub.add_parser("set", help='add, edit or delete one: {"base": "<from show>", "changes": {"delete": "<id>"}}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_bullets_set)
    for name, func, about in (
            ("prompt", cmd_bullets_prompt, "print what to ask Claude to turn notes into a bullet; asks nothing itself"),
            ("drafts", cmd_bullets_drafts, 'check what Claude wrote against the notes: {"about": {...}, "answer": {...}}')):
        s = bsub.add_parser(name, help=about)
        x = s.add_mutually_exclusive_group(required=True)
        x.add_argument("--json")
        x.add_argument("--file", help="a file, or - for standard input")
        s.set_defaults(func=func)
    bsub.add_parser("undo", help="put back the bullets as they were before the last save").set_defaults(func=cmd_bullets_undo)
    g = sub.add_parser("facts", help="read or change your facts, as the desktop app does")
    fsub = g.add_subparsers(dest="facts_command", required=True)
    fsub.add_parser("show", help="print the facts as JSON").set_defaults(func=cmd_facts_show)
    s = fsub.add_parser("set", help='make one change: {"base": "<from show>", "changes": {"delete_skill": "<name>"}}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_facts_set)
    fsub.add_parser("undo", help="put back the facts as they were before the last save").set_defaults(func=cmd_facts_undo)
    s = sub.add_parser("stats", help="response and interview rates, funnel counts and threshold suggestions")
    s.add_argument("--since", help="YYYY-MM-DD: applications on or after this date, jobs found on or after it")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_stats)
    s = sub.add_parser("restore", help="bring back a filtered-out job: scored next run, or waits for its JD")
    s.add_argument("key")
    s.set_defaults(func=cmd_restore)
    s = sub.add_parser("remove", help="soft delete a job: kept, but runs, counts and stats leave it out")
    s.add_argument("key")
    s.set_defaults(func=cmd_remove)
    s = sub.add_parser("unremove", help="undo jobinthebag remove")
    s.add_argument("key")
    s.set_defaults(func=cmd_unremove)
    s = sub.add_parser("forget", help="delete a job and the data and files kept for it")
    s.add_argument("key")
    s.add_argument("--yes", action="store_true", help="delete; without it, only list what would be deleted")
    s.set_defaults(func=cmd_forget)
    s = sub.add_parser("demo", help="run a full offline demo in a temporary folder")
    s.add_argument("--keep", action="store_true", help="keep the temporary folder and print its path")
    s.set_defaults(func=cmd_demo)
    sub.add_parser("validate-profile-data", help="check the tracks JSON, bullets.toml and facts.toml").set_defaults(
        func=cmd_validate_profile_data)
    g = sub.add_parser("gaps", help="the gap interview: topics from the critic's gaps, and your answers")
    gsub = g.add_subparsers(dest="gaps_command", required=True)
    s = gsub.add_parser("list", help="gap topics to ask (reads saved critiques first)")
    s.add_argument("--all", action="store_true", help="also topics already answered yes or no")
    s.add_argument("--json", dest="as_json", action="store_true")
    s.set_defaults(func=cmd_gaps_list)
    s = gsub.add_parser("tag", help='give untagged gaps a topic: {"<gap id>": "<topic>", ...}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_gaps_tag)
    s = gsub.add_parser("retopic", help="move every gap of one topic to another (merges them)")
    s.add_argument("old")
    s.add_argument("new")
    s.set_defaults(func=cmd_gaps_retopic)
    s = gsub.add_parser("answer", help="record an answer for a topic: yes (with skill and bullets), no or skip")
    s.add_argument("topic")
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_gaps_answer)
    gsub.add_parser("show", help="print the waiting topics as JSON, as the desktop app reads them").set_defaults(
        func=cmd_gaps_show)
    s = gsub.add_parser("set", help='answer one as the app does: {"base": "<from show>", "changes": {"topic": "<key>", '
                                    '"answer": "no"}}')
    x = s.add_mutually_exclusive_group(required=True)
    x.add_argument("--json")
    x.add_argument("--file")
    s.set_defaults(func=cmd_gaps_set)
    gsub.add_parser("undo", help="take back the last answer").set_defaults(func=cmd_gaps_undo)
    gsub.add_parser("done", help="end the interview and list jobs your answers may improve").set_defaults(
        func=cmd_gaps_done)
    gsub.add_parser("later", help="hide the dashboard's gap prompt until a new gap turns up").set_defaults(func=cmd_gaps_later)
    s = gsub.add_parser("due", help="is a gap interview due")
    s.add_argument("--json", dest="as_json", action="store_true")
    s.set_defaults(func=cmd_gaps_due)
    sub.add_parser("report", help="show the last run report").set_defaults(func=cmd_report)
    sub.add_parser("doctor", help="check the setup").set_defaults(func=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except JobInTheBagError as e:
        print(f"error: {str(e).splitlines()[0] if str(e) else 'failed'}", file=sys.stderr)
        if isinstance(e, skillask.NeedsSkill):   # the app turns this into a question
            print("ask: " + json.dumps(e.ask, ensure_ascii=True), file=sys.stderr)
        return 1
    except Exception as e:  # a bug, not a user mistake
        print(f"internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
