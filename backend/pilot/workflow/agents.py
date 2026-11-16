"""Agentes especializados de pasos fijos (arquitectura multiagente determinista).

"Agente" designa un componente de software con una responsabilidad única, una
entrada y una salida tipadas y una versión. Ninguno decide qué paso sigue: lo
decide el orquestador con una secuencia fija. Ninguno modifica el expediente ni
toma decisiones jurídicas; la autoridad decisoria es siempre humana.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from integration import sha256_hex

from ..expediente.source import case_source_root, ordered_activities, sanitize_case
from .ports import PORTS, knowledge_fingerprint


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
        return {"activities": ctx.activity_count, "case_source_root": ctx.case_source_root}


class MappingAgent(Agent):
    name = "act-mapping"
    responsibility = "Asocia cada actuación con un acto procesal canónico de la base de conocimiento COGEP"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        kb = PORTS.require().knowledge_loader()
        acts = kb.get("actos", []) if isinstance(kb, dict) else []
        mapped, unmapped = [], []
        for seq, activity in enumerate(ordered_activities(ctx.case), 1):
            text = f"{activity.get('NombreProvidencia') or ''} {activity.get('TipoProvidencia') or ''}".upper()
            match = next(
                (a for a in acts if any(str(kw).upper() in text for kw in a.get("keywords", []))),
                None,
            )
            graph = str(activity.get("IdGrafoFlujoEstructura") or "")
            event = {
                "seq": seq,
                "date": str(activity.get("FechaProvidencia") or "")[:10],
                "activity": activity.get("NombreProvidencia") or "",
                "type": activity.get("TipoProvidencia") or "",
                "node_id": graph.split("-", 1)[1] if "-" in graph else None,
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
        ctx.knowledge_hash = knowledge_fingerprint()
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


class ExplanationAgent(Agent):
    name = "xai-explanation"
    responsibility = "Construye la explicación verificable: regla, norma, hechos, cálculo y evidencia"

    def run(self, ctx: EvaluationContext) -> dict[str, Any]:
        envelope = dict(ctx.engine_result.get("xai") or {})
        by_act: dict[str, list[int]] = {}
        for event in ctx.mapping.get("mapped_events", []):
            by_act.setdefault(event["act_id"], []).append(event["seq"])
        for trace, result in zip(envelope.get("trace", []), ctx.rule_results):
            trace["evidence_refs"] = {
                "from_act_events": by_act.get(result.get("acto_desde") or "", [])[:1],
                "to_act_events": by_act.get(result.get("acto_hasta") or "", [])[:1],
            }
        envelope["knowledge_hash"] = ctx.knowledge_hash
        envelope["input_hash"] = ctx.input_hash
        envelope.pop("generated_at", None)
        ctx.xai = envelope
        evaluated = [r for r in ctx.rule_results if r.get("estado") != "NO_EVALUABLE"]
        ctx.human_review_required = bool(envelope.get("human_review_required", True))
        if not evaluated:
            ctx.status = "NOT_EVALUABLE"
        elif ctx.human_review_required:
            ctx.status = "NEEDS_REVIEW"
        else:
            ctx.status = "COMPLETED"
        return {"status": ctx.status, "human_review_required": ctx.human_review_required,
                "traces": len(envelope.get("trace", []))}


PIPELINE: tuple[Agent, ...] = (IngestionAgent(), MappingAgent(), RuleAgent(), ExplanationAgent())
