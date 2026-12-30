"""Identidad: inicio de sesión con Keycloak (OIDC) y verificación del token en cada petición.

Flujo «Authorization Code + PKCE»:
  1. /auth/login      redirige a Keycloak, que pide usuario y contraseña.
  2. /auth/callback   Keycloak devuelve un código; el servidor lo canjea por tokens.
  3. El navegador solo recibe una cookie opaca (HttpOnly). Los tokens se quedan en el servidor.
  4. En cada petición se verifica la firma, la vigencia, el emisor y la audiencia del token.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import ssl
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient

from legaltechgov.compartido.config import get_settings


SESSION_COOKIE = "ltg_session"
STATE_COOKIE = "ltg_login_state"
LOGIN_TTL_SECONDS = 600
LEEWAY_SECONDS = 30
ROLES = ("juez", "administrador")


class TokenError(Exception):
    """Token ausente, inválido, vencido o emitido para otro destinatario."""


@dataclass(frozen=True)
class Principal:
    """Quién hace la petición. Sin sesión válida es anónimo."""
    usuario: str = "anonimo"
    rol: str = ""
    autenticado: bool = False
    error: str = ""

    @classmethod
    def from_claims(cls, claims: dict) -> "Principal":
        roles = [r for r in (claims.get("realm_access") or {}).get("roles", []) if r in ROLES]
        rol = roles[0] if roles else ""          # cada usuario de prueba tiene un único rol
        return cls(usuario=str(claims.get("preferred_username") or claims.get("sub")), rol=rol, autenticado=True)

    def public_dict(self) -> dict:
        return {"subject": self.usuario, "authenticated": self.autenticado, "role": self.rol,
                "roles": [self.rol] if self.rol else []}


ANONIMO = Principal()


# ── Comunicación con Keycloak ─────────────────────────────────────────────
def _http(timeout: float = 10) -> httpx.Client:
    return httpx.Client(verify=ssl.create_default_context(cafile=get_settings().tls_ca_file),
                        timeout=timeout, trust_env=False)


def _endpoint(path: str, *, public: bool) -> str:
    s = get_settings()
    return f"{s.oidc_issuer if public else s.oidc_internal_base}/protocol/openid-connect/{path}"


@lru_cache(maxsize=1)
def _jwks() -> PyJWKClient:
    class Jwks(PyJWKClient):          # descarga las claves públicas de Keycloak verificando su certificado
        def fetch_data(self):
            with _http(5) as client:
                response = client.get(self.uri)
                response.raise_for_status()
                data = response.json()
            if self.jwk_set_cache is not None:
                self.jwk_set_cache.put(data)
            return data
    return Jwks(_endpoint("certs", public=False), cache_keys=True, lifespan=300, timeout=5)


def verify_access_token(token: str) -> dict:
    """Verificación local del token: firma RS256, vigencia, emisor y audiencia."""
    s = get_settings()
    try:
        key = _jwks().get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256"], audience=s.oidc_audience, issuer=s.oidc_issuer,
                          leeway=LEEWAY_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token_vencido") from exc
    except (jwt.PyJWTError, httpx.HTTPError, OSError, ValueError) as exc:
        raise TokenError("token_invalido") from exc


def verify_id_token(id_token: str, nonce: str) -> dict:
    s = get_settings()
    try:
        key = _jwks().get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=s.oidc_client_id, issuer=s.oidc_issuer,
                            leeway=LEEWAY_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]})
    except (jwt.PyJWTError, httpx.HTTPError, OSError, ValueError) as exc:
        raise TokenError("id_token_invalido") from exc
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise TokenError("nonce_invalido")
    return claims


def new_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(state: str, nonce: str, challenge: str) -> str:
    s = get_settings()
    return _endpoint("auth", public=True) + "?" + urlencode({
        "client_id": s.oidc_client_id, "response_type": "code", "scope": "openid profile",
        "redirect_uri": f"{s.app_public_url}/auth/callback", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def logout_url(id_token: str) -> str:
    s = get_settings()
    return _endpoint("logout", public=True) + "?" + urlencode({
        "client_id": s.oidc_client_id, "id_token_hint": id_token,
        "post_logout_redirect_uri": f"{s.app_public_url}/pages/workflow.html"})


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float
    refresh_expires_at: float


def _token_request(data: dict) -> TokenSet:
    s = get_settings()
    try:
        with _http() as client:
            response = client.post(_endpoint("token", public=False),
                                   data={**data, "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret})
    except httpx.HTTPError as exc:
        raise TokenError("keycloak_no_disponible") from exc
    if response.status_code != 200:
        raise TokenError("canje_rechazado")
    p = response.json()
    now = time.time()
    return TokenSet(p["access_token"], p.get("refresh_token", ""), p.get("id_token", ""),
                    now + int(p.get("expires_in", 300)), now + int(p.get("refresh_expires_in", 1800)))


def exchange_code(code: str, verifier: str) -> TokenSet:
    return _token_request({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                           "redirect_uri": f"{get_settings().app_public_url}/auth/callback"})


def refresh(refresh_token: str) -> TokenSet:
    return _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})


def revoke(refresh_token: str) -> None:
    s = get_settings()
    try:
        with _http(5) as client:
            client.post(_endpoint("logout", public=False), data={
                "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret, "refresh_token": refresh_token})
    except httpx.HTTPError:
        pass


# ── Sesiones del servidor (el navegador solo tiene una cookie opaca) ──────
@dataclass
class Session:
    session_id: str
    tokens: TokenSet
    usuario: str
    created_at: float
    last_seen: float
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def access_token(self) -> str:
        with self.lock:
            if self.tokens.expires_at - 30 < time.time():
                self.tokens = refresh(self.tokens.refresh_token)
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
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items() if now - v.created_at < LOGIN_TTL_SECONDS}
            self._pending[state] = PendingLogin(verifier, nonce, next_path, now)
        return state

    def finish_login(self, state: str) -> PendingLogin | None:
        with self._lock:
            pending = self._pending.pop(state, None)
        return pending if pending and time.time() - pending.created_at <= LOGIN_TTL_SECONDS else None

    def create(self, tokens: TokenSet, usuario: str) -> Session:
        now = time.time()
        session = Session(secrets.token_urlsafe(32), tokens, usuario, now, now)
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        if not session_id:
            return None
        s, now = get_settings(), time.time()
        with self._lock:
            session = self._sessions.get(session_id)
            if session and (session.tokens.refresh_expires_at < now or now - session.last_seen > s.session_idle_seconds
                            or now - session.created_at > s.session_max_seconds):
                self._sessions.pop(session_id, None)
                return None
            if session:
                session.last_seen = now
            return session

    def drop(self, session_id: str | None) -> Session | None:
        with self._lock:
            return self._sessions.pop(session_id, None) if session_id else None


STORE = SessionStore()
