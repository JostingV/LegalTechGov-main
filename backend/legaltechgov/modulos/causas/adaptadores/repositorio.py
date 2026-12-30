"""Repositorio de causas y asignaciones en PostgreSQL: índice de causas y qué juez ve cuál."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import asignaciones, causas
from legaltechgov.compartido.errores import PilotError
from legaltechgov.modulos.causas.dominio import Causa, process_code_of, seudonimo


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
        clave = get_settings().case_pseudonym_key
        for path in sorted(self.cases_dir.glob("*.json")):
            try:
                data = read_case_file(path)
            except (OSError, json.JSONDecodeError):
                continue
            numero = str(data.get("juicio") or path.stem)
            header = data.get("cabecera") or {}
            row = {"ref": seudonimo(numero, clave), "numero": numero, "archivo": path.name,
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
