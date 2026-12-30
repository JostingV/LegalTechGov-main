"""Evidencia explicable de un documento subido (PDF o TXT) frente a la base COGEP."""

import logging
from pathlib import Path

from legaltechgov.compartido.rutas import COGEP_PDF
from legaltechgov.modulos.cogep.adaptadores.archivos import load_kb


log = logging.getLogger(__name__)


def analyze_uploaded_evidence(raw, filename, acto="", expediente=""):
    from legaltechgov.modulos.xai.aplicacion.analisis_documental import analyze_upload
    from legaltechgov.modulos.xai.aplicacion.indice_legal import get_index
    kb = load_kb()
    if "error" in kb:
        return kb
    number = "".join(ch for ch in Path(expediente).stem if ch.isdigit())
    try:
        return analyze_upload(raw, filename, acts=kb.get("actos", []),
                              index=get_index(COGEP_PDF) if COGEP_PDF else None,
                              case_number=number, act_id=acto)
    except Exception:
        log.exception("fallo de extracción documental")
        return {"estado": "NO_EVALUABLE", "error": "No se pudo leer el documento; requiere revisión manual."}
