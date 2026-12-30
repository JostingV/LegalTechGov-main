"""Adaptador HTTP del módulo 03 · Ontología MALTG."""

import json

from fastapi import APIRouter, Body

from legaltechgov.compartido.rutas import ONTO_INFO, ONTO_JSON
from legaltechgov.modulos.ontologia.adaptadores.archivos import parse_ontology


router = APIRouter()


# ─── Endpoints ────────────────────────────────────────────────────────────────
@router.get("/api/ontology",    summary="MALTG_ontology.json (estructura) → D3 graph", tags=["MALTG Data"])
def get_ontology(): return parse_ontology()


@router.get("/api/ontology-info", summary="MALTG_ontologyInfo.json → detalle por nodo", tags=["MALTG Data"])
def get_ontology_info():
    """Detalles informativos de cada nodo (descripción conceptual, norma, score)."""
    if not ONTO_INFO.exists():
        return {"info": {}}
    try:
        return json.loads(ONTO_INFO.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}", "info": {}}


@router.post("/api/ontology/score", summary="Actualizar el score de un nodo (persistente)", tags=["MALTG Data"])
def set_ontology_score(payload: dict = Body(...)):
    """
    Persiste el nuevo score (0-100) de un nodo de la ontología en
    MALTG_ontology.json (estructura — alimenta barras y radar) y en
    MALTG_ontologyInfo.json (detalle). Lo usa el slider de cada leyenda.
    """
    node = (payload or {}).get("id")
    if not node:
        return {"error": "falta 'id'"}
    try:
        score = max(0, min(100, int(round(float(payload.get("score"))))))
    except (TypeError, ValueError):
        return {"error": "score inválido"}

    updated = []
    # 1) estructura (drive del gráfico y del radar)
    if ONTO_JSON.exists():
        try:
            d = json.loads(ONTO_JSON.read_text(encoding="utf-8-sig"))
            hit = False
            for n in d.get("nodes", []):
                if n.get("id") == node:
                    n["score"] = str(score); hit = True
            if hit:
                ONTO_JSON.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
                updated.append("MALTG_ontology.json")
        except Exception as e:
            return {"error": f"no se pudo escribir MALTG_ontology.json: {e}"}
    # 2) info (detalle por nodo)
    if ONTO_INFO.exists():
        try:
            d2 = json.loads(ONTO_INFO.read_text(encoding="utf-8-sig"))
            info = d2.get("info", {})
            if node in info:
                info[node]["score"] = str(score)
                ONTO_INFO.write_text(json.dumps(d2, ensure_ascii=False, indent=2), encoding="utf-8")
                updated.append("MALTG_ontologyInfo.json")
        except Exception as e:
            return {"error": f"no se pudo escribir MALTG_ontologyInfo.json: {e}"}

    if not updated:
        return {"error": f"nodo no encontrado: {node}"}
    return {"ok": True, "id": node, "score": score, "updated": updated}
