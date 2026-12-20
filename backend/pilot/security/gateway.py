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

PUBLIC_EXACT = {"/api/health"}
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
    _r("GET", "/api/ledger/verify", Perm.CASE_READ, "file"),
    _r("GET", "/api/opendata", Perm.CASE_READ, "file"),
    _r("GET", "/api/integration/evaluation", Perm.CASE_READ, "file"),
    _r("GET", "/api/adaptativo/variabilidad", Perm.CASE_READ, "file"),
    _r("GET", "/api/adaptativo/drift", Perm.CASE_READ, "file"),
    _r("GET", "/api/adaptativo/alertas", Perm.CASE_READ, "file"),
    _r("GET", "/api/eval/causa", Perm.CASE_READ, "file"),
    # Harness XAI: lectura acotada a la causa asignada; ejecutar exige además permiso de evaluación.
    _r("GET", "/api/harness/causa", Perm.CASE_READ, "file"),
    _r("GET", "/api/harness/documentos", Perm.CASE_READ, "file"),
    _r("GET", "/api/harness/opciones", Perm.CASE_READ, "file"),
    _r("POST", "/api/harness/ejecutar", Perm.WORKFLOW_EVALUATE, "file"),
    _r("GET", "/api/harness/evaluacion", Perm.RESEARCH_READ),
    _r("GET", "/api/harness/estado", Perm.WORKFLOW_READ),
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
)

LEGACY_READ = frozenset('/api/'+p for p in (
    'ontology','ontology-info','dt-arch','validation','sdt-files','methodology','maltg','workflow-files',
    'expedientes','workflow','cogep/kb','cogep/ontology','cogep/alineacion','cogep/owl/verificacion','cogep/cq'))
LEGACY_ADMIN = frozenset('/api/'+p for p in (
    'ontology/score','sdt-cj/scrape','evidence/capture','bitacora','adaptativo/config','adaptativo/feriados',
    'adaptativo/supuestos','eval/gold','eval/run','adaptativo/kb-cambio','rubrica/evidencia','ahp',
    'cogep/owl/generar','cogep/cq','experto/verificacion-externa','experto/pesos-dimensiones',
    'experto/rubrica-eval','experto/simulacion'))
LEGACY_RESEARCH = frozenset('/api/'+p for p in ('sdt-cj','evidence/runs','evidence/manifest','evidence/verify',
    'evidence/snapshot','evidence/protocolo','evidence/seeds','bitacora'))

# An added v1 endpoint needs an explicit perimeter policy as well as its handler's authorization.
V1_PATHS = frozenset(('/api/v1/'+p) for p in (
    'platform/status','me','cases','cases/{case_ref}','cases/{case_ref}/integrity','workflow-evaluations',
    'workflow-evaluations/{evaluation_id}','workflow-evaluations/{evaluation_id}/reviews','workflow-evaluations/{evaluation_id}/verify',
    'integrity/records/{record_id}/proof','integrity/records/{record_id}/verify','integrity/records/{record_id}/trace',
    'integrity/records/{record_id}/export','integrity/suppressions/preview','integrity/suppressions','integrity/retention',
    'integrity/anchor-batches','integrity/batches','xai/models','xai/legal-search','xai/metrics','audit/access-log','audit/verify',
    'security/status','security/alerts','security/alerts/{alert_id}/acknowledge','security/assignments/events'))

V1_POST_PATHS = frozenset('/api/v1/'+p for p in (
    'workflow-evaluations','workflow-evaluations/{evaluation_id}/reviews','workflow-evaluations/{evaluation_id}/verify',
    'integrity/records/{record_id}/verify','integrity/suppressions/preview','integrity/suppressions',
    'integrity/anchor-batches','security/alerts/{alert_id}/acknowledge','security/assignments/events'))
V1_GET_PATHS = (V1_PATHS-V1_POST_PATHS)|{'/api/v1/workflow-evaluations'}

V1_GET_PATHS |= frozenset('/api/v1/' + p for p in (
    'workflow-definition', 'workflow-runs', 'workflow-runs/{run_id}', 'review-batches',
    'review-batches/{batch_id}', 'review-batches/{batch_id}/items/{item_id}', 'workflow-schedules',
    'opendata/datasets', 'opendata/datasets/{dataset_id}'))
V1_POST_PATHS |= frozenset('/api/v1/' + p for p in (
    'workflow-runs', 'workflow-runs/{run_id}/cancel', 'review-batches', 'workflow-schedules',
    'workflow-schedules/{schedule_id}/state', 'opendata/datasets',
    'opendata/datasets/{dataset_id}/reviews', 'opendata/datasets/{dataset_id}/publish',
    'opendata/datasets/{dataset_id}/withdraw'))


def public_opendata(request):
    import re
    return request.method == 'GET' and bool(re.fullmatch(
        r'/api/public/opendata/(?:catalog|datasets/[0-9a-f-]{36}(?:/(?:json|csv|jsonld|proof))?)', request.url.path))

def known_v1(request):
    # Do not depend on FastAPI's internal representation of included routers.
    # A method must have an explicit policy, even if the framework registers it.
    from starlette.routing import compile_path
    paths=V1_GET_PATHS if request.method=='GET' else V1_POST_PATHS if request.method=='POST' else ()
    return any(compile_path(path)[0].fullmatch(request.url.path) for path in paths)


def _is_public(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


def _match_legacy(method: str, path: str) -> Rule | None:
    for rule in LEGACY_RULES:
        if method in rule.methods and (path==rule.prefix or rule.prefix.endswith('/') and path.startswith(rule.prefix)):
            return rule
    if method=='GET' and path in LEGACY_READ: return _r('GET',path,Perm.WORKFLOW_READ)
    if method=='GET' and path in LEGACY_RESEARCH: return _r('GET',path,Perm.RESEARCH_READ)
    if method in UNSAFE_METHODS and path in LEGACY_ADMIN: return _r(method,path,Perm.KNOWLEDGE_ADMIN)
    if path=='/api/security/demo-token': return _r(method,path,Perm.AUTHENTICATED)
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
    try:
        token = await run_in_threadpool(session.current_access_token)
        claims = await run_in_threadpool(verify_access_token, token)
        return Principal.from_claims(claims, "session")
    except TokenError as exc:
        STORE.drop(session.session_id)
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

    public_data = public_opendata(request)
    protected = path.startswith("/api/") and not (_is_public(path) or public_data)
    if not protected:
        if path.startswith("/api/") or path.startswith("/auth/"):
            request.state.principal = await resolve_principal(request)
        response = await call_next(request)
        if path.startswith('/auth/') or public_data:
            principal=request.state.principal
            await run_in_threadpool(record_access,{'correlation_id':request.state.correlation_id,
                'subject':principal.subject,'roles':list(principal.roles),'method':method,'path':path,
                'permission':'opendata:public' if public_data else 'authentication','decision':'deny' if response.status_code>=400 else 'allow',
                'reason':'authentication_rejected' if response.status_code>=400 else '', 'status_code':response.status_code})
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
    elif (is_v1 and not known_v1(request)) or (not is_v1 and rule is None):
        decision,reason,status='deny','policy_not_defined',403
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
    # Also captures validation failures and endpoints that return before fine authorization.
    await run_in_threadpool(record_access,{**audit,'decision':'deny' if response.status_code>=400 else decision,
        'reason':'handler_rejected' if response.status_code>=400 else reason,'status_code':response.status_code})
    return response
