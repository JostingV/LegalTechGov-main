"""Servicios transversales del piloto LegalTech del módulo 06.

Funciones puras compartidas por el backend heredado y el piloto:

* Canonicalización JSON y SHA-256 para evidencias reproducibles.
* Sobre XAI de las evaluaciones deterministas del razonador COGEP.
* Vista Open Data pseudonimizada (JSON-LD/DCAT y CSV).
* Cadena SHA-256 heredada de ``/api/ledger`` (solo visualización: la evidencia
  verificable y anclada en blockchain está en ``pilot.integrity``).

El control de acceso Zero Trust se trasladó a ``pilot.security`` (Keycloak OIDC).
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import time
from pathlib import Path
from typing import Any, Iterable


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


def merkle_root(leaves: Iterable[str]) -> str:
    """Calcula una raíz Merkle binaria; duplica el último nodo si es impar."""

    level = [str(leaf) for leaf in leaves]
    if not level:
        return sha256_hex("")
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha256_hex(level[index] + level[index + 1]) for index in range(0, len(level), 2)]
    return level[0]


def build_integrity_ledger(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Construye evidencia local compatible con un futuro adaptador Fabric.

    Los registros completos no se copian al ledger devuelto: únicamente se
    exponen sus hashes, metadatos mínimos y el encadenamiento.
    """

    blocks: list[dict[str, Any]] = []
    previous = "0" * 64
    for index, record in enumerate(records):
        payload_hash = sha256_hex(record)
        occurred_at = str(record.get("FechaProvidencia") or record.get("occurred_at") or "")
        block_hash = sha256_hex(f"{index}|{occurred_at}|{payload_hash}|{previous}")
        blocks.append(
            {
                "idx": index,
                "fecha": occurred_at,
                "actividad": record.get("NombreProvidencia") or record.get("name") or "",
                "tipo": record.get("TipoProvidencia") or record.get("type") or "",
                "data_hash": payload_hash,
                "prev_hash": previous,
                "block_hash": block_hash,
            }
        )
        previous = block_hash

    verification = verify_integrity_ledger(blocks)
    return {
        "bloques": blocks,
        "longitud": len(blocks),
        "root": previous,
        "merkle_root": merkle_root(block["data_hash"] for block in blocks),
        "algoritmo": "SHA-256 canonical hash-chain + Merkle root",
        "valido": verification["valid"],
        "verification": verification,
        "anchor_status": "LOCAL_NOT_ANCHORED",
        "disclaimer": (
            "Evidencia criptográfica local del piloto. Requiere publicar la raíz Merkle "
            "en el servicio Registro Inmutable para constituir un anclaje externo."
        ),
    }


def verify_integrity_ledger(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    previous = "0" * 64
    failures: list[int] = []
    for index, block in enumerate(blocks):
        expected = sha256_hex(
            f"{block.get('idx')}|{block.get('fecha', '')}|{block.get('data_hash', '')}|{previous}"
        )
        if block.get("prev_hash") != previous or block.get("block_hash") != expected:
            failures.append(index)
        previous = str(block.get("block_hash") or "")
    return {"valid": not failures, "failures": failures, "checked_blocks": len(blocks)}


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


def _pseudonym(identifier: str, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), identifier.encode("utf-8"), hashlib.sha256).hexdigest()
    return "case-" + digest[:20]


def build_open_data_dataset(data: dict[str, Any], pseudonym_key: str) -> dict[str, Any]:
    """Publica una vista minimizada; nunca expone el número real ni logins."""

    header = data.get("cabecera") or {}
    case_number = str(data.get("juicio") or "unknown")
    public_id = _pseudonym(case_number, pseudonym_key)
    activities = sorted(data.get("actividades") or [], key=lambda item: str(item.get("FechaProvidencia") or ""))
    public_activities = [
        {
            "@type": "schema:Action",
            "schema:position": item.get("Secuencia"),
            "schema:name": item.get("TipoProvidencia") or "Actuación procesal",
            "schema:startTime": str(item.get("FechaProvidencia") or "")[:7],
            "tipoProvidencia": item.get("TipoProvidencia") or "",
        }
        for item in activities
    ]
    return {
        "@context": {
            "@vocab": "http://maltg.arch/onto#",
            "schema": "https://schema.org/",
            "dct": "http://purl.org/dc/terms/",
            "dcat": "http://www.w3.org/ns/dcat#",
        },
        "@id": f"urn:maltg:expediente:{public_id}",
        "@type": "ExpedienteJudicialPseudonimizado",
        "schema:identifier": public_id,
        "schema:about": header.get("Materia") or "",
        "dct:title": f"Proceso judicial pseudonimizado — {public_id}",
        "dct:created": str(header.get("FechaIngreso") or "")[:7],
        "tipoAccion": header.get("Tipo Accion") or "",
        "estadoProcesal": header.get("EstadoProcesal") or "",
        "dct:conformsTo": "Código Orgánico General de Procesos (COGEP)",
        "dct:rights": "Prototipo académico; publicación sujeta a autorización y política institucional.",
        "actuaciones": public_activities,
        "dcat:dataset": {
            "@type": "dcat:Dataset",
            "dct:publisher": "Proyecto académico LegalTechGov",
            "dcat:keyword": ["justicia abierta", "COGEP", "workflow", "datos pseudonimizados"],
            "dct:format": ["application/ld+json", "text/csv"],
        },
        "privacy": {
            "strategy": "HMAC-SHA256 pseudonymization + data minimization",
            "excluded_fields": [
                "numero_real_de_causa",
                "partes_procesales",
                "login_del_juzgador",
                "identificador_de_judicatura",
                "contenido_documental",
            ],
            "research_only": True,
            "date_precision": "month",
        },
    }


def open_data_csv(dataset: dict[str, Any]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["case_id", "sequence", "date", "type", "action"])
    case_id = dataset.get("schema:identifier") or ""
    for activity in dataset.get("actuaciones", []):
        writer.writerow(
            [
                case_id,
                activity.get("schema:position") or "",
                activity.get("schema:startTime") or "",
                activity.get("tipoProvidencia") or "",
                activity.get("schema:name") or "",
            ]
        )
    return buffer.getvalue()
