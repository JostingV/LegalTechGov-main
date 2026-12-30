"""Casos de uso de las causas: preparar el índice al arrancar y abrir un expediente con su flujo."""

from __future__ import annotations

import json
from pathlib import Path

from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import init_db, transaction
from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.causas.adaptadores.archivos import read_case
from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository, seed_assignments
from legaltechgov.modulos.causas.dominio import causa_flujo, causa_label, grafo_node
from legaltechgov.modulos.cogep.aplicacion.plazos import attach_explanations
from legaltechgov.modulos.flujos.adaptadores.bpmn import flujo_por_codigo
from legaltechgov.modulos.harness.dominio.ubicacion import ubicar


def preparar_datos() -> None:
    init_db()
    with transaction() as conn:
        CaseRepository().refresh_index(conn)
        seed_assignments(conn, get_settings().assignments_file)


def abrir_expediente(file: str) -> dict:
    """Causa con su recorrido por el flujo, para el análisis interactivo.

      • ``pasos``    – actuaciones por FechaProvidencia, cada una con ``seq`` (desde 1) y su ``nodeId``.
                       Las que el SATJE no ubicó se ubican por su nombre (módulo 06, marcadas en «ubicacion»).
      • ``nodeRefs`` – nodos BPMN recorridos, sin repetir (para resaltarlos en el diagrama).
    """
    name = Path(file).name
    cand = (EXP_DIR / name).resolve()
    if not name or cand.parent != EXP_DIR.resolve() or not cand.exists():
        return {"error": f"invalid or unknown case file: {file}"}
    try:
        data = read_case(cand)
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}"}

    acts = data.get("actividades") or []
    ordered = sorted(acts, key=lambda a: str(a.get("FechaProvidencia") or ""))
    pasos = []
    for i, a in enumerate(ordered, 1):
        paso = dict(a)
        paso["seq"] = i
        paso["nodeId"] = grafo_node(a.get("IdGrafoFlujoEstructura"))
        pasos.append(paso)
    ubicar(pasos, flujo_por_codigo(causa_flujo(data)), cand.stem)
    refs = list(dict.fromkeys(p["nodeId"] for p in pasos if p["nodeId"]))

    attach_explanations(data, pasos)
    label, juicio = causa_label(data, name)
    data["pasos"]    = pasos
    data["nodeRefs"] = refs
    data["flujo"]    = causa_flujo(data)
    data["label"]    = label
    data["file"]     = name
    return data
