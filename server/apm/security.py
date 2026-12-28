"""Passwords, sign-in tokens and encryption."""
import base64
import hashlib
import hmac
import secrets
import threading
import time

from cryptography.fernet import Fernet, InvalidToken

from . import config

_N, _R, _P = 2**15, 8, 1


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=80 * 1024 * 1024)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=80 * 1024 * 1024)
        return hmac.compare_digest(got, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


DUMMY = hash_password(secrets.token_hex(8))  # checked when a name does not exist, so timing gives nothing away


def new_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_recovery_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4))


def clean_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


class Throttle:
    """Five wrong tries, then a wait that doubles each time."""

    def __init__(self, tries: int = 5, base: float = 15, cap: float = 900):
        self.tries, self.base, self.cap = tries, base, cap
        self._d: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def wait(self, key: str) -> int:
        with self._lock:
            n, until = self._d.get(key, (0, 0.0))
            return max(0, int(until - time.monotonic() + 0.999)) if n >= self.tries else 0

    def fail(self, key: str) -> None:
        with self._lock:
            n = self._d.get(key, (0, 0.0))[0] + 1
            delay = min(self.cap, self.base * 2 ** max(0, n - self.tries)) if n >= self.tries else 0
            self._d[key] = (n, time.monotonic() + delay)
            if len(self._d) > 10_000:
                self._d.pop(next(iter(self._d)))

    def ok(self, key: str) -> None:
        with self._lock:
            self._d.pop(key, None)


def _fernet() -> Fernet:
    path = config.SECRET_FILE
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
        try:
            path.chmod(0o600)
        except OSError:
            pass
    try:
        return Fernet(path.read_bytes().strip())
    except ValueError:  # a damaged key opens nothing, so the saved AI keys have to be entered again
        path.replace(path.with_name(f"{path.name}.damaged-{int(time.time())}"))
        return _fernet()


def encrypt(s: str) -> str:
    return _fernet().encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    try:
        return _fernet().decrypt(s.encode()).decode()
    except InvalidToken:
        return ""
