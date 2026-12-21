"""Funciones puras compartidas por el backend heredado y el piloto.

* Canonicalización JSON y SHA-256 para evidencias reproducibles.
* Sobre XAI de las evaluaciones deterministas del razonador COGEP.

La blockchain está en ``pilot.blockchain`` y el control de acceso en ``pilot.zerotrust``.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


def canonical_json(value: Any) -> str:
    """Serialización estable usada para hashes y evidencias reproducibles."""

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_hex(value: Any) -> str:
    if isinstance(value, bytes):
        raw = value
    elif isinstance(value, str):
        raw = value.encode("utf-8")
    else:
        raw = canonical_json(value).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def file_sha256(path: Path) -> str:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return ""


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
