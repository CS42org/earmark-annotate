"""Stands in front of every address: cleans what is sent, refuses the impossible, and says what went wrong in plain words."""
import errno
import json
import math
import re

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError

from . import config

BIGGEST = 2**53  # the largest whole number a browser can hold exactly
MOST_JSON = 200 * 1024 * 1024
UNREADABLE = "The app could not read what was sent. Reload the page and try again."
GONE = "This does not exist, or it was removed."
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def tidy(s: str) -> str:
    """Text without characters that no file or database can hold, such as half of an emoji."""
    return _BAD.sub("", s)


def sane(v):
    """The same value with its text cleaned. Raises when a number is impossible."""
    if isinstance(v, str):
        return tidy(v)
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        if not math.isfinite(v) if isinstance(v, float) else abs(v) > BIGGEST:
            raise HTTPException(422, "One of the numbers is too large, or is not a number.")
        return v
    if isinstance(v, list):
        return [sane(x) for x in v]
    return {tidy(k): sane(x) for k, x in v.items()}


class Checked(Request):
    async def json(self):
        try:
            return sane(json.loads(await self.body()))
        except (ValueError, RecursionError):
            raise HTTPException(400, UNREADABLE) from None


class Route(APIRoute):
    def get_route_handler(self):
        inner = super().get_route_handler()

        async def handler(request: Request):
            size = request.headers.get("content-length", "")
            if "json" in request.headers.get("content-type", "") and size.isdigit() and int(size) > MOST_JSON:
                raise HTTPException(413, "That is too much to save at once.")
            for v in request.path_params.values():
                if re.fullmatch(r"\s*[+-]?[\d_]+\s*", str(v)) and len(str(v)) > 15:
                    raise HTTPException(404, GONE)
            for v in request.query_params.values():
                if v != tidy(v) or len(v) > 1000 or (re.fullmatch(r"\s*[+-]?[\d_]+\s*", v) and len(v) > 15):
                    raise HTTPException(422, "The address has a part the app cannot use.")
            return await inner(Checked(request.scope, request.receive))

        return handler


FIELDS = {"name": "name", "password": "password", "new": "new password", "old": "current password", "code": "code", "text": "text", "rules": "rules", "color": "colour", "pitch": "pitch range",
          "train": "training part", "val": "validation part", "test": "test part", "key": "key", "url": "address", "model": "model", "language": "language", "share": "share of files", "copies": "number of copies",
          "points": "points", "pts": "points", "edges": "lines", "limit": "number of files", "ids": "list of files", "items": "list of files", "user_ids": "list of people", "theme": "theme", "role": "role", "kind": "type",
          "voice_type": "type of recording", "steps": "list of changes", "gap": "length of the silence", "quiet": "loudness of the silence", "mode": "choice", "status": "status", "state": "choice", "format": "format",
          "anns": "labels", "label_id": "label", "keys": "shortcuts", "files": "files", "a": "start time", "b": "end time", "d": "length", "ch": "side of the recording", "who": "choice", "q": "search"}


def explain_input(errors: list) -> tuple[int, str]:
    """What to say when a request does not have the right shape."""
    e = errors[0] if errors else {}
    loc, kind, ctx = e.get("loc", ()), e.get("type", ""), e.get("ctx") or {}
    if loc and loc[0] == "path":
        return 404, GONE
    known = [FIELDS[x] for x in loc[1:] if x in FIELDS]
    if not known:
        return 422, UNREADABLE
    f = known[-1]
    if kind == "missing":
        return 422, f"The {f} is missing."
    if kind == "string_too_long":
        return 422, f"The {f} is too long. Use at most {ctx['max_length']:,} characters."
    if kind == "string_too_short":
        return 422, f"The {f} is empty." if ctx["min_length"] == 1 else f"The {f} is too short. Use at least {ctx['min_length']} characters."
    if kind == "too_long":
        return 422, f"The {f} is too long. At most {ctx['max_length']:,} fit at once."
    if kind == "too_short":
        return 422, f"The {f} is empty."
    for k, word in (("ge", "at least"), ("gt", "more than"), ("le", "at most"), ("lt", "less than")):
        if k in ctx:
            return 422, f"The {f} must be {word} {ctx[k]:,g}."
    return 422, f"Please check the {f}."


def explain_failure(e: BaseException) -> tuple[int, str]:
    """What to say when something broke that the person can do something about."""
    seen, chain = set(), [e]
    while chain:
        x = chain.pop()
        if x is None or id(x) in seen:
            continue
        seen.add(id(x))
        chain += [x.__cause__, x.__context__, getattr(x, "orig", None)]
        words = str(x).lower()
        if getattr(x, "errno", None) == errno.ENOSPC or getattr(x, "winerror", None) in (39, 112) or "disk is full" in words or "no space left" in words:
            return 507, f"There is no space left on the disk of {config.HERE}. Free some space, then try again. Your saved work is safe."
        if isinstance(x, MemoryError):
            return 507, f"{config.HERE.capitalize()} does not have enough free memory for this. Close other programs, then try again."
        if isinstance(x, PermissionError):
            return 503, "Another program is using a file the app needs, or the app may not write in its data folder. Try again in a moment."
        if isinstance(x, (IntegrityError, StaleDataError)):
            return 409, "Someone else changed or removed this at the same moment. Reload the page and try again."
        if "malformed" in words or "not a database" in words:
            return 503, "The database is damaged. Close the app and start it again. It will say what to do."
        if isinstance(x, OperationalError):
            return 503, "The database is busy or not answering. Try again in a moment."
    return 500, "Something went wrong in the app. Your saved work is safe. Please try again."
