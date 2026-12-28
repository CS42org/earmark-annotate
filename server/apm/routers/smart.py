"""Smart select, Smart split, transcription, and the models behind them."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import media, smart
from ..deps import Db, Me, Owner, get_item
from ..guard import Route
from .sound import open_sound

router = APIRouter(route_class=Route)
LANGUAGE = "^[a-z]{2,3}$"


@router.get("/smart/models")
def models(me: Owner):
    return smart.listing()


@router.post("/smart/models/{key}")
def get_model(key: str, me: Owner):
    if key not in smart.MODELS:
        raise HTTPException(404, "There is no such model.")
    smart.fetch(key)
    return smart.listing()


@router.delete("/smart/models/{key}")
def remove_model(key: str, me: Owner):
    if key not in smart.MODELS:
        raise HTTPException(404, "There is no such model.")
    try:
        smart.drop(key)
    except smart.NotReady as e:
        raise HTTPException(409, str(e)) from None
    return smart.listing()


Number = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]


class Clicks(BaseModel):
    points: list[tuple[Number, Number, Literal[0, 1]]] = Field(min_length=1, max_length=60)


@router.post("/items/{iid}/smart-select")
def select(iid: int, body: Clicks, me: Me, db: Db):
    item = get_item(db, me, iid)
    if not item.width:
        raise HTTPException(422, "This file is not an image.")
    try:
        return smart.select(item, body.points)
    except smart.NotReady as e:
        raise HTTPException(409, str(e)) from None
    except (media.Skip, OSError):
        raise HTTPException(422, "This image could not be read.") from None


@router.post("/items/{iid}/smart-look")
def look(iid: int, me: Me, db: Db):
    """Gets a picture ready before the first click, so the click feels quick."""
    item = get_item(db, me, iid)
    if item.width and smart.have("select"):
        try:
            smart.look(item)
        except (media.Skip, OSError, smart.NotReady):
            pass
    return {"ok": True}


class Silence(BaseModel):
    ch: Literal[0, 1] | None = None
    gap: float = Field(0.35, ge=0.05, le=5)
    quiet: float = Field(0.5, ge=0, le=1)


@router.post("/items/{iid}/smart-split")
def split(iid: int, body: Silence, me: Me, db: Db):
    return {"parts": smart.split(open_sound(db, me, iid), body.ch, body.gap, body.quiet)}


class Listen(BaseModel):
    a: float = Field(ge=0)
    b: float
    ch: Literal[0, 1] | None = None
    language: str | None = Field(None, pattern=LANGUAGE)


@router.post("/items/{iid}/transcribe")
def transcribe(iid: int, body: Listen, me: Me, db: Db):
    s = open_sound(db, me, iid)
    if not body.a < body.b <= s.seconds + 0.1 or body.b - body.a > 600:
        raise HTTPException(422, "Choose a part of up to ten minutes.")
    db.close()  # listening can take a while, and needs no database
    try:
        return smart.transcribe(s, body.a, body.b, body.ch, body.language)
    except smart.NotReady as e:
        raise HTTPException(409, str(e)) from None
    except ValueError:
        raise HTTPException(422, "The model does not know this language.") from None
