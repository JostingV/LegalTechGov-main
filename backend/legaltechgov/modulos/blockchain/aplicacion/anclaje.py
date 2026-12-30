"""Tarea en segundo plano: cierra y ancla los lotes pendientes y el último hash de la bitácora de accesos."""

from __future__ import annotations

import logging
import threading
import time

from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import transaction
from legaltechgov.modulos.blockchain.aplicacion import registro as blockchain
from legaltechgov.modulos.zerotrust.aplicacion import bitacora


log = logging.getLogger(__name__)


# ── Tareas en segundo plano: anclar lotes y la bitácora ───────────────────
parar_anclaje = threading.Event()


def ciclo_de_anclaje() -> None:
    s = get_settings()
    ultimo_punto = 0.0
    while not parar_anclaje.wait(s.anchor_interval_seconds):
        try:
            if time.time() - ultimo_punto >= s.audit_checkpoint_seconds:
                with transaction() as conn:
                    bitacora.anclar_ultimo_hash(conn)
                ultimo_punto = time.time()
            blockchain.ciclo()
        except Exception:                    # la red puede estar caída: se reintenta en el próximo ciclo
            log.warning("ciclo de anclaje no completado", exc_info=True)
