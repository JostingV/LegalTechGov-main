"""Servicios transversales del piloto LegalTech del módulo 06.

Este módulo materializa cuatro capacidades exigidas por el Plan TIC aprobado:

* XAI: trazas deterministas y reproducibles del razonador COGEP.
* Integridad: cadena SHA-256 y raíz Merkle para un adaptador de registro inmutable.
* Zero Trust: identidad verificable, scopes, autorización por causa y auditoría.
* Open Data: publicación pseudonimizada en JSON-LD/DCAT y CSV.

La implementación es autocontenida para que el piloto pueda ejecutarse sin una
infraestructura institucional. En modo ``enforce`` la seguridad exige tokens
HS256; el contrato permite sustituir el validador local por Keycloak/JWKS.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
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


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True)
class SecurityContext:
    subject: str = "anonymous"
    authenticated: bool = False
    roles: tuple[str, ...] = ()
    scopes: frozenset[str] = field(default_factory=frozenset)
    cases: frozenset[str] = field(default_factory=frozenset)
    token_id: str = ""
    issuer: str = ""
    error: str = ""

    def permits(self, scope: str | None) -> bool:
        if not scope:
            return True
        return "*" in self.scopes or scope in self.scopes or "admin" in self.roles

    def permits_case(self, case_reference: str | None) -> bool:
        if not case_reference:
            return True
        reference = Path(str(case_reference)).stem
        return "*" in self.cases or reference in self.cases or str(case_reference) in self.cases

    def public_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["scopes"] = sorted(self.scopes)
        payload["cases"] = sorted(self.cases)
        return payload


class ZeroTrustSecurity:
    """Validador Zero Trust del piloto con modos audit y enforce."""

    def __init__(self, data_dir: Path):
        self.mode = os.getenv("ZERO_TRUST_MODE", "audit").strip().lower()
        if self.mode not in {"off", "audit", "enforce"}:
            self.mode = "audit"
        self.issuer = os.getenv("ZERO_TRUST_ISSUER", "maltg-local")
        self.audience = os.getenv("ZERO_TRUST_AUDIENCE", "maltg-api")
        configured_secret = os.getenv("ZERO_TRUST_SECRET", "")
        self.secret_configured = len(configured_secret) >= 32
        self.secret = configured_secret or "development-only-secret-change-before-enforce"
        self.demo_tokens_enabled = os.getenv("ZERO_TRUST_DEMO_TOKENS", "1") == "1"
        self.audit_path = data_dir / "zero_trust_audit.jsonl"
        self._lock = threading.Lock()

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "issuer": self.issuer,
            "audience": self.audience,
            "secret_configured": self.secret_configured,
            "demo_tokens_enabled": self.demo_tokens_enabled,
            "enforce_ready": self.secret_configured,
            "controls": [
                "JWT HS256 signature and expiration",
                "scope-based authorization",
                "case-level authorization",
                "deny-by-default in enforce mode",
                "hash-chained access audit",
                "correlation identifier",
            ],
            "target_adapter": "Keycloak OIDC/JWKS + mTLS service identity",
        }

    def authenticate(self, authorization: str | None) -> SecurityContext:
        if self.mode == "off":
            return SecurityContext(subject="security-disabled", authenticated=False)
        if not authorization or not authorization.lower().startswith("bearer "):
            return SecurityContext(error="missing_bearer_token")
        token = authorization.split(" ", 1)[1].strip()
        try:
            header_part, payload_part, signature_part = token.split(".")
            header = json.loads(_b64url_decode(header_part))
            if header.get("alg") != "HS256":
                raise ValueError("unsupported_alg")
            signing_input = f"{header_part}.{payload_part}".encode("ascii")
            expected = hmac.new(self.secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
            supplied = _b64url_decode(signature_part)
            if not hmac.compare_digest(expected, supplied):
                raise ValueError("invalid_signature")
            payload = json.loads(_b64url_decode(payload_part))
            now = int(time.time())
            if int(payload.get("exp", 0)) <= now:
                raise ValueError("expired")
            if int(payload.get("nbf", 0)) > now:
                raise ValueError("not_yet_valid")
            if payload.get("iss") != self.issuer or payload.get("aud") != self.audience:
                raise ValueError("invalid_issuer_or_audience")
            scopes = payload.get("scope", "")
            if isinstance(scopes, str):
                scopes = scopes.split()
            return SecurityContext(
                subject=str(payload.get("sub") or "unknown"),
                authenticated=True,
                roles=tuple(payload.get("roles") or ()),
                scopes=frozenset(scopes or ()),
                cases=frozenset(str(value) for value in (payload.get("cases") or ())),
                token_id=str(payload.get("jti") or ""),
                issuer=str(payload.get("iss") or ""),
            )
        except Exception as error:  # token errors must not leak cryptographic detail
            return SecurityContext(error=str(error))

    def issue_demo_token(
        self,
        subject: str = "researcher",
        roles: Iterable[str] = ("researcher",),
        scopes: Iterable[str] = ("workflow:read", "workflow:evaluate", "case:read", "integrity:read", "opendata:read"),
        cases: Iterable[str] = ("*",),
        ttl_seconds: int = 900,
    ) -> str:
        now = int(time.time())
        header = {"alg": "HS256", "typ": "JWT"}
        payload = {
            "sub": subject,
            "roles": list(roles),
            "scope": " ".join(scopes),
            "cases": list(cases),
            "iss": self.issuer,
            "aud": self.audience,
            "iat": now,
            "nbf": now,
            "exp": now + max(60, min(ttl_seconds, 3600)),
            "jti": str(uuid.uuid4()),
        }
        encoded_header = _b64url_encode(canonical_json(header).encode("utf-8"))
        encoded_payload = _b64url_encode(canonical_json(payload).encode("utf-8"))
        signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
        signature = hmac.new(self.secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
        return f"{encoded_header}.{encoded_payload}.{_b64url_encode(signature)}"

    def append_audit(self, event: dict[str, Any]) -> str:
        """Bitácora de acceso hash-encadenada; nunca guarda el token."""

        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            previous = "0" * 64
            if self.audit_path.exists():
                try:
                    lines = self.audit_path.read_text(encoding="utf-8").splitlines()
                    if lines:
                        previous = json.loads(lines[-1]).get("entry_hash", previous)
                except (OSError, json.JSONDecodeError):
                    previous = "0" * 64
            record = {
                "timestamp": int(time.time()),
                **event,
                "prev_hash": previous,
            }
            record["entry_hash"] = sha256_hex(record)
            with self.audit_path.open("a", encoding="utf-8", newline="\n") as target:
                target.write(canonical_json(record) + "\n")
            return record["entry_hash"]


def required_scope(method: str, path: str) -> str | None:
    method = method.upper()
    if path.startswith("/api/security/") or path in {"/api/health", "/api/integration/status"}:
        return None
    if path.startswith("/api/workflow") or path in {"/api/cogep/kb", "/api/cogep/ontology"}:
        return "workflow:read"
    if path in {"/api/expediente", "/api/expedientes", "/api/cogep/juicio"}:
        return "case:read"
    if path.startswith("/api/cogep/") and method != "GET":
        return "workflow:evaluate"
    if path.startswith("/api/ledger"):
        return "integrity:read"
    if path.startswith("/api/opendata") or path.startswith("/api/v1/opendata"):
        return "opendata:read"
    if path.startswith("/api/integration/evaluation"):
        return "workflow:evaluate"
    return None


def integration_status(security: ZeroTrustSecurity) -> dict[str, Any]:
    return {
        "product": "Módulo 06 WorkFlows — Piloto de Integración LegalTech",
        "architecture": "modular-monolith-with-ports-and-adapters",
        "process": {"code": "141", "name": "Sumario COGEP"},
        "capabilities": {
            "workflow": {"status": "IMPLEMENTED", "engine": "BPMN graph + symbolic rules"},
            "xai": {"status": "IMPLEMENTED", "mode": "deterministic rule trace"},
            "blockchain": {"status": "PILOT", "mode": "SHA-256 chain + Merkle; external anchor pending"},
            "zero_trust": {"status": "PILOT", **security.status()},
            "open_data": {"status": "IMPLEMENTED", "mode": "pseudonymized JSON-LD/DCAT + CSV"},
        },
        "invariants": [
            "SATJE read-only",
            "human decision authority",
            "no documents or PII on blockchain",
            "versioned and explainable knowledge",
            "deny-by-default when Zero Trust enforce mode is enabled",
        ],
    }
