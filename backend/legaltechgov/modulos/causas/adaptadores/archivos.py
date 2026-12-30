"""Lectura de las causas exportadas del SATJE (JSON en /data/LegalCase), siempre de solo lectura."""

import json
from pathlib import Path

from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.causas.dominio import causa_label, grafo_node, sanitize_case


def read_case(path):
    """Lee una causa heredada SIN datos personales de funcionarios (capa anticorrupción)."""
    return sanitize_case(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def iter_causas():
    if not EXP_DIR.exists(): return
    for p in sorted(EXP_DIR.glob("*.json")):
        try: d = read_case(p)
        except Exception: continue
        label, juicio = causa_label(d, p.stem)
        yield p.name, label, juicio, d


def load_case_light(file):
    """Causa ordenada con ``seq`` y ``nodeId``, sin la explicación por actuación (para el corpus)."""
    name = Path(file).name
    cand = (EXP_DIR / name).resolve()
    if not name or cand.parent != EXP_DIR.resolve() or not cand.exists():
        return {"error": f"invalid or unknown case file: {file}"}
    data = read_case(cand)
    ordered = sorted(data.get("actividades") or [], key=lambda a: str(a.get("FechaProvidencia") or ""))
    data["pasos"] = [dict(a, seq=i, nodeId=grafo_node(a.get("IdGrafoFlujoEstructura"))) for i, a in enumerate(ordered, 1)]
    return data
