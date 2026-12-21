"""API del piloto (versión 1) y su instalación sobre la aplicación existente.

    /auth/*               inicio y cierre de sesión con Keycloak
    /api/v1/*             causas, evaluaciones, blockchain, bitácora, asignaciones y Open Data
    /api/public/opendata  catálogo y descargas abiertas (sin sesión)

Cada ruta pasa antes por la puerta Zero Trust (zerotrust/puerta.py), que exige identidad,
aplica la tabla de roles y registra el acceso. Aquí solo se añade el control fino de causa.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__
from .blockchain import registro as blockchain
from .blockchain.fabric import Fabric
from .causas import CaseRepository, assign, is_assigned, list_assignments, seed_assignments, unassign
from .config import get_settings
from .db import init_db, read_only, transaction
from .errors import PilotError, install_error_handlers
from .opendata import servicio as opendata
from .workflow import servicio as workflow
from .xai.legal_index import get_index
from .workflow.ports import PORTS
from .zerotrust import bitacora, identidad
from .zerotrust.identidad import SESSION_COOKIE, STATE_COOKIE, STORE
from .zerotrust.politica import JUEZ
from .zerotrust.puerta import denegar_causa, principal_of, puerta_zero_trust

log = logging.getLogger("pilot.api")

auth = APIRouter(prefix="/auth", tags=["Zero Trust · sesión"])
v1 = APIRouter(prefix="/api/v1", tags=["Piloto v1"])
publica = APIRouter(prefix="/api/public/opendata", tags=["Open Data · público"])


def _exigir_causa(request: Request, conn, causa_ref: str) -> None:
    """Mínimo privilegio: el juez solo opera sobre causas asignadas a él."""
    p = principal_of(request)
    if p.rol != JUEZ or not is_assigned(conn, p.usuario, causa_ref):
        denegar_causa(request, causa_ref)
        raise PilotError(403, "causa_no_asignada", "La causa no está asignada a este usuario")


# ── Sesión (Authorization Code + PKCE; los tokens se quedan en el servidor) ──
def _siguiente(path: str | None) -> str:
    ok = path and path.startswith("/") and not path.startswith("//") and "\\" not in path
    return path if ok else "/pages/workflow.html"


@auth.get("/login", summary="Inicia sesión en Keycloak")
def login(next: str = "/pages/workflow.html"):
    verifier, challenge = identidad.new_pkce_pair()
    nonce = secrets.token_urlsafe(24)
    state = STORE.start_login(verifier, nonce, _siguiente(next))
    response = RedirectResponse(identidad.authorization_url(state, nonce, challenge), status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=get_settings().secure_cookies,
                        samesite="lax", path="/auth")
    return response


@auth.get("/callback", summary="Keycloak devuelve el código; se canjea y se crea la sesión")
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


@auth.post("/logout", summary="Cierra la sesión local y en Keycloak")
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


@auth.get("/me", summary="Identidad de la sesión actual (anónima si no hay sesión)")
def me(request: Request):
    return {"identity": principal_of(request).public_dict()}


# ── Identidad y estado ────────────────────────────────────────────────────
@v1.get("/yo")
def yo(request: Request):
    return principal_of(request).public_dict()


@v1.get("/estado", summary="Estado de los cuatro pilares del piloto")
def estado():
    fabric = Fabric().estado()
    with read_only() as conn:
        resumen = blockchain.resumen(conn)
    return {
        "producto": "LegalTechGov — Módulo 06 · Proceso 141 Sumario COGEP", "version": __version__,
        "zero_trust": {"identidad": "Keycloak (OIDC, tokens RS256 de 5 minutos)", "roles": ["juez", "administrador"],
                       "principios": ["verificar siempre la identidad", "mínimo privilegio (rol + causa asignada)",
                                      "registrar cada acceso en una bitácora encadenada"],
                       "accesos": bitacora.resumen()},
        "blockchain": {"red": "Hyperledger Fabric (1 canal, 2 peers, 1 orderer Raft)", **fabric, **resumen},
        "workflow": {"agentes": 6, "decision": "siempre humana (el juez confirma, corrige o rechaza)"},
        "open_data": {"catalogo": "/api/public/opendata/catalogo", "grupo_minimo": get_settings().opendata_min_group},
    }


# ── Causas ────────────────────────────────────────────────────────────────
@v1.get("/causas", summary="Causas asignadas al juez")
def causas(request: Request):
    with read_only() as conn:
        items = CaseRepository().list_assigned(conn, principal_of(request).usuario)
    return {"items": [c.public_dict() for c in items], "total": len(items)}


@v1.get("/causas/{ref}/integridad", summary="¿Cambió el expediente desde su última evaluación?")
def integridad_causa(ref: str, request: Request):
    repo = CaseRepository()
    with read_only() as conn:
        _exigir_causa(request, conn, ref)
        return workflow.verificar_expediente(conn, repo.get(conn, ref), repo)


# ── Workflow: evaluar (agentes) y revisar (juez) ──────────────────────────
class EvaluacionReq(BaseModel):
    case_ref: str = Field(min_length=3, max_length=40, pattern=r"^c-[0-9a-f]+$")


class RevisionReq(BaseModel):
    decision: str = Field(max_length=16)
    comment: str = Field(default="", max_length=2000)


@v1.post("/evaluaciones", status_code=201, summary="Los agentes evalúan la causa y proponen un resultado")
def crear_evaluacion(body: EvaluacionReq, request: Request):
    repo = CaseRepository()
    with transaction() as conn:
        _exigir_causa(request, conn, body.case_ref)
        return workflow.evaluar(conn, causa=repo.get(conn, body.case_ref), usuario=principal_of(request).usuario, repo=repo)


@v1.get("/evaluaciones", summary="Evaluaciones de una causa")
def listar_evaluaciones(request: Request, case_ref: str = Query(..., max_length=40)):
    with read_only() as conn:
        _exigir_causa(request, conn, case_ref)
        return {"items": workflow.listar(conn, case_ref)}


@v1.get("/evaluaciones/{evaluation_id}", summary="Detalle de una evaluación")
def obtener_evaluacion(evaluation_id: str, request: Request):
    with read_only() as conn:
        _exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.obtener(conn, evaluation_id)


@v1.post("/evaluaciones/{evaluation_id}/revision", status_code=201, summary="Decisión del juez sobre la propuesta")
def revisar(evaluation_id: str, body: RevisionReq, request: Request):
    with transaction() as conn:
        _exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.revisar(conn, evaluation_id=evaluation_id, usuario=principal_of(request).usuario,
                                decision=body.decision, comentario=body.comment)


@v1.post("/evaluaciones/{evaluation_id}/verificar", summary="¿El resultado es el que se ancló en la blockchain?")
def verificar_evaluacion(evaluation_id: str, request: Request):
    with read_only() as conn:
        if principal_of(request).rol == JUEZ:
            _exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.verificar(conn, evaluation_id)


# ── Blockchain ────────────────────────────────────────────────────────────
def _registro_permitido(request: Request, conn, registro_id: str) -> None:
    from .db import registros
    from sqlalchemy import select
    causa_ref = conn.execute(select(registros.c.causa_ref).where(registros.c.id == registro_id)).scalar()
    if causa_ref is None:
        raise PilotError(404, "registro_no_encontrado", "Registro no encontrado")
    if principal_of(request).rol == JUEZ and causa_ref:
        _exigir_causa(request, conn, causa_ref)


@v1.get("/blockchain/registros/{registro_id}", summary="Prueba de anclaje de un registro (sin su contenido)")
def prueba_registro(registro_id: str, request: Request):
    with read_only() as conn:
        _registro_permitido(request, conn, registro_id)
        return blockchain.prueba(conn, registro_id)


@v1.post("/blockchain/registros/{registro_id}/verificar", summary="Verifica un registro contra Fabric")
def verificar_registro(registro_id: str, request: Request):
    with read_only() as conn:
        _registro_permitido(request, conn, registro_id)
        return blockchain.verificar(conn, registro_id)


@v1.get("/blockchain/lotes", summary="Lotes Merkle y su anclaje")
def lotes():
    with read_only() as conn:
        return {"resumen": blockchain.resumen(conn), "fabric": Fabric().estado(), "items": blockchain.listar_lotes(conn)}


@v1.post("/blockchain/lotes/{lote_id}/verificar", summary="Recalcula la raíz del lote y la compara con Fabric")
def verificar_lote(lote_id: str):
    with read_only() as conn:
        return blockchain.verificar_lote(conn, lote_id)


@v1.post("/blockchain/anclar", summary="Cierra el lote pendiente y lo ancla ahora")
def anclar_ahora():
    return blockchain.ciclo()


# ── Bitácora de accesos ───────────────────────────────────────────────────
@v1.get("/bitacora", summary="Últimos accesos (permitidos y denegados)")
def ver_bitacora(limite: int = 100, usuario: str = "", decision: str = ""):
    return {"resumen": bitacora.resumen(), "items": bitacora.listar(limite, usuario, decision)}


@v1.get("/bitacora/verificar", summary="Recorre la cadena y comprueba su último punto anclado")
def verificar_bitacora():
    return bitacora.verificar()


# ── Asignaciones (las gestiona el administrador) ──────────────────────────
class AsignacionReq(BaseModel):
    usuario: str = Field(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9._@-]+$")
    numero: str = Field(min_length=5, max_length=32, pattern=r"^[0-9A-Za-z]+$")


def _cambiar_asignacion(body: AsignacionReq, request: Request, activa: bool):
    admin = principal_of(request).usuario
    with transaction() as conn:
        causa = CaseRepository().find_by_number(conn, body.numero)
        if causa is None:
            raise PilotError(404, "causa_no_encontrada", "No existe una causa con ese número")
        cambio = assign(conn, body.usuario, causa.ref, admin) if activa else unassign(conn, body.usuario, causa.ref)
        if cambio:
            blockchain.registrar(conn, "asignacion", {"usuario": body.usuario, "causa_ref": causa.ref,
                                                      "activa": activa, "por": admin}, causa.ref)
    return {"cambio": cambio, "usuario": body.usuario, "numero": body.numero, "activa": activa}


@v1.get("/asignaciones")
def ver_asignaciones():
    with read_only() as conn:
        return {"items": list_assignments(conn)}


@v1.post("/asignaciones", summary="Asigna una causa a un juez")
def asignar(body: AsignacionReq, request: Request):
    return _cambiar_asignacion(body, request, True)


@v1.delete("/asignaciones", summary="Retira una causa a un juez")
def retirar(body: AsignacionReq, request: Request):
    return _cambiar_asignacion(body, request, False)


# ── Open Data ─────────────────────────────────────────────────────────────
@v1.get("/opendata/vista-previa", summary="Lo que se publicaría ahora")
def vista_previa():
    with read_only() as conn:
        return opendata.construir(conn)


@v1.post("/opendata/publicar", status_code=201, summary="Publica una nueva versión del dataset")
def publicar(request: Request):
    with transaction() as conn:
        return opendata.publicar(conn, principal_of(request).usuario)


@publica.get("/catalogo", summary="Catálogo DCAT (JSON-LD)")
def catalogo():
    with read_only() as conn:
        return opendata.catalogo(conn)


@publica.get("/datasets/{dataset_id}/verificacion", summary="Recalcula la huella y la compara con la blockchain")
def verificar_dataset(dataset_id: str):
    with read_only() as conn:
        return opendata.verificar(conn, dataset_id)


@publica.get("/datasets/{dataset_id}/{formato}", summary="Descarga en CSV o JSON")
def descargar(dataset_id: str, formato: str):
    with read_only() as conn:
        data, media = opendata.archivo(conn, dataset_id, formato)
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="legaltechgov-{dataset_id[:8]}.{formato}"'})


# ── XAI ───────────────────────────────────────────────────────────────────
@v1.get("/xai/busqueda-legal", summary="Búsqueda en el COGEP (BM25, sin LLM)")
def busqueda_legal(q: str = Query(min_length=3, max_length=200), k: int = Query(default=5, ge=1, le=10)):
    if PORTS.legal_source is None:
        raise PilotError(503, "indice_no_disponible", "El índice normativo no está disponible")
    index = get_index(PORTS.legal_source)
    if re.search(r"\bart(?:s?\.|[íi]culos?)?\s*\d", q, re.I):          # «Art. 333»: referencia directa
        items = [{"article": a.label + (f" num. {n}" if n else ""), "title": a.title, "page": a.excerpt_page(n),
                  "excerpt": a.excerpt(n, limit=600), "score": None, "matched_terms": {}} for a, n in index.resolve(q)]
        return {"query": q, "items": items[:k]}
    return {"query": q, "items": index.search(q, k=k)}


# ── Tareas en segundo plano: anclar lotes y la bitácora ───────────────────
_parar = threading.Event()


def _bucle() -> None:
    s = get_settings()
    ultimo_punto = 0.0
    while not _parar.wait(s.anchor_interval_seconds):
        try:
            if time.time() - ultimo_punto >= s.audit_checkpoint_seconds:
                with transaction() as conn:
                    bitacora.anclar_ultimo_hash(conn)
                ultimo_punto = time.time()
            blockchain.ciclo()
        except Exception:                    # la red puede estar caída: se reintenta en el próximo ciclo
            log.warning("ciclo de anclaje no completado", exc_info=True)


def preparar_datos() -> None:
    init_db()
    with transaction() as conn:
        CaseRepository().refresh_index(conn)
        seed_assignments(conn, get_settings().assignments_file)


def install(app: FastAPI) -> None:
    install_error_handlers(app)
    app.middleware("http")(puerta_zero_trust)
    for router in (auth, v1, publica):
        app.include_router(router)

    @app.on_event("startup")
    def _startup() -> None:
        preparar_datos()
        threading.Thread(target=_bucle, name="anclaje", daemon=True).start()

    @app.on_event("shutdown")
    def _shutdown() -> None:
        _parar.set()
