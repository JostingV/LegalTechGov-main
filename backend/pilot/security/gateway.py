"""Punto de aplicación de políticas (PEP) para toda la API.

Principio: **denegar por defecto**. Toda ruta ``/api/*`` exige identidad salvo una
lista explícita de rutas públicas. Las rutas heredadas del módulo 06 se mapean a
permisos; cualquier ruta heredada no listada exige, como mínimo, ``workflow:read``
para lectura y ``knowledge:admin`` para escritura. Las rutas ``/api/v1`` aplican
además su autorización fina (rol + causa) dentro del servicio.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import read_only
from ..expediente.assignments import is_assigned
from ..expediente.source import CaseRepository
from .audit import record_access
from .oidc import TokenError, refresh, verify_access_token
from .policy import ANONYMOUS, CASE_SCOPED, Perm, Principal
from .sessions import SESSION_COOKIE, STORE

log = logging.getLogger("pilot.gateway")

PUBLIC_EXACT = {"/api/health", "/api/v1/platform/status"}
PUBLIC_PREFIXES = ("/auth/",)
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class Rule:
    methods: frozenset[str]
    prefix: str
    permission: str
    case_param: str = ""


def _r(methods: str, prefix: str, permission: str, case_param: str = "") -> Rule:
    return Rule(frozenset(methods.split(",")), prefix, permission, case_param)


# Orden: de lo más específico a lo más general.
LEGACY_RULES: tuple[Rule, ...] = (
    _r("GET", "/api/expediente", Perm.CASE_READ, "file"),
    _r("GET", "/api/cogep/juicio", Perm.CASE_READ, "file"),
    _r("GET", "/api/ledger", Perm.CASE_READ, "file"),
    _r("GET", "/api/opendata", Perm.CASE_READ, "file"),
    _r("GET", "/api/integration/evaluation", Perm.CASE_READ, "file"),
    _r("GET", "/api/adaptativo/variabilidad", Perm.CASE_READ, "file"),
    _r("GET", "/api/adaptativo/drift", Perm.CASE_READ, "file"),
    _r("GET", "/api/eval/causa", Perm.CASE_READ, "file"),
    _r("POST", "/api/cogep/chat", Perm.CASE_READ),          # causa en el cuerpo: se valida en el handler
    _r("POST", "/api/cogep/analisis", Perm.WORKFLOW_EVALUATE),
    _r("POST", "/api/cogep/juicio-pdf", Perm.WORKFLOW_EVALUATE),
    # Vistas agregadas de investigación (MAPE-K, validación experta): no son del operador judicial.
    _r("GET", "/api/adaptativo/", Perm.RESEARCH_READ),
    _r("GET", "/api/eval/", Perm.RESEARCH_READ),
    _r("GET", "/api/experto/", Perm.RESEARCH_READ),
    _r("GET", "/api/cogep/salud-global", Perm.RESEARCH_READ),
    _r("GET", "/api/rubrica", Perm.RESEARCH_READ),
    _r("GET", "/api/ahp", Perm.RESEARCH_READ),
    _r("GET", "/api/sensibilidad", Perm.RESEARCH_READ),
    _r("GET", "/api/security/context", Perm.AUTHENTICATED),
    _r("GET", "/api/integration/status", Perm.AUTHENTICATED),
    _r("GET", "/api/", Perm.WORKFLOW_READ),
    _r("POST,PUT,PATCH,DELETE", "/api/", Perm.KNOWLEDGE_ADMIN),
)


def _is_public(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


def _match_legacy(method: str, path: str) -> Rule | None:
    for rule in LEGACY_RULES:
        if method in rule.methods and path.startswith(rule.prefix):
            return rule
    return None


async def resolve_principal(request: Request) -> Principal:
    authorization = request.headers.get("authorization") or ""
    if authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        try:
            claims = await run_in_threadpool(verify_access_token, token)
            return Principal.from_claims(claims, "bearer")
        except TokenError as exc:
            return Principal(error=str(exc))

    session_id = request.cookies.get(SESSION_COOKIE)
    session = STORE.get(session_id)
    if session is None:
        return ANONYMOUS if not session_id else Principal(error="session_expired")
    if session.tokens.expires_at - 30 < time.time():
        try:
            tokens = await run_in_threadpool(refresh, session.tokens.refresh_token)
            STORE.update_tokens(session.session_id, tokens)
        except TokenError:
            STORE.drop(session.session_id)
            return Principal(error="session_expired")
    try:
        claims = await run_in_threadpool(verify_access_token, session.tokens.access_token)
        return Principal.from_claims(claims, "session")
    except TokenError as exc:
        return Principal(error=str(exc))


def _origin_allowed(request: Request) -> bool:
    allowed = get_settings().allowed_origins
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin:
        return origin in allowed
    referer = request.headers.get("referer") or ""
    return any(referer.startswith(o + "/") for o in allowed)


def legacy_case_allowed(principal: Principal, file_name: str) -> tuple[bool, str]:
    """¿Puede el sujeto acceder a la causa referida por un nombre de archivo heredado?"""

    if not file_name:
        return True, ""
    with read_only() as conn:
        entry = CaseRepository().find_by_legacy_file(conn, file_name)
        if entry is None:
            return False, ""
        return is_assigned(conn, principal.subject, entry.case_ref), entry.case_ref


def _deny(request: Request, status: int, code: str) -> JSONResponse:
    response = JSONResponse(
        status_code=status,
        content={"error": code, "status": status, "correlation_id": request.state.correlation_id},
    )
    if status == 401:
        response.headers["WWW-Authenticate"] = 'Bearer realm="legaltechgov"'
    return response


def _apply_headers(response, request: Request) -> None:
    response.headers["X-Correlation-ID"] = request.state.correlation_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Zero-Trust-Mode"] = get_settings().zero_trust_mode
    if request.url.path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"


async def zero_trust_gateway(request: Request, call_next):
    settings = get_settings()
    path = request.url.path
    method = request.method.upper()
    incoming = (request.headers.get("x-correlation-id") or "")[:64]
    request.state.correlation_id = incoming if incoming.replace("-", "").isalnum() else str(uuid4())
    request.state.principal = ANONYMOUS

    protected = path.startswith("/api/") and not _is_public(path)
    if not protected:
        if path.startswith("/api/") or path.startswith("/auth/"):
            request.state.principal = await resolve_principal(request)
        response = await call_next(request)
        _apply_headers(response, request)
        return response

    principal = await resolve_principal(request)
    request.state.principal = principal
    is_v1 = path.startswith("/api/v1/")
    rule = None if is_v1 else _match_legacy(method, path)
    permission = Perm.AUTHENTICATED if is_v1 else (rule.permission if rule else Perm.KNOWLEDGE_ADMIN)

    decision, reason, status, case_ref = "allow", "", 200, ""
    if not principal.authenticated:
        decision, reason, status = "deny", principal.error or "authentication_required", 401
    elif method in UNSAFE_METHODS and principal.auth_method == "session" and not _origin_allowed(request):
        decision, reason, status = "deny", "csrf_origin_mismatch", 403
    elif not principal.has(permission):
        decision, reason, status = "deny", "missing_permission", 403
    elif rule and rule.case_param and permission in CASE_SCOPED:
        allowed, case_ref = await run_in_threadpool(
            legacy_case_allowed, principal, request.query_params.get(rule.case_param, "")
        )
        if not allowed:
            decision, reason, status = "deny", "case_not_assigned", 403

    audit = {
        "correlation_id": request.state.correlation_id,
        "subject": principal.subject,
        "roles": list(principal.roles),
        "method": method,
        "path": path,
        "permission": permission,
        "case_ref": case_ref,
    }

    if decision == "deny":
        if settings.enforce:
            await run_in_threadpool(record_access, {**audit, "decision": "deny", "reason": reason, "status_code": status})
            response = _deny(request, status, reason)
            _apply_headers(response, request)
            return response
        decision = "would_deny"

    response = await call_next(request)
    _apply_headers(response, request)
    # Las rutas v1 registran su propia decisión fina; aquí se registran las heredadas.
    if not is_v1 or decision == "would_deny":
        await run_in_threadpool(
            record_access,
            {**audit, "decision": decision, "reason": reason, "status_code": response.status_code},
        )
    return response
