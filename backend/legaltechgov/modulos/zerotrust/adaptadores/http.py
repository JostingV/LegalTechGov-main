"""Adaptador HTTP de Zero Trust: inicio y cierre de sesión con Keycloak (/auth), contexto de seguridad de la petición y bitácora de accesos."""

import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from legaltechgov.compartido.config import get_settings
from legaltechgov.modulos.zerotrust.adaptadores import keycloak as identidad
from legaltechgov.modulos.zerotrust.adaptadores.keycloak import SESSION_COOKIE, STATE_COOKIE, STORE
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of
from legaltechgov.modulos.zerotrust.aplicacion import bitacora


router = APIRouter()


@router.get("/api/security/context", summary="Contexto Zero Trust de la solicitud", tags=["Zero Trust"])
def get_security_context(request: Request):
    return {
        "zero_trust": {"identity_provider": "Keycloak OIDC (RS256/JWKS)",
                       "principles": ["verificar siempre", "mínimo privilegio", "registrar cada acceso"]},
        "identity": principal_of(request).public_dict(),
    }


# ── Sesión (Authorization Code + PKCE; los tokens se quedan en el servidor) ──
def _siguiente(path: str | None) -> str:
    ok = path and path.startswith("/") and not path.startswith("//") and "\\" not in path
    return path if ok else "/pages/workflow.html"


@router.get("/auth/login", tags=["Zero Trust · sesión"], summary="Inicia sesión en Keycloak")
def login(next: str = "/pages/workflow.html"):
    verifier, challenge = identidad.new_pkce_pair()
    nonce = secrets.token_urlsafe(24)
    state = STORE.start_login(verifier, nonce, _siguiente(next))
    response = RedirectResponse(identidad.authorization_url(state, nonce, challenge), status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=get_settings().secure_cookies,
                        samesite="lax", path="/auth")
    return response


@router.get("/auth/callback", tags=["Zero Trust · sesión"], summary="Keycloak devuelve el código; se canjea y se crea la sesión")
def callback(request: Request, code: str = "", state: str = ""):
    pending = STORE.finish_login(state) if state and secrets.compare_digest(state, request.cookies.get(STATE_COOKIE, "")) else None
    if pending is None or not code:
        return JSONResponse(status_code=400, content={"error": "inicio_de_sesion_invalido"})
    try:
        tokens = identidad.exchange_code(code, pending.verifier)
        claims = identidad.verify_id_token(tokens.id_token, pending.nonce)
        identidad.verify_access_token(tokens.access_token)
    except identidad.TokenError as exc:
        return JSONResponse(status_code=401, content={"error": str(exc)})
    session = STORE.create(tokens, str(claims.get("preferred_username") or claims["sub"]))
    p = identidad.Principal.from_claims(identidad.verify_access_token(tokens.access_token))
    bitacora.registrar_acceso(p.usuario, p.rol, "GET", "/auth/callback", "PERMITIDO", 302, "inicio_de_sesion")
    response = RedirectResponse(pending.next_path, status_code=302)
    response.set_cookie(SESSION_COOKIE, session.session_id, httponly=True, secure=get_settings().secure_cookies,
                        samesite="lax", path="/")
    response.delete_cookie(STATE_COOKIE, path="/auth")
    return response


@router.post("/auth/logout", tags=["Zero Trust · sesión"], summary="Cierra la sesión local y en Keycloak")
def logout(request: Request):
    session = STORE.drop(request.cookies.get(SESSION_COOKIE))
    url = "/pages/workflow.html"
    if session:
        identidad.revoke(session.tokens.refresh_token)
        url = identidad.logout_url(session.tokens.id_token)
        bitacora.registrar_acceso(session.usuario, "", "POST", "/auth/logout", "PERMITIDO", 200, "cierre_de_sesion")
    response = JSONResponse({"logout_url": url})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/auth/me", tags=["Zero Trust · sesión"], summary="Identidad de la sesión actual (anónima si no hay sesión)")
def me(request: Request):
    return {"identity": principal_of(request).public_dict()}


# ── Bitácora de accesos ───────────────────────────────────────────────────
@router.get("/api/v1/bitacora", tags=["Piloto v1"], summary="Últimos accesos (permitidos y denegados)")
def ver_bitacora(limite: int = 100, usuario: str = "", decision: str = ""):
    return {"resumen": bitacora.resumen(), "items": bitacora.listar(limite, usuario, decision)}


@router.get("/api/v1/bitacora/verificar", tags=["Piloto v1"], summary="Recorre la cadena y comprueba su último punto anclado")
def verificar_bitacora():
    return bitacora.verificar()
