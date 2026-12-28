"""Reading and writing label files that other tools use."""
import csv
import io
import json
import re
import uuid
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image
from scipy import ndimage

from . import config, shapes
from .guard import tidy
from .models import Annotation, Group, Item, Label, Project

APP = "Earmark Annotate"
OLD_APP = "Annotation Pro Max"  # the name until 28 December 2026: its files still open
MOST_LABELS = 20_000  # on one file
MOST_TEXT = 20_000
BAD = (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, ArithmeticError, RecursionError, MemoryError, csv.Error, ET.ParseError)


@dataclass
class Read:
    """One label found in a file, before it is matched to the project."""
    file: str
    kind: str
    label: str | None
    data: dict
    text: str | None = None
    source: str = ""  # the label file it came from, and its place there
    number: int = 0


@dataclass
class Found:
    labels: list[Read] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    colors: dict[str, str] = field(default_factory=dict)
    skeleton: dict | None = None
    status: dict[str, str] = field(default_factory=dict)
    left: dict[tuple[str, str], list[int]] = field(default_factory=dict)

    def leave(self, name: str, what: str, number: int) -> None:
        """One line or label that makes no sense. The rest of the file is still used."""
        self.left.setdefault((name, what), []).append(number)

    def finish(self) -> None:
        """Checks what was read, whatever the file claimed, and says what was left out."""
        good = []
        for r in self.labels:
            if not isinstance(r.file, str) or not isinstance(r.kind, str) or not isinstance(r.data, dict) or not isinstance(r.label, (str, int, float, type(None))) or not isinstance(r.text, (str, int, float, type(None))):
                self.leave(r.source, "label", r.number)
                continue
            r.file, r.label, r.text = tidy(r.file), None if r.label is None else tidy(str(r.label)), None if r.text is None else tidy(str(r.text))[:MOST_TEXT]
            good.append(r)
        self.labels = good
        for (name, what), n in self.left.items():
            self.problems.append(f"{name}: {what} {n[0]:,} could not be read and was left out." if len(n) == 1 else f"{name}: {len(n):,} {what}s could not be read and were left out. The first is {what} {n[0]:,}.")


def stem(name: str) -> str:
    return PurePosixPath(name.replace("\\", "/")).name.rsplit(".", 1)[0].lower()


# ---------------------------------------------------------------- reading
def read_all(files: list[tuple[str, bytes]], project: Project, sizes: dict[str, Item]) -> Found:
    out = Found()
    names: list[str] = []
    for name, raw in files:
        low = name.lower()
        if low.endswith((".yaml", ".yml", ".names")) or (project.kind == "image" and low in ("classes.txt", "labels.txt", "obj.names", "_darknet.labels")):
            names = class_names(text_of(raw), low) or names
    known = {x.name.lower(): x.name for x in project.labels}
    for name, raw in files:
        ext, before = name.lower().rsplit(".", 1)[-1], len(out.labels)
        try:
            if ext == "json":
                d = json.loads(text_of(raw))
                if isinstance(d, dict) and d.get("app") in (APP, OLD_APP):
                    own_json(d, out, name)
                elif project.kind == "image" and isinstance(d, dict) and "images" in d and "annotations" in d:
                    coco(d, out, name)
                else:
                    out.problems.append(f"{name}: this JSON layout is not one the app knows.")
            elif ext == "csv":
                own_csv(text_of(raw), project.kind, out, name)
            elif project.kind == "image":
                if ext == "xml":
                    voc(raw, out, name)
                elif ext == "txt" and name.lower() not in ("classes.txt", "labels.txt", "readme.txt", "about.txt", "train.txt", "val.txt", "test.txt", "requirements.txt"):
                    yolo(text_of(raw), name, names, sizes, out)
            elif ext == "txt" and name.lower() not in ("readme.txt", "about.txt"):
                audacity(text_of(raw), name, known, project.voice_type, out)
            elif ext == "textgrid":
                textgrid(text_of(raw), name, project.voice_type, out)
            elif ext == "rttm":
                rttm(text_of(raw), name, known, out)
            elif ext in ("srt", "vtt"):
                subtitles(text_of(raw), name, known, out)
        except json.JSONDecodeError as e:
            out.problems.append(f"{name}: this is not a complete JSON file. The problem is at line {e.lineno:,}.")
        except ET.ParseError as e:
            out.problems.append(f"{name}: this is not a complete XML file. The problem is at line {e.position[0]:,}.")
        except BAD:
            out.problems.append(f"{name}: the file is damaged, or it has another layout than its ending says.")
        for n, r in enumerate(out.labels[before:], 1):
            r.source, r.number = name, n
    out.finish()
    return out


def text_of(raw: bytes) -> str:
    for enc in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def class_names(t: str, name: str) -> list[str]:
    if not name.endswith((".yaml", ".yml")):
        return [x.strip() for x in t.splitlines() if x.strip()]
    m = re.search(r"^names:[ \t]*(\[.*?\])", t, re.S | re.M)
    if m:
        return [a or b or c.strip() for a, b, c in re.findall(r"""'([^']*)'|"([^"]*)"|([^\[\],'"\n]+)""", m[1]) if (a or b or c.strip())]
    m = re.search(r"^names:[ \t]*\n((?:[ \t]*(?:-|\d+:).*\n?)+)", t, re.M)
    if not m:
        return []
    return [re.sub(r"^\s*(?:-|\d+:)\s*", "", x).strip().strip("'\"") for x in m[1].splitlines() if x.strip()]


def unrle(counts, h: int, w: int) -> np.ndarray:
    """COCO's column-by-column mask, plain or packed into text."""
    if isinstance(counts, str):
        nums, p = [], 0
        while p < len(counts):
            x, k, more = 0, 0, True
            while more:
                c = ord(counts[p]) - 48
                x |= (c & 0x1F) << 5 * k
                more = bool(c & 0x20)
                p, k = p + 1, k + 1
                if k > 12:
                    raise ValueError
                if not more and c & 0x10:
                    x |= -1 << 5 * k
            nums.append(x + nums[-2] if len(nums) > 2 else x)
        counts = nums
    runs = np.asarray(counts, dtype=np.int64)
    if not 0 < h * w <= config.MAX_PIXELS or runs.ndim != 1 or (runs < 0).any() or (runs > h * w).any() or runs.sum() != h * w:
        raise ValueError
    return np.repeat(np.arange(len(runs)) % 2 == 1, runs).reshape(w, h).T


def coco(d: dict, out: Found, name: str) -> None:
    pics = {i["id"]: i for i in d["images"]}
    cats = {c["id"]: c for c in d.get("categories", [])}
    for c in cats.values():
        if c.get("keypoints") and not out.skeleton:
            out.skeleton = {"points": [str(k) for k in c["keypoints"]], "edges": [[a - 1, b - 1] for a, b in c.get("skeleton") or []]}
    for n, a in enumerate(d["annotations"], 1):
        try:
            coco_one(a, pics, cats, out)
        except BAD:
            out.leave(name, "label", n)


def coco_one(a: dict, pics: dict, cats: dict, out: Found) -> None:
    pic, label = pics[a["image_id"]], str(cats[a["category_id"]]["name"]) if a.get("category_id") in cats else None
    f, seg = pic["file_name"], a.get("segmentation")
    if a.get("keypoints") and any(a["keypoints"][2::3]):
        k = a["keypoints"]
        out.labels.append(Read(f, "key", label, {"pts": [[k[i], k[i + 1], int(k[i + 2])] for i in range(0, len(k), 3)]}))
        return
    if isinstance(seg, dict):
        h, w = seg["size"]
        m = shapes.pack(unrle(seg["counts"], h, w))
        if m:
            out.labels.append(Read(f, "mask", label, m))
    elif seg and len(seg) == 1 and len(seg[0]) >= 6:
        out.labels.append(Read(f, "poly", label, {"pts": [list(p) for p in zip(seg[0][::2], seg[0][1::2])]}))
    elif seg and len(seg) > 1 and pic.get("width"):
        if not 0 < pic["height"] * pic["width"] <= config.MAX_PIXELS:
            raise ValueError
        m = np.zeros((pic["height"], pic["width"]), bool)
        for s in seg:
            m |= shapes.full_mask("poly", {"pts": list(zip(s[::2], s[1::2]))}, pic["width"], pic["height"])
        p = shapes.pack(m)
        if p:
            out.labels.append(Read(f, "mask", label, p))
    elif a.get("bbox"):
        x, y, w, h = a["bbox"]
        out.labels.append(Read(f, "box", label, {"x": x, "y": y, "w": w, "h": h}))


def yolo(t: str, name: str, names: list[str], sizes: dict[str, Item], out: Found) -> None:
    item = sizes.get(stem(name))
    if not item:
        out.problems.append(f"{name}: no image in this project has this name.")
        return
    W, H = item.width, item.height
    for no, line in enumerate(t.splitlines(), 1):
        v = line.split()
        if not v:
            continue
        try:
            c, n = int(float(v[0])), [float(x) for x in v[1:]]
            if c < 0 or not all(-1 <= x <= 2 for x in n):  # places are parts of the picture, so pixels do not belong here
                raise ValueError
            label = names[c] if c < len(names) else f"Class {c}"
            if len(n) in (4, 5):
                x, y, w, h = n[:4]
                out.labels.append(Read(item.name, "box", label, {"x": (x - w / 2) * W, "y": (y - h / 2) * H, "w": w * W, "h": h * H}))
            elif len(n) >= 6 and len(n) % 2 == 0:
                out.labels.append(Read(item.name, "poly", label, {"pts": [[a * W, b * H] for a, b in zip(n[::2], n[1::2])]}))
            else:
                raise ValueError
        except BAD:
            out.leave(name, "line", no)


def voc(raw: bytes, out: Found, name: str) -> None:
    r = ET.fromstring(raw)
    if r.tag != "annotation":
        raise ValueError
    f = r.findtext("filename") or name  # without a name inside, the label file's own name says which picture it is
    for n, o in enumerate(r.iter("object"), 1):
        try:
            b = o.find("bndbox")
            x1, y1, x2, y2 = (float(b.findtext(k)) for k in ("xmin", "ymin", "xmax", "ymax"))
            out.labels.append(Read(f, "box", o.findtext("name"), {"x": x1 - 1, "y": y1 - 1, "w": x2 - x1 + 1, "h": y2 - y1 + 1}))
        except BAD:
            out.leave(name, "label", n)


def speaker(t: str, known: dict[str, str]) -> tuple[str | None, str | None]:
    """Splits "Speaker A: hello" into its label and its words."""
    t = t.strip()
    if t.lower() in known:
        return known[t.lower()], None
    m = re.match(r"^([^:\n]{1,60}):\s+(.+)$", t, re.S)
    return (known.get(m[1].strip().lower(), m[1].strip()), m[2].strip()) if m else (None, t)


def with_speakers(t: str, known: dict[str, str]) -> dict[str, str]:
    """Adds names that the file itself uses as "Name: words", so a line with only the name is understood too."""
    seen = re.findall(r"(?:^|\t)([^:\t\n<>]{1,60}):[ \t]+\S", t, re.M)
    return {s.strip().lower(): s.strip() for s in seen if not re.fullmatch(r"[\d.,\s]*", s)} | known


def audacity(t: str, name: str, known: dict, voice_type: str | None, out: Found) -> None:
    known = with_speakers(t, known)
    last = None
    for no, line in enumerate(t.splitlines(), 1):
        v = line.split("\t")
        if not line.strip():
            continue
        try:
            if line.startswith("\\"):
                if last and len(v) >= 3 and float(v[2]) > float(v[1]) >= 0:
                    last.kind = "freq"
                    last.data |= {"lo": float(v[1]), "hi": float(v[2])}
                continue
            a, b, s = float(v[0].replace(",", ".")), float(v[1].replace(",", ".")), v[2] if len(v) > 2 else ""
        except BAD:
            out.leave(name, "line", no)
            continue
        label, words = speaker(s, known) if s.strip() else (None, None)
        if b <= a:
            last = Read(name, "flag", None, {"t": a}, s.strip() or None)
        else:
            if voice_type != "speech" and label is None and words:
                label, words = words[:80], None
            last = Read(name, "seg", label, {"a": a, "b": b}, words)
        out.labels.append(last)


def textgrid(t: str, name: str, voice_type: str | None, out: Found) -> None:
    """Praat's long and short layouts: both are the same values in the same order."""
    v = [m[1].replace('""', '"') if m[1] is not None else m[2] for m in re.finditer(r'"((?:[^"]|"")*)"|(?<![\w\[])(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?![\w\]])', re.sub(r"\[\d*\]", "", t))]
    k = 2 + 2 if len(v) > 1 and "TextGrid" in v[1] else 2
    tiers, k = int(v[k]), k + 1
    for _ in range(tiers):
        cls, tier = v[k], v[k + 1]
        n, k = int(v[k + 4]), k + 5
        for _ in range(n):
            if cls == "IntervalTier":
                a, b, s = float(v[k]), float(v[k + 1]), v[k + 2].strip()
                k += 3
                if s:
                    own = voice_type == "speech"
                    out.labels.append(Read(name, "seg", tier if own else s[:80], {"a": a, "b": b}, None if not own or s.lower() == tier.lower() else s))
            else:
                a, s = float(v[k]), v[k + 1].strip()
                k += 2
                out.labels.append(Read(name, "flag", None, {"t": a}, s or None))


RTTM_OTHERS = {"SPKR-INFO", "SEGMENT", "LEXEME", "NON-LEX", "NON-SPEECH", "FILLER", "EDIT", "SU", "IP", "CB", "A/P", "NOSCORE", "NO_RT_METADATA"}  # lines that hold something else than who spoke


def rttm(t: str, name: str, known: dict, out: Found) -> None:
    under = {k.replace(" ", "_"): x for k, x in known.items()}
    for no, line in enumerate(t.splitlines(), 1):
        v = line.split()
        if not v or v[0].startswith(";") or v[0].upper() in RTTM_OTHERS:
            continue
        try:
            if v[0].upper() != "SPEAKER":
                raise ValueError
            a = float(v[3])
            out.labels.append(Read(v[1] + ".wav", "seg", under.get(v[7].lower(), v[7].replace("_", " ")), {"a": a, "b": a + float(v[4])}))
        except BAD:
            out.leave(name, "line", no)


def subtitles(t: str, name: str, known: dict, out: Found) -> None:
    known = with_speakers(t, known)

    def sec(s: str) -> float:
        p = [float(x) for x in s.replace(",", ".").split(":")]
        return sum(x * 60**i for i, x in enumerate(reversed(p)))

    used = 0
    for block in re.split(r"\n\s*\n", t.replace("\r\n", "\n")):
        m = re.search(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)[^\n]*\n(.*)", block, re.S)
        if not m:
            continue
        s, who = m[3].strip(), None
        used += 1
        v = re.match(r"<v[^>\s]*\s+([^>]+)>(.*)", s, re.S)
        if v:
            who, s = known.get(v[1].strip().lower(), v[1].strip()), v[2]
        s = re.sub(r"<[^>]+>", "", s).strip()
        if not who:
            who, s = speaker(s, known) if s else (None, None)
        elif s.lower() == who.lower():
            s = ""
        out.labels.append(Read(name, "seg", who, {"a": sec(m[1]), "b": sec(m[2])}, s or None))
    if not used and t.strip() not in ("", "WEBVTT"):
        raise ValueError


def own_json(d: dict, out: Found, name: str) -> None:
    out.colors |= {str(x["name"]): x["color"] for x in d.get("labels") or [] if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(x.get("color")))}
    out.skeleton = out.skeleton or d.get("skeleton")
    n = 0
    for k, f in enumerate(d["files"], 1):
        try:
            if f.get("status") in ("todo", "progress", "review", "done"):
                out.status[f["name"]] = f["status"]
            anns = list(f.get("annotations") or [])
        except BAD:
            out.leave(name, "file", k)
            continue
        for a in anns:
            n += 1
            try:
                out.labels.append(Read(f["name"], a["kind"], a.get("label"), a["data"], a.get("text")))
            except BAD:
                out.leave(name, "label", n)


def own_csv(t: str, kind: str, out: Found, name: str) -> None:
    rows = csv.DictReader(io.StringIO(t))
    head = {h.strip().lower(): h for h in rows.fieldnames or []}
    need = ("file", "label", "x", "y", "width", "height") if kind == "image" else ("file", "label", "start", "end")
    if not all(h in head for h in need):
        out.problems.append(f"{name}: the CSV needs the columns {', '.join(need)}.")
        return
    for no, r in enumerate(rows, 2):
        try:
            csv_row(r, head, kind, out)
        except BAD:
            out.leave(name, "line", no)


def csv_row(r: dict, head: dict, kind: str, out: Found) -> None:
    g = lambda k: (r.get(head[k]) or "").strip() if k in head else ""  # noqa: B023, E731
    text = plain(g("text")) or None
    if kind == "image":
        if g("shape") == "tag":
            out.labels.append(Read(g("file"), "tag", g("label") or None, {}, text))
        elif g("points"):
            p = [[float(n) for n in q.split()] for q in g("points").split(";")]
            out.labels.append(Read(g("file"), {"polygon": "poly", "line": "line", "keypoints": "key"}.get(g("shape"), "poly"), g("label") or None, {"pts": [[q[0], q[1], int(q[2])] if len(q) > 2 else q for q in p]}))
        elif g("width"):
            out.labels.append(Read(g("file"), "box", g("label") or None, {k: float(g(n)) for k, n in (("x", "x"), ("y", "y"), ("w", "width"), ("h", "height"))}))
    elif not g("start"):
        if g("label") or text:
            out.labels.append(Read(g("file"), "tag", g("label") or None, {}, text))
    elif not g("end") or float(g("end")) <= float(g("start")):
        out.labels.append(Read(g("file"), "flag", g("label") or None, {"t": float(g("start"))}, text))
    else:
        data = {"a": float(g("start")), "b": float(g("end"))}
        if g("low hz"):
            data |= {"lo": float(g("low hz")), "hi": float(g("high hz"))}
        r3 = {k: int(g(k)) for k in shapes.RATINGS if g(k)}
        if r3:
            data["r"] = r3
        out.labels.append(Read(g("file"), "freq" if "lo" in data else "seg", g("label") or None, data, text))


# ---------------------------------------------------------------- writing
@dataclass
class Row:
    item: Item
    name: str  # unique within the export
    group: str
    anns: list[Annotation]
    size: tuple[int, int] | None = None  # when the picture in the export has another size
    extra: dict = field(default_factory=dict)

    @property
    def wh(self) -> tuple[int, int]:
        return self.size or (self.item.width or 0, self.item.height or 0)


IMAGE_FORMATS = {"coco": {"box", "poly", "mask", "key"}, "yolo": {"box", "poly", "mask"}, "yolo-seg": {"box", "poly", "mask"}, "voc": {"box", "poly", "mask"}, "masks": {"box", "poly", "mask", "line"},
                 "csv": {"box", "poly", "mask", "line", "key", "tag"}, "json": {"box", "poly", "mask", "line", "key", "tag"}}
VOICE_FORMATS = {"json": {"seg", "flag", "freq", "tag"}, "csv": {"seg", "flag", "freq", "tag"}, "audacity": {"seg", "flag", "freq"}, "textgrid": {"seg", "flag"}, "rttm": {"seg"}, "srt": {"seg"}, "vtt": {"seg"}}


def left_out(fmt: str, project: Project, kind: str, label_id: int | None) -> bool:
    """Whether a format cannot hold this label."""
    if kind not in (IMAGE_FORMATS if project.kind == "image" else VOICE_FORMATS)[fmt]:
        return True
    return label_id is None and (fmt in ("coco", "yolo", "yolo-seg", "voc", "masks", "rttm"))


def plain(s: str) -> str:
    return s[1:] if s[:2] in ("'=", "'+", "'-", "'@") else s


def cell(s: str | None) -> str:
    """Stops spreadsheet programs from running text as a formula."""
    s = s or ""
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def write(fmt: str, project: Project, rows: list[Row], split_dirs: bool) -> Iterator[tuple[str, bytes]]:
    """Yields (path in the ZIP, content) for the label files."""
    labels = list(project.labels)
    index = {x.id: i for i, x in enumerate(labels)}
    name = {x.id: x.name for x in labels}
    keep = [Row(r.item, r.name, r.group, [a for a in r.anns if not left_out(fmt, project, a.kind, a.label_id)], r.size, r.extra) for r in rows]
    where = (lambda r: (r.item.split or "train") + "/") if split_dirs else (lambda r: "")
    if fmt == "json":
        yield "labels.json", json.dumps(full_json(project, keep, name), ensure_ascii=False, indent=1).encode()
    elif fmt == "csv":
        yield "labels.csv", b"\xef\xbb\xbf" + (image_csv if project.kind == "image" else voice_csv)(keep, name, split_dirs).encode()
    elif fmt == "coco":
        by: dict[str, list[Row]] = defaultdict(list)
        for r in keep:
            by[r.item.split or "train" if split_dirs else "all"].append(r)
        for part, rs in by.items():
            yield f"annotations/{'instances_' + part if split_dirs else 'instances'}.json", json.dumps(coco_out(project, rs, index), ensure_ascii=False).encode()
    elif fmt in ("yolo", "yolo-seg"):
        parts = sorted({r.item.split or "train" for r in keep}) if split_dirs else ["train"]
        for r in keep:
            yield f"labels/{(r.item.split or 'train') if split_dirs else 'train'}/{r.name.rsplit('.', 1)[0]}.txt", yolo_out(r, index, fmt == "yolo-seg").encode()
        q = lambda s: "'" + s.replace("'", "''") + "'"  # noqa: E731
        paths = "".join(f"{p}: images/{p}\n" for p in parts) + ("" if "val" in parts else "val: images/train\n")
        yield "data.yaml", (f"path: .\n{paths}nc: {len(labels)}\nnames:\n" + "".join(f"  {i}: {q(x.name)}\n" for i, x in enumerate(labels))).encode()
        yield "classes.txt", "\n".join(x.name for x in labels).encode()
    elif fmt == "voc":
        for r in keep:
            yield f"{where(r)}Annotations/{r.name.rsplit('.', 1)[0]}.xml", voc_out(r, name).encode()
    elif fmt == "masks":
        pal = [0, 0, 0] + [int(x.color[i : i + 2], 16) for x in labels for i in (1, 3, 5)]
        for r in keep:
            w, h = r.wh
            m = np.zeros((h, w), np.uint8)
            for a in r.anns:
                m[shapes.full_mask(a.kind, a.data, w, h)] = index[a.label_id] + 1
            im = Image.fromarray(m, "P")
            im.putpalette(pal[:768])
            b = io.BytesIO()
            im.save(b, "PNG", optimize=True)
            yield f"{where(r)}masks/{r.name.rsplit('.', 1)[0]}.png", b.getvalue()
        yield "classes.csv", ("value,label,color\n0,background,#000000\n" + "".join(f"{i + 1},{csv_cell(x.name)},{x.color}\n" for i, x in enumerate(labels))).encode()
    else:
        for r in keep:
            fn, ext = {"audacity": (audacity_out, "txt"), "textgrid": (textgrid_out, "TextGrid"), "rttm": (rttm_out, "rttm"), "srt": (srt_out, "srt"), "vtt": (vtt_out, "vtt")}[fmt]
            yield f"{where(r)}{r.name.rsplit('.', 1)[0]}.{ext}", fn(r, name, project).encode()


def csv_cell(s: str) -> str:
    b = io.StringIO()
    csv.writer(b, lineterminator="").writerow([cell(s)])
    return b.getvalue()


def full_json(project: Project, rows: list[Row], name: dict) -> dict:
    return {"app": APP, "version": 1, "project": project.name, "kind": project.kind, "voice_type": project.voice_type, "skeleton": project.skeleton,
            "labels": [{"name": x.name, "color": x.color} for x in project.labels],
            "files": [{"name": r.name, "group": r.group, "status": r.item.status, "split": r.item.split,
                       **({"width": r.wh[0], "height": r.wh[1]} if project.kind == "image" else {"seconds": r.extra.get("seconds", r.item.duration), "rate": r.item.rate}),
                       "annotations": [{"kind": a.kind, "label": name.get(a.label_id), "data": a.data, "text": a.text, "source": a.source, **({"measured": r.extra["measured"][a.uid]} if a.uid in r.extra.get("measured", {}) else {})} for a in r.anns]} for r in rows]}


def image_csv(rows: list[Row], name: dict, split: bool) -> str:
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(["file", "group", "label", "shape", "x", "y", "width", "height", "points", "text", "split", "status"])
    kinds = {"box": "box", "poly": "polygon", "mask": "mask", "line": "line", "key": "keypoints", "tag": "tag"}
    for r in rows:
        for a in r.anns or [None]:
            if a is None:
                w.writerow([cell(r.name), cell(r.group), "", "", "", "", "", "", "", "", r.item.split or "", r.item.status])
                continue
            box = [round(v, 2) for v in (shapes.bounds(a.kind, a.data) or ())] if a.kind != "tag" else []
            pts = a.data.get("pts") or (shapes.outline_of("mask", a.data)[:1] or [None])[0] if a.kind == "mask" else a.data.get("pts")
            w.writerow([cell(r.name), cell(r.group), cell(name.get(a.label_id)), kinds[a.kind], *(box or [""] * 4), ";".join(" ".join(f"{v:g}" for v in p) for p in pts or []), cell(a.text), r.item.split or "", r.item.status])
    return b.getvalue()


MEASURED = {"pitch": "mean pitch hz", "low": "lowest pitch hz", "high": "highest pitch hz", "loud": "loudness db", "jitter": "jitter %", "shimmer": "shimmer %", "hnr": "tone to noise db", "voiced": "voiced %"}


def none(v):
    return "" if v is None else v


def voice_csv(rows: list[Row], name: dict, split: bool) -> str:
    more = MEASURED if any("measured" in r.extra for r in rows) else {}
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow(["file", "group", "label", "start", "end", "low hz", "high hz", "text", *shapes.RATINGS, "split", "status", *more.values()])
    for r in rows:
        for a in sorted(r.anns, key=lambda a: a.data.get("a", a.data.get("t", -1))) or [None]:
            if a is None:
                w.writerow([cell(r.name), cell(r.group), *[""] * 9, r.item.split or "", r.item.status, *[""] * len(more)])
                continue
            d = a.data
            w.writerow([cell(r.name), cell(r.group), cell(name.get(a.label_id)), d.get("a", d.get("t", "")), d.get("b", ""), d.get("lo", ""), d.get("hi", ""), cell(a.text), *(d.get("r", {}).get(k, "") for k in shapes.RATINGS), r.item.split or "", r.item.status, *(none(r.extra.get("measured", {}).get(a.uid, {}).get(k)) for k in more)])
    return b.getvalue()


def coco_out(project: Project, rows: list[Row], index: dict) -> dict:
    sk = project.skeleton
    images, anns = [], []
    npts = len(sk["points"]) if sk else max((len(a.data["pts"]) for r in rows for a in r.anns if a.kind == "key"), default=0)
    for i, r in enumerate(rows, 1):
        w, h = r.wh
        images.append({"id": i, "file_name": r.name, "width": w, "height": h})
        for a in r.anns:
            d = {"id": len(anns) + 1, "image_id": i, "category_id": index[a.label_id] + 1, "iscrowd": 0}
            x, y, bw, bh = shapes.bounds(a.kind, a.data)
            d["bbox"], d["area"], d["segmentation"] = [round(v, 2) for v in (x, y, bw, bh)], round(shapes.area(a.kind, a.data), 2), []
            if a.kind == "poly":
                d["segmentation"] = [[v for p in a.data["pts"] for v in p]]
            elif a.kind == "mask":
                m = shapes.mask_of(a.data)
                outer = shapes.outlines(m, a.data["x"], a.data["y"])
                if not np.array_equal(ndimage.binary_fill_holes(m), m):  # outlines cannot show holes
                    f = shapes.full_mask("mask", a.data, w, h).T
                    d["segmentation"] = {"size": [h, w], "counts": shapes.to_rle(f)}
                else:
                    d["segmentation"] = [[v for p in o for v in p] for o in outer]
            elif a.kind == "key":
                pts = (a.data["pts"] + [[0, 0, 0]] * npts)[:npts]
                d["keypoints"], d["num_keypoints"], d["area"] = [v for p in pts for v in p], sum(1 for p in pts if p[2]), round(bw * bh, 2)
            anns.append(d)
    cats = [{"id": i + 1, "name": x.name, **({"keypoints": sk["points"] if sk else [str(k + 1) for k in range(npts)], "skeleton": [[a + 1, b + 1] for a, b in (sk["edges"] if sk else [])]} if npts else {})} for i, x in enumerate(project.labels)]
    return {"info": {"description": project.name}, "images": images, "annotations": anns, "categories": cats}


def yolo_out(r: Row, index: dict, outline: bool) -> str:
    w, h = r.wh
    f = lambda v: f"{min(1, max(0, v)):.6f}"  # noqa: E731
    out = []
    for a in r.anns:
        c = index[a.label_id]
        if outline:
            out += [f"{c} " + " ".join(f"{f(x / w)} {f(y / h)}" for x, y in p) for p in shapes.outline_of(a.kind, a.data)]
        else:
            x, y, bw, bh = shapes.bounds(a.kind, a.data)
            out.append(f"{c} {f((x + bw / 2) / w)} {f((y + bh / 2) / h)} {f(bw / w)} {f(bh / h)}")
    return "\n".join(out) + ("\n" if out else "")


def voc_out(r: Row, name: dict) -> str:
    w, h = r.wh
    objs = ""
    for a in r.anns:
        x, y, bw, bh = shapes.bounds(a.kind, a.data)
        objs += (f"  <object>\n    <name>{escape(name[a.label_id])}</name>\n    <pose>Unspecified</pose>\n    <truncated>0</truncated>\n    <difficult>0</difficult>\n    <bndbox>\n      <xmin>{round(x) + 1}</xmin>\n"
                 f"      <ymin>{round(y) + 1}</ymin>\n      <xmax>{max(round(x) + 1, round(x + bw))}</xmax>\n      <ymax>{max(round(y) + 1, round(y + bh))}</ymax>\n    </bndbox>\n  </object>\n")
    return f"<annotation>\n  <folder>images</folder>\n  <filename>{escape(r.name)}</filename>\n  <size>\n    <width>{w}</width>\n    <height>{h}</height>\n    <depth>3</depth>\n  </size>\n  <segmented>0</segmented>\n{objs}</annotation>\n"


def segs(r: Row, *kinds: str) -> list[Annotation]:
    return sorted((a for a in r.anns if a.kind in kinds), key=lambda a: a.data.get("a", a.data.get("t", 0)))


def said(a: Annotation, name: dict) -> str:
    who, t = name.get(a.label_id), re.sub(r"\s+", " ", a.text or "")
    return f"{who}: {t}" if who and t else who or t


def audacity_out(r: Row, name: dict, _) -> str:
    out = ""
    for a in segs(r, "seg", "freq", "flag"):
        d = a.data
        out += f"{d.get('a', d.get('t')):.6f}\t{d.get('b', d.get('t')):.6f}\t{said(a, name)}\n"
        if a.kind == "freq":
            out += f"\\\t{d['lo']:.6f}\t{d['hi']:.6f}\n"
    return out


def textgrid_out(r: Row, name: dict, project: Project) -> str:
    end = r.extra.get("seconds", r.item.duration)
    q = lambda s: '"' + s.replace('"', '""') + '"'  # noqa: E731
    tiers: list[tuple[str, list[tuple[float, float, str]]]] = []

    def lay(title: str, rows: list[tuple[float, float, str]]) -> None:
        """Praat tiers cannot hold overlaps, so overlapping parts go to an extra tier."""
        lanes: list[list[tuple[float, float, str]]] = []
        for s in sorted(rows):
            lane = next((x for x in lanes if x[-1][1] <= s[0] + 1e-9), None)
            lane.append(s) if lane else lanes.append([s])
        tiers.extend((title, x) for x in lanes)

    if project.voice_type == "speech":
        for lid in dict.fromkeys(a.label_id for a in segs(r, "seg")):
            lay(name.get(lid, "No label"), [(a.data["a"], a.data["b"], a.text or name.get(lid, "speech")) for a in segs(r, "seg") if a.label_id == lid])
    else:
        lay("Parts", [(a.data["a"], a.data["b"], name.get(a.label_id) or a.text or "part") for a in segs(r, "seg")])
    flags = segs(r, "flag")
    out = f'File type = "ooTextFile"\nObject class = "TextGrid"\n\nxmin = 0\nxmax = {end}\ntiers? <exists>\nsize = {len(tiers) + bool(flags)}\nitem []:\n'
    for i, (title, rows) in enumerate(tiers, 1):
        full, at = [], 0.0
        for a, b, s in rows:
            if a > at + 1e-9:
                full.append((at, a, ""))
            full.append((max(a, at), b, s))
            at = b
        if at < end - 1e-9:
            full.append((at, end, ""))
        out += f'    item [{i}]:\n        class = "IntervalTier"\n        name = {q(title)}\n        xmin = 0\n        xmax = {end}\n        intervals: size = {len(full)}\n'
        out += "".join(f"        intervals [{k}]:\n            xmin = {a}\n            xmax = {b}\n            text = {q(s)}\n" for k, (a, b, s) in enumerate(full, 1))
    if flags:
        out += f'    item [{len(tiers) + 1}]:\n        class = "TextTier"\n        name = "Markers"\n        xmin = 0\n        xmax = {end}\n        points: size = {len(flags)}\n'
        out += "".join(f"        points [{k}]:\n            number = {a.data['t']}\n            mark = {q(said(a, name))}\n" for k, a in enumerate(flags, 1))
    return out


def rttm_out(r: Row, name: dict, _) -> str:
    one = lambda x: re.sub(r"\s+", "_", x)  # noqa: E731
    f = one(r.name.rsplit(".", 1)[0])
    return "".join(f"SPEAKER {f} 1 {a.data['a']:.3f} {a.data['b'] - a.data['a']:.3f} <NA> <NA> {one(name[a.label_id])} <NA> <NA>\n" for a in segs(r, "seg"))


def stamp(t: float, sep: str) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{sep}{ms % 1000:03}"


def srt_out(r: Row, name: dict, _) -> str:
    return "\n".join(f"{i}\n{stamp(a.data['a'], ',')} --> {stamp(a.data['b'], ',')}\n{said(a, name)}\n" for i, a in enumerate(segs(r, "seg"), 1))


def vtt_out(r: Row, name: dict, _) -> str:
    def words(a):
        who, t = name.get(a.label_id), escape(re.sub(r"\s+", " ", a.text or ""))
        return f"<v {escape(who)}>{t or escape(who)}" if who else t

    return "WEBVTT\n\n" + "\n".join(f"{stamp(a.data['a'], '.')} --> {stamp(a.data['b'], '.')}\n{words(a)}\n" for a in segs(r, "seg"))


def rows_of(items: list[Item], groups: list[Group], anns: dict[int, list[Annotation]]) -> list[Row]:
    """Gives every file a name of its own, even when two folders hold the same one."""
    title, used, out = {g.id: g.name for g in groups}, set(), []
    for i in items:
        s, _, ext = i.name.rpartition(".")
        n = i.name
        if (s or n).lower() in used:
            n = f"{s}_{i.id}.{ext}"
        used.add(n.rpartition(".")[0].lower())
        out.append(Row(i, n, title.get(i.group_id, ""), anns.get(i.id, [])))
    return out


def new_uid() -> str:
    return uuid.uuid4().hex[:16]


def color_for(n: int) -> str:
    c = ["#3B8EEA", "#8E4EC6", "#5BB318", "#F5A524", "#E54D9C", "#12A594", "#E5484D", "#7A8594"]
    return c[n % len(c)]


__all__ = ["Label", "read_all", "write"]
