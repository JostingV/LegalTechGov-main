"""Adaptador HTTP del módulo 07 · COGEP: base de conocimiento, ontología, juicio de valor, evidencia documental y Asistente."""

import json
import logging
from pathlib import Path

from fastapi import APIRouter, File as FFile, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from legaltechgov.compartido.http import read_upload
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import EXP_DIR, KB_PATH
from legaltechgov.modulos.causas.adaptadores.archivos import read_case
from legaltechgov.modulos.causas.dominio import causa_flujo, causa_label
from legaltechgov.modulos.cogep.adaptadores.archivos import load_kb
from legaltechgov.modulos.cogep.aplicacion.evidencia import analyze_uploaded_evidence
from legaltechgov.modulos.cogep.composicion import cogep_chat_answer
from legaltechgov.modulos.zerotrust.adaptadores.acceso import ensure_case_access


log = logging.getLogger(__name__)
router = APIRouter()


@router.get("/api/cogep/kb", summary="Base de conocimiento COGEP (cruda)", tags=["COGEP IA"])
def get_cogep_kb():
    return load_kb()


@router.get("/api/cogep/ontology", summary="Ontología COGEP → grafo D3", tags=["COGEP IA"])
def get_cogep_ontology():
    """Convierte cogep_kb.json en un grafo (procedimiento→etapa→acto→término→artículo)."""
    kb = load_kb()
    if "error" in kb: return kb
    nodes, links, seen = [], [], set()
    def add(nid, label, tipo, r=10, info=""):
        if nid in seen: return
        seen.add(nid); nodes.append({"id": nid, "label": label, "type": tipo, "r": r, "description": info})
    add("COGEP", "COGEP", "core", 26, "Código Orgánico General de Procesos — Ecuador")
    for s in kb.get("sujetos", []):
        add(s["id"], s["nombre"], "sujeto", 11, s.get("rol",""))
        links.append({"s": "COGEP", "t": s["id"], "type": "define", "w": 1.0, "dash": True})
    for pr in kb.get("principios", []):
        add(pr["id"], pr["nombre"], "principio", 9, pr.get("articulo",""))
        links.append({"s": "COGEP", "t": pr["id"], "type": "rige", "w": 1.0, "dash": True})
    actos = {a["id"]: a for a in kb.get("actos", [])}
    for p in kb.get("procedimientos", []):
        add(p["id"], p["nombre"], "procedimiento", 18, p.get("articulos",""))
        links.append({"s": "COGEP", "t": p["id"], "type": "subClassOf", "w": 1.4, "dash": False})
        for e in p.get("etapas", []):
            add(e["id"], e["nombre"], "etapa", 13, f"Etapa de {p['nombre']}")
            links.append({"s": p["id"], "t": e["id"], "type": "tieneEtapa", "w": 1.2, "dash": False})
            for aid in e.get("actos", []):
                a = actos.get(aid)
                if not a: continue
                add(aid, a["nombre"], "acto", 10, a.get("articulo",""))
                links.append({"s": e["id"], "t": aid, "type": "contieneActo", "w": 1.0, "dash": False})
                if a.get("sujeto"):
                    links.append({"s": aid, "t": a["sujeto"], "type": "ejecutadoPor", "w": 0.8, "dash": True})
    for r in kb.get("reglas", []):
        tid = "T_" + r["id"]
        add(tid, f"{r['termino_dias']} días — {r['articulo']}", "termino", 8, r["texto_norma"])
        links.append({"s": r["acto_hasta"], "t": tid, "type": "sujetoATermino", "w": 1.0, "dash": True})
        links.append({"s": tid, "t": r["acto_desde"], "type": "computaDesde", "w": 0.7, "dash": True})
    return {"nodes": nodes, "links": links, "node_count": len(nodes), "link_count": len(links),
            "hash": file_hash(KB_PATH), "meta": kb.get("meta", {})}


@router.get("/api/cogep/juicio", summary="Juicio de valor IA sobre un expediente", tags=["COGEP IA"])
def get_cogep_juicio(file: str = ""):
    name = Path(file).name
    cand = (EXP_DIR / name).resolve()
    if not name or cand.parent != EXP_DIR.resolve() or not cand.exists():
        return {"error": f"invalid or unknown case file: {file}"}
    try:
        data = read_case(cand)
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}"}
    label, _ = causa_label(data, name)
    data["label"] = label
    from legaltechgov.modulos.workflow.aplicacion.agentes import EvaluationContext
    from legaltechgov.modulos.workflow.aplicacion.orquestador import run_pipeline
    ctx = EvaluationContext(case_ref="legacy-read-only", process_code=causa_flujo(data) or "", raw_case=data)
    run_pipeline(ctx)
    return {**ctx.engine_result, "xai": ctx.xai, "persistence": "NOT_PERSISTED",
            "evaluation_endpoint": "/api/v1/evaluaciones"}


@router.post("/api/cogep/juicio-pdf", summary="Evidencia explicable de una actuación (PDF/TXT)", tags=["COGEP IA"])
async def post_cogep_juicio_pdf(file: UploadFile = FFile(...)):
    raw = await read_upload(file)
    if raw is None:
        return JSONResponse(status_code=413, content={"error": "archivo_demasiado_grande"})
    result = await run_in_threadpool(analyze_uploaded_evidence, raw, file.filename or "document.txt")
    # Compatibilidad de los nombres de campos de la vista documental anterior.
    act = result.get("acto") or {}
    return {**result, "acto_id": act.get("id"), "articulo_acto": act.get("articulo"),
            "fechas_detectadas": result.get("fechas", []), "juez_detectado": None}


@router.post("/api/cogep/analisis", summary="Indicios documentales con página y fragmento verificables", tags=["COGEP IA"])
async def post_cogep_analisis(request: Request, file: UploadFile = FFile(...), acto: str = Form(""), expediente: str = Form("")):
    denied = ensure_case_access(request, expediente)
    if denied is not None:
        return denied
    raw = await read_upload(file)
    if raw is None:
        return JSONResponse(status_code=413, content={"error": "archivo_demasiado_grande"})
    return await run_in_threadpool(analyze_uploaded_evidence, raw, file.filename or "document.txt", acto, expediente)


class ChatReq(BaseModel):
    file: str = ""
    question: str = ""


@router.post("/api/cogep/chat", summary="Chat IA sobre la causa (razonador COGEP)", tags=["COGEP IA"])
def post_cogep_chat(req: ChatReq, request: Request):
    denied = ensure_case_access(request, req.file)
    if denied is not None:
        return denied
    try:
        return cogep_chat_answer(req.file, req.question[:1000])
    except Exception:
        log.exception("fallo del razonador del chat")
        return {"answer": "El razonador no pudo responder la pregunta.", "intent": "error", "sugerencias": []}
