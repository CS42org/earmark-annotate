"""What the voice timeline draws and plays."""
from typing import Annotated

import av
from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse

from .. import measure as voice
from .. import sound
from ..deps import Db, Me, get_item, get_project
from ..guard import Route
from ..media import Skip

router = APIRouter(route_class=Route)
KEEP = {"Cache-Control": "private, max-age=600"}
Side = Annotated[int | None, Query(ge=0, le=1)]
Time = Annotated[float, Query(ge=0, le=1e7, allow_inf_nan=False)]


def open_sound(db, me, iid: int) -> sound.Sound:
    item = get_item(db, me, iid)
    if not item.duration:
        raise HTTPException(422, "This file is not a recording.")
    try:
        return sound.Sound(item)
    except FileNotFoundError:
        raise HTTPException(410, "This file is missing from the data folder.") from None
    except (Skip, OSError, ValueError, IndexError, av.FFmpegError):
        raise HTTPException(422, "This recording could not be read.") from None


@router.get("/items/{iid}/sound")
def play(iid: int, me: Me, db: Db):
    return FileResponse(open_sound(db, me, iid).path, media_type="audio/wav", headers=KEEP)


@router.get("/items/{iid}/wave")
def wave(iid: int, me: Me, db: Db, ch: Side = None):
    s = open_sound(db, me, iid)
    raw, per_second, top = sound.wave(s, ch)
    return Response(raw, media_type="application/octet-stream", headers=KEEP | {"x-per-second": repr(per_second), "x-top": repr(top), "x-rate": str(s.rate), "x-seconds": repr(s.seconds)})


@router.get("/items/{iid}/samples")
def samples(iid: int, me: Me, db: Db, a: Time, b: Time, ch: Side = None):
    s = open_sound(db, me, iid)
    i, j = max(0, round(a * s.rate)), min(s.n, round(b * s.rate))
    if j - i < 1 or j - i > 500_000:
        raise HTTPException(422, "Ask for a shorter part.")
    return Response((s.read(i, j, ch) * 32767).astype("<i2").tobytes(), media_type="application/octet-stream", headers=KEEP | {"x-start": repr(i / s.rate), "x-rate": str(s.rate)})


@router.get("/items/{iid}/spectrogram")
def spectrogram(iid: int, me: Me, db: Db, a: Time, d: Annotated[float, Query(gt=0, le=100_000, allow_inf_nan=False)], top: Annotated[float, Query(ge=100, le=96_000, allow_inf_nan=False)] = 8000,
                w: Annotated[int, Query(ge=16, le=1024)] = 512, h: Annotated[int, Query(ge=16, le=512)] = 256, ch: Side = None):
    s = open_sound(db, me, iid)
    if a > s.seconds:
        raise HTTPException(422, "That part is outside the recording.")
    return Response(sound.spectrogram(s, a, d, w, h, top, ch), media_type="image/png", headers=KEEP)


@router.get("/items/{iid}/curves")
def curves(iid: int, me: Me, db: Db, ch: Side = None):
    s = open_sound(db, me, iid)
    item = get_item(db, me, iid)
    return voice.curves(item, s, ch, *pitch_range(db, me, item))


@router.get("/items/{iid}/measure")
def measure(iid: int, me: Me, db: Db, a: Time, b: Time, ch: Side = None):
    s = open_sound(db, me, iid)
    if not 0 <= a < b <= s.seconds + 0.1:
        raise HTTPException(422, "That part is outside the recording.")
    return voice.measure(s, a, b, ch, *pitch_range(db, me, get_item(db, me, iid)))


def pitch_range(db, me, item) -> tuple[float, float]:
    return tuple(get_project(db, me, item.project_id).pitch or (voice.LOW, voice.HIGH))
