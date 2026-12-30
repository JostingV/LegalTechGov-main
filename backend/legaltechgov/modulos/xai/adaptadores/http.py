"""Adaptador HTTP de la búsqueda normativa en el COGEP (BM25, sin LLM)."""

from __future__ import annotations

import re

from fastapi import APIRouter, Query

from legaltechgov.compartido.errores import PilotError
from legaltechgov.modulos.workflow.puertos import PORTS
from legaltechgov.modulos.xai.aplicacion.indice_legal import get_index


router = APIRouter()


# ── XAI ───────────────────────────────────────────────────────────────────
@router.get("/api/v1/xai/busqueda-legal", tags=["Piloto v1"], summary="Búsqueda en el COGEP (BM25, sin LLM)")
def busqueda_legal(q: str = Query(min_length=3, max_length=200), k: int = Query(default=5, ge=1, le=10)):
    if PORTS.legal_source is None:
        raise PilotError(503, "indice_no_disponible", "El índice normativo no está disponible")
    index = get_index(PORTS.legal_source)
    if re.search(r"\bart(?:s?\.|[íi]culos?)?\s*\d", q, re.I):          # «Art. 333»: referencia directa
        items = [{"article": a.label + (f" num. {n}" if n else ""), "title": a.title, "page": a.excerpt_page(n),
                  "excerpt": a.excerpt(n, limit=600), "score": None, "matched_terms": {}} for a, n in index.resolve(q)]
        return {"query": q, "items": items[:k]}
    return {"query": q, "items": index.search(q, k=k)}
