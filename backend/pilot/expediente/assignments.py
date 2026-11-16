"""Asignación de causas a usuarios (autorización por causa, ESC-03).

En la institución la asignación proviene del sorteo de SATJE. En el piloto se
siembra desde reglas declarativas (sin números de causa en el repositorio): por
ejemplo, "las primeras 12 causas del proceso 141" para el usuario juez de prueba.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from ..db import case_assignments, case_index


def apply_seed(conn: Connection, seed_file: Path) -> int:
    if not seed_file.exists():
        return 0
    rules = json.loads(seed_file.read_text(encoding="utf-8")).get("rules", [])
    inserted = 0
    for rule in rules:
        query = select(case_index.c.case_ref).order_by(case_index.c.case_number)
        if rule.get("process"):
            query = query.where(case_index.c.process_code == str(rule["process"]))
        if not rule.get("all"):
            query = query.offset(int(rule.get("offset", 0))).limit(int(rule.get("limit", 10)))
        for (case_ref,) in conn.execute(query).all():
            stmt = pg_insert(case_assignments).values(
                subject=rule["subject"], case_ref=case_ref, source="seed"
            ).on_conflict_do_nothing(constraint="uq_assignment")
            inserted += conn.execute(stmt).rowcount or 0
    return inserted


def is_assigned(conn: Connection, subject: str, case_ref: str) -> bool:
    row = conn.execute(
        select(case_assignments.c.id).where(
            (case_assignments.c.subject == subject) & (case_assignments.c.case_ref == case_ref)
        )
    ).first()
    return row is not None
