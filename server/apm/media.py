"""Reading image and audio files safely, and making thumbnails."""
import errno
import hashlib
import io
import lzma
import re
import shutil
import time
import uuid
import warnings
import zipfile
import zlib
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import av
import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .guard import tidy
from .models import Group, Item, Project

IMAGE_EXT = {"jpg", "jpeg", "png", "webp", "tif", "tiff", "bmp"}
AUDIO_EXT = {"wav", "mp3", "flac", "m4a", "ogg"}
OPENS = ("JPEG", "PNG", "WEBP", "TIFF", "BMP", "GIF")  # what a file really is, whatever its ending says
NEEDS_COPY = {"tif", "tiff", "bmp"}  # browsers cannot show these reliably
Image.MAX_IMAGE_PIXELS = config.MAX_PIXELS


class Skip(Exception):
    """A file that cannot be used. The message is shown to the person."""


def project_dir(project_id: int, sub: str = "files") -> Path:
    d = config.PROJECTS_DIR / str(project_id) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def file_path(item: Item) -> Path:
    return project_dir(item.project_id) / item.key


def display_path(item: Item) -> Path:
    return project_dir(item.project_id, "display") / item.display if item.display else file_path(item)


def thumb_path(item: Item) -> Path:
    return project_dir(item.project_id, "thumbs") / (item.key.split(".")[0] + ".webp")


def open_image(path: Path) -> Image.Image:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with path.open("rb") as f:  # closed again even when the picture is broken, or Windows would not let the app remove it
            im = Image.open(f, formats=OPENS)
            im.load()
            try:
                im.getexif().get_ifd(0x8769)  # read the camera's notes while the file is open
            except Exception:
                pass
    return im


def flatten(im: Image.Image) -> Image.Image:
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    if im.mode in ("I", "F") or im.mode.startswith("I;16"):  # scientific images: stretch to what a screen can show
        a = np.asarray(im).astype(np.float32)
        real = a[np.isfinite(a)]
        lo, hi = (float(real.min()), float(real.max())) if real.size else (0.0, 0.0)
        a = np.nan_to_num(a, nan=lo, posinf=hi, neginf=lo)
        return Image.fromarray(((a - lo) / (hi - lo or 1) * 255).astype(np.uint8)).convert("RGB")
    return im.convert("RGB")


def upright(item: Item) -> bytes | None:
    """A photo stored sideways, written the right way up, so labels still fit in programs that ignore the camera's note. None if it is fine."""
    if not item.display or item.ext in NEEDS_COPY:
        return None
    with Image.open(file_path(item)) as im:
        b = io.BytesIO()
        ImageOps.exif_transpose(im).save(b, im.format, quality=95)
        return b.getvalue()


def no_room(e: BaseException) -> bool:
    """A full disk or memory is not the file's fault, so it must not be reported as a damaged file."""
    return isinstance(e, MemoryError) or getattr(e, "errno", None) == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112)


def what_is(path: Path) -> str:
    """Why a picture cannot be read, as far as its first bytes tell."""
    with path.open("rb") as f:
        head = f.read(32)
    if not head:
        return "The file is empty."
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"avif"):
        return "This is a HEIC or AVIF photo with another ending. Save it as JPG first."
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG", b"II*\0", b"MM\0*", b"BM", b"GIF8")) or head[8:12] == b"WEBP":
        return "The image is damaged, or only part of it was copied."
    return "This is not an image, although its name says so."


def _read_image(path: Path, item: Item) -> None:
    try:
        im = open_image(path)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Skip("The image is too large to open safely.") from None
    except Exception as e:
        if no_room(e):
            raise
        raise Skip(what_is(path)) from None
    try:
        _keep_image(im, item)
    except Exception as e:
        if no_room(e):
            raise
        raise Skip("The image is damaged, or only part of it was copied.") from None


def _keep_image(im: Image.Image, item: Item) -> None:
    turned = False
    try:  # a camera's own notes are often broken, and a picture is still good without them
        exif = im.getexif()
        raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        if raw:
            item.taken_at = datetime.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    try:
        turned = im.getexif().get(274, 1) in range(2, 9)
        im = ImageOps.exif_transpose(im) if turned else im
    except Exception:
        turned = False
    item.width, item.height = im.size
    rgb = flatten(im)
    stem = item.key.split(".")[0]
    if turned or item.ext in NEEDS_COPY:
        item.display = stem + ".png" if item.ext in NEEDS_COPY else stem + ".jpg"
        rgb.save(project_dir(item.project_id, "display") / item.display, **({} if item.ext in NEEDS_COPY else {"quality": 95}))
    t = rgb.copy()
    t.thumbnail((480, 480))
    t.save(thumb_path(item), "WEBP", quality=82)


def decode_audio(path: Path, rate: int | None = None, mono: bool = True, max_seconds: float | None = None) -> tuple[np.ndarray, int]:
    """Returns float32 samples shaped (channels, n) and the sample rate."""
    with av.open(str(path)) as box:
        if not box.streams.audio:
            raise Skip("There is no sound in this file.")
        s = box.streams.audio[0]
        out = rate or s.codec_context.sample_rate
        layout = "mono" if mono or s.codec_context.layout.nb_channels == 1 else "stereo"
        rs = av.AudioResampler(format="fltp", layout=layout, rate=out)
        parts, n = [], 0
        for frame in box.decode(s):
            frame.pts = None
            for f in rs.resample(frame):
                a = f.to_ndarray()
                parts.append(a)
                n += a.shape[1]
            if max_seconds and n > max_seconds * out:
                break
        for f in rs.resample(None):
            parts.append(f.to_ndarray())
    if not parts:
        raise Skip("There is no sound in this file.")
    return np.nan_to_num(np.concatenate(parts, axis=1).astype(np.float32, copy=False), copy=False, posinf=1, neginf=-1), out


def _read_audio(path: Path, item: Item) -> None:
    try:
        with av.open(str(path)) as box:
            s = box.streams.audio[0]
            item.rate, item.channels = s.codec_context.sample_rate, s.codec_context.layout.nb_channels
        x, r = decode_audio(path, 8000)
    except Skip:
        raise
    except Exception as e:
        if no_room(e):
            raise
        if not item.size:
            raise Skip("The file is empty.") from None
        raise Skip("There is no sound in this file." if isinstance(e, IndexError) else "The recording is damaged, or it is not a recording although its name says so.") from None
    if not item.channels or not item.rate or item.rate < 500:
        raise Skip("The recording has too few samples each second to be a sound.")
    x = x[0]
    if len(x) < 80:
        raise Skip("The recording is empty.")
    item.duration = round(len(x) / r, 3)
    top = float(np.abs(x).max()) or 1.0
    item.peaks = [round(float(np.abs(b).max()) / top, 3) for b in np.array_split(x, min(120, len(x)))]


def natural(s: str) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]


def add_file(db: Session, project: Project, src: Path, name: str, folder: str, mtime: float | None) -> Item | None:
    """Copies one file into the project. Returns None when the project already has it."""
    ext = PurePosixPath(name).suffix.lower().lstrip(".")
    wanted = IMAGE_EXT if project.kind == "image" else AUDIO_EXT
    if ext not in wanted:
        if ext in AUDIO_EXT | IMAGE_EXT:
            raise Skip("This is a recording, and this project holds images." if ext in AUDIO_EXT else "This is an image, and this project holds recordings.")
        use = "JPG, PNG, WebP, TIFF or BMP" if project.kind == "image" else "WAV, MP3, FLAC, M4A or OGG"
        raise Skip(f"The app cannot use {'files without an ending' if not ext else 'this type of file'}. Use {use}.")
    size = src.stat().st_size
    if size > config.MAX_FILE_BYTES:
        raise Skip("The file is too large.")
    with src.open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    if db.scalar(select(Item.id).where(Item.project_id == project.id, Item.sha == sha).limit(1)):
        return None
    name = shorter(tidy(name)) or f"file.{ext}"
    item = Item(project_id=project.id, name=name, path=tidy(folder)[:1000], key=f"{uuid.uuid4().hex}.{ext}", ext=ext, size=size, sha=sha)
    if mtime and 0 < mtime < 4e12:
        item.taken_at = datetime.fromtimestamp(mtime / 1000, timezone.utc).replace(tzinfo=None)
    dest = file_path(item)
    shutil.copyfile(src, dest)
    try:
        (_read_image if project.kind == "image" else _read_audio)(dest, item)
    except Skip:
        remove_files(item)
        raise
    db.add(item)
    db.flush()
    return item


def shorter(name: str, most: int = 200) -> str:
    """A very long name, cut in the middle so that it keeps its ending."""
    stem, dot, ext = name.rpartition(".")
    return name if len(name) <= most else stem[: most - len(ext) - 1] + dot + ext


def remove_files(item: Item) -> None:
    paths = [file_path(item), thumb_path(item)]
    if item.display:
        paths.append(display_path(item))
    stem = item.key.split(".")[0]
    paths += list(project_dir(item.project_id, "cache").glob(stem + "*"))
    for p in paths:
        drop(p)


LEFT = config.DATA_DIR / "leftovers.txt"


def drop(p: Path) -> None:
    """Removes a file. Windows refuses while another program has it open, so then it goes the next time the app starts."""
    for wait in (0, 0.05, 0.2):
        time.sleep(wait)
        try:
            return p.unlink(missing_ok=True)
        except PermissionError:
            pass
    with LEFT.open("a", encoding="utf-8") as f:
        f.write(f"{p.relative_to(config.DATA_DIR).as_posix() if p.is_relative_to(config.DATA_DIR) else p}\n")  # so the folder can be moved


def drop_folder(d: Path) -> None:
    shutil.rmtree(d, onexc=lambda _, p, e: drop(Path(p)) if isinstance(e, PermissionError) and Path(p).is_file() else None)


def drop_leftovers() -> None:
    if not LEFT.exists():
        return
    names = LEFT.read_text("utf-8").splitlines()
    LEFT.unlink()
    for n in names:
        p = config.DATA_DIR / n
        if p.is_relative_to(config.PROJECTS_DIR) and p.is_file():
            drop(p)
        for d in p.parents:  # a removed project leaves empty folders behind
            if d == config.PROJECTS_DIR or not d.is_relative_to(config.PROJECTS_DIR) or not d.exists() or any(d.iterdir()):
                break
            d.rmdir()


def clean_folder(p: str) -> str:
    """The folder a file came from, only ever used as text."""
    parts = [x for x in PurePosixPath(tidy(p).replace("\\", "/")).parts if x not in ("/", "..", ".") and ":" not in x]
    return "/".join(parts)


LABEL_EXT = {"json", "txt", "xml", "csv", "textgrid", "rttm", "srt", "vtt", "yaml", "yml", "names"}


def is_note(name: str) -> bool:
    """Text that comes with a data set but holds no labels, such as our own about.txt."""
    return re.fullmatch(r"(about|readme|licen[cs]e|notice|changelog).*\.(txt|md)", name, re.I) is not None


def keep_labels(project: Project, src: Path, name: str) -> None:
    """Sets a label file aside for the import step, with its own name beside it."""
    if src.stat().st_size > 400 * 1024 * 1024:
        raise Skip("The label file is too large.")
    base = project_dir(project.id, "incoming") / uuid.uuid4().hex
    shutil.copyfile(src, base.with_suffix(".data"))
    base.with_suffix(".name").write_text(name, encoding="utf-8")


def add_zip(db: Session, project: Project, src: Path, zip_name: str, each: Callable[[str, Item | None, str | None], None], labels: list[str]) -> None:
    try:
        z = zipfile.ZipFile(src)
    except Exception as e:
        if no_room(e):
            raise
        raise Skip("The ZIP file is damaged, or only part of it was copied.") from None
    with z:
        infos = [i for i in z.infolist() if not i.is_dir() and not PurePosixPath(i.filename).name.startswith(".") and "__MACOSX" not in i.filename]
        if len(infos) > config.MAX_ZIP_FILES or sum(i.file_size for i in infos) > config.MAX_ZIP_BYTES:
            raise Skip("The ZIP file is too large.")
        for i in infos:
            p = PurePosixPath(i.filename.replace("\\", "/"))
            tmp = config.TMP_DIR / uuid.uuid4().hex
            try:
                if i.flag_bits & 1:
                    raise Skip("The ZIP file has a password.")
                left = config.MAX_FILE_BYTES
                with z.open(i) as a, tmp.open("wb") as b:  # count real bytes, never trust the header
                    while chunk := a.read(1 << 20):
                        left -= len(chunk)
                        if left < 0:
                            raise Skip("The file is too large.")
                        b.write(chunk)
                folder = clean_folder(str(p.parent)) or Path(zip_name).stem
                if is_note(p.name):
                    continue
                if p.suffix.lower().lstrip(".") in LABEL_EXT:
                    keep_labels(project, tmp, p.name)
                    labels.append(p.name)
                    continue
                try:
                    mtime = datetime(*i.date_time, tzinfo=timezone.utc).timestamp() * 1000 if i.date_time[0] > 1980 else None
                except ValueError:
                    mtime = None
                each(p.name, add_file(db, project, tmp, p.name, folder, mtime), None)
            except Skip as e:
                each(p.name, None, str(e))
            except (zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, RuntimeError, ValueError, OSError) as e:  # RuntimeError also covers a packing method Python does not know
                if no_room(e):
                    raise
                each(p.name, None, "The file inside the ZIP is damaged.")
            finally:
                tmp.unlink(missing_ok=True)


def group_name(item: Item, mode: str, common: str) -> str:
    if mode == "date":
        return item.taken_at.strftime("%d %B %Y").lstrip("0") if item.taken_at else "No date"
    if mode == "name":
        stem = item.name.rsplit(".", 1)[0]
        base = re.sub(r"[\s_\-.()]*\d+[\s_\-.()\d]*$", "", stem).strip(" _-.")
        return (base.replace("_", " ") or "Numbered files")[:160]
    rest = item.path[len(common):].strip("/") if common else item.path
    return (rest.replace("/", " / ") or common.rsplit("/", 1)[-1] or "All files")[:160]


def regroup(db: Session, project: Project, mode: str) -> None:
    """Sorts every file into groups by folder, date or file name."""
    items = db.scalars(select(Item).where(Item.project_id == project.id)).all()
    folders = {i.path for i in items}
    common = ""
    if folders and all(folders):
        first = [f.split("/") for f in folders]
        k = 0
        while all(len(f) > k for f in first) and len({f[k] for f in first}) == 1:
            k += 1
        common = "/".join(first[0][:k])
    names: dict[str, list[Item]] = {}
    for i in items:
        names.setdefault(group_name(i, mode, common), []).append(i)
    old = {g.name: g for g in db.scalars(select(Group).where(Group.project_id == project.id))}
    if mode == "date":
        order = sorted(names, key=lambda n: min((x.taken_at or datetime.max for x in names[n])))
    else:
        order = sorted(names, key=natural)
    for pos, n in enumerate(order):
        g = old.pop(n, None)
        if not g:
            g = Group(project_id=project.id, name=n)
            db.add(g)
        g.position = pos
        db.flush()
        for i in names[n]:
            i.group_id = g.id
    db.flush()
    for g in old.values():
        db.delete(g)
