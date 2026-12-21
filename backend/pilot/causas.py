"""Causas y asignaciones.

* Lee las causas exportadas del SATJE sin modificarlas nunca (solo lectura).
* Sustituye el número de causa por un seudónimo opaco (HMAC-SHA256).
* Quita los datos personales de funcionarios antes de que la causa salga de aquí.
* Guarda qué juez tiene asignada qué causa: la base del «mínimo privilegio».
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from integration import canonical_json

from .config import get_settings
from .db import asignaciones, causas
from .errors import PilotError
from .blockchain.merkle import leaf_hash, merkle_root

# Campos con datos personales de funcionarios que nunca salen de este módulo.
PERSONAL_FIELDS = {"Login", "login", "Usuario", "usuario", "LoginJuez", "Cedula", "cedula"}


@dataclass(frozen=True)
class Causa:
    ref: str
    numero: str
    archivo: str
    proceso: str
    materia: str
    tipo_accion: str
    actuaciones: int

    def public_dict(self) -> dict[str, Any]:
        return {
            "case_ref": self.ref, "case_number": self.numero, "process_code": self.proceso,
            "matter": self.materia, "action_type": self.tipo_accion, "activity_count": self.actuaciones,
            "label": " - ".join(p for p in (self.proceso, self.numero, self.materia) if p),
            "legacy_file": self.archivo,
        }


# ── Lectura y saneamiento ─────────────────────────────────────────────────
def seudonimo(numero: str) -> str:
    key = get_settings().case_pseudonym_key.encode("utf-8")
    return "c-" + hmac.new(key, numero.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def process_code_of(data: dict[str, Any]) -> str:
    for activity in data.get("actividades") or []:
        graph = str(activity.get("IdGrafoFlujoEstructura") or "")
        if "-" in graph and graph.upper() not in {"NULL", "0"}:
            return graph.split("-", 1)[0]
    return ""


def sanitize_case(data: dict[str, Any]) -> dict[str, Any]:
    """Copia de la causa sin datos personales de funcionarios."""
    clean = copy.deepcopy(data)
    for part in [*(clean.get("actividades") or []), clean.get("cabecera") or {}, *(clean.get("instancias") or [])]:
        if isinstance(part, dict):
            for name in PERSONAL_FIELDS:
                part.pop(name, None)
    return clean


def ordered_activities(data: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(data.get("actividades") or [],
                  key=lambda a: (str(a.get("FechaProvidencia") or ""), str(a.get("Secuencia") or "")))


def case_source_root(raw: dict[str, Any]) -> tuple[str, int]:
    """Raíz Merkle de las actuaciones tal como están en la fuente: detecta cualquier alteración posterior."""
    leaves = [leaf_hash(canonical_json(activity).encode("utf-8")) for activity in ordered_activities(raw)]
    return merkle_root(leaves).hex(), len(leaves)


def read_case_file(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _causa(row) -> Causa:
    return Causa(row.ref, row.numero, row.archivo, row.proceso, row.materia, row.tipo_accion, row.actuaciones)


class CaseRepository:
    """Índice de causas. Nunca escribe en la fuente."""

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
            numero = str(data.get("juicio") or path.stem)
            header = data.get("cabecera") or {}
            row = {"ref": seudonimo(numero), "numero": numero, "archivo": path.name,
                   "proceso": process_code_of(data), "materia": str(header.get("Materia") or "")[:200],
                   "tipo_accion": str(header.get("Tipo Accion") or "")[:200],
                   "actuaciones": len(data.get("actividades") or [])}
            conn.execute(pg_insert(causas).values(**row).on_conflict_do_update(index_elements=[causas.c.ref], set_=row))
            count += 1
        return count

    def get(self, conn: Connection, ref: str) -> Causa:
        row = conn.execute(select(causas).where(causas.c.ref == ref)).first()
        if row is None:
            raise PilotError(404, "causa_no_encontrada", "Causa no encontrada")
        return _causa(row)

    def find_by_legacy_file(self, conn: Connection, file_name: str) -> Causa | None:
        name = Path(file_name).name
        row = conn.execute(select(causas).where((causas.c.archivo == name) | (causas.c.numero == Path(name).stem))).first()
        return _causa(row) if row else None

    def find_by_number(self, conn: Connection, numero: str) -> Causa | None:
        row = conn.execute(select(causas).where(causas.c.numero == numero.strip())).first()
        return _causa(row) if row else None

    def list_assigned(self, conn: Connection, usuario: str) -> list[Causa]:
        rows = conn.execute(select(causas).join(asignaciones, asignaciones.c.causa_ref == causas.c.ref)
                            .where(asignaciones.c.usuario == usuario)
                            .order_by(causas.c.proceso, causas.c.numero)).all()
        return [_causa(r) for r in rows]

    def load_raw(self, causa: Causa) -> dict[str, Any]:
        path = (self.cases_dir / causa.archivo).resolve()
        if path.parent != self.cases_dir.resolve() or not path.exists():
            raise PilotError(404, "fuente_no_disponible", "La fuente de la causa no está disponible")
        return read_case_file(path)

    def load_sanitized(self, causa: Causa) -> dict[str, Any]:
        return sanitize_case(self.load_raw(causa))


# ── Asignaciones (mínimo privilegio) ──────────────────────────────────────
def is_assigned(conn: Connection, usuario: str, causa_ref: str) -> bool:
    return conn.execute(select(asignaciones.c.usuario).where(
        asignaciones.c.usuario == usuario, asignaciones.c.causa_ref == causa_ref)).first() is not None


def assign(conn: Connection, usuario: str, causa_ref: str, por: str) -> bool:
    """Asigna la causa; devuelve False si ya estaba asignada."""
    result = conn.execute(pg_insert(asignaciones).values(usuario=usuario, causa_ref=causa_ref, asignada_por=por)
                          .on_conflict_do_nothing().returning(asignaciones.c.usuario))
    return result.first() is not None   # RETURNING es fiable; rowcount no lo es con ON CONFLICT


def unassign(conn: Connection, usuario: str, causa_ref: str) -> bool:
    result = conn.execute(delete(asignaciones).where(asignaciones.c.usuario == usuario,
                                                     asignaciones.c.causa_ref == causa_ref))
    return result.rowcount == 1


def list_assignments(conn: Connection) -> list[dict[str, Any]]:
    rows = conn.execute(select(asignaciones, causas.c.numero, causas.c.proceso)
                        .join(causas, causas.c.ref == asignaciones.c.causa_ref)
                        .order_by(asignaciones.c.usuario, causas.c.numero)).mappings()
    return [{"usuario": r["usuario"], "causa_ref": r["causa_ref"], "numero": r["numero"], "proceso": r["proceso"],
             "asignada_por": r["asignada_por"],
             "asignada_en": r["asignada_en"].isoformat() if r["asignada_en"] else None} for r in rows]


def seed_assignments(conn: Connection, seed_file: Path) -> int:
    """Asignación inicial de las causas de prueba (solo si la tabla está vacía).

    Reglas: {"usuario": ..., "proceso": "141", "desde": 0, "cantidad": 12} o {"numeros": [...]}.
    """
    if conn.execute(select(asignaciones.c.usuario).limit(1)).first() or not seed_file.exists():
        return 0
    total = 0
    for rule in json.loads(seed_file.read_text(encoding="utf-8"))["reglas"]:
        query = select(causas.c.ref).order_by(causas.c.numero)
        if rule.get("numeros"):
            query = query.where(causas.c.numero.in_(rule["numeros"]))
        else:
            if rule.get("proceso"):
                query = query.where(causas.c.proceso == str(rule["proceso"]))
            query = query.offset(int(rule.get("desde", 0))).limit(int(rule.get("cantidad", 10)))
        for (ref,) in conn.execute(query).all():
            total += assign(conn, rule["usuario"], ref, "asignacion-inicial")
    return total
