"""Trabajador asíncrono del piloto (mismo código e imagen, otro proceso).

Ciclo: (1) punto de control de la bitácora de accesos, (2) cierre de lotes Merkle
con los registros pendientes, (3) anclaje de los lotes en Besu con reintentos.
Si la red blockchain cae, las evaluaciones no se pierden: quedan ANCHOR_PENDING.

Ejecución: ``python -m pilot.worker``
"""

from __future__ import annotations

import logging
import signal
import time

from sqlalchemy import desc, select

from .config import get_settings
from .db import access_log, audit_checkpoints, init_db, transaction
from .integrity.anchor import get_anchor
from .integrity.registry import anchor_pending, append_record, close_batch

log = logging.getLogger("pilot.worker")
_running = True


def _stop(*_):
    global _running
    _running = False


def audit_checkpoint() -> str | None:
    """Registra el último hash de la bitácora como evidencia a anclar."""

    with transaction() as conn:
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
        )
        conn.execute(
            audit_checkpoints.insert().values(
                last_entry_id=last.id, last_entry_hash=last.entry_hash, integrity_record_id=record["record_id"]
            )
        )
        return record["record_id"]


def tick() -> None:
    settings = get_settings()
    audit_checkpoint()
    with transaction() as conn:
        batch_id = close_batch(
            conn, max_records=settings.batch_max_records, min_age_seconds=settings.batch_max_age_seconds
        )
    if batch_id:
        log.info("lote Merkle cerrado: %s", batch_id)
    for result in anchor_pending(get_anchor()):
        log.info("anclaje: %s", result)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}')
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
