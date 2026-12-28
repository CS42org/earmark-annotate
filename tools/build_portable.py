"""Builds the portable version for Windows: one folder with an exe, Python, the app and the smart models.

    python -B tools/build_portable.py  [folder]

Run it again after a change: only the program is replaced. The "data" folder is never touched.
Nothing is downloaded. Python and the packages are copied from the ones this script runs with.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from home import HOME, ROOT

PARTS = ROOT / "tools/portable"
TO = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT.anchor + "Earmark Annotate").resolve()
MODELS = Path(os.environ.get("APM_MODELS") or HOME / "models")
WINDOWS = Path(os.environ["SystemRoot"])
BASE = Path(sys.base_prefix)
NO_LIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "venv", "pydoc_data", "site-packages", "__pycache__", "turtle.py"}
# Thousands of small files with long names. In one ZIP, which Python can read from, the folder is quicker to copy.
PACKED = "anthropic"
# For NVIDIA cards, but it does nothing without other NVIDIA files, and it has a licence of its own
LEFT_OUT = {"cudnn64_9.dll"}
# Parts of Visual C++ that a new Windows does not have
RUNTIME = re.compile(r"(msvcp|vcruntime|concrt|vcomp|vcamp|vccorlib)\d", re.I)


def packages() -> list[metadata.Distribution]:
    """What the app asks for, and what those packages ask for in turn. Test tools stay out."""
    todo = [Requirement(line.split("#")[0]) for f in ("requirements.txt", "requirements-smart.txt") for line in (ROOT / "server" / f).read_text("utf-8").splitlines() if line.split("#")[0].strip()]
    found, seen = {}, set()
    while todo:
        r = todo.pop()
        if (r.name, *sorted(r.extras)) in seen or r.marker and not r.marker.evaluate({"extra": ""}):
            continue
        seen.add((r.name, *sorted(r.extras)))
        d = found.setdefault(canonicalize_name(r.name), metadata.distribution(r.name))
        for line in d.requires or []:
            q = Requirement(line)
            if q.marker is None or any(q.marker.evaluate({"extra": x}) for x in {"", *r.extras}):
                q.marker = None
                todo.append(q)
    return [found[k] for k in sorted(found)]


def copy_python(to: Path) -> None:
    to.mkdir(parents=True)
    for f in BASE.iterdir():
        if f.suffix.lower() in (".exe", ".dll") and f.name != "pythonw.exe" or f.name == "LICENSE.txt":
            shutil.copy2(f, to)
    shutil.copytree(BASE / "Lib", to / "Lib", ignore=lambda d, names: NO_LIB & set(names) if Path(d) == BASE / "Lib" else {"__pycache__"} & set(names))
    shutil.copytree(BASE / "DLLs", to / "DLLs", ignore=shutil.ignore_patterns("_test*", "_tkinter*", "tcl*", "tk*", "_ctypes_test*", "xxlimited*", "*.ico", "*.cat"))
    # Only these folders are used, whatever Python or settings the other computer has
    (to / f"python{sys.version_info.major}{sys.version_info.minor}._pth").write_text(f"Lib\nDLLs\nLib\\site-packages\nLib\\{PACKED}.zip\n..\\server\n", "utf-8")
    site = to / "Lib/site-packages"
    for d in packages():
        for f in d.files or []:
            src = Path(d.locate_file(f))
            if ".." in f.parts or "__pycache__" in f.parts or f.suffix == ".pyc" or f.name in LEFT_OUT or f.parts[0] == "scipy" and "tests" in f.parts or not src.is_file():
                continue
            dest = site.joinpath(*f.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        print(f"  {d.metadata['Name']} {d.version}")


def licences(app: Path) -> str:
    """Puts the licence texts in the app folder, and returns the overview that goes beside the exe."""
    shutil.copytree(PARTS / "licences", app / "licences", ignore=shutil.ignore_patterns("About.txt"))
    rows = []
    for d in packages():
        m = d.metadata
        short = m.get("License-Expression") or "; ".join(c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License ::")) or (m.get("License") or "").strip().split("\n")[0]
        links = {k.strip().lower(): v.strip() for k, v in (u.split(",", 1) for u in m.get_all("Project-URL") or [])}
        rows.append(f"  {m['Name']} {d.version}, {short or sys.exit('No licence is known for ' + m['Name'])}\n    {m.get('Home-page') or next((links[k] for k in ('source', 'source code', 'repository', 'homepage', 'github') if k in links), 'https://pypi.org/project/' + m['Name'])}")
    about = (PARTS / "licences/About.txt").read_text("utf-8")
    version = re.search(r'__version__ = "(.+)"', (ROOT / "server/apm/__init__.py").read_text("utf-8"))[1]
    return about.format(version=version, python=sys.version.split()[0], packages="\n".join(rows))


def imports(f: Path) -> set[str]:
    """The names of the DLLs that a program file asks for, read from its headers."""
    b = f.read_bytes()
    if b[:2] != b"MZ":
        return set()
    pe = struct.unpack_from("<I", b, 60)[0]
    if b[pe:pe + 4] != b"PE\0\0":
        return set()
    count, opt = struct.unpack_from("<H", b, pe + 6)[0], pe + 24
    size, wide = struct.unpack_from("<H", b, pe + 20)[0], struct.unpack_from("<H", b, opt)[0] == 0x20B
    parts = [struct.unpack_from("<IIII", b, opt + size + 40 * i + 8) for i in range(count)]

    def at(rva: int) -> int:
        return next((rva - v + raw for vs, v, rs, raw in parts if v <= rva < v + max(vs, rs)), 0)

    names, table = set(), opt + (112 if wide else 96)
    for entry, step, name_at in ((1, 20, 12), (13, 32, 4)):  # ordinary and delayed imports
        o = at(struct.unpack_from("<I", b, table + 8 * entry)[0])
        while o:
            rva = struct.unpack_from("<I", b, o + name_at)[0]
            if not rva:
                break
            s = at(rva)
            names.add(b[s:b.index(b"\0", s)].decode("ascii", "replace").lower())
            o += step
    return names


def missing(folder: Path) -> tuple[set[str], set[str]]:
    """Runtime files that must come along, and names found nowhere."""
    files = [f for f in folder.rglob("*") if f.suffix.lower() in (".dll", ".pyd", ".exe")]
    here, runtime, unknown = {f.name.lower() for f in files}, set(), set()
    for f in files:
        for n in imports(f) - here:
            if n.startswith(("api-ms-", "ext-ms-")):
                continue
            if RUNTIME.match(n):
                runtime.add(n)
            elif not (WINDOWS / "System32" / n).exists():
                unknown.add(f"{n} (for {f.name})")
    return runtime, unknown


def free(d: Path) -> None:
    """Google Drive marks its folders read-only, and copies keep the mark. Such a folder cannot be deleted."""
    for p in (d, *d.rglob("*")):
        if p.stat().st_file_attributes & 1:
            p.chmod(0o777)


def remove(d: Path) -> None:
    """Virus scanners and the search index hold new files for a moment, and Windows does not delete a file in use."""
    for wait in (0.5, 1, 2, 4, 0):
        free(d)
        shutil.rmtree(d, ignore_errors=True)
        if not d.exists():
            return
        time.sleep(wait)
    sys.exit(f"{d} could not be removed, because another program is using it. Delete it yourself, or build again later.")


def main() -> None:
    if TO in (Path(TO.anchor), ROOT) or TO.is_relative_to(ROOT) or ROOT.is_relative_to(TO):
        sys.exit("Choose another folder, outside the project.")
    if TO.exists() and any(TO.iterdir()) and not (TO / "app/server/apm").is_dir():
        sys.exit(f"{TO} holds something else. Choose an empty folder.")
    exe, app, new, old = TO / "Earmark Annotate.exe", TO / "app", TO / "app.new", TO / "app.old"
    TO.mkdir(parents=True, exist_ok=True)
    for d in (new, old):
        if d.exists():
            remove(d)
    if app.exists():  # Windows refuses to rename a folder whose programs are running
        try:
            app.rename(old)
            old.rename(app)
        except OSError:
            sys.exit("The portable app is running. Press Stop in its window, then build again.")

    print("Python and packages")
    copy_python(new / "python")
    shutil.copytree(ROOT / "server/apm", new / "server/apm", ignore=shutil.ignore_patterns("__pycache__"))
    about = licences(new)
    free(new)
    for _ in range(3):  # a runtime file can ask for another one
        runtime, unknown = missing(new)
        for n in runtime:
            shutil.copy2(WINDOWS / "System32" / n, new / "python" / n)
            print(f"  {n} from Windows")
        if not runtime:
            break
    if unknown:
        sys.exit("Nothing was replaced, because these files are missing: " + ", ".join(sorted(unknown)))
    # Compiled once here, so the first start is quick and nothing is ever written to this folder
    r = subprocess.run([str(new / "python/python.exe"), "-B", "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", str(new), str(new / "python/Lib"), str(new / "server")], capture_output=True, text=True)
    if r.returncode:
        print("  Not compiled:", (r.stdout + r.stderr).strip()[:600])

    pack = new / "python/Lib/site-packages" / PACKED
    with zipfile.ZipFile(new / f"python/Lib/{PACKED}.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(pack.rglob("*")):
            if f.is_file():  # compiled files go beside their source, where Python looks for them in a ZIP
                q = f.relative_to(pack.parent)
                z.write(f, (q.parent.parent / (q.name.split(".")[0] + ".pyc") if q.parent.name == "__pycache__" else q).as_posix())
    shutil.rmtree(pack)

    print("Models")
    for m in sorted(p for p in MODELS.iterdir() if p.is_dir()):
        for f in m.iterdir():
            dest = TO / "models" / m.name / f.name
            if f.suffix != ".part" and not (dest.exists() and dest.stat().st_size == f.stat().st_size):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        print(f"  {m.name}")

    print("Exe")
    made = new / "launcher.exe"
    subprocess.run([str(WINDOWS / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"), "-nologo", "-target:winexe", "-optimize+", "-platform:x64", "-codepage:65001", "-warnaserror+", f"-out:{made}", "-win32icon:icon.ico", "-win32manifest:app.manifest",
                    "-resource:cat.png,cat.png", "-r:System.dll,System.Drawing.dll,System.Windows.Forms.dll", "Launcher.cs"], cwd=PARTS, check=True)
    if app.exists():
        app.rename(old)
    new.rename(app)
    os.replace(app / "launcher.exe", exe)
    shutil.copyfile(PARTS / "Read me.txt", TO / "Read me.txt")
    (TO / "Licences.txt").write_text(about, "utf-8", newline="\r\n")
    if old.exists():
        remove(old)

    files = [f for part in ("app", "models") for f in (TO / part).rglob("*") if f.is_file()]
    longest = max((str(f.relative_to(TO)) for f in files), key=len)
    print(f"\n{exe}\n{len(files):,} files, {sum(f.stat().st_size for f in files) / 1e6:,.0f} MB. The longest name inside is {len(longest)} characters, so the folder's own path may have up to {258 - len(longest)}.\n  {longest}")


if __name__ == "__main__":
    main()
