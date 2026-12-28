"""Starts the app:  python -m apm  [--open]"""
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from http.client import HTTPException

import uvicorn


def leave(text: str) -> None:
    print(f"\n{text}\n", file=sys.stderr, flush=True)
    sys.exit(1)


try:
    from . import config
except ValueError as e:
    leave(f"One of the app's settings is not a number, so the app cannot start: {e}")
except OSError as e:
    leave(f"The app cannot use its data folder. Check that the disk is connected and that you may write there.\n{e}")


PARENT = os.environ.get("APM_STOP_WITH_PARENT") == "1"


def running(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=2) as r:
            return r.status == 200
    except (OSError, HTTPException):  # nothing there, or something that is not this app
        return False


def wait_for(url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while not (up := running(url)) and time.monotonic() < end:
        time.sleep(0.25)
    return up


def take_port(url: str) -> socket.socket:
    """Taken before anything else, so a second copy of the app stops before it can disturb the first."""
    s = socket.socket(socket.AF_INET6 if ":" in config.HOST else socket.AF_INET)
    if sys.platform != "win32":  # there it means "right after a restart too", on Windows it would mean "even if it is in use"
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((config.HOST, config.PORT))
        s.listen(2048)
        return s
    except OverflowError:
        leave(f"APM_PORT is {config.PORT}. Choose a number from 1024 to 65535.")
    except OSError as e:
        s.close()
        if config.LOCAL and wait_for(url, 15):
            print(f"Earmark Annotate is already running at {url}")
            if "--open" in sys.argv:
                webbrowser.open(url)
            sys.exit()
        leave(f"The app cannot start, because another program is using port {config.PORT}. Close that program, or set APM_PORT to another number, such as {config.PORT + 1 if config.PORT < 65535 else 4242}.\n{e}")


def stop_with_parent(server: uvicorn.Server) -> None:
    """The portable version's window holds our input open. When it closes, or that program is gone, the app stops tidily."""
    if sys.platform == "win32":  # looks now and then. While a thread waits in a read, Windows cannot load DLLs, and the start hangs.
        import ctypes
        import msvcrt

        look = ctypes.WinDLL("kernel32").PeekNamedPipe
        look.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        pipe = msvcrt.get_osfhandle(0)
        while look(pipe, None, 0, None, None, None):
            time.sleep(0.25)
    else:
        while sys.stdin.buffer.read(1024):
            pass
    server.should_exit = True


def check_database() -> None:
    from sqlalchemy.exc import DatabaseError

    from . import models  # noqa: F401
    from .db import Base, engine

    try:
        Base.metadata.create_all(engine)
    except (DatabaseError, OSError) as e:
        why = str(getattr(e, "orig", None) or e).strip().splitlines()[0]
        if "not a database" in why or "malformed" in why:
            leave(f"The database is damaged, so the app cannot start: {engine.url.database}\n"
                  "Nothing was changed. Rename every file there that starts with that name, then put your last backup back. The read me file shows how.")
        leave(f"The app cannot open its database: {why}")


def main() -> None:
    url = f"http://127.0.0.1:{config.PORT}"
    if "--open" in sys.argv and running(url):
        webbrowser.open(url)
        return
    port = take_port(url)
    check_database()
    if "--open" in sys.argv:
        threading.Thread(target=lambda: wait_for(url, 60) and webbrowser.open(url), daemon=True).start()
    if config.LOCAL:
        print(f"Earmark Annotate is running at {url}\nYour files are kept in {config.DATA_DIR}\nClose this window to stop it.", flush=True)
    else:
        print(f"Earmark Annotate is running for {', '.join(config.ALLOWED_HOSTS)}", flush=True)
    server = uvicorn.Server(uvicorn.Config("apm.main:app", host=config.HOST, port=config.PORT, log_level="warning", proxy_headers=not config.LOCAL,
                                           forwarded_allow_ips="*" if not config.LOCAL else None, timeout_graceful_shutdown=5 if PARENT else None))
    if PARENT:
        threading.Thread(target=stop_with_parent, args=(server,), daemon=True).start()
    try:
        server.run(sockets=[port])
    except KeyboardInterrupt:
        pass
    if not server.started:
        sys.exit(3)


if __name__ == "__main__":
    main()
