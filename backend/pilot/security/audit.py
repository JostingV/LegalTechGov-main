"""Bitácora de accesos append-only y hash-encadenada en PostgreSQL.

Cada decisión (permitida o denegada) se registra. El encadenamiento se serializa
con un bloqueo consultivo de PostgreSQL, de modo que funciona con varios procesos.
El trabajador ancla periódicamente el último hash de la cadena en blockchain,
así que reescribir la bitácora completa también es detectable.
"""

from __future__ import annotations

import logging
from typing import Any
from datetime import datetime,timezone

from sqlalchemy import desc, select, text, func

from integration import sha256_hex

from ..db import access_log, transaction, records, batches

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
            now=datetime.now(timezone.utc)
            row["entry_hash"] = sha256_hex({**row,"ts":now.isoformat(timespec="microseconds"),"entry_schema":2})
            row.update(ts=now,entry_schema=2)
            conn.execute(access_log.insert().values(**row))
            if row['decision']=='deny':
                from .alerts import denied_access
                denied_access(conn,row['subject'])
            return row["entry_hash"]
    except Exception:  # la auditoría nunca debe exponer detalles al cliente
        log.exception("no se pudo registrar el acceso")
        from ..errors import PilotError
        raise PilotError(503,"audit_unavailable","La operación requiere un registro de auditoría disponible") from None


def _body(row):
    body={key:row[key] for key in ('correlation_id','subject','roles','method','path','permission','case_ref','decision','reason','status_code','prev_hash')}
    if row.get('entry_schema',1)==2:
        body.update(entry_schema=2,ts=row['ts'].astimezone(timezone.utc).isoformat(timespec='microseconds'))
    return body


def verify_checkpoint(conn, last_id: int, expected_hash: str) -> bool:
    previous=GENESIS
    observed_id=None
    for row in conn.execute(select(access_log).where(access_log.c.id<=last_id).order_by(access_log.c.id)).mappings():
        body=_body(row)
        if row['prev_hash']!=previous or sha256_hex(body)!=row['entry_hash']:
            return False
        previous=row['entry_hash']; observed_id=row['id']
    return observed_id==last_id and previous==expected_hash


def verify_chain(limit: int | None = None) -> dict[str, Any]:
    from ..db import read_only

    with read_only() as conn:
        query=select(access_log).order_by(access_log.c.id)
        if limit is not None: query=query.limit(limit)
        rows = conn.execute(query).mappings().all()
        total=conn.execute(select(func.count()).select_from(access_log)).scalar()
        anchored=conn.execute(select(records.c.id).join(batches,records.c.batch_id==batches.c.id)
            .where(records.c.record_type=='audit_checkpoint',batches.c.status=='ANCHORED')
            .order_by(records.c.seq.desc()).limit(1)).first()
        checkpoint=None
        if anchored:
            from ..integrity.registry import verify_record
            from ..integrity.anchor import get_anchor
            checkpoint=verify_record(conn,anchored.id,get_anchor())
    previous = GENESIS
    broken: list[int] = []
    for row in rows:
        body = _body(row)
        if row["prev_hash"] != previous or sha256_hex(body) != row["entry_hash"]:
            broken.append(row["id"])
        previous = row["entry_hash"]
    complete=len(rows)==total
    return {"valid":not broken and complete and (not rows or bool(checkpoint and checkpoint.get('valid'))),
            "chain_valid":not broken,"complete":complete,"checked":len(rows),"total":total,
            "broken_ids":broken[:20],"last_hash":previous,"anchored_checkpoint":checkpoint}
