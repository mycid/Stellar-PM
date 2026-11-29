"""Shared-account sign-in with salted PBKDF2 and process-local sessions.

The server takes its password hash from STELLAR_PASSWORD_HASH. No password, hash,
or session is read from or written to an old configuration or session file.
Sessions are intentionally invalidated on server restart.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time

ITER = 240_000
COOKIE = "stellar_session"


def hash_password(pw: str, salt: bytes | None = None, iters: int = ITER) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iters)
    return f"pbkdf2_sha256${iters}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def valid_password_hash(stored: str) -> bool:
    """Check the supported hash format without disclosing it or hashing a password."""
    try:
        algo, iters, salt, dk = stored.split("$")
        return (algo == "pbkdf2_sha256" and 1 <= int(iters) <= 10_000_000
                and bool(base64.b64decode(salt, validate=True))
                and len(base64.b64decode(dk, validate=True)) == hashlib.sha256().digest_size)
    except (ValueError, TypeError):
        return False


def verify_password(pw: str, stored: str) -> bool:
    if not isinstance(pw, str) or not valid_password_hash(stored):
        return False
    try:
        _, iters, salt, dk = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), base64.b64decode(salt), int(iters))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


class Auth:
    def __init__(self, username: str, password_hash: str, sessions_path: str | None = None, hours: float = 12,
                 secure_cookie: bool = False):
        # sessions_path is accepted for compatibility but is never read or written.
        self.username = username
        self.password_hash = password_hash
        self.ttl = hours * 3600
        self.secure = secure_cookie
        self.lock = threading.RLock()
        self.fails: dict[str, list[float]] = {}
        self.global_fails: list[float] = []
        self.sessions: dict[str, dict] = {}

    def locked_out(self, ip: str) -> int:
        """Per-address and global limits, including when proxy headers are spoofed."""
        with self.lock:
            now = time.time()
            recent = [t for t in self.fails.get(ip, []) if now - t < 900]
            self.global_fails = [t for t in self.global_fails if now - t < 900]
            if recent:
                self.fails[ip] = recent
            else:
                self.fails.pop(ip, None)
            waits = []
            if len(recent) >= 10:
                waits.append(900 - (now - recent[0]))
            if len(self.global_fails) >= 30:
                waits.append(900 - (now - self.global_fails[0]))
            return max(1, int(max(waits))) if waits else 0

    def login(self, ip: str, user: str, pw: str, name: str) -> str | None:
        with self.lock:
            if self.locked_out(ip):
                return None
            user = user if isinstance(user, str) else ""
            name = name if isinstance(name, str) else ""
            # Compare bytes so non-ASCII input cannot cause compare_digest errors.
            ok_user = hmac.compare_digest(user.strip().lower().encode(), self.username.lower().encode())
            ok_pw = bool(self.password_hash) and verify_password(pw, self.password_hash)
            if not (ok_user and ok_pw):
                self.fails.setdefault(ip, []).append(time.time())
                self.global_fails.append(time.time())
                return None
            self.fails.pop(ip, None)
            self.global_fails.clear()
            now = time.time()
            self.sessions = {k: v for k, v in self.sessions.items() if v["exp"] > now}
            token = secrets.token_urlsafe(32)
            self.sessions[token] = {"name": name.strip()[:60] or self.username, "exp": now + self.ttl}
            return token

    def session(self, cookie_header: str | None) -> dict | None:
        tok = None
        for part in (cookie_header or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                tok = v
        if not tok:
            return None
        with self.lock:
            s = self.sessions.get(tok)
            if not s:
                return None
            if s["exp"] < time.time():
                self.sessions.pop(tok, None)
                return None
            return dict(s, token=tok)

    def logout(self, token: str):
        with self.lock:
            self.sessions.pop(token, None)

    def cookie(self, token: str, clear=False) -> str:
        attrs = f"{COOKIE}={'' if clear else token}; Path=/; HttpOnly; SameSite=Strict"
        attrs += "; Max-Age=0" if clear else f"; Max-Age={int(self.ttl)}"
        if self.secure:
            attrs += "; Secure"
        return attrs
