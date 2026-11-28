"""Accounts and sign-in, for when the tool is reached from other machines (ADR 0003).

With no accounts the tool answers only to the PC it runs on, as before. Once an account exists, everyone signs in,
at that PC too. Accounts are kept on the PC that runs the tool, and passwords only as scrypt hashes. Sessions are
held in memory, so restarting the tool signs everyone out.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date
from pathlib import Path

USERS_FILE = Path.home() / ".site-analysis" / "users.json"
COOKIE = "site_analysis_session"
SESSION_SECONDS = 7 * 24 * 3600
MIN_PASSWORD = 10
MAX_FAILURES, LOCK_SECONDS = 5, 15 * 60
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")


class AccountProblem(ValueError):
    pass


# ------------------------------------------------------------------ passwords
def hash_password(password, salt=None):
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${h.hex()}"


def check_password(password, stored):
    try:
        kind, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(h) // 2)
    except (ValueError, AttributeError):
        return False
    return kind == "scrypt" and hmac.compare_digest(got.hex(), h)


_dummy = []


def _waste_time(password):
    """An unknown name costs the same time as a wrong password, so names can't be found by timing."""
    if not _dummy:
        _dummy.append(hash_password(secrets.token_hex(8)))
    check_password(password, _dummy[0])


# ------------------------------------------------------------------ accounts
_cache = {"key": None, "users": {}}
_file_lock = threading.Lock()


def _load():
    """The accounts, or None when there is no accounts file. An unreadable file raises: it never turns sign-in off."""
    path = Path(USERS_FILE)
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            users = json.loads(path.read_text(encoding="utf-8"))["users"]
            if not isinstance(users, dict):
                raise TypeError("'users' is not a list of accounts")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise AccountProblem(f"The accounts file {path} can't be read ({exc}). Fix it or delete it.") from exc
        _cache.update(key=key, users=users)
    return _cache["users"]


def enabled():
    """True once any account exists. Fails closed: if the accounts file is damaged, sign-in stays on."""
    try:
        return bool(_load())
    except AccountProblem:
        return True


def users():
    return sorted(_load() or {})


def _canonical(name):
    return (name or "").strip().lower()


def add_user(name, password):
    """Adds an account, or sets a new password for one that exists. Returns True if the account is new."""
    name = _canonical(name)
    if not _NAME.match(name):
        raise AccountProblem("Use 1 to 40 letters, digits, dots, dashes or underscores for the name, e.g. yida.zhou")
    if len(password) < MIN_PASSWORD:
        raise AccountProblem(f"Use a password of at least {MIN_PASSWORD} characters.")
    with _file_lock:
        current = dict(_load() or {})
        new = name not in current
        current[name] = {"hash": hash_password(password), "added": (current.get(name) or {}).get("added")
                         or date.today().isoformat()}
        _save(current)
    end_all(name)  # a new password signs that person out everywhere
    return new


def remove_user(name):
    name = _canonical(name)
    with _file_lock:
        current = dict(_load() or {})
        if name not in current:
            raise AccountProblem(f"There is no account called {name}.")
        del current[name]
        _save(current)
    end_all(name)


def _save(users_):
    path = Path(USERS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"users": users_}, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ signing in
_failures = {}  # name -> times of recent wrong passwords
_sessions = {}  # token -> (name, expires)
_lock = threading.Lock()


class SignInRefused(ValueError):
    pass


def sign_in(name, password, now=None):
    """Checks a name and password and returns a session token. After MAX_FAILURES wrong passwords for a name,
    that name is refused for LOCK_SECONDS."""
    now = time.time() if now is None else now
    name = _canonical(name)
    with _lock:
        if len(_failures) > 5000:  # names that were only guessed at don't pile up
            for k in [k for k, v in _failures.items() if not v or now - v[-1] >= LOCK_SECONDS]:
                del _failures[k]
        recent = [t for t in _failures.get(name, []) if now - t < LOCK_SECONDS]
        if len(recent) >= MAX_FAILURES:
            _failures[name] = recent
            wait = int((LOCK_SECONDS - (now - recent[0])) // 60) + 1
            raise SignInRefused(f"Too many wrong passwords. Try again in {wait} minutes.")
        _failures[name] = recent + [now]  # counted as wrong until it proves right, so parallel guesses count too
    rec = (_load() or {}).get(name)
    if rec:
        ok = check_password(password or "", rec["hash"])
    else:
        _waste_time(password or "")
        ok = False
    with _lock:
        if not ok:
            raise SignInRefused("That name and password don't match an account.")
        _failures.pop(name, None)
        token = secrets.token_urlsafe(32)
        _sessions[token] = (name, now + SESSION_SECONDS)
        return token


def who(token, now=None):
    """The signed-in name for a session token, or None. A removed account loses access at once."""
    now = time.time() if now is None else now
    if not token:
        return None
    with _lock:
        s = _sessions.get(token)
        if s is None:
            return None
        if s[1] < now:
            _sessions.pop(token, None)
            return None
    try:
        return s[0] if s[0] in (_load() or {}) else None
    except AccountProblem:
        return None


def sign_out(token):
    with _lock:
        _sessions.pop(token, None)


def end_all(name):
    with _lock:
        for t in [t for t, s in _sessions.items() if s[0] == name]:
            del _sessions[t]


def reset():
    """Forgets sessions and wrong-password counts (for tests)."""
    with _lock:
        _sessions.clear()
        _failures.clear()
    _cache.update(key=None, users={})
