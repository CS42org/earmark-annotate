# Working on the code

If you only want to use the app, take the [ready-made download](../README.md) instead. It needs nothing installed.

## What you need
- [Python 3.14](https://www.python.org/downloads/), 64-bit
- [Node.js 24](https://nodejs.org) or newer, to build the pages
- Google Chrome, only for the page tests

Development happens on Windows. The server part also runs on Linux: see [VPS.md](VPS.md).

## First set-up
In the project folder:

```powershell
py -3.14 -m venv .home\venv
.home\venv\Scripts\python.exe -m pip install -r server\requirements.txt -r server\requirements-smart.txt -r server\requirements-dev.txt
.home\venv\Scripts\python.exe -B tools\build_web.py
```

Then double-click `Start Earmark Annotate.bat`. Smart select and transcription each need a model. The app offers to download them under **Smart tools**.

Python, the packages, the models and your test projects go into `.home`. That is thousands of files, so keep them out of Google Drive, OneDrive and Dropbox. If the project is in a synced folder, write another place in a file called `tools\home.txt`, for example `D:\EarmarkHome`, and make the `venv` there.

## After a change

| Changed | Do this |
|---|---|
| `web/` (TypeScript) | `.home\venv\Scripts\python.exe -B tools\build_web.py`, then reload the page |
| `server/` (Python) | Close the app and start it again |
| Anything, for the portable app | `.home\venv\Scripts\python.exe -B tools\build_portable.py "D:\Earmark Annotate"` |

The portable build copies Python, the packages and the models of this computer, so download both models first. It replaces the program and never touches the `data` folder.

## Tests
In Git Bash:

```sh
bash tools/test.sh                # the server, about 1.5 minutes
bash tools/test.sh phase2 phase5  # only some of it
node tools/e2e/phase1.mjs         # the pages, in a real Chrome window; phase1 to phase9
node tools/e2e/random.mjs 7       # random clicking; the same number repeats the same choices
```

Every run starts its own app with an empty data folder, so your projects are not touched. [TESTS.md](TESTS.md) says what was tested, and what was not.

## Where things are

| | |
|---|---|
| `server/apm/` | The program: FastAPI and SQLAlchemy, with SQLite on one computer or PostgreSQL on a server |
| `web/src/` | The pages: React and TypeScript |
| `tools/` | Building and testing. The exe comes from `tools/portable/Launcher.cs` |
| `deploy/` | Files for a server |
