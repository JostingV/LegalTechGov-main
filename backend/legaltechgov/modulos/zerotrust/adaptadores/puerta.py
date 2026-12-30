"""Puerta Zero Trust: el único punto por el que pasa cada petición a /api.

Para cada petición, sin excepciones y sin confiar en que venga «de dentro»:
  1. Verifica la identidad   → token de Keycloak válido (firma, vigencia, emisor, audiencia).
  2. Aplica mínimo privilegio → el rol debe estar permitido para esa ruta y,
                                si la ruta abre una causa, la causa debe estar asignada al juez.
  3. Registra la decisión     → bitácora encadenada (permitido o denegado).
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import read_only
from legaltechgov.compartido.errores import PilotError
from legaltechgov.modulos.zerotrust.adaptadores.keycloak import (
    ANONIMO, SESSION_COOKIE, STORE, Principal, TokenError, verify_access_token
)
from legaltechgov.modulos.zerotrust.aplicacion.bitacora import registrar_acceso
from legaltechgov.modulos.zerotrust.dominio.politica import JUEZ, decidir, es_publica, regla_para


def principal_of(request: Request) -> Principal:
    return getattr(request.state, "principal", None) or ANONIMO


def causa_de_archivo(principal: Principal, archivo: str) -> tuple[bool, str]:
    """¿Puede este usuario abrir la causa de ese archivo? Devuelve (permitido, ref de la causa)."""
    from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository, is_assigned
    if not archivo:
        return True, ""
    with read_only() as conn:
        causa = CaseRepository().find_by_legacy_file(conn, archivo)
        if causa is None:
            return False, ""
        return principal.rol == JUEZ and is_assigned(conn, principal.usuario, causa.ref), causa.ref


def denegar_causa(request: Request, causa_ref: str = "") -> None:
    """Para manejadores que validan la causa por su cuenta: deja el motivo para la bitácora."""
    request.state.motivo, request.state.causa_ref = "causa_no_asignada", causa_ref


async def _identificar(request: Request) -> Principal:
    session = STORE.get(request.cookies.get(SESSION_COOKIE))
    if session is None:
        return ANONIMO
    try:
        token = await run_in_threadpool(session.access_token)
        return Principal.from_claims(await run_in_threadpool(verify_access_token, token))
    except TokenError as exc:
        STORE.drop(session.session_id)
        return Principal(error=str(exc))


def _origen_valido(request: Request) -> bool:
    """Protección CSRF: las escrituras solo se aceptan desde el propio portal."""
    allowed = get_settings().app_public_url
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin:
        return origin == allowed
    return (request.headers.get("referer") or "").startswith(allowed + "/")


def _cabeceras(response) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Strict-Transport-Security"] = "max-age=31536000"


async def _registrar(*args) -> bool:
    try:
        await run_in_threadpool(registrar_acceso, *args)
        return True
    except PilotError:
        return False


def _sin_bitacora() -> JSONResponse:
    response = JSONResponse(status_code=503, content={"error": "bitacora_no_disponible", "status": 503})
    _cabeceras(response)
    return response


async def puerta_zero_trust(request: Request, call_next):
    path, metodo = request.url.path, request.method.upper()
    request.state.principal = ANONIMO
    if not path.startswith(("/api/", "/auth/")):          # páginas, estilos y scripts del portal
        response = await call_next(request)
        _cabeceras(response)
        return response

    principal = await _identificar(request)
    request.state.principal = principal
    if es_publica(path):
        response = await call_next(request)
        _cabeceras(response)
        response.headers["Cache-Control"] = "no-store"
        return response

    regla = regla_para(metodo, path)
    permitido, codigo, motivo = decidir(principal.autenticado, principal.rol, regla,
                                        origen_valido=_origen_valido(request), metodo=metodo)
    causa_ref = ""
    if permitido and regla.causa:
        asignada, causa_ref = await run_in_threadpool(causa_de_archivo, principal, request.query_params.get(regla.causa, ""))
        if not asignada:
            permitido, codigo, motivo = False, 403, "causa_no_asignada"

    if not permitido:
        await _registrar(principal.usuario, principal.rol, metodo, path, "DENEGADO",
                         codigo, principal.error or motivo, causa_ref)
        response = JSONResponse(status_code=codigo, content={"error": principal.error or motivo, "status": codigo})
        _cabeceras(response)
        return response

    response = await call_next(request)
    _cabeceras(response)
    response.headers["Cache-Control"] = "no-store"
    # El manejador también puede denegar (p. ej. una evaluación de otra causa): se registra igual.
    rechazada = response.status_code >= 400
    registrada = await _registrar(principal.usuario, principal.rol, metodo, path,
                                  "DENEGADO" if rechazada else "PERMITIDO", response.status_code,
                                  getattr(request.state, "motivo", "") or ("rechazada_por_el_servicio" if rechazada else ""),
                                  getattr(request.state, "causa_ref", "") or causa_ref)
    return response if registrada else _sin_bitacora()
