"""What every AI service has in common."""
import math
import time
from dataclasses import dataclass

import httpx


pause = time.sleep


@dataclass(frozen=True)
class Picture:
    jpeg: bytes
    w: int
    h: int


@dataclass(frozen=True)
class Sound:
    wav: bytes
    seconds: float


@dataclass(frozen=True)
class Answer:
    text: str  # JSON
    tokens_in: int
    tokens_out: int


class Trouble(Exception):
    """Something a person can read. "final" means the other files would fail in the same way."""

    def __init__(self, text: str, final: bool = False):
        super().__init__(text)
        self.final = final


def fit(w: int, h: int, patch: int, edge: int, most: int) -> tuple[int, int]:
    """The largest size of the same proportions that the service will not shrink again, so positions stay true."""

    def ok(a, b):
        return math.ceil(a / patch) * patch <= edge and math.ceil(b / patch) * patch <= edge and math.ceil(a / patch) * math.ceil(b / patch) <= most

    if ok(w, h):
        return w, h
    if h > w:
        b, a = fit(h, w, patch, edge, most)
        return a, b
    lo, hi = 1, w
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if ok(mid, max(round(mid * h / w), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo * h / w), 1)


def said(r: httpx.Response) -> str:
    """The service's own words about what went wrong."""
    try:
        e = r.json().get("error")
        return str(e.get("message") if isinstance(e, dict) else e or "")[:300]
    except (ValueError, AttributeError):
        return ""


def explain(name: str, status: int, words: str) -> Trouble:
    if status == 401:
        return Trouble(f"{name} did not accept this key.", True)
    if status == 403:
        return Trouble(f"{name} does not allow this key to do that. {words}".strip(), True)
    if status == 404:
        return Trouble(f"{name} does not offer this model to you. Choose another one.", True)
    if status == 402 or "credit" in words.lower() or "billing" in words.lower() or "quota" in words.lower():
        return Trouble(f"{name} says there is no credit left, or a limit was reached. {words}".strip(), True)
    if status == 429:
        return Trouble(f"{name} is getting too many requests from this key. Try again in a few minutes.")
    if status >= 500:
        return Trouble(f"{name} is not working right now. Try again later.")
    return Trouble(f"{name} could not use this request. {words}".strip())


def call(name: str, method: str, url: str, headers: dict | None = None, body: dict | None = None, timeout: float = 300, tries: int = 3) -> dict:
    """One request. Busy moments are tried again twice."""
    for k in range(tries):
        try:
            r = httpx.request(method, url, headers=headers, json=body, timeout=httpx.Timeout(timeout, connect=10))
        except httpx.TimeoutException:
            raise Trouble(f"{name} took too long to answer.") from None
        except httpx.HTTPError:
            raise Trouble(f"{name} could not be reached.", True) from None
        if r.status_code < 400:
            try:
                return r.json()
            except ValueError:
                raise Trouble(f"{name} gave an answer the app could not read.") from None
        if k + 1 < tries and (r.status_code in (408, 429) or r.status_code >= 500):
            try:
                wait = float(r.headers.get("retry-after", ""))
            except ValueError:
                wait = 1.5 * 2**k
            pause(min(wait, 30))
            continue
        raise explain(name, r.status_code, said(r))
    raise Trouble(f"{name} did not answer.")
