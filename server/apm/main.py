import asyncio
import logging
import tempfile
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, config, media, models
from . import smart as tools
from .ai import run as assistant
from .db import Base, add_new_columns, engine
from .guard import explain_failure, explain_input
from .routers import ai, auth, augment, items, projects, share, smart, sound, work

log = logging.getLogger("apm")


def quiet(loop, what: dict) -> None:
    """Closing a window while it still loads is normal. On Windows, Python reports it as an error."""
    if not isinstance(what.get("exception"), ConnectionResetError | ConnectionAbortedError | BrokenPipeError):
        loop.default_exception_handler(what)


@asynccontextmanager
async def lifespan(_: FastAPI):
    asyncio.get_running_loop().set_exception_handler(quiet)
    tempfile.tempdir = str(config.TMP_DIR)
    for f in config.TMP_DIR.glob("*"):  # leftovers from an interrupted upload
        if f.is_file():
            media.drop(f)
    media.drop_leftovers()
    Base.metadata.create_all(engine)
    add_new_columns(engine)
    augment.tidy()
    assistant.tidy()
    tools.start()
    yield
    assistant.halt()
    augment.stop()
    tools.stop()


app = FastAPI(title="Earmark Annotate", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
for r in (auth, projects, items, work, share, sound, augment, smart, ai):
    app.include_router(r.router, prefix="/api")

CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
SAFE = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Content-Security-Policy": CSP}


@app.middleware("http")
async def guard(request: Request, call_next):
    # A page on another site cannot add this header, so it cannot act for a signed-in person.
    if request.method not in ("GET", "HEAD") and request.url.path.startswith("/api") and request.headers.get("x-apm") != "1":
        return JSONResponse({"detail": "This request did not come from the app."}, 403)
    res = await call_next(request)
    for k, v in SAFE.items():
        res.headers.setdefault(k, v)
    if request.url.path.startswith("/api"):
        res.headers.setdefault("Cache-Control", "no-store")
    return res


app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)


@app.exception_handler(RequestValidationError)
async def bad_input(_: Request, e: RequestValidationError):
    status, words = explain_input(e.errors())
    return JSONResponse({"detail": words}, status)


@app.exception_handler(Exception)
async def broken(request: Request, e: Exception):
    log.exception("Unexpected problem in %s", request.url.path, exc_info=e)
    status, words = explain_failure(e)
    return JSONResponse({"detail": words}, status, headers=SAFE | {"Cache-Control": "no-store"})


@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__}


@app.get("/{path:path}")
def web(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found."}, 404)
    root = config.WEB_DIR.resolve()
    f = (root / path).resolve()
    if path and f.is_file() and f.is_relative_to(root):
        return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {"Cache-Control": "no-cache"})
    index = root / "index.html"
    if not index.exists():
        return JSONResponse({"detail": "The web pages have not been built yet. Run tools/build_web.py."}, 503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
