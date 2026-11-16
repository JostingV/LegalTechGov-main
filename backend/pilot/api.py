"""API v1 del producto y endpoints de autenticación del BFF.

Todas las rutas de negocio son síncronas: FastAPI las ejecuta en un pool de
hilos y cada una abre su propia transacción.
"""

from __future__ import annotations

import logging
import secrets
import time
from typing import Any

from fastapi import APIRouter, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select

from . import __version__
from .config import get_settings
from .db import access_log, batches, init_db, read_only, transaction
from .errors import PilotError, install_error_handlers
from .expediente.assignments import apply_seed
from .expediente.source import CaseRepository, case_source_root, ordered_activities
from .integrity.anchor import get_anchor
from .integrity.registry import anchor_pending, close_batch, proof_for, stats, verify_record
from .security import oidc
from .security.audit import verify_chain
from .security.authz import authorize, principal_of
from .security.gateway import zero_trust_gateway
from .security.policy import Perm, Principal
from .security.sessions import SESSION_COOKIE, STATE_COOKIE, STORE
from .workflow.service import evaluate_case, get_evaluation, latest_evaluation, list_evaluations, review_evaluation

log = logging.getLogger("pilot.api")

auth_router = APIRouter(prefix="/auth", tags=["Autenticación (BFF OIDC)"])
v1 = APIRouter(prefix="/api/v1", tags=["Piloto v1"])


# ── Autenticación (Authorization Code + PKCE, tokens solo en el servidor) ─────
def _safe_next(path: str | None) -> str:
    if path and path.startswith("/") and not path.startswith("//") and "\\" not in path:
        return path
    return "/pages/workflow.html"


@auth_router.get("/login", summary="Inicia sesión con Keycloak (OIDC + PKCE)")
def login(next: str = "/pages/workflow.html"):
    verifier, challenge = oidc.new_pkce_pair()
    nonce = secrets.token_urlsafe(24)
    state = STORE.start_login(verifier, nonce, _safe_next(next))
    response = RedirectResponse(oidc.authorization_url(state, nonce, challenge), status_code=302)
    response.set_cookie(
        STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
        secure=get_settings().session_cookie_secure, path="/auth",
    )
    return response


@auth_router.get("/callback", summary="Retorno de Keycloak: canje del código y creación de la sesión")
def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        raise PilotError(401, "login_rejected", "El proveedor de identidad rechazó el inicio de sesión")
    cookie_state = request.cookies.get(STATE_COOKIE, "")
    if not state or not secrets.compare_digest(state, cookie_state):
        raise PilotError(400, "invalid_state", "Estado de inicio de sesión inválido")
    pending = STORE.finish_login(state)
    if pending is None:
        raise PilotError(400, "login_expired", "El inicio de sesión expiró; vuelva a intentarlo")
    try:
        tokens = oidc.exchange_code(code, pending.verifier)
        oidc.verify_id_token(tokens.id_token, pending.nonce)
        claims = oidc.verify_access_token(tokens.access_token)
    except oidc.TokenError as exc:
        raise PilotError(401, str(exc), "No se pudo completar el inicio de sesión") from exc
    principal = Principal.from_claims(claims, "session")
    session = STORE.create(tokens, principal.subject)
    response = RedirectResponse(pending.next_path, status_code=302)
    response.delete_cookie(STATE_COOKIE, path="/auth")
    response.set_cookie(
        SESSION_COOKIE, session.session_id, httponly=True, samesite="lax",
        secure=get_settings().session_cookie_secure, path="/", max_age=36000,
    )
    return response


@auth_router.post("/logout", summary="Cierra la sesión local y en Keycloak")
def logout(request: Request):
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin and origin not in get_settings().allowed_origins:
        raise PilotError(403, "csrf_origin_mismatch", "Origen no permitido")
    session = STORE.drop(request.cookies.get(SESSION_COOKIE))
    url = "/pages/workflow.html"
    if session:
        oidc.revoke(session.tokens.refresh_token)
        url = oidc.logout_url(session.tokens.id_token)
    response = JSONResponse({"logout_url": url})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@auth_router.get("/me", summary="Identidad de la sesión actual (anónima si no hay sesión)")
def me(request: Request):
    principal = principal_of(request)
    return {"identity": principal.public_dict(), "zero_trust_mode": get_settings().zero_trust_mode}


# ── Estado de la plataforma (honesto: implementado / piloto / pendiente) ──────
@v1.get("/platform/status", summary="Estado real de las capacidades del Plan TIC")
def platform_status():
    anchor = get_anchor().status()
    with read_only() as conn:
        integrity = stats(conn)
    return {
        "product": "LegalTechGov — Módulo 06 WorkFlows · Proceso 141 Sumario COGEP",
        "version": __version__,
        "architecture": "monolito modular hexagonal + plataforma de confianza externa",
        "capabilities": {
            "workflow": {"status": "IMPLEMENTED", "engine": "orquestador determinista de agentes + reglas COGEP"},
            "xai": {"status": "IMPLEMENTED", "mode": "traza regla-norma-hechos-cálculo con referencias a actuaciones"},
            "rag_nlp": {"status": "PLANNED_WEEK_10", "mode": "recuperación de artículos COGEP y extracción con cita"},
            "blockchain": {"status": "IMPLEMENTED" if anchor.get("available") else "DEGRADED", **anchor, **integrity},
            "zero_trust": {
                "status": "IMPLEMENTED",
                "mode": get_settings().zero_trust_mode,
                "identity_provider": "Keycloak (OIDC, RS256/JWKS)",
                "controls": [
                    "denegación por defecto en /api",
                    "verificación de token en cada solicitud",
                    "autorización por rol y por causa asignada",
                    "separación de funciones en la revisión",
                    "protección CSRF por origen en sesiones",
                    "auditoría hash-encadenada anclada en blockchain",
                ],
                "pending": ["mTLS entre servicios", "gestor de secretos dedicado"],
            },
            "open_data": {"status": "PILOT", "mode": "vista pseudonimizada heredada; catálogo DCAT en semana 10"},
        },
        "invariants": [
            "SATJE de solo lectura",
            "autoridad decisoria humana",
            "sin documentos ni datos personales en blockchain",
            "conocimiento versionado por huella",
            "denegación por defecto",
        ],
    }


# ── Causas ────────────────────────────────────────────────────────────────────
@v1.get("/me", summary="Identidad y permisos efectivos")
def v1_me(request: Request):
    return principal_of(request).public_dict()


@v1.get("/cases", summary="Causas asignadas al usuario")
def list_cases(request: Request):
    principal = authorize(request, Perm.CASE_READ)
    with read_only() as conn:
        items = CaseRepository().list_assigned(conn, principal.subject)
    return {"items": [e.public_dict() for e in items], "total": len(items)}


@v1.get("/cases/{case_ref}", summary="Detalle saneado de una causa asignada")
def get_case(case_ref: str, request: Request):
    authorize(request, Perm.CASE_READ, case_ref)
    repo = CaseRepository()
    with read_only() as conn:
        entry = repo.get(conn, case_ref)
    data = repo.load_sanitized(entry)
    steps = []
    for seq, activity in enumerate(ordered_activities(data), 1):
        graph = str(activity.get("IdGrafoFlujoEstructura") or "")
        steps.append({**activity, "seq": seq, "nodeId": graph.split("-", 1)[1] if "-" in graph else None})
    return {**entry.public_dict(), "header": data.get("cabecera") or {}, "steps": steps}


@v1.get("/cases/{case_ref}/integrity", summary="¿Cambió el expediente desde su última evaluación anclada?")
def case_integrity(case_ref: str, request: Request):
    authorize(request, Perm.INTEGRITY_VERIFY)
    repo = CaseRepository()
    with read_only() as conn:
        entry = repo.get(conn, case_ref)
        latest = latest_evaluation(conn, case_ref)
        if latest is None:
            raise PilotError(404, "no_evaluation", "La causa aún no tiene evaluaciones registradas")
        verification = verify_record(conn, latest["integrity_record_id"], get_anchor())
    current_root, count = case_source_root(repo.load_raw(entry))
    source_unchanged = current_root == latest["case_source_root"]
    return {
        "case_ref": case_ref,
        "evaluation_id": latest["id"],
        "recorded_source_root": latest["case_source_root"],
        "current_source_root": current_root,
        "current_activity_count": count,
        "source_unchanged": source_unchanged,
        "evaluation_record": verification,
        "verdict": (
            "INTEGRO" if source_unchanged and verification.get("valid")
            else "EXPEDIENTE_ALTERADO" if not source_unchanged
            else verification.get("status", "NO_VERIFICABLE")
        ),
    }


# ── Evaluaciones y revisión humana ───────────────────────────────────────────
class EvaluationRequest(BaseModel):
    case_ref: str = Field(min_length=3, max_length=40, pattern=r"^c-[0-9a-f]+$")
    purpose: str = Field(default="JUDICIAL_SUPPORT", max_length=40)


class ReviewRequest(BaseModel):
    decision: str = Field(max_length=16)
    comment: str = Field(default="", max_length=2000)
    rule_decisions: dict[str, str] = Field(default_factory=dict)


@v1.post("/workflow-evaluations", status_code=201, summary="Evalúa una causa con el orquestador de agentes")
def create_evaluation(
    body: EvaluationRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=80),
):
    principal = authorize(request, Perm.WORKFLOW_EVALUATE, body.case_ref)
    repo = CaseRepository()
    with transaction() as conn:
        entry = repo.get(conn, body.case_ref)
        return evaluate_case(
            conn, entry=entry, requested_by=principal.subject, purpose=body.purpose,
            idempotency_key=idempotency_key, repository=repo,
        )


@v1.get("/workflow-evaluations", summary="Evaluaciones de una causa")
def evaluations_of_case(request: Request, case_ref: str = Query(pattern=r"^c-[0-9a-f]+$")):
    authorize(request, Perm.CASE_READ, case_ref)
    with read_only() as conn:
        return {"items": list_evaluations(conn, case_ref)}


@v1.get("/workflow-evaluations/{evaluation_id}", summary="Detalle de una evaluación")
def evaluation_detail(evaluation_id: str, request: Request):
    with read_only() as conn:
        evaluation = get_evaluation(conn, evaluation_id)
    authorize(request, Perm.CASE_READ, evaluation["case_ref"])
    return evaluation


@v1.post("/workflow-evaluations/{evaluation_id}/reviews", status_code=201, summary="Revisión humana de los hallazgos")
def create_review(evaluation_id: str, body: ReviewRequest, request: Request):
    with read_only() as conn:
        case_ref = get_evaluation(conn, evaluation_id)["case_ref"]
    principal = authorize(request, Perm.WORKFLOW_REVIEW, case_ref)
    with transaction() as conn:
        return review_evaluation(
            conn, evaluation_id=evaluation_id, reviewer=principal.subject, decision=body.decision,
            comment=body.comment, rule_decisions=body.rule_decisions,
        )


# ── Integridad y anclaje ─────────────────────────────────────────────────────
@v1.get("/integrity/records/{record_id}/proof", summary="Prueba de inclusión Merkle de un registro")
def record_proof(record_id: str, request: Request):
    authorize(request, Perm.INTEGRITY_VERIFY)
    with read_only() as conn:
        proof = proof_for(conn, record_id)
    if proof is None:
        raise PilotError(404, "record_not_found", "Registro no encontrado")
    return proof


@v1.post("/integrity/records/{record_id}/verify", summary="Verificación contra la raíz anclada en blockchain")
def record_verify(record_id: str, request: Request):
    authorize(request, Perm.INTEGRITY_VERIFY)
    with read_only() as conn:
        return verify_record(conn, record_id, get_anchor())


@v1.post("/integrity/anchor-batches", summary="Cierra el lote pendiente y lo ancla ahora")
def anchor_now(request: Request):
    authorize(request, Perm.INTEGRITY_ANCHOR)
    with transaction() as conn:
        batch_id = close_batch(conn)
    results = anchor_pending(get_anchor())
    return {"closed_batch": batch_id, "anchoring": results}


@v1.get("/integrity/batches", summary="Lotes Merkle y su estado de anclaje")
def list_batches(request: Request, limit: int = Query(default=20, ge=1, le=100)):
    authorize(request, Perm.INTEGRITY_VERIFY)
    with read_only() as conn:
        rows = conn.execute(select(batches).order_by(desc(batches.c.created_at)).limit(limit)).mappings().all()
    return {
        "items": [
            {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}
            for row in rows
        ]
    }


# ── Auditoría ────────────────────────────────────────────────────────────────
@v1.get("/audit/access-log", summary="Bitácora de accesos (auditor de seguridad)")
def audit_log(request: Request, limit: int = Query(default=50, ge=1, le=500), decision: str | None = None):
    authorize(request, Perm.AUDIT_READ)
    query = select(access_log).order_by(desc(access_log.c.id)).limit(limit)
    if decision:
        query = query.where(access_log.c.decision == decision)
    with read_only() as conn:
        rows = conn.execute(query).mappings().all()
    return {"items": [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]}


@v1.get("/audit/verify", summary="Verifica el encadenamiento de la bitácora")
def audit_verify(request: Request):
    authorize(request, Perm.AUDIT_READ)
    return verify_chain()


# ── Composición ──────────────────────────────────────────────────────────────
def bootstrap_data(retries: int = 30) -> dict[str, Any]:
    """Crea esquemas, indexa causas y siembra asignaciones. Espera a PostgreSQL."""

    last_error: Exception | None = None
    for _ in range(retries):
        try:
            init_db()
            with transaction() as conn:
                indexed = CaseRepository().refresh_index(conn)
                assigned = apply_seed(conn, get_settings().assignments_file)
            log.info("piloto listo: %s causas indexadas, %s asignaciones nuevas", indexed, assigned)
            return {"indexed": indexed, "assigned": assigned}
        except Exception as exc:  # noqa: BLE001 - reintento mientras la base arranca
            last_error = exc
            time.sleep(2)
    raise RuntimeError("no se pudo inicializar la base de datos del piloto") from last_error


def install(app: FastAPI) -> None:
    """Instala el piloto sobre la aplicación existente (raíz de composición)."""

    install_error_handlers(app)
    app.middleware("http")(zero_trust_gateway)
    app.include_router(auth_router)
    app.include_router(v1)

    @app.on_event("startup")
    def _startup() -> None:
        bootstrap_data()
