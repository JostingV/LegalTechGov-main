"""Capa anticorrupción del Expediente.

* Lee las causas desde la fuente disponible (hoy: archivos JSON exportados; en el
  futuro: réplica de solo lectura de SATJE) sin escribir nunca en ella.
* Sustituye el número de causa por un pseudónimo opaco (HMAC-SHA256, clave K1).
* Elimina datos personales de funcionarios (``Login``) antes de que la causa salga
  del contexto: ningún otro módulo ni la API reciben esos campos.
* Calcula la huella Merkle de las actuaciones tal como están en la fuente, para
  detectar después cualquier alteración del expediente.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from integration import canonical_json

from ..config import get_settings
from ..db import case_assignments, case_index, suppression_marks
from ..errors import PilotError
from ..integrity.merkle import leaf_hash, merkle_root

# Campos con datos personales de funcionarios o partes que nunca salen del contexto.
PERSONAL_FIELDS = {"Login", "login", "Usuario", "usuario", "LoginJuez", "Cedula", "cedula"}


@dataclass(frozen=True)
class CaseEntry:
    case_ref: str
    case_number: str
    source_file: str
    process_code: str
    matter: str
    action_type: str
    activity_count: int

    def public_dict(self) -> dict[str, Any]:
        return {
            "case_ref": self.case_ref,
            "case_number": self.case_number,
            "process_code": self.process_code,
            "matter": self.matter,
            "action_type": self.action_type,
            "activity_count": self.activity_count,
            "label": " - ".join(p for p in (self.process_code, self.case_number, self.matter) if p),
            "legacy_file": self.source_file,
        }


def case_pseudonym(case_number: str) -> str:
    key = get_settings().case_pseudonym_key.encode("utf-8")
    digest = hmac.new(key, case_number.encode("utf-8"), hashlib.sha256).hexdigest()
    return "c-" + digest[:24]


def process_code_of(data: dict[str, Any]) -> str:
    for activity in data.get("actividades") or []:
        graph = str(activity.get("IdGrafoFlujoEstructura") or "")
        if "-" in graph and graph.upper() not in {"NULL", "0"}:
            return graph.split("-", 1)[0]
    return ""


def sanitize_case(data: dict[str, Any]) -> dict[str, Any]:
    """Copia de la causa sin datos personales de funcionarios."""

    clean = copy.deepcopy(data)
    for activity in clean.get("actividades") or []:
        for name in PERSONAL_FIELDS:
            activity.pop(name, None)
    header = clean.get("cabecera") or {}
    for name in PERSONAL_FIELDS:
        header.pop(name, None)
    for instance in clean.get("instancias") or []:
        if isinstance(instance, dict):
            for name in PERSONAL_FIELDS:
                instance.pop(name, None)
    return clean


def ordered_activities(data: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(
        data.get("actividades") or [],
        key=lambda a: (str(a.get("FechaProvidencia") or ""), str(a.get("Secuencia") or "")),
    )


def case_source_root(raw: dict[str, Any]) -> tuple[str, int]:
    """Raíz Merkle de las actuaciones tal como están en la fuente (incluye todos los campos)."""

    leaves = [leaf_hash(canonical_json(activity).encode("utf-8")) for activity in ordered_activities(raw)]
    return merkle_root(leaves).hex(), len(leaves)


def read_case_file(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


class CaseRepository:
    """Índice de causas y lectura saneada. Solo lectura respecto a la fuente."""

    def __init__(self, cases_dir: Path | None = None):
        self.cases_dir = cases_dir or get_settings().cases_dir

    def refresh_index(self, conn: Connection) -> int:
        count = 0
        if not self.cases_dir.exists():
            return 0
        for path in sorted(self.cases_dir.glob("*.json")):
            try:
                data = read_case_file(path)
            except (OSError, json.JSONDecodeError):
                continue
            number = str(data.get("juicio") or path.stem)
            header = data.get("cabecera") or {}
            row = {
                "case_ref": case_pseudonym(number),
                "case_number": number,
                "source_file": path.name,
                "process_code": process_code_of(data),
                "matter": str(header.get("Materia") or ""),
                "action_type": str(header.get("Tipo Accion") or ""),
                "activity_count": len(data.get("actividades") or []),
            }
            conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:s,0))'),{'s':row['case_ref']})
            if conn.execute(select(suppression_marks.c.subject_ref).where(suppression_marks.c.subject_ref==row['case_ref'])).first():
                continue
            stmt = pg_insert(case_index).values(**row)
            stmt = stmt.on_conflict_do_update(index_elements=[case_index.c.case_ref], set_=row)
            conn.execute(stmt)
            count += 1
        return count

    @staticmethod
    def _entry(row) -> CaseEntry:
        return CaseEntry(
            case_ref=row.case_ref,
            case_number=row.case_number,
            source_file=row.source_file,
            process_code=row.process_code,
            matter=row.matter,
            action_type=row.action_type,
            activity_count=row.activity_count,
        )

    def get(self, conn: Connection, case_ref: str) -> CaseEntry:
        row = conn.execute(select(case_index).where(case_index.c.case_ref == case_ref)).first()
        if row is None:
            raise PilotError(404, "case_not_found", "Causa no encontrada")
        return self._entry(row)

    def find_by_legacy_file(self, conn: Connection, file_name: str) -> CaseEntry | None:
        stem = Path(file_name).stem
        row = conn.execute(
            select(case_index).where(
                (case_index.c.source_file == Path(file_name).name) | (case_index.c.case_number == stem)
            )
        ).first()
        return self._entry(row) if row else None

    def list_assigned(self, conn: Connection, subject: str) -> list[CaseEntry]:
        from .assignments import fresh_assignment
        rows = conn.execute(
            select(case_index)
            .join(case_assignments, case_assignments.c.case_ref == case_index.c.case_ref)
            .where(case_assignments.c.subject == subject,fresh_assignment())
            .order_by(case_index.c.process_code, case_index.c.case_number)
        ).all()
        return [self._entry(row) for row in rows]

    def load_raw(self, entry: CaseEntry) -> dict[str, Any]:
        path = (self.cases_dir / entry.source_file).resolve()
        if path.parent != self.cases_dir.resolve() or not path.exists():
            raise PilotError(404, "case_source_missing", "La fuente de la causa no está disponible")
        return read_case_file(path)

    def load_sanitized(self, entry: CaseEntry) -> dict[str, Any]:
        return sanitize_case(self.load_raw(entry))
