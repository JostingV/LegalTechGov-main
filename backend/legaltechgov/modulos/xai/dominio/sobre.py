"""Sobre XAI de una evaluación determinista: traza de cada regla, hechos, cálculo y limitaciones."""

from __future__ import annotations

import time
from typing import Any

from legaltechgov.compartido.huellas import sha256_hex


def build_xai_envelope(
    result: dict[str, Any],
    *,
    input_payload: Any,
    knowledge_hash: str,
    engine_version: str = "cogep-symbolic-1.1",
) -> dict[str, Any]:
    """Crea la explicación estructurada de una evaluación determinista."""

    traces = []
    for item in result.get("resultados", []):
        traces.append(
            {
                "rule_id": item.get("regla"),
                "legal_basis": item.get("articulo"),
                "status": item.get("estado"),
                "facts": {
                    "from_act": item.get("acto_desde"),
                    "to_act": item.get("acto_hasta"),
                    "from_date": item.get("desde_fecha"),
                    "to_date": item.get("hasta_fecha"),
                },
                "calculation": {
                    "business_days": item.get("dias"),
                    "deadline_days": item.get("termino_dias"),
                    "excess_days": item.get("exceso"),
                },
                "explanation": item.get("dictamen"),
            }
        )

    return {
        "type": "RULE_BASED_XAI",
        "engine_version": engine_version,
        "deterministic": True,
        "decision_authority": "HUMAN_ONLY",
        "input_hash": sha256_hex(input_payload),
        "knowledge_hash": knowledge_hash,
        "generated_at": int(time.time()),
        "trace": traces,
        "limitations": [
            "El resultado es apoyo técnico y no constituye decisión judicial.",
            "Un acto no mapeado o evidencia insuficiente produce NO_EVALUABLE.",
            "Las reglas y fuentes jurídicas requieren validación experta y control de versión.",
        ],
        "human_review_required": any(
            item.get("estado") in {"ALERTA", "INCUMPLE", "NO_EVALUABLE"}
            for item in result.get("resultados", [])
        ),
    }
