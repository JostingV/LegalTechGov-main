"""Agentes especializados de pasos fijos (arquitectura multiagente determinista).

"Agente" designa un componente de software con una responsabilidad única, una
entrada y una salida tipadas y una versión. Ninguno decide qué paso sigue: lo
decide el orquestador con una secuencia fija. Ninguno modifica el expediente ni
toma decisiones jurídicas; la autoridad decisoria es siempre humana.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from legaltechgov.compartido.huellas import sha256_hex
from legaltechgov.modulos.causas.dominio import case_source_root, ordered_activities, sanitize_case
from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.workflow.puertos import PORTS, knowledge_fingerprint
from legaltechgov.modulos.xai import XAI_VERSION
from legaltechgov.modulos.xai.aplicacion.explicacion import explain_rules, summarize
from legaltechgov.modulos.xai.aplicacion.extraccion import (
    case_documents, date_consistency, extract_document, link_activity, unavailable_document, verify_facts
)
from legaltechgov.modulos.xai.aplicacion.indice_legal import get_index
from legaltechgov.modulos.xai.aplicacion.registro_modelos import model_registry


@dataclass
class EvaluationContext:
    case_ref: str
    process_code: str
    raw_case: dict[str, Any]
    case: dict[str, Any] = field(default_factory=dict)
    case_source_root: str = ""
    activity_count: int = 0
    input_hash: str = ""
    knowledge_hash: str = ""
    mapping: dict[str, Any] = field(default_factory=dict)
    engine_result: dict[str, Any] = field(default_factory=dict)
    rule_results: list[dict[str, Any]] = field(default_factory=list)
    xai: dict[str, Any] = field(default_factory=dict)
    documents: list[dict[str, Any]] = field(default_factory=list)
    legal_index: Any = None
    evidence_hash: str = ""
    knowledge_snapshot: dict[str, Any] = field(default_factory=dict)
    status: str = "RECEIVED"
    human_review_required: bool = True


class Agent:
    name = "agent"
    version = "1.0.0"
    responsibility = ""

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:  # pragma: no cover - interfaz
        raise NotImplementedError


class IngestionAgent(Agent):
    name = "expediente-ingestion"
    responsibility = "Normaliza la causa desde la capa anticorrupción y calcula su huella de origen"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        ctx.case = sanitize_case(ctx.raw_case)
        ctx.case_source_root, ctx.activity_count = case_source_root(ctx.raw_case)
        ctx.input_hash = sha256_hex(
            {"cabecera": ctx.case.get("cabecera"), "actividades": ordered_activities(ctx.case)}
        )
        ctx.status = "NORMALIZING"
        ctx.knowledge_hash = knowledge_fingerprint()
        ctx.knowledge_snapshot = PORTS.require().knowledge_loader()
        return {"activities": ctx.activity_count, "case_source_root": ctx.case_source_root}


class MappingAgent(Agent):
    name = "act-mapping"
    responsibility = "Asocia cada actuación con un acto procesal canónico de la base de conocimiento COGEP"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        kb = ctx.knowledge_snapshot
        acts = kb.get("actos", []) if isinstance(kb, dict) else []
        mapped, unmapped = [], []
        for seq, activity in enumerate(ordered_activities(ctx.case), 1):
            decision = match_activity(acts, activity.get("NombreProvidencia"), activity.get("TipoProvidencia"))
            match = decision.pop("act")
            graph = str(activity.get("IdGrafoFlujoEstructura") or "")
            event = {
                "seq": seq,
                "date": str(activity.get("FechaProvidencia") or "")[:10],
                "activity": activity.get("NombreProvidencia") or "",
                "type": activity.get("TipoProvidencia") or "",
                "node_id": graph.split("-", 1)[1] if "-" in graph else None,
                "mapping": decision,
            }
            if match:
                mapped.append({**event, "act_id": match["id"], "act_name": match.get("nombre", match["id"]),
                               "legal_basis": match.get("articulo", "")})
            else:
                unmapped.append(event)
        total = len(mapped) + len(unmapped)
        ctx.mapping = {
            "mapped_events": mapped,
            "unmapped_events": unmapped,
            "coverage": round(len(mapped) / total, 4) if total else 0.0,
        }
        ctx.status = "MAPPING"
        return {"mapped": len(mapped), "unmapped": len(unmapped), "coverage": ctx.mapping["coverage"]}


class RuleAgent(Agent):
    name = "cogep-rules"
    responsibility = "Evalúa términos y plazos con reglas deterministas versionadas (sin LLM)"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        ports = PORTS.require()
        result = ports.rule_engine(ctx.case)
        if "error" in result:
            raise RuntimeError("rule_engine_failed")
        ctx.engine_result = result
        ctx.rule_results = result.get("resultados", [])
        ctx.status = "EVALUATING"
        return {
            "rules_total": len(ctx.rule_results),
            "evaluated": result.get("evaluadas", 0),
            "procedure": (result.get("procedimiento") or {}).get("id"),
        }


class DocumentEvidenceAgent(Agent):
    name = "document-evidence"
    responsibility = "Extrae hechos de los documentos con documento, página y fragmento, y los verifica literalmente"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        kb = ctx.knowledge_snapshot
        acts = kb.get("actos", []) if isinstance(kb, dict) else []
        number = str(ctx.raw_case.get("juicio") or "")
        paths = case_documents(PORTS.cases_dir, number) if PORTS.cases_dir and number else []
        index = get_index(PORTS.legal_source) if PORTS.legal_source else None
        activities = ordered_activities(ctx.raw_case)
        documents = []
        seen_hashes: dict[str, str] = {}
        for path in paths:
            try:
                with path.open("rb") as source:
                    digest = hashlib.file_digest(source, "sha256").hexdigest()
                if digest in seen_hashes:
                    doc = unavailable_document(path, "DUPLICATE")
                    doc["duplicate_of"] = seen_hashes[digest]
                    doc["findings"] = [{"type": "ADVERTENCIA", "check": "Archivo duplicado",
                                        "detail": "Contenido idéntico a otro archivo de la causa; revise nombres y procedencia."}]
                    documents.append(doc)
                    continue
                seen_hashes[digest] = path.name
                doc = extract_document(path, acts=acts, index=index, case_number=number,
                                       cache_dir=PORTS.cases_dir / ".harness_cache" / "ocr")
            except Exception:  # noqa: BLE001 - un documento ilegible no detiene la evaluación
                documents.append(unavailable_document(path, "UNREADABLE"))
                continue
            verified = verify_facts(path, doc["facts"])
            for fact in doc["facts"]:
                fact["literal_verified"] = fact["literal_verified"] and verified.get(fact["fact_id"], False)
            linked = link_activity(doc, activities, ctx.mapping.get("mapped_events", []))
            doc["linked_seq"] = linked["seq"] if linked else None
            doc["linked_activity"] = (linked["activity"].get("NombreProvidencia") if linked else None)
            doc["link_method"] = linked["method"] if linked else None
            doc["date_consistency"] = date_consistency(doc, linked)
            documents.append(doc)
        ctx.documents = documents
        ctx.legal_index = index
        ctx.evidence_hash = sha256_hex(documents)
        facts = [f for d in documents for f in d.get("facts", [])]
        return {
            "documents": len(documents),
            "facts": len(facts),
            "verified": sum(1 for f in facts if f["literal_verified"]),
            "consistent_dates": sum(1 for d in documents if d.get("date_consistency", {}).get("status") == "CONSISTENT"),
        }


class LegalRetrievalAgent(Agent):
    name = "legal-retrieval"
    responsibility = "Recupera el texto de los artículos del COGEP que fundamentan cada regla (RAG, BM25)"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        index = ctx.legal_index
        ctx.legal_index = index
        if index is None:
            return {"index": "NO_DISPONIBLE", "rules_with_norm": 0}
        resolved = sum(1 for r in ctx.rule_results if index.resolve(r.get("articulo", "")))
        return {"articles_indexed": len(index.articles), "rules_with_norm": resolved,
                "source_hash": index.source_hash}


class ExplanationAgent(Agent):
    name = "xai-explanation"
    version = "2.1.0"
    responsibility = "Construye la explicación verificable: norma, hechos, evidencia, cálculo y contrafactual"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        kb = ctx.knowledge_snapshot
        explanations = explain_rules(
            rule_results=ctx.rule_results,
            rules_kb=kb.get("reglas", []),
            acts_kb=kb.get("actos", []),
            mapped_events=ctx.mapping.get("mapped_events", []),
            documents=ctx.documents,
            index=ctx.legal_index,
            business_days=PORTS.business_days,
            holidays=PORTS.holidays,
        )
        envelope = dict(ctx.engine_result.get("xai") or {})
        by_rule = {e["rule_id"]: e for e in explanations}
        for trace in envelope.get("trace", []):
            facts = by_rule.get(trace.get("rule_id"), {}).get("facts", {})
            trace["evidence_refs"] = {
                f"{side}_act_events": [facts[side]["satje_seq"]] if facts.get(side, {}).get("satje_seq") else []
                for side in ("from", "to")
            }
        envelope.pop("generated_at", None)
        metrics = summarize(explanations, ctx.documents)
        envelope.update({
            "type": "RULE_BASED_XAI_WITH_EVIDENCE",
            "xai_version": XAI_VERSION,
            "engine_version": PORTS.engine_version,
            "knowledge_hash": ctx.knowledge_hash,
            "input_hash": ctx.input_hash,
            "evidence_hash": ctx.evidence_hash,
            "explanations": explanations,
            "documents": ctx.documents,
            "metrics": metrics,
            "models": model_registry(ctx.legal_index),
            "decision_authority": "HUMAN_ONLY",
            "knowledge_snapshot": kb,
            "calendar_snapshot": sorted(d.isoformat() for d in PORTS.holidays()),
            "limitations": ["Confianza heurística, no probabilidad calibrada.",
                            "La vigencia histórica del PDF normativo requiere validación experta.",
                            "El OCR es orientativo: sus fragmentos requieren cotejo humano con el original.",
                            "La calidad jurídica requiere un gold standard real; cobertura no equivale a exactitud."],
        })
        ctx.xai = envelope
        evaluated = [r for r in ctx.rule_results if r.get("estado") != "NO_EVALUABLE"]
        ctx.human_review_required = (any(e["human_review_required"] for e in explanations) or not explanations
                                    or any(d.get("status") != "PROCESSED" or d.get("link_reason") in {"CASE_MISMATCH", "AMBIGUOUS"}
                                           or any(f.get("type") == "ERROR" for f in d.get("findings", [])) for d in ctx.documents))
        if not evaluated:
            ctx.status = "NOT_EVALUABLE"
        elif ctx.human_review_required:
            ctx.status = "NEEDS_REVIEW"
        else:
            ctx.status = "COMPLETED"
        ctx.xai["evaluation_status"] = ctx.status
        ctx.xai["human_review_required"] = ctx.human_review_required
        ctx.xai["integrity_schema"] = "xai-result-v3"
        if knowledge_fingerprint() != ctx.knowledge_hash:
            raise RuntimeError("knowledge_changed_during_evaluation")
        return {"status": ctx.status, "explanations": len(explanations),
                "with_document_evidence": metrics["rules_with_document_evidence"],
                "human_review_required": ctx.human_review_required}


PIPELINE: tuple[Agent, ...] = (
    IngestionAgent(),
    MappingAgent(),
    RuleAgent(),
    DocumentEvidenceAgent(),
    LegalRetrievalAgent(),
    ExplanationAgent(),
)
