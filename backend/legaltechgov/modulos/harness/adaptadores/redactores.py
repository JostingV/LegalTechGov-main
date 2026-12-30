"""Elige el redactor según el entorno: la API de Anthropic si hay clave (o HARNESS_IA_MODO=api); si no, el simulado."""

from __future__ import annotations

import os
import threading
from typing import Any

from legaltechgov.modulos.harness.adaptadores.anthropic import ClienteAnthropic
from legaltechgov.modulos.harness.adaptadores.simulado import SIMULADO
from legaltechgov.modulos.harness.aplicacion.redaccion import configuracion, estado_publico
from legaltechgov.modulos.harness.puertos import RedaccionError, Redactor


_CLIENTE: tuple[tuple, Any] | None = None


_CLIENTE_LOCK = threading.Lock()


def cliente_por_defecto(config: dict | None = None) -> Redactor:
    """Redactor según el entorno. En modo API sin clave no hay redactor: la hoja explica qué falta."""
    global _CLIENTE
    config = config or configuracion()
    if config["modo"] == "simulado":
        return SIMULADO
    clave = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not clave:
        raise RedaccionError("sin_clave", estado_publico(config)["falta"], estado=503)
    firma = ("api", hash(clave))
    with _CLIENTE_LOCK:
        if _CLIENTE is None or _CLIENTE[0] != firma:
            _CLIENTE = (firma, ClienteAnthropic(clave))
        return _CLIENTE[1]
