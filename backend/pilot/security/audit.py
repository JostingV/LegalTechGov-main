"""Bitácora de accesos append-only y hash-encadenada en PostgreSQL.

Cada decisión (permitida o denegada) se registra. El encadenamiento se serializa
con un bloqueo consultivo de PostgreSQL, de modo que funciona con varios procesos.
El trabajador ancla periódicamente el último hash de la cadena en blockchain,
así que reescribir la bitácora completa también es detectable.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import desc, select, text

from integration import sha256_hex

from ..db import access_log, transaction

log = logging.getLogger("pilot.audit")
AUDIT_LOCK_ID = 7_301_001
GENESIS = "0" * 64


def record_access(entry: dict[str, Any]) -> str:
    try:
        with transaction() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_ID})
            last = conn.execute(select(access_log.c.entry_hash).order_by(desc(access_log.c.id)).limit(1)).first()
            row = {
                "correlation_id": str(entry.get("correlation_id", ""))[:64],
                "subject": str(entry.get("subject", "anonymous"))[:120],
                "roles": list(entry.get("roles", [])),
                "method": str(entry.get("method", ""))[:10],
                "path": str(entry.get("path", ""))[:300],
                "permission": str(entry.get("permission", ""))[:40],
                "case_ref": str(entry.get("case_ref", ""))[:64],
                "decision": str(entry.get("decision", ""))[:20],
                "reason": str(entry.get("reason", ""))[:80],
                "status_code": int(entry.get("status_code", 0)),
                "prev_hash": last.entry_hash if last else GENESIS,
            }
            row["entry_hash"] = sha256_hex(row)
            conn.execute(access_log.insert().values(**row))
            return row["entry_hash"]
    except Exception:  # la auditoría nunca debe exponer detalles al cliente
        log.exception("no se pudo registrar el acceso")
        return ""


def verify_chain(limit: int = 5000) -> dict[str, Any]:
    from ..db import read_only

    with read_only() as conn:
        rows = conn.execute(select(access_log).order_by(access_log.c.id).limit(limit)).mappings().all()
    previous = GENESIS
    broken: list[int] = []
    for row in rows:
        body = {
            key: row[key]
            for key in (
                "correlation_id", "subject", "roles", "method", "path", "permission",
                "case_ref", "decision", "reason", "status_code", "prev_hash",
            )
        }
        if row["prev_hash"] != previous or sha256_hex(body) != row["entry_hash"]:
            broken.append(row["id"])
        previous = row["entry_hash"]
    return {"valid": not broken, "checked": len(rows), "broken_ids": broken[:20], "last_hash": previous}
