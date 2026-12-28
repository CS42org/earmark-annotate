"""Settings. Everything can be set with environment variables, so the same code runs on a PC or a VPS."""
import os
from pathlib import Path


def _flag(name: str, default: bool) -> bool:
    return os.environ.get(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


DATA_DIR = Path(os.environ.get("APM_DATA") or Path.home() / "Earmark Annotate").resolve()
PROJECTS_DIR = DATA_DIR / "projects"
TMP_DIR = DATA_DIR / "tmp"
MODELS_DIR = Path(os.environ.get("APM_MODELS") or DATA_DIR / "models")
DATABASE_URL = os.environ.get("APM_DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'annotation.db').as_posix()}"
SECRET_FILE = Path(os.environ.get("APM_SECRET_FILE") or DATA_DIR / "secret.key")  # unlocks the saved AI keys
WEB_DIR = Path(os.environ.get("APM_WEB") or Path(__file__).parent / "web")

# LOCAL means: runs on the user's own computer and only answers that computer.
LOCAL = _flag("APM_LOCAL", True)
HERE = "this computer" if LOCAL else "the server"  # for messages
HOST = os.environ.get("APM_HOST", "127.0.0.1")
PORT = int(os.environ.get("APM_PORT", "4242"))
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("APM_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
SECURE_COOKIE = _flag("APM_SECURE_COOKIE", not LOCAL)
SETUP_CODE = os.environ.get("APM_SETUP_CODE", "")

IDLE_MINUTES = float(os.environ.get("APM_IDLE_MINUTES", "10"))
SESSION_HOURS = 24
MAX_FILE_BYTES = int(os.environ.get("APM_MAX_FILE_MB", "2048")) * 1024 * 1024
MAX_ZIP_FILES = 50_000
MAX_ZIP_BYTES = 40 * 1024**3
MAX_PIXELS = 200_000_000

for d in (DATA_DIR, PROJECTS_DIR, TMP_DIR, MODELS_DIR):
    d.mkdir(parents=True, exist_ok=True)
