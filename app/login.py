"""Sign-in for one user: the app's password, then a signed cookie that lasts a week."""

import hashlib
import hmac
import time
from collections import deque
from functools import lru_cache

COOKIE = "session"
LASTS = 7 * 24 * 60 * 60
MAX_WRONG = 10
"""Wrong passwords allowed in one minute, from everyone together."""

_wrong: deque[float] = deque(maxlen=MAX_WRONG)


@lru_cache(maxsize=2)
def _key(password: str) -> bytes:
    """Slow to compute, so a stolen cookie does not help to guess the password."""
    return hashlib.scrypt(
        password.encode(), salt=b"resume-tailor session", n=2**14, r=8, p=1
    )


def _sign(expires: str, password: str) -> str:
    return hmac.new(_key(password), expires.encode(), hashlib.sha256).hexdigest()


def new_session(password: str) -> str:
    """The cookie's value. Nothing is stored, and a new password ends every session."""
    expires = str(int(time.time()) + LASTS)
    return f"{expires}.{_sign(expires, password)}"


def is_signed_in(cookie: str, password: str) -> bool:
    expires, _, signature = cookie.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(expires, password).encode()):
        return False
    return int(expires) > time.time()


def too_many_wrong() -> bool:
    return len(_wrong) == MAX_WRONG and time.monotonic() - _wrong[0] < 60


def is_right(given: str, password: str) -> bool:
    right = hmac.compare_digest(given.encode(), password.encode())
    if right:
        _wrong.clear()
    else:
        _wrong.append(time.monotonic())
    return right
