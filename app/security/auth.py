import re
import time
from functools import wraps
from urllib.parse import urlparse

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from flask import redirect, request, session, url_for

_ph = PasswordHasher()
_attempts: dict[str, list[float]] = {}
MAX_ATTEMPTS, WINDOW = 5, 300


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hashed: str, pw: str) -> bool:
    try:
        return _ph.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


def password_problems(pw: str) -> list[str]:
    out = []
    if len(pw) < 12:
        out.append("at least 12 characters")
    if not re.search(r"[a-z]", pw):
        out.append("a lowercase letter")
    if not re.search(r"[A-Z]", pw):
        out.append("an uppercase letter")
    if not re.search(r"\d", pw):
        out.append("a digit")
    if not re.search(r"[^A-Za-z0-9]", pw):
        out.append("a symbol")
    return out


def rate_limited(key: str) -> bool:
    now = time.time()
    hits = [t for t in _attempts.get(key, []) if now - t < WINDOW]
    _attempts[key] = hits
    return len(hits) >= MAX_ATTEMPTS


def record_failure(key: str) -> None:
    _attempts.setdefault(key, []).append(time.time())


def clear_failures(key: str) -> None:
    _attempts.pop(key, None)


def reset_rate_limits() -> None:
    _attempts.clear()


def safe_next(target: str | None, default: str) -> str:
    """Only allow same-site relative redirects."""
    if not target:
        return default
    p = urlparse(target)
    if p.scheme or p.netloc or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return default
    root = request.script_root
    if root and target != root and not target.startswith(root + "/"):
        target = root + target  # targets built from request.path lack the proxy prefix
    return target


def login_required(view):
    @wraps(view)
    def wrapper(*a, **kw):
        if not session.get("uid"):
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*a, **kw)

    return wrapper
