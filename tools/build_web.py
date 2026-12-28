"""Builds the web pages.

The packages are thousands of small files, so they are kept outside web/. This copies web/ to the build folder, builds there, and puts the finished pages in server/apm/web.
"""
import filecmp
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from home import HOME, ROOT

BUILD = Path(os.environ.get("APM_WEB_BUILD") or HOME / "web-build")
SRC, OUT = ROOT / "web", ROOT / "server" / "apm" / "web"
npm = shutil.which("npm") or sys.exit("Node.js is needed to build the web pages: https://nodejs.org")
BUILD.mkdir(parents=True, exist_ok=True)
lock = SRC / "package-lock.json"
stale = not (BUILD / "node_modules").exists() or not (BUILD / "package-lock.json").exists() or not filecmp.cmp(lock, BUILD / "package-lock.json", shallow=False)
for old in ("src", "public"):
    shutil.rmtree(BUILD / old, ignore_errors=True)
shutil.copytree(SRC, BUILD, dirs_exist_ok=True, ignore=shutil.ignore_patterns("node_modules", "dist"))
if stale:
    subprocess.run([npm, "ci", "--no-fund", "--no-audit"], cwd=BUILD, check=True)
r = subprocess.run([npm, "run", "build", "--silent"], cwd=BUILD, env=os.environ | {"APM_WEB_OUT": "dist"})
if r.returncode:
    sys.exit(r.returncode)
# The licences of the packages that end up in the pages
used = subprocess.run([npm, "ls", "--omit=dev", "--all", "--parseable"], cwd=BUILD, capture_output=True, text=True, check=True).stdout.splitlines()[1:]
texts = []
for d in sorted({Path(u) for u in used}):
    about = json.loads((d / "package.json").read_text("utf-8"))
    texts.append(f"{about['name']} {about['version']}, {about['license']}\n\n" + next(d.glob("[Ll][Ii][Cc][Ee][Nn][SsCc][Ee]*")).read_text("utf-8").strip())
(BUILD / "dist/licences.txt").write_text(("\n\n" + "-" * 70 + "\n\n").join(texts) + "\n", "utf-8", newline="\n")
shutil.copytree(BUILD / "dist", OUT, dirs_exist_ok=True)
for f in OUT.rglob("*"):  # drop files from the last build; the sync program may hold one for a moment, which is harmless
    if f.is_file() and not (BUILD / "dist" / f.relative_to(OUT)).exists():
        try:
            f.unlink()
        except OSError:
            pass
print("Built", OUT)
