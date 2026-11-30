"""Trabajador asíncrono del piloto (mismo código e imagen, otro proceso).

Ciclo: (1) punto de control de la bitácora de accesos, (2) cierre de lotes Merkle
con los registros pendientes, (3) anclaje en Fabric y publicación al testigo con
reintentos, (4) verificación periódica, incluida la historia de Besu.
Si la red blockchain cae, las evaluaciones no se pierden: quedan ANCHOR_PENDING.

Ejecución: ``python -m pilot.worker``
"""

from __future__ import annotations

import logging
import json
import signal
import time

from sqlalchemy import desc, select, update, text, or_
from datetime import datetime, timezone, timedelta

from .config import get_settings
from .db import access_log, audit_checkpoints, init_db, transaction, records
from .integrity.anchor import get_anchor
from .integrity.registry import anchor_pending, append_record, close_batch, verify_record, backfill_legacy_proofs
from .integrity.witness import publish_pending

log = logging.getLogger("pilot.worker")
_running = True


def _stop(*_):
    global _running
    _running = False


def audit_checkpoint() -> str | None:
    """Registra el último hash de la bitácora como evidencia a anclar."""

    with transaction() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(7301006)"))
        last = conn.execute(select(access_log.c.id, access_log.c.entry_hash).order_by(desc(access_log.c.id)).limit(1)).first()
        if last is None:
            return None
        previous = conn.execute(
            select(audit_checkpoints.c.last_entry_id).order_by(desc(audit_checkpoints.c.id)).limit(1)
        ).first()
        if previous and previous.last_entry_id >= last.id:
            return None
        record = append_record(
            conn,
            "audit_checkpoint",
            "audit",
            {"last_entry_id": int(last.id), "last_entry_hash": last.entry_hash},
            event_id=f"audit-checkpoint:{last.id}",source="security",
        )
        conn.execute(
            audit_checkpoints.insert().values(
                last_entry_id=last.id, last_entry_hash=last.entry_hash, integrity_record_id=record["record_id"]
            )
        )
        return record["record_id"]


def verify_due() -> list[dict]:
    settings=get_settings()
    results=[]
    with transaction() as conn:
        if not conn.execute(text("SELECT pg_try_advisory_xact_lock(7301007)")).scalar():
            return []
        cutoff=datetime.now(timezone.utc)-timedelta(seconds=settings.integrity_verify_interval_seconds)
        due=conn.execute(select(records.c.id).where(records.c.batch_id.is_not(None),
            or_(records.c.last_verified_at.is_(None),records.c.last_verified_at<cutoff))
            .order_by(records.c.last_verified_at.asc().nulls_first(),records.c.seq)
            .limit(settings.integrity_verify_batch_size)).all()
        for row in due:
            result=verify_record(conn,row.id,get_anchor())
            status=result.get("status","NOT_VERIFIABLE")
            conn.execute(update(records).where(records.c.id==row.id).values(last_verified_at=datetime.now(timezone.utc),verification_status=status))
            results.append({"record_id":row.id,"status":status})
            if status in {"TAMPERED","DOCUMENTS_CHANGED"}:
                log.error("integrity_divergence record_id=%s status=%s",row.id,status)
                from .security.alerts import emit
                emit(conn,'INTEGRITY_DIVERGENCE',row.id,{'record_id':row.id,'status':status},dedup_key='integrity:'+row.id)
    return results


def tick() -> None:
    settings = get_settings()
    from .expediente.assignments import apply_seed
    from .security.alerts import collect_pki_events
    try: collect_pki_events()
    except Exception: log.exception('security_event_collection_failed')
    try:
        with transaction() as conn: apply_seed(conn,settings.assignments_file,force=False)
    except (OSError,ValueError):
        log.error('assignment_source_unavailable; existing grants expire without confirmation')
    audit_checkpoint()
    with transaction() as conn:
        batch_id = close_batch(
            conn, max_records=settings.batch_max_records, min_age_seconds=settings.batch_max_age_seconds
        )
    if batch_id:
        log.info("lote Merkle cerrado: %s", batch_id)
    for result in anchor_pending(get_anchor()):
        log.info("anclaje: %s", result)
    publish_pending(force=False)
    backfill_legacy_proofs(get_anchor())
    verify_due()


def main() -> None:
    class JsonFormatter(logging.Formatter):
        def format(self,record):
            return json.dumps({'ts':self.formatTime(record),'level':record.levelname,
                'logger':record.name,'msg':record.getMessage(),'exception_type':record.exc_info[0].__name__ if record.exc_info else None})
    handler=logging.StreamHandler();handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO,handlers=[handler])
    logging.getLogger('httpx').setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    settings = get_settings()
    for _ in range(30):
        try:
            init_db()
            break
        except Exception:  # noqa: BLE001
            time.sleep(2)
    log.info("trabajador del piloto iniciado (intervalo %ss)", settings.worker_interval_seconds)
    while _running:
        try:
            tick()
        except Exception:  # noqa: BLE001 - el trabajador nunca se detiene por un fallo puntual
            log.exception("fallo en el ciclo del trabajador")
        for _ in range(settings.worker_interval_seconds * 10):
            if not _running:
                break
            time.sleep(0.1)
    log.info("trabajador detenido")


if __name__ == "__main__":
    main()
