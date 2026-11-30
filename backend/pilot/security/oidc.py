"""Cliente OIDC frente a Keycloak y verificación de tokens por JWKS (RS256).

El navegador usa la URL pública del emisor (autorización y cierre de sesión);
el backend usa la URL interna de la red de contenedores (token y JWKS). El
emisor (``iss``) esperado es siempre el público.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient

from ..config import get_settings
from .tls import client as tls_client

ALGORITHMS = ["RS256"]
LEEWAY_SECONDS = 30


class TokenError(Exception):
    """Token ausente, inválido, expirado o con emisor/audiencia incorrectos."""


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float
    refresh_expires_at: float


def _endpoint(path: str, *, public: bool) -> str:
    settings = get_settings()
    base = settings.oidc_public_base if public else settings.oidc_internal_base
    return f"{base}/protocol/openid-connect/{path}"


@lru_cache(maxsize=1)
def _jwks_client() -> PyJWKClient:
    class WorkloadJWKClient(PyJWKClient):
        def fetch_data(self):
            with tls_client(timeout=5) as client:
                response=client.get(self.uri); response.raise_for_status(); data=response.json()
            if self.jwk_set_cache is not None: self.jwk_set_cache.put(data)
            return data
    return WorkloadJWKClient(_endpoint("certs",public=False),cache_keys=False,lifespan=30,timeout=5)


def verify_access_token(token: str) -> dict:
    settings = get_settings()
    try:
        key = _jwks_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        if settings.oidc_introspection:
            if claims.get('typ')!='Bearer' or not claims.get('jti') or claims['exp']-claims['iat']>settings.token_max_lifetime_seconds+LEEWAY_SECONDS:
                raise TokenError('invalid_access_token_profile')
            with tls_client(timeout=5) as client:
                response=client.post(_endpoint('token/introspect',public=False),data={'token':token,
                    'client_id':settings.oidc_client_id,'client_secret':settings.oidc_client_secret})
            response.raise_for_status()
            current=response.json()
            if not current.get('active') or current.get('sub')!=claims['sub']:
                raise TokenError('token_revoked')
        return claims
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token_expired") from exc
    except jwt.InvalidAudienceError as exc:
        raise TokenError("invalid_audience") from exc
    except jwt.InvalidIssuerError as exc:
        raise TokenError("invalid_issuer") from exc
    except (jwt.PyJWTError, httpx.HTTPError, ValueError,OSError) as exc:
        raise TokenError("invalid_token") from exc


def verify_id_token(id_token: str, nonce: str) -> dict:
    settings = get_settings()
    try:
        key = _jwks_client().get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(
            id_token,
            key,
            algorithms=ALGORITHMS,
            audience=settings.oidc_client_id,
            issuer=settings.oidc_issuer,
            leeway=LEEWAY_SECONDS,
            options={'require':['exp','iat','iss','aud','sub','nonce']},
        )
    except (jwt.PyJWTError,httpx.HTTPError,OSError,ValueError) as exc:
        raise TokenError("invalid_id_token") from exc
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise TokenError("invalid_nonce")
    return claims


def new_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(state: str, nonce: str, challenge: str) -> str:
    settings = get_settings()
    query = urlencode(
        {
            "client_id": settings.oidc_client_id,
            "response_type": "code",
            "scope": "openid profile",
            "redirect_uri": f"{settings.app_public_url}/auth/callback",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{_endpoint('auth', public=True)}?{query}"


def logout_url(id_token: str) -> str:
    settings = get_settings()
    query = urlencode(
        {
            "client_id": settings.oidc_client_id,
            "id_token_hint": id_token,
            "post_logout_redirect_uri": f"{settings.app_public_url}/pages/workflow.html",
        }
    )
    return f"{_endpoint('logout', public=True)}?{query}"


def _token_request(data: dict) -> TokenSet:
    settings = get_settings()
    data = {**data, "client_id": settings.oidc_client_id, "client_secret": settings.oidc_client_secret}
    try:
        with tls_client(timeout=10) as client:
            response = client.post(_endpoint("token",public=False),data=data)
    except httpx.HTTPError as exc:
        raise TokenError("idp_unavailable") from exc
    if response.status_code != 200:
        raise TokenError("token_exchange_failed")
    payload = response.json()
    now = time.time()
    return TokenSet(
        access_token=payload["access_token"],
        refresh_token=payload.get("refresh_token", ""),
        id_token=payload.get("id_token", ""),
        expires_at=now + int(payload.get("expires_in", 300)),
        refresh_expires_at=now + int(payload.get("refresh_expires_in", 1800)),
    )


def exchange_code(code: str, verifier: str) -> TokenSet:
    settings = get_settings()
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": f"{settings.app_public_url}/auth/callback",
            "code_verifier": verifier,
        }
    )


def refresh(refresh_token: str) -> TokenSet:
    return _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})


def revoke(refresh_token: str) -> None:
    settings = get_settings()
    try:
        with tls_client(timeout=5) as client:
            client.post(
            _endpoint("logout", public=False),
            data={
                "client_id": settings.oidc_client_id,
                "client_secret": settings.oidc_client_secret,
                "refresh_token": refresh_token,
            },
            )
    except httpx.HTTPError:
        pass
