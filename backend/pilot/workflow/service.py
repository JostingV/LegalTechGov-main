"""Casos de uso del contexto WorkFlows: evaluar una causa y registrar la revisión humana."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select, update
from sqlalchemy.engine import Connection

from integration import sha256_hex

from ..errors import PilotError
from ..expediente.source import CaseEntry, CaseRepository
from ..integrity.registry import append_record, get_record, verify_record
from ..xai.integrity import evaluation_content_hash, check_evaluation_content, check_document_sources
from ..xai.extraction import case_documents
from ..db import evaluations, reviews, workflow_runs
from .agents import EvaluationContext
from .orchestrator import OrchestrationError, run_pipeline
from .ports import PORTS

REVIEW_DECISIONS = {"CONFIRMED", "CORRECTED", "REJECTED"}
PURPOSES = {"JUDICIAL_SUPPORT", "RESEARCH_VALIDATION", "AUDIT"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _result_hash(ctx: EvaluationContext, summary: dict | None = None) -> str:
    return evaluation_content_hash(
        {
            "case_ref": ctx.case_ref,
            "process_code": ctx.process_code,
            "engine_version": PORTS.engine_version,
            "knowledge_hash": ctx.knowledge_hash,
            "input_hash": ctx.input_hash,
            "case_source_root": ctx.case_source_root,
            "rule_results": ctx.rule_results,
            "mapping": ctx.mapping,
            "xai": ctx.xai,
            "summary": summary,
        }
    )


def evaluate_case(
    conn: Connection,
    *,
    entry: CaseEntry,
    requested_by: str,
    purpose: str,
    idempotency_key: str | None,
    repository: CaseRepository,
) -> dict[str, Any]:
    if purpose not in PURPOSES:
        raise PilotError(422, "invalid_purpose", "Propósito no permitido", ", ".join(sorted(PURPOSES)))

    if idempotency_key:
        existing = conn.execute(
            select(evaluations.c.id).where(
                (evaluations.c.requested_by == requested_by) & (evaluations.c.idempotency_key == idempotency_key)
            )
        ).first()
        if existing:
            previous = get_evaluation(conn, existing.id)
            if previous["case_ref"] != entry.case_ref or previous["purpose"] != purpose:
                raise PilotError(409, "idempotency_conflict", "La clave de idempotencia pertenece a otra solicitud")
            return previous | {"idempotent_replay": True}

    ctx = EvaluationContext(case_ref=entry.case_ref, process_code=entry.process_code, raw_case=repository.load_raw(entry))
    try:
        trace = run_pipeline(ctx)
    except OrchestrationError as exc:
        raise PilotError(503, "evaluation_failed", "La evaluación no pudo completarse", f"agente: {exc.agent}") from exc

    return persist_evaluation(conn, ctx=ctx, trace=trace, entry=entry, requested_by=requested_by,
                              purpose=purpose, idempotency_key=idempotency_key)


def persist_evaluation(conn, *, ctx, trace, entry, requested_by, purpose, idempotency_key):
    """Atomic result and integrity outbox, shared by synchronous and durable execution."""
    evaluation_id = str(uuid.uuid4())
    created_at = _now_iso()
    summary = {
        "procedure": ctx.engine_result.get("procedimiento"),
        "health": ctx.engine_result.get("salud"),
        "summary": ctx.engine_result.get("resumen"),
        "evaluated": ctx.engine_result.get("evaluadas", 0),
        "complies": ctx.engine_result.get("cumple", 0),
        "alerts": ctx.engine_result.get("alertas", 0),
        "breaches": ctx.engine_result.get("incumplimientos", 0),
        "node_alerts": ctx.engine_result.get("node_alerts", {}),
        "activity_count": ctx.activity_count,
        "human_review_required": ctx.human_review_required,
        "decision_authority": "HUMAN_ONLY",
        "xai_metrics": (ctx.xai or {}).get("metrics", {}),
    }
    result_hash = _result_hash(ctx, summary)
    from ..integrity.documents import observe_documents
    source_records = observe_documents(conn,entry,(ctx.xai or {}).get("documents",[]))
    record = append_record(
        conn,
        "workflow_evaluation",
        entry.case_ref,
        {
            "evaluation_id": evaluation_id,
            "case_ref": entry.case_ref,
            "process_code": entry.process_code,
            "engine_version": PORTS.engine_version,
            "knowledge_hash": ctx.knowledge_hash,
            "input_hash": ctx.input_hash,
            "result_hash": result_hash,
            "integrity_schema": "xai-result-v3",
            "case_source_root": ctx.case_source_root,
            "evidence_hash": ctx.evidence_hash,
            "activity_count": ctx.activity_count,
            "status": ctx.status,
            "human_review_required": ctx.human_review_required,
            "created_at": created_at,
            "operator":requested_by,
        },
        event_id="evaluation:"+evaluation_id,source="workflow",references=source_records,
    )
    trace.append(
        {
            "step": len(trace) + 1,
            "agent": "integrity-registration",
            "version": "1.0.0",
            "responsibility": "Registra la huella de la evaluación para su anclaje en blockchain",
            "outcome": "OK",
            "duration_ms": 0.0,
            "output": {"record_id": record["record_id"], "leaf_hash": record["leaf_hash"]},
            "output_hash": sha256_hex(record),
        }
    )
    conn.execute(
        evaluations.insert().values(
            id=evaluation_id,
            case_ref=entry.case_ref,
            process_code=entry.process_code,
            status=ctx.status,
            review_status="PENDING" if ctx.human_review_required else "NOT_REQUIRED",
            purpose=purpose,
            requested_by=requested_by,
            idempotency_key=idempotency_key,
            engine_version=PORTS.engine_version,
            kb_hash=ctx.knowledge_hash,
            input_hash=ctx.input_hash,
            result_hash=result_hash,
            case_source_root=ctx.case_source_root,
            summary=summary,
            rule_results=ctx.rule_results,
            mapping=ctx.mapping,
            xai=ctx.xai,
            agent_trace=trace,
            integrity_record_id=record["record_id"],
        )
    )
    return get_evaluation(conn, evaluation_id)


def _serialize(row) -> dict[str, Any]:
    return {
        "evaluation_id": row["id"],
        "case_ref": row["case_ref"],
        "process_code": row["process_code"],
        "status": row["status"],
        "review_status": row["review_status"],
        "purpose": row["purpose"],
        "requested_by": row["requested_by"],
        "engine_version": row["engine_version"],
        "knowledge_hash": row["kb_hash"],
        "input_hash": row["input_hash"],
        "result_hash": row["result_hash"],
        "case_source_root": row["case_source_root"],
        "summary": row["summary"],
        "rule_results": row["rule_results"],
        "mapping": row["mapping"],
        "xai": row["xai"],
        "agent_trace": row["agent_trace"],
        "integrity_record_id": row["integrity_record_id"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


def get_evaluation(conn: Connection, evaluation_id: str) -> dict[str, Any]:
    row = conn.execute(select(evaluations).where(evaluations.c.id == evaluation_id)).mappings().first()
    if row is None:
        raise PilotError(404, "evaluation_not_found", "Evaluación no encontrada")
    out = _serialize(row)
    out["reviews"] = [
        {
            "review_id": r["id"],
            "reviewer": r["reviewer"],
            "decision": r["decision"],
            "comment": r["comment"],
            "rule_decisions": r["rule_decisions"],
            "integrity_record_id": r["integrity_record_id"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for r in conn.execute(
            select(reviews).where(reviews.c.evaluation_id == evaluation_id).order_by(reviews.c.created_at)
        ).mappings()
    ]
    return out


def verify_evaluation(conn: Connection, evaluation_id: str, anchor) -> dict:
    evaluation = get_evaluation(conn, evaluation_id)
    record = get_record(conn, evaluation["integrity_record_id"])
    payload=record["payload"] if record else {}
    content = check_evaluation_content(evaluation, payload.get("content",payload))
    chain = verify_record(conn, evaluation["integrity_record_id"], anchor)
    entry = CaseRepository().get(conn, evaluation["case_ref"])
    paths = case_documents(PORTS.cases_dir, entry.case_number) if PORTS.cases_dir else []
    sources = check_document_sources(evaluation["xai"].get("documents", []), paths)
    referenced = [verify_record(conn,ref,anchor) for ref in payload.get("references",[])]
    references_valid=all(r.get("valid") for r in referenced)
    valid = content["valid"] and chain.get("valid", False) and sources["unchanged"] and references_valid
    status = ("LEGACY_UNVERIFIABLE" if not content["supported"] else "TAMPERED" if not content["valid"]
              else "DOCUMENTS_CHANGED" if not sources["unchanged"]
              else "SOURCE_RECORD_UNVERIFIED" if not references_valid
              else "VERIFIED" if valid else chain.get("status", "NOT_VERIFIABLE"))
    return {"evaluation_id": evaluation_id, "valid": valid, "status": status,
            "checks": {**content["checks"], **chain.get("checks", {}), "document_sources_unchanged": sources["unchanged"],"source_records_verified":references_valid},
            "content": content, "chain": chain, "document_sources": sources}


def list_evaluations(conn: Connection, case_ref: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        select(
            evaluations.c.id, evaluations.c.status, evaluations.c.review_status, evaluations.c.requested_by,
            evaluations.c.result_hash, evaluations.c.integrity_record_id, evaluations.c.created_at,
        )
        .where(evaluations.c.case_ref == case_ref)
        .order_by(desc(evaluations.c.created_at))
        .limit(limit)
    ).mappings()
    return [
        {
            "evaluation_id": r["id"],
            "status": r["status"],
            "review_status": r["review_status"],
            "requested_by": r["requested_by"],
            "result_hash": r["result_hash"],
            "integrity_record_id": r["integrity_record_id"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for r in rows
    ]


def latest_evaluation(conn: Connection, case_ref: str):
    return conn.execute(
        select(evaluations).where(evaluations.c.case_ref == case_ref).order_by(desc(evaluations.c.created_at)).limit(1)
    ).mappings().first()


def review_evaluation(
    conn: Connection,
    *,
    evaluation_id: str,
    reviewer: str,
    decision: str,
    comment: str,
    rule_decisions: dict[str, str],
) -> dict[str, Any]:
    decision = decision.upper()
    if decision not in REVIEW_DECISIONS:
        raise PilotError(422, "invalid_decision", "Decisión de revisión inválida", ", ".join(sorted(REVIEW_DECISIONS)))
    row = conn.execute(select(evaluations).where(evaluations.c.id == evaluation_id).with_for_update()).mappings().first()
    if row is None:
        raise PilotError(404, "evaluation_not_found", "Evaluación no encontrada")
    if row["requested_by"] == reviewer:
        raise PilotError(403, "separation_of_duties", "Quien solicitó la evaluación no puede revisarla")
    # Even a result without mandatory review needs an independent confirmation
    # before it can contribute to Open Data. Permit that one voluntary review.
    if row["review_status"] not in {"PENDING", "NOT_REQUIRED"}:
        raise PilotError(409, "already_reviewed", "La evaluación ya tiene una revisión registrada")
    if row["status"] not in {"NEEDS_REVIEW", "NOT_EVALUABLE", "COMPLETED"}:
        raise PilotError(409, "not_reviewable", "La evaluación no admite revisión en su estado actual")

    valid_rules = {r.get("regla") for r in row["rule_results"]}
    if any(k not in valid_rules or str(v).upper() not in REVIEW_DECISIONS for k, v in (rule_decisions or {}).items()):
        raise PilotError(422, "invalid_rule_decision", "Regla o decisión de revisión inválida")
    if decision in {"CORRECTED", "REJECTED"} and not comment.strip():
        raise PilotError(422, "review_reason_required", "La corrección o el rechazo requiere una justificación")
    clean_rules = {k: str(v).upper() for k, v in (rule_decisions or {}).items()}
    review_id = str(uuid.uuid4())
    record = append_record(
        conn,
        "human_review",
        row["case_ref"],
        {
            "review_id": review_id,
            "evaluation_id": evaluation_id,
            "evaluation_result_hash": row["result_hash"],
            "decision": decision,
            "rule_decisions": clean_rules,
            "comment_hash": sha256_hex(comment or ""),
            "reviewer_ref": sha256_hex(reviewer)[:24],
            "created_at": _now_iso(),
        },
        event_id="review:"+review_id,source="workflow",references=[row["integrity_record_id"]],
    )
    conn.execute(
        reviews.insert().values(
            id=review_id,
            evaluation_id=evaluation_id,
            reviewer=reviewer,
            decision=decision,
            comment=comment or "",
            rule_decisions=clean_rules,
            integrity_record_id=record["record_id"],
        )
    )
    conn.execute(
        update(evaluations)
        .where(evaluations.c.id == evaluation_id)
        .values(review_status=decision, status="COMPLETED" if row["status"] == "NEEDS_REVIEW" else row["status"])
    )
    conn.execute(update(workflow_runs).where(workflow_runs.c.evaluation_id == evaluation_id,
        workflow_runs.c.status == 'AWAITING_REVIEW').values(status='COMPLETED', updated_at=datetime.now(timezone.utc)))
    return get_evaluation(conn, evaluation_id)
