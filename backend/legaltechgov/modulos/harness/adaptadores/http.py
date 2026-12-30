"""Adaptador HTTP del Harness XAI (módulo 06): /api/harness/*.

Solo POST /api/harness/generar llama al modelo, una vez por punto del recorrido.
"""

import re
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from legaltechgov.compartido.rutas import COGEP_PDF, EXP_DIR, WF_DIR
from legaltechgov.modulos.cogep.aplicacion import asistente
from legaltechgov.modulos.harness.aplicacion import servicio
from legaltechgov.modulos.harness.composicion import harness_deps
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of


router = APIRouter()


def _harness_call(fn, *args, **kwargs):
    try:
        return fn(harness_deps(), *args, **kwargs)
    except servicio.HarnessError as exc:
        return JSONResponse(status_code=exc.estado, content={"error": str(exc), **exc.detalle})


def _harness_file(file):
    return Path(file or "").name if file else ""


@router.get("/api/harness/estado", summary="Harness XAI · estado, versión y garantías", tags=["Harness XAI"])
def get_harness_estado():
    return _harness_call(servicio.status)


@router.get("/api/harness/causa", summary="Harness XAI · trayectoria BPMN de la causa, cortes y etapa desbloqueable", tags=["Harness XAI"])
def get_harness_causa(file: str = ""):
    if not _harness_file(file):
        return JSONResponse(status_code=400, content={"error": "indique la causa (file)"})
    return _harness_call(servicio.case_overview, _harness_file(file))


@router.get("/api/harness/documentos", summary="Harness XAI · análisis por PDF (texto nativo u OCR, fechas, acto, vínculo)", tags=["Harness XAI"])
def get_harness_documentos(file: str = "", ocr: int = 1):
    if not _harness_file(file):
        return JSONResponse(status_code=400, content={"error": "indique la causa (file)"})
    return _harness_call(servicio.case_documents, _harness_file(file), ocr=bool(ocr))


@router.get("/api/harness/opciones", summary="Harness XAI · opciones ordenadas y explicadas en el punto de decisión", tags=["Harness XAI"])
def get_harness_opciones(file: str = "", modo: str = "validacion", corte: str = "", fecha: str = "", limite: int = 15,
                         ruta: str = "", aceptadas: str = ""):
    """ruta: nodos BPMN ya elegidos por el juez en continuación (separados por coma), hasta un evento FIN.
    aceptadas: «paso:id» de las providencias generadas que el juez aceptó (se leen de la caché, sin llamar a la API)."""
    if not _harness_file(file):
        return JSONResponse(status_code=400, content={"error": "indique la causa (file)"})
    return _harness_call(servicio.options, _harness_file(file), modo, corte or None, fecha or None,
                         limit=max(1, min(int(limite), 400)), ruta=ruta[:4000] or None, aceptadas=aceptadas[:4000] or None,
                         posteriores=True)


@router.get("/api/harness/ruta-optima", summary="Harness XAI · rutas al evento FIN (recomendada, rápida, corta) validadas paso a paso",
         tags=["Harness XAI"])
def get_harness_ruta_optima(file: str = ""):
    if not _harness_file(file):
        return JSONResponse(status_code=400, content={"error": "indique la causa (file)"})
    return _harness_call(servicio.optimal_route, _harness_file(file))


@router.get("/api/harness/skills", summary="Harness XAI · hubs y skills del asistente COGEP y cómo se enrutan las preguntas",
         tags=["Harness XAI"])
def get_harness_skills():
    return asistente.skills_catalog()


@router.post("/api/harness/generar", summary="Harness XAI · redacta la providencia de la actividad elegida (API, con caché)",
          tags=["Harness XAI"])
def post_harness_generar(request: Request, file: str = "", modo: str = "validacion", opcion: str = "", corte: str = "",
                         fecha: str = "", ocr: int = 0, ruta: str = "", aceptadas: str = "", confirmar: int = 0):
    """Única ruta que llama al modelo: una vez por causa, punto, actividad, modelo y versión de las instrucciones."""
    if not _harness_file(file) or not opcion:
        return JSONResponse(status_code=400, content={"error": "indique la causa (file) y la actividad (opcion)"})
    actor = principal_of(request).usuario or "harness"
    return _harness_call(servicio.generate, _harness_file(file), modo, opcion, corte or None, fecha or None,
                         ocr=bool(ocr), ruta=ruta[:4000] or None, aceptadas=aceptadas[:4000] or None,
                         confirmar=bool(confirmar), actor=actor)


@router.get("/api/harness/providencia", summary="Harness XAI · providencia real ya dictada (HTML saneado, texto y PDF)",
         tags=["Harness XAI"])
def get_harness_providencia(file: str = "", seq: int = 0):
    if not _harness_file(file) or seq < 1:
        return JSONResponse(status_code=400, content={"error": "indique la causa (file) y la actuación (seq)"})
    return _harness_call(servicio.real_document, _harness_file(file), seq)


def _harness_pdf(path):
    from fastapi.responses import FileResponse
    return FileResponse(path, media_type="application/pdf", content_disposition_type="inline",
                        filename=Path(path).name, headers={"Cache-Control": "private, max-age=300"})


@router.get("/api/harness/pdf", summary="Harness XAI · PDF de la causa (solo los listados en su carpeta)", tags=["Harness XAI"])
def get_harness_pdf(file: str = "", doc: str = ""):
    if not _harness_file(file) or not doc or "/" in doc or "\\" in doc:
        return JSONResponse(status_code=400, content={"error": "indique la causa (file) y el documento (doc)"})
    try:
        return _harness_pdf(servicio.case_pdf(harness_deps(), _harness_file(file), doc))
    except servicio.HarnessError as exc:
        return JSONResponse(status_code=exc.estado, content={"error": str(exc)})


@router.get("/api/harness/cogep-pdf", summary="Harness XAI · texto oficial del COGEP (PDF)", tags=["Harness XAI"])
def get_harness_cogep_pdf():
    if not COGEP_PDF or not COGEP_PDF.exists():
        return JSONResponse(status_code=404, content={"error": "No está cargado el PDF del COGEP."})
    return _harness_pdf(COGEP_PDF)


@router.get("/api/harness/flujo-pdf", summary="Harness XAI · diagrama oficial del procedimiento (PDF)", tags=["Harness XAI"])
def get_harness_flujo_pdf(flujo: str = "141"):
    if not re.fullmatch(r"\d{1,4}", flujo or ""):
        return JSONResponse(status_code=400, content={"error": "flujo inválido"})
    found = next((p for p in sorted(WF_DIR.glob("*.pdf")) if p.name.startswith(f"[{flujo}]")), None) if WF_DIR.exists() else None
    if found is None:
        return JSONResponse(status_code=404, content={"error": f"No está el PDF del flujo {flujo}."})
    return _harness_pdf(found)


@router.get("/api/harness/evaluacion", summary="Harness XAI · validación en lote (cada corte de cada causa)", tags=["Harness XAI"])
def get_harness_evaluacion(causas: str = ""):
    files = [_harness_file(c if c.endswith(".json") else c + ".json") for c in causas.split(",") if c.strip()]
    return _harness_call(servicio.evaluate, files or sorted(p.name for p in EXP_DIR.glob("*.json")))
