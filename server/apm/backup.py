"""Backups, and moving the app from one computer to another.

    python -m apm.backup save    FOLDER [--keep 14]            make a backup now
    python -m apm.backup daily   FOLDER [--keep 14] [--at 3]   make one every day at this hour
    python -m apm.backup check   FILE                          is this backup complete?
    python -m apm.backup restore FILE                          put it into an app that has no accounts yet

FOLDER/backup-DATE.zip holds everyone's work: people, projects, labels, comments. FOLDER/files holds the images and recordings.
A file is copied once, so a daily backup stays small. The same backup fits SQLite and PostgreSQL, so it also moves the app to a server.
The key that unlocks saved AI keys (secret.key) is left out on purpose: a stolen backup must not give away anyone's AI key.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import DateTime, func, insert, inspect, select, text
from sqlalchemy.exc import DatabaseError

from . import __version__, config, models
from .db import Base, add_new_columns, engine
from .guard import explain_failure

MARK = "Earmark Annotate backup"
MARKS = (MARK, "Annotation Pro Max backup")  # the name until 28 December 2026: its backups still open
OURS = (".earmark-annotate", ".annotation-pro-max")  # says that the "files" folder is ours
SKIP_FOLDERS = {"cache"}  # made again when needed
SKIP_TABLES = {"logins"}  # everyone signs in again


class Problem(Exception):
    """Something the person has to know. The message is shown as it is."""


def _tables():
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIP_TABLES]


def _on_disk(root: Path) -> dict[str, int]:
    """Every file worth keeping, as project/folder/name, with its size."""
    out = {}
    for p in root.glob("*/*"):
        if p.is_dir() and p.name not in SKIP_FOLDERS:
            out |= {f.relative_to(root).as_posix(): f.stat().st_size for f in p.rglob("*") if f.is_file()}
    return out


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, part)
    os.replace(part, dest)


def about(file: Path) -> dict:
    try:
        with zipfile.ZipFile(file) as z:
            d = json.loads(z.read("about.json"))
        assert d["what"] in MARKS
        return d
    except (OSError, KeyError, ValueError, AssertionError, zipfile.BadZipFile):
        raise Problem(f"{file} is not a backup of this app, or it is damaged.") from None


def save(folder: Path, keep: int = 14) -> Path:
    folder = folder.resolve()
    if folder.is_relative_to(config.PROJECTS_DIR) or config.PROJECTS_DIR.is_relative_to(folder / "files"):
        raise Problem("Choose a folder outside the app's own files.")
    files = folder / "files"
    if files.exists() and not any((files / m).exists() for m in OURS) and any(files.iterdir()):  # old files are cleared out of this folder later, so it has to be ours
        raise Problem(f"{files} already holds something else. Choose an empty folder.")
    files.mkdir(parents=True, exist_ok=True)
    (files / OURS[0]).touch()
    stamp = datetime.now()
    out = folder / f"backup-{stamp:%Y-%m-%d-%H%M%S}.zip"
    part = out.with_suffix(".part")
    counts, dates = {}, lambda v: v.isoformat() if isinstance(v, datetime) else str(v)
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        with engine.connect() as c:
            # One moment in time for all tables, while people keep working.
            if engine.dialect.name == "sqlite":
                c.exec_driver_sql("BEGIN")
            else:
                c = c.execution_options(isolation_level="REPEATABLE READ")
            for t in _tables():
                n = 0
                with z.open(f"{t.name}.jsonl", "w", force_zip64=True) as f:
                    for row in c.execution_options(yield_per=500).execute(select(t)).mappings():
                        f.write(json.dumps(dict(row), ensure_ascii=False, default=dates).encode() + b"\n")
                        n += 1
                counts[t.name] = n
        have = _on_disk(config.PROJECTS_DIR)
        kept = {}
        for rel, size in have.items():
            to = files / rel
            try:
                if not to.exists() or to.stat().st_size != size:
                    _copy(config.PROJECTS_DIR / rel, to)
                kept[rel] = to.stat().st_size
            except FileNotFoundError:
                pass  # removed by someone in this very moment
        z.writestr("about.json", json.dumps({"what": MARK, "version": __version__, "made": stamp.isoformat(timespec="seconds"), "counts": counts, "files": kept}))
    os.replace(part, out)
    check(out)
    _tidy(folder, keep)
    return out


def _tidy(folder: Path, keep: int) -> None:
    """Keeps the newest backups, and only the images and recordings that one of them needs."""
    zips = sorted(folder.glob("backup-????-??-??-??????.zip"), reverse=True)
    needed = set()
    for z in zips[:keep]:
        needed |= set(about(z)["files"])  # a damaged one stops the tidying here, before anything is removed
    for z in zips[keep:]:
        z.unlink()
    for f in (folder / "files").rglob("*"):
        if f.is_file() and f.name not in OURS and f.relative_to(folder / "files").as_posix() not in needed:
            f.unlink()


def check(file: Path) -> dict:
    d = about(file)
    with zipfile.ZipFile(file) as z:
        if bad := z.testzip():
            raise Problem(f"The backup is damaged: {bad}")
    files = file.resolve().parent / "files"
    gone = [r for r, size in d["files"].items() if not (files / r).is_file() or (files / r).stat().st_size != size]
    if gone:
        raise Problem(f"{len(gone)} files are missing from {files}, such as {gone[0]}. Keep the backup next to its “files” folder.")
    return d


def restore(file: Path) -> dict:
    d, files = check(file), file.resolve().parent / "files"
    Base.metadata.create_all(engine)
    add_new_columns(engine)
    with engine.connect() as c:
        if c.scalar(select(func.count()).select_from(models.User.__table__)) or c.scalar(select(func.count()).select_from(models.Project.__table__)):
            raise Problem("This app already has accounts or projects. A backup can only go into a new, empty one, so that nothing is overwritten.")
    if unknown := set(d["counts"]) - {t.name for t in _tables()}:
        raise Problem(f"This backup comes from a newer version of the app ({d['version']}). Update the app first. It does not know: {', '.join(sorted(unknown))}.")
    for rel in d["files"]:
        dest = (config.PROJECTS_DIR / rel).resolve()
        if not dest.is_relative_to(config.PROJECTS_DIR.resolve()):
            raise Problem("The backup is damaged: it points outside its folder.")
        _copy(files / rel, dest)
    with zipfile.ZipFile(file) as z, engine.begin() as c:  # all or nothing
        for t in _tables():
            if t.name not in d["counts"]:
                continue
            when = {x.name for x in t.columns if isinstance(x.type, DateTime)}
            rows, n = [], 0
            with z.open(f"{t.name}.jsonl") as f:
                for line in f:
                    row = json.loads(line)
                    if more := set(row) - set(t.columns.keys()):
                        raise Problem(f"This backup comes from a newer version of the app ({d['version']}). Update the app first. It does not know: {', '.join(sorted(more))}.")
                    rows.append({k: datetime.fromisoformat(v) if k in when and v else v for k, v in row.items()})
                    n += 1
                    if len(rows) == 500:
                        c.execute(insert(t), rows)
                        rows = []
                if rows:
                    c.execute(insert(t), rows)
            if n != d["counts"][t.name]:
                raise Problem(f"The backup is damaged: {t.name} has {n} rows instead of {d['counts'][t.name]}.")
            if engine.dialect.name == "postgresql" and "id" in t.c:  # the next new row must get a free number
                c.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), (SELECT COALESCE(MAX(id), 0) + 1 FROM {t.name}), false)"))
        items = c.execute(select(models.Item.project_id, models.Item.key, models.Item.name, models.Item.sha)).all()
    wrong = []
    for pid, key, name, sha in items:
        f = config.PROJECTS_DIR / str(pid) / "files" / key
        if not f.is_file() or hashlib.file_digest(f.open("rb"), "sha256").hexdigest() != sha:
            wrong.append(name)
    return d | {"wrong": wrong}


def _daily(folder: Path, keep: int, hour: int) -> None:
    for _ in range(60):  # the app makes the tables when it first starts
        if inspect(engine).has_table("users"):
            break
        time.sleep(5)
    last = max((f.stat().st_mtime for f in folder.glob("backup-*.zip")), default=0)
    due = time.time() - last > 20 * 3600  # a restart must not push out the older backups
    while True:
        try:
            if due:
                print("Backup made:", save(folder, keep), flush=True)
        except Exception as e:  # one bad night must not end the backups
            print("BACKUP FAILED:", e, file=sys.stderr, flush=True)
        due = True
        now = datetime.now()
        at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        time.sleep(((at if at > now else at + timedelta(days=1)) - now).total_seconds())


def main(args: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m apm.backup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("save", "daily", "check", "restore"))
    p.add_argument("where", type=Path)
    p.add_argument("--keep", type=int, default=14, help="how many backups to keep (14)")
    p.add_argument("--at", type=int, default=3, help="hour of the day for daily backups (3)")
    a = p.parse_args(args)
    a.keep = max(1, a.keep)
    try:
        if a.what == "save":
            f = save(a.where, a.keep)
            d = about(f)
            print(f"Backup made: {f}\n{d['counts']['projects']} projects, {d['counts']['annotations']} labels, {len(d['files'])} files.\nKeep it together with the “files” folder beside it.")
        elif a.what == "daily":
            _daily(a.where, a.keep, a.at)
        elif a.what == "check":
            d = check(a.where)
            print(f"The backup is complete. Made {d['made'].replace('T', ' at ')}: {d['counts']['projects']} projects, {d['counts']['annotations']} labels, {len(d['files'])} files.")
        else:
            d = restore(a.where)
            print(f"Restored {d['counts']['users']} people, {d['counts']['projects']} projects, {d['counts']['annotations']} labels and {len(d['files'])} files.")
            if d["wrong"]:
                print(f"These files differ from the originals: {', '.join(d['wrong'][:20])}", file=sys.stderr)
                return 1
    except Problem as e:
        print(e, file=sys.stderr)
        return 1
    except (OSError, DatabaseError) as e:  # a full disk, a folder that cannot be written, a database that does not answer
        print(f"This did not work: {explain_failure(e)[1]}\n{str(getattr(e, 'orig', None) or e).splitlines()[0]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
