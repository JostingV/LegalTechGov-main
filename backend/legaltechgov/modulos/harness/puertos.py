"""Puertos del Harness XAI: lo que la aplicación necesita del exterior, sin saber quién lo da.

    Redactor  redacta el borrador de una providencia (adaptadores/anthropic.py o adaptadores/simulado.py)
    Deps      causas, flujos BPMN, base COGEP, calendario, índice normativo, bitácora y redactor

La composición (composicion.py) conecta cada puerto con su adaptador; las pruebas pasan los suyos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Protocol


class RedaccionError(RuntimeError):
    """Error presentable en la hoja (sin datos de la causa ni la clave)."""

    def __init__(self, codigo: str, mensaje: str, *, estado: int = 502, detalle: dict | None = None):
        super().__init__(mensaje)
        self.codigo, self.mensaje, self.estado, self.detalle = codigo, mensaje, estado, detalle or {}


@dataclass
class Respuesta:
    datos: dict                     # JSON del esquema (con seudónimos)
    modelo: str                     # modelo que respondió (con el respaldo puede ser otro)
    stop_reason: str
    uso: dict = field(default_factory=dict)


class Redactor(Protocol):
    """Redacta una providencia con el esquema JSON pedido. ``modo``: «api» o «simulado»."""
    modo: str

    def generar(self, *, modelo: str, esfuerzo: str, sistema: str, mensaje: str, esquema: dict,
                max_tokens: int) -> Respuesta: ...


@dataclass
class Deps:
    """Dependencias que inyecta la composición (sin estado global en la aplicación)."""
    cases_dir: Path
    kb: dict
    workflow_for: Callable[[str], dict | None]            # código de flujo → grafo BPMN normalizado
    load_case: Callable[[str], dict]                      # archivo → expediente con «pasos»
    list_cases: Callable[[], list[str]]
    business_days: Callable[[datetime, datetime], int]
    match_activity: Callable
    legal_index: Any = None
    legal_basis: Callable[[str, Any], dict | None] | None = None
    cache_dir: Path | None = None
    log: Callable[..., None] | None = None
    today: Callable[[], date] = date.today
    load_case_light: Callable[[str], dict] | None = None   # sin enriquecimientos, para el corpus
    redactor: Redactor | None = None                       # redactor fijo (las pruebas pasan el simulado)
    elegir_redactor: Callable[[dict], Redactor] | None = None   # configuración de la IA → redactor del entorno
    ia: dict | None = None                # configuración de la IA (None: la del entorno)
    generaciones_dir: Path | None = None  # None: <causas>/.harness_cache/generaciones
