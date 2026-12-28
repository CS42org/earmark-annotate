"""The questions for the model, and turning its answers into suggestions a person can accept or refuse."""
import io
import json
import wave
from dataclasses import dataclass, field

import numpy as np
from PIL import Image
from scipy.signal import resample_poly

from .. import media, sound
from ..models import Annotation, Item
from ..shapes import BadShape, bounds, clean, iou, overlap
from .base import Picture, Sound, Trouble

PIECE = 300  # seconds of a recording in one question
WHOLE = {"type": "integer"}
NUMBER = {"type": "number"}
WORDS = {"type": "string"}


@dataclass
class Job:
    """What every question in one run shares."""
    mode: str  # suggest, review, sample
    kind: str  # image, voice
    type: str | None  # speech, health, clip, sounds
    labels: list[tuple[int, str]]
    rules: str
    frame: str  # how this model gives positions: pixels, thousand, gemini
    hears: bool
    size: object  # (width, height) -> the size to send
    ids: dict[str, int] = field(init=False)

    def __post_init__(self):
        self.ids = {}
        for i, n in self.labels:
            self.ids.setdefault(n, i)


@dataclass
class Question:
    system: str
    parts: list
    schema: dict
    size: tuple[int, int] = (0, 0)
    start: float = 0
    seconds: float = 0


def _object(**kw) -> dict:
    return {"type": "object", "properties": kw, "required": list(kw), "additionalProperties": False}


def _list(name: str, **kw) -> dict:
    return _object(**{name: {"type": "array", "items": _object(**kw)}})


def sends(kind: str, hears: bool) -> str:
    """What leaves the app: images, recordings or text."""
    return "images" if kind == "image" else "recordings" if hears else "text"


def possible(mode: str, kind: str, type: str | None, sees: bool, hears: bool) -> str | None:
    """Why this model cannot do this here, or None."""
    if kind == "image":
        return None if sees else "This model cannot look at images. Choose another one."
    if hears or (mode == "review" and type == "speech"):
        return None
    return "This model cannot listen to recordings. It can only check what was written down." if type == "speech" else "This model cannot listen to recordings. Choose another one."


def _picture(item: Item, job: Job) -> Picture:
    im = media.flatten(media.open_image(media.display_path(item)))
    w, h = job.size(item.width, item.height)
    b = io.BytesIO()  # a new picture, so the camera's notes, such as the place, are not sent
    im.resize((w, h), Image.Resampling.LANCZOS).save(b, "JPEG", quality=90)
    return Picture(b.getvalue(), w, h)


def _sound(s: "sound.Sound", a: float, b: float) -> Sound:
    x = s.part(a, b)
    if s.rate != 16000:
        g = np.gcd(s.rate, 16000)
        x = resample_poly(x, 16000 // g, s.rate // g)
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return Sound(f.getvalue(), b - a)


# ---- positions in a picture
BOX = {"pixels": ("box", _object(x1=WHOLE, y1=WHOLE, x2=WHOLE, y2=WHOLE)), "thousand": ("box", _object(x1=WHOLE, y1=WHOLE, x2=WHOLE, y2=WHOLE)), "gemini": ("box_2d", {"type": "array", "items": WHOLE})}
WHERE = {"pixels": "The image is {w} pixels wide and {h} pixels high. Give positions in pixels from its top left corner: x1 and y1 for the top left of the box, x2 and y2 for the bottom right.",
         "thousand": "Give positions as whole numbers from 0 to 1000, where 0 is the left or top edge of the image and 1000 is the right or bottom edge: x1 and y1 for the top left of the box, x2 and y2 for the bottom right.",
         "gemini": "Give each box as box_2d: [ymin, xmin, ymax, xmax], normalized to 0-1000."}


def _to_frame(d: tuple, item: Item, job: Job, size: tuple[int, int]) -> str:
    fx, fy = (size[0] / item.width, size[1] / item.height) if job.frame == "pixels" else (1000 / item.width, 1000 / item.height)
    x, y, w, h = d
    x1, y1, x2, y2 = round(x * fx), round(y * fy), round((x + w) * fx), round((y + h) * fy)
    return f"[{y1}, {x1}, {y2}, {x2}]" if job.frame == "gemini" else f"x1 {x1}, y1 {y1}, x2 {x2}, y2 {y2}"


def _from_frame(row: dict, item: Item, job: Job, size: tuple[int, int]) -> dict | None:
    if job.frame == "gemini":
        b = row.get("box_2d") or []
        if len(b) != 4:
            return None
        y1, x1, y2, x2 = b
    else:
        x1, y1, x2, y2 = (row["box"][k] for k in ("x1", "y1", "x2", "y2"))
    fx, fy = (item.width / size[0], item.height / size[1]) if job.frame == "pixels" else (item.width / 1000, item.height / 1000)
    x1, x2, y1, y2 = min(x1, x2) * fx, max(x1, x2) * fx, min(y1, y2) * fy, max(y1, y2) * fy
    try:
        return clean("box", {"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1}, item.width, item.height)
    except BadShape:
        return None


# ---- the questions
def _names(job: Job) -> str:
    return "\n".join(f"- {n}" for n in job.ids)


def _rules(job: Job) -> str:
    return f"\n\nThe project's own rules, written by its owner:\n{job.rules.strip()}" if job.rules.strip() else ""


def _name_of(job: Job, i: int | None) -> str:
    return next((n for k, n in job.labels if k == i), "no label")


def questions(job: Job, item: Item, anns: list[Annotation]) -> list[Question]:
    names = {"type": "string", "enum": list(job.ids)}
    if job.kind == "image":
        pic = _picture(item, job)
        size = (pic.w, pic.h)
        key, box = BOX[job.frame]
        where = WHERE[job.frame].format(w=pic.w, h=pic.h)
        if job.mode != "review":
            return [Question("You label images for a data set. Find every object in the image that belongs to one of the labels below. For each one, give its label and one box that touches the outer edges of the part you can see, with no empty margin. "
                             f"Leave out anything that fits none of the labels, and anything you are not reasonably sure about. If there is nothing, return an empty list.\n\nLabels:\n{_names(job)}\n\n{where}{_rules(job)}",
                             [pic, "Label this image."], _list("objects", label=names, **{key: box}), size)]
        rows = "\n".join(f"{i}. {_name_of(job, a.label_id)}, {'box' if a.kind == 'box' else 'outline inside this box'}: {_to_frame(bounds(a.kind, a.data), item, job, size)}" for i, a in enumerate(anns, 1))
        return [Question("You check labels that a person drew on an image. Report only real mistakes that someone training a model would want fixed. Small differences of taste are not mistakes. If everything is right, return an empty list.\n\n"
                         "Work in two steps. First check every label in the list. Then look over the whole image again, also at small and pale objects and near the edges, and count the objects that belong to each label. If there are more objects than labels, report each one without a label as missing.\n\nKinds of problem:\n- move: the object is there, but its box clearly cuts off part of it, leaves a wide empty margin, or is much too big. Give the correct box.\n- rename: the object has the wrong label. Give the correct label.\n"
                         "- missing: an object that belongs to one of the labels has no label at all. Use number 0, and give its label and box.\n- extra: nothing in that place belongs to any of the labels, or the same object is labelled twice. If the object is there and only its box is bad, use move.\n\n"
                         f"Always fill in every field. When the label or the box is not the problem, repeat the one that is there. In \"reason\", say in one or two short, plain sentences what is wrong, for the person who drew it. An outline follows the object's shape, so do not report it as move.\n\nLabels:\n{_names(job)}\n\n{where}{_rules(job)}",
                         [pic, f"The labels on this image:\n{rows or '(none)'}"], _list("problems", number=WHOLE, problem={"type": "string", "enum": ["move", "rename", "missing", "extra"]}, label=names, **{key: box}, reason=WORDS), size)]
    return _voice(job, item, anns, names)


ABOUT = {"speech": "The labels say who is speaking.", "health": "The labels name parts of a voice recording, such as breathing, a held vowel or a cough. Do not judge the person's health.", "sounds": "The labels name sounds.", "clip": "One label describes the whole recording."}


def _voice(job: Job, item: Item, anns: list[Annotation], names: dict) -> list[Question]:
    about, listen, speech = ABOUT[job.type or "speech"], job.hears, job.type == "speech"
    s = sound.Sound(item) if listen else None
    if job.type == "clip":
        heard = _sound(s, 0, min(PIECE, s.seconds))
        if job.mode != "review":
            return [Question(f"You label recordings for a data set. {about} Listen, and choose the label that fits best.\n\nLabels:\n{_names(job)}{_rules(job)}", [heard, "Label this recording."], _object(label=names), seconds=s.seconds)]
        now = _name_of(job, anns[0].label_id) if anns else "no label"
        return [Question(f"You check labels that a person gave to recordings. {about} Say whether the label is right. If it is wrong, give the correct one. If it is right, repeat it. In \"reason\", say why in one short, plain sentence.\n\nLabels:\n{_names(job)}{_rules(job)}",
                         [heard, f"The label on this recording: {now}"], _object(right={"type": "boolean"}, label=names, reason=WORDS), seconds=s.seconds)]
    if not listen:  # words only
        rows = "\n".join(f"{i}. [{a.data['a']:.1f} to {a.data['b']:.1f}] {_name_of(job, a.label_id)}: {a.text}" for i, a in enumerate(anns, 1) if a.text)
        return [] if not rows else [Question(
            f"You check a transcript that a person wrote. You cannot hear the recording, so report only what the words themselves show: spelling mistakes, a wrong word that sounds like the right one, a repeated or missing word, or a speaker who does not fit the conversation. {about} "
            "Do not change the way people speak, and do not tidy up their grammar. If everything looks right, return an empty list.\n\nKinds of problem:\n- text: give the whole corrected text of that part.\n- rename: give the correct speaker.\n\n"
            f"Always fill in every field. When the speaker or the text is not the problem, repeat the one that is there. In \"reason\", say in one short, plain sentence what is wrong. Write corrected text in the language of the transcript.\n\nLabels:\n{_names(job)}{_rules(job)}",
            [f"The transcript:\n{rows}"], _list("problems", number=WHOLE, problem={"type": "string", "enum": ["text", "rename"]}, label=names, text=WORDS, reason=WORDS), seconds=item.duration)]
    out = []
    t = 0.0
    while t < s.seconds - 0.05:
        end = min(s.seconds, t + PIECE)
        heard, where = _sound(s, t, end), f"The recording is {end - t:.1f} seconds long. Give times in seconds from its start, with two decimals."
        if job.mode != "review":
            text = " Write down exactly what is said, in the language that is spoken." if speech else " Leave the text empty."
            out.append(Question(f"You label recordings for a data set. {about} Find every part that belongs to one of the labels, and say when it starts and ends.{text} Leave out anything you are not reasonably sure about. If there is nothing, return an empty list.\n\nLabels:\n{_names(job)}\n\n{where}{_rules(job)}",
                                [heard, "Label this recording."], _list("parts", label=names, start=NUMBER, end=NUMBER, text=WORDS), start=t, seconds=end - t))
        else:
            rows = "\n".join(f"{i}. [{max(0, a.data['a'] - t):.2f} to {a.data['b'] - t:.2f}] {_name_of(job, a.label_id)}{': ' + a.text if a.text and speech else ''}" for i, a in enumerate(anns, 1) if a.data["b"] > t and a.data["a"] < end)
            out.append(Question("You check labels that a person made on a recording. " + about + " Report only real mistakes that someone training a model would want fixed. Small differences of taste are not mistakes. If everything is right, return an empty list.\n\n"
                                "Kinds of problem:\n- move: the part starts or ends clearly in the wrong place. Give the correct times.\n- rename: it has the wrong label. Give the correct one.\n- missing: something that belongs to one of the labels was not marked. Use number 0.\n- extra: there is nothing like that there, or it is marked twice.\n"
                                + ("- text: the words are written down wrongly. Give the whole corrected text of that part.\n" if speech else "")
                                + f"\nAlways fill in every field. Repeat what is there when it is not the problem. In \"reason\", say in one or two short, plain sentences what is wrong.\n\nLabels:\n{_names(job)}\n\n{where}{_rules(job)}",
                                [heard, f"The labels on this recording:\n{rows or '(none)'}"], _list("problems", number=WHOLE, problem={"type": "string", "enum": ["move", "rename", "missing", "extra", *(["text"] if speech else [])]}, label=names, start=NUMBER, end=NUMBER, text=WORDS, reason=WORDS), start=t, seconds=end - t))
        t = end
    return out


# ---- the answers
def _parse(text: str) -> dict:
    try:
        d = json.loads(text)
    except ValueError:
        raise Trouble("The model gave an answer the app could not read.") from None
    if not isinstance(d, dict):
        raise Trouble("The model gave an answer the app could not read.")
    return d


def _near(kind: str, a: dict, b: Annotation | dict, item: Item) -> float:
    """How far two places are the same, from 0 to 1."""
    k, d = (b.kind, b.data) if isinstance(b, Annotation) else (b["kind"], b["data"])
    if kind == "box":
        return iou(("box", a), (k, d), item.width, item.height) if k in ("box", "poly", "mask") else 0
    return overlap(a, d) if k in ("seg", "freq") else 0


def _place(row: dict, job: Job, item: Item, q: Question) -> dict | None:
    if job.kind == "image":
        return _from_frame(row, item, job, q.size)
    a, b = q.start + float(row["start"]), q.start + float(row["end"])
    try:
        return clean("seg", {"a": min(a, b), "b": max(a, b)}, duration=item.duration)
    except BadShape:
        return None


def found(job: Job, item: Item, q: Question, text: str) -> list[dict]:
    """Labels the model made by itself: suggest and sample."""
    d = _parse(text)
    try:
        if job.type == "clip":
            return [{"kind": "tag", "label_id": job.ids[d["label"]], "data": {}, "text": None}]
        kind, out = "box" if job.kind == "image" else "seg", []
        for row in d["objects" if kind == "box" else "parts"][:500]:
            where, lab = _place(row, job, item, q), job.ids.get(row["label"])
            if where and lab and not any(o["label_id"] == lab and _near(kind, where, o, item) > 0.85 for o in out):
                out.append({"kind": kind, "label_id": lab, "data": where, "text": (str(row.get("text") or "").strip()[:5000] or None) if job.type == "speech" else None})
        return out
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Trouble("The model gave an answer the app could not read.") from None


def fresh(new: list[dict], anns: list[Annotation], item: Item, clip: bool) -> list[dict]:
    """Leaves out what is labelled already."""
    if clip:
        return [] if any(a.kind == "tag" and a.label_id for a in anns) else new
    return [n for n in new if not any(a.label_id == n["label_id"] and _near(n["kind"], n["data"], a, item) >= 0.5 for a in anns)]


def _was(a: Annotation) -> dict:
    return {"kind": a.kind, "label_id": a.label_id, "data": a.data, "text": a.text}


def _title(a: Annotation, b: dict, kind: str) -> str:
    """What is wrong with a place, worked out from the two places themselves."""
    if kind == "image":
        o, n = bounds(a.kind, a.data), bounds("box", b)
        gaps = [n[0] - o[0], n[1] - o[1], o[0] + o[2] - n[0] - n[2], o[1] + o[3] - n[1] - n[3]]
        few = 0.02 * max(o[2], o[3])
        return "Box is too loose" if min(gaps) > -few else "Box is too tight" if max(gaps) < few else "Box is in the wrong place"
    o, few = a.data, 0.02 * (a.data["b"] - a.data["a"])
    return "Too long" if b["a"] >= o["a"] - few and b["b"] <= o["b"] + few else "Too short" if b["a"] <= o["a"] + few and b["b"] >= o["b"] - few else "In the wrong place"


def disagree(job: Job, item: Item, anns: list[Annotation], q: Question, text: str) -> list[dict]:
    """The labels the model would change, each with a reason."""
    d, out, seen = _parse(text), [], set()
    try:
        if job.type == "clip":
            lab, a = job.ids[d["label"]], anns[0] if anns else None
            if d["right"] or (a and a.label_id == lab):
                return []
            return [{"kind": "relabel" if a else "add", "target": a.uid if a else None, "title": f"{d['label']}, not {_name_of(job, a.label_id)}" if a else f"{d['label']} is missing", "reason": str(d["reason"])[:400],
                     "data": {"kind": "tag", "label_id": lab, "data": {}, "text": a.text if a else None, "was": _was(a) if a else None}}]
        kind = "box" if job.kind == "image" else "seg"
        for row in d["problems"][:200]:
            what, n, lab, reason = row["problem"], row["number"], job.ids.get(row["label"]), str(row["reason"]).strip()[:400]
            if what == "missing":
                where = _place(row, job, item, q)
                if not where or not lab or any(_near(kind, where, a, item) >= 0.5 for a in anns) or any(o["kind"] == "add" and _near(kind, where, o["data"], item) >= 0.5 for o in out):
                    continue
                words = (str(row.get("text") or "").strip() or None) if job.type == "speech" else None
                out.append({"kind": "add", "target": None, "title": f"{row['label']} is missing", "reason": reason, "data": {"kind": kind, "label_id": lab, "data": where, "text": words, "was": None}})
                continue
            if not isinstance(n, int) or not 1 <= n <= len(anns) or n in seen:
                continue
            a = anns[n - 1]
            new = _was(a)
            if what == "extra":
                k, title = "remove", f"{_name_of(job, a.label_id)} may not belong here"
            elif what == "rename":
                if not lab or lab == a.label_id:
                    continue
                k, title, new["label_id"] = "relabel", f"{row['label']}, not {_name_of(job, a.label_id)}", lab
            elif what == "text":
                words = str(row["text"]).strip()
                if not words or words == (a.text or "").strip():
                    continue
                k, title, new["text"] = "change", "The words may be wrong", words[:5000]
            else:
                where = _place(row, job, item, q)
                if not where or a.kind not in ("box", "seg") or _near(kind, where, a, item) >= 0.9:
                    continue  # too small a difference to bother anyone with
                k, title, new["data"] = "change", _title(a, where, job.kind), {**a.data, **where}
            seen.add(n)
            out.append({"kind": k, "target": a.uid, "title": title[:200], "reason": reason, "data": new | {"was": _was(a)}})
        return out
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Trouble("The model gave an answer the app could not read.") from None


def can_check(job_kind: str, type: str | None, anns: list[Annotation]) -> list[Annotation]:
    """The labels a model is asked about: things with a place and a name, not notes."""
    if job_kind == "image":
        return [a for a in anns if a.kind in ("box", "poly", "mask")]
    return [a for a in anns if a.kind == "tag" and a.label_id] if type == "clip" else [a for a in anns if a.kind in ("seg", "freq")]
