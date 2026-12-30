"""Workflow del piloto: la IA propone, el juez decide.

    1. evaluar()   seis agentes deterministas revisan la causa (actuaciones, actos, plazos COGEP,
                   documentos, norma aplicable y explicación). El resultado se guarda con su huella
                   y la huella se registra para anclarse en la blockchain.
    2. revisar()   el juez confirma, corrige o rechaza la propuesta. Su decisión también se registra.
    3. verificar() comprueba que el resultado guardado es exactamente el que se ancló.

Estados de la evaluación:  PENDIENTE de revisión → CONFIRMED | CORRECTED | REJECTED.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.engine import Connection

from legaltechgov.compartido.db import evaluaciones, registros
from legaltechgov.compartido.errores import PilotError
from legaltechgov.compartido.huellas import sha256_hex
from legaltechgov.modulos.blockchain.adaptadores.fabric import Fabric
from legaltechgov.modulos.blockchain.aplicacion.registro import registrar, verificar as verificar_registro
from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository
from legaltechgov.modulos.causas.dominio import Causa
from legaltechgov.modulos.workflow.aplicacion.agentes import EvaluationContext
from legaltechgov.modulos.workflow.aplicacion.orquestador import OrchestrationError, run_pipeline
from legaltechgov.modulos.workflow.puertos import PORTS
from legaltechgov.modulos.xai.aplicacion.extraccion import case_documents
from legaltechgov.modulos.xai.dominio.integridad import check_document_sources, evaluation_content_hash


DECISIONES = {"CONFIRMED", "CORRECTED", "REJECTED"}


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def evaluar(conn: Connection, *, causa: Causa, usuario: str, repo: CaseRepository) -> dict[str, Any]:
    ctx = EvaluationContext(case_ref=causa.ref, process_code=causa.proceso, raw_case=repo.load_raw(causa))
    try:
        trace = run_pipeline(ctx)
    except OrchestrationError as exc:
        raise PilotError(503, "evaluacion_fallida", "La evaluación no pudo completarse", f"agente: {exc.agent}") from exc

    evaluation_id = str(uuid.uuid4())
    e = ctx.engine_result
    resultado = {
        "case_ref": causa.ref, "process_code": causa.proceso, "engine_version": PORTS.engine_version,
        "knowledge_hash": ctx.knowledge_hash, "input_hash": ctx.input_hash, "case_source_root": ctx.case_source_root,
        "rule_results": ctx.rule_results, "mapping": ctx.mapping, "xai": ctx.xai,
        "summary": {"procedure": e.get("procedimiento"), "health": e.get("salud"), "summary": e.get("resumen"),
                    "evaluated": e.get("evaluadas", 0), "complies": e.get("cumple", 0), "alerts": e.get("alertas", 0),
                    "breaches": e.get("incumplimientos", 0), "node_alerts": e.get("node_alerts", {}),
                    "activity_count": ctx.activity_count, "human_review_required": True,
                    "decision_authority": "HUMAN_ONLY", "xai_metrics": (ctx.xai or {}).get("metrics", {})},
    }
    hash_resultado = evaluation_content_hash(resultado)
    registro_id = registrar(conn, "evaluacion", {
        "evaluacion_id": evaluation_id, "causa_ref": causa.ref, "hash_resultado": hash_resultado,
        "huella_expediente": ctx.case_source_root, "huella_conocimiento": ctx.knowledge_hash,
        "huella_evidencia": ctx.evidence_hash, "motor": PORTS.engine_version, "estado": ctx.status,
        "evaluado_por": usuario, "fecha": _ahora()}, causa.ref)
    trace.append({"step": len(trace) + 1, "agent": "integrity-registration", "version": "2.0.0",
                  "responsibility": "Registra la huella del resultado para anclarla en Hyperledger Fabric",
                  "outcome": "OK", "duration_ms": 0.0, "output": {"record_id": registro_id},
                  "output_hash": sha256_hex(registro_id)})
    resultado["agent_trace"] = trace
    conn.execute(evaluaciones.insert().values(
        id=evaluation_id, causa_ref=causa.ref, proceso=causa.proceso, estado=ctx.status, evaluado_por=usuario,
        resultado=resultado, hash_resultado=hash_resultado, registro_id=registro_id, revision="PENDIENTE"))
    return obtener(conn, evaluation_id)


def _publica(row) -> dict[str, Any]:
    """Forma que consume el portal (los nombres en inglés se conservan por compatibilidad)."""
    r = row["resultado"]
    out = {**r, "evaluation_id": row["id"], "status": row["estado"], "requested_by": row["evaluado_por"],
           "review_status": "PENDING" if row["revision"] == "PENDIENTE" else row["revision"],
           "result_hash": row["hash_resultado"], "integrity_record_id": row["registro_id"],
           "created_at": row["evaluado_en"].isoformat() if row["evaluado_en"] else None, "reviews": []}
    if row["revisado_por"]:
        out["reviews"] = [{"reviewer": row["revisado_por"], "decision": row["revision"], "comment": row["comentario"],
                           "integrity_record_id": row["registro_revision_id"],
                           "created_at": row["revisado_en"].isoformat() if row["revisado_en"] else None}]
    return out


def obtener(conn: Connection, evaluation_id: str) -> dict[str, Any]:
    row = conn.execute(select(evaluaciones).where(evaluaciones.c.id == evaluation_id)).mappings().first()
    if row is None:
        raise PilotError(404, "evaluacion_no_encontrada", "Evaluación no encontrada")
    return _publica(row)


def causa_de(conn: Connection, evaluation_id: str) -> str:
    ref = conn.execute(select(evaluaciones.c.causa_ref).where(evaluaciones.c.id == evaluation_id)).scalar()
    if ref is None:
        raise PilotError(404, "evaluacion_no_encontrada", "Evaluación no encontrada")
    return ref


def listar(conn: Connection, causa_ref: str, limite: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(select(evaluaciones.c.id, evaluaciones.c.estado, evaluaciones.c.revision,
                               evaluaciones.c.evaluado_por, evaluaciones.c.evaluado_en)
                        .where(evaluaciones.c.causa_ref == causa_ref)
                        .order_by(desc(evaluaciones.c.evaluado_en)).limit(limite)).mappings()
    return [{"evaluation_id": r["id"], "status": r["estado"], "review_status": r["revision"],
             "requested_by": r["evaluado_por"], "created_at": r["evaluado_en"].isoformat()} for r in rows]


def revisar(conn: Connection, *, evaluation_id: str, usuario: str, decision: str, comentario: str) -> dict[str, Any]:
    decision = decision.upper()
    if decision not in DECISIONES:
        raise PilotError(422, "decision_invalida", "La decisión debe ser CONFIRMED, CORRECTED o REJECTED")
    if decision != "CONFIRMED" and not comentario.strip():
        raise PilotError(422, "justificacion_requerida", "Corregir o rechazar exige una justificación")
    row = conn.execute(select(evaluaciones).where(evaluaciones.c.id == evaluation_id).with_for_update()).mappings().first()
    if row is None:
        raise PilotError(404, "evaluacion_no_encontrada", "Evaluación no encontrada")
    if row["revision"] != "PENDIENTE":
        raise PilotError(409, "ya_revisada", "La evaluación ya tiene una decisión registrada")
    registro_id = registrar(conn, "revision", {
        "evaluacion_id": evaluation_id, "hash_resultado": row["hash_resultado"], "decision": decision,
        "hash_comentario": sha256_hex(comentario or ""), "revisado_por": usuario, "fecha": _ahora()}, row["causa_ref"])
    conn.execute(update(evaluaciones).where(evaluaciones.c.id == evaluation_id).values(
        revision=decision, revisado_por=usuario, revisado_en=datetime.now(timezone.utc),
        comentario=comentario or "", registro_revision_id=registro_id,
        estado="COMPLETED" if row["estado"] == "NEEDS_REVIEW" else row["estado"]))
    return obtener(conn, evaluation_id)


def verificar(conn: Connection, evaluation_id: str, fabric: Fabric | None = None) -> dict[str, Any]:
    """¿El resultado que se muestra es el que se ancló? ¿Siguen iguales los documentos de la causa?"""
    row = conn.execute(select(evaluaciones).where(evaluaciones.c.id == evaluation_id)).mappings().first()
    if row is None:
        raise PilotError(404, "evaluacion_no_encontrada", "Evaluación no encontrada")
    anclado = conn.execute(select(registros.c.contenido).where(registros.c.id == row["registro_id"])).scalar() or {}
    cadena = verificar_registro(conn, row["registro_id"], fabric)
    causa = CaseRepository().get(conn, row["causa_ref"])
    paths = case_documents(PORTS.cases_dir, causa.numero) if PORTS.cases_dir else []
    documentos = check_document_sources((row["resultado"].get("xai") or {}).get("documents", []), paths)
    checks = {
        "result_matches_record": evaluation_content_hash(row["resultado"]) == row["hash_resultado"] == anclado.get("hash_resultado"),
        **cadena["checks"],
        "document_sources_unchanged": documentos["unchanged"],
    }
    if row["registro_revision_id"]:
        checks["review_record_verified"] = verificar_registro(conn, row["registro_revision_id"], fabric)["valido"]
    estado = ("TAMPERED" if not checks["result_matches_record"] else "DOCUMENTS_CHANGED" if not documentos["unchanged"]
              else "VERIFIED" if all(checks.values()) else cadena["estado"])
    return {"evaluation_id": evaluation_id, "valid": estado == "VERIFIED", "status": estado, "checks": checks,
            "chain": cadena, "document_sources": documentos}


def verificar_expediente(conn: Connection, causa: Causa, repo: CaseRepository) -> dict[str, Any]:
    """¿Cambió el expediente del SATJE desde su última evaluación? Compara su huella Merkle actual."""
    from legaltechgov.modulos.causas.dominio import case_source_root
    row = conn.execute(select(evaluaciones).where(evaluaciones.c.causa_ref == causa.ref)
                       .order_by(desc(evaluaciones.c.evaluado_en)).limit(1)).mappings().first()
    if row is None:
        raise PilotError(404, "sin_evaluacion", "La causa aún no tiene evaluaciones registradas")
    actual, cantidad = case_source_root(repo.load_raw(causa))
    registrada = row["resultado"]["case_source_root"]
    return {"case_ref": causa.ref, "evaluation_id": row["id"], "recorded_source_root": registrada,
            "current_source_root": actual, "current_activity_count": cantidad,
            "verdict": "INTEGRO" if actual == registrada else "EXPEDIENTE_ALTERADO"}
