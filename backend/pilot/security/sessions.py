"""Sesiones del BFF: los tokens nunca llegan al JavaScript del navegador.

El navegador solo recibe una cookie opaca ``HttpOnly``. Los tokens se guardan en
memoria del proceso (un único worker de Uvicorn en el piloto); un reinicio cierra
las sesiones y obliga a volver a autenticarse, lo cual es aceptable y seguro.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass,field

from .oidc import TokenSet
from ..config import get_settings

SESSION_COOKIE = "ltg_session"
STATE_COOKIE = "ltg_login_state"
LOGIN_TTL_SECONDS = 600


@dataclass
class Session:
    session_id: str
    tokens: TokenSet
    subject: str
    created_at: float
    last_seen: float = 0
    refresh_lock: threading.Lock = field(default_factory=threading.Lock,repr=False)

    def current_access_token(self):
        from .oidc import refresh
        with self.refresh_lock:
            if self.tokens.expires_at-30<time.time():
                self.tokens=refresh(self.tokens.refresh_token)
            return self.tokens.access_token


@dataclass
class PendingLogin:
    verifier: str
    nonce: str
    next_path: str
    created_at: float


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._pending: dict[str, PendingLogin] = {}
        self._lock = threading.Lock()

    def start_login(self, verifier: str, nonce: str, next_path: str) -> str:
        state = secrets.token_urlsafe(32)
        with self._lock:
            self._purge()
            self._pending[state] = PendingLogin(verifier, nonce, next_path, time.time())
        return state

    def finish_login(self, state: str) -> PendingLogin | None:
        with self._lock:
            pending = self._pending.pop(state, None)
        if pending is None or time.time() - pending.created_at > LOGIN_TTL_SECONDS:
            return None
        return pending

    def create(self, tokens: TokenSet, subject: str) -> Session:
        session = Session(secrets.token_urlsafe(32),tokens,subject,time.time(),time.time())
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        with self._lock:
            session = self._sessions.get(session_id)
            settings=get_settings(); now=time.time()
            if session and (session.tokens.refresh_expires_at<now or now-session.last_seen>settings.session_idle_seconds or now-session.created_at>settings.session_max_seconds):
                self._sessions.pop(session_id, None)
                return None
            if session: session.last_seen=now
            return session

    def update_tokens(self, session_id: str, tokens: TokenSet) -> None:
        with self._lock:
            if session_id in self._sessions:
                self._sessions[session_id].tokens = tokens

    def drop(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        with self._lock:
            return self._sessions.pop(session_id, None)

    def _purge(self) -> None:
        now = time.time()
        for state in [s for s, p in self._pending.items() if now - p.created_at > LOGIN_TTL_SECONDS]:
            self._pending.pop(state, None)
        for sid in [s for s, v in self._sessions.items() if v.tokens.refresh_expires_at < now]:
            self._sessions.pop(sid, None)


STORE = SessionStore()
