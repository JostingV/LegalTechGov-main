"""Análisis de archivos subidos: indicios verificables, sin inferir plazos de fechas aisladas."""

from pathlib import Path
from tempfile import TemporaryDirectory

from legaltechgov.modulos.xai import XAI_VERSION
from legaltechgov.modulos.xai.aplicacion.explicacion import norm_for_rule
from legaltechgov.modulos.xai.aplicacion.extraccion import extract_document, verify_facts
from legaltechgov.modulos.xai.aplicacion.registro_modelos import model_registry


def analyze_upload(raw: bytes, filename: str, *, acts: list[dict], index, case_number: str = "", act_id: str = "") -> dict:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".txt"}:
        return {"estado": "NO_EVALUABLE", "error": "Formato no admitido: utilice PDF o TXT."}
    selected = next((a for a in acts if a["id"] == act_id), None)
    if act_id and not selected:
        return {"estado": "NO_EVALUABLE", "error": "Acto procesal desconocido."}
    with TemporaryDirectory() as temp:
        path = Path(temp) / Path(filename.replace("\\", "/")).name
        path.write_bytes(raw)
        doc = extract_document(path, acts=acts, index=index, case_number=case_number, selected_act=selected)
        verified = verify_facts(path, doc["facts"])
        for fact in doc["facts"]:
            fact["literal_verified"] = verified.get(fact["fact_id"], False)
    usable = [f for f in doc["facts"] if f["literal_verified"]]
    ocr_facts = [f for f in doc["facts"] if f.get("details", {}).get("text_source") == "ocr"]
    requirements = [f for f in usable if f["factor"] == "requirement"]
    found = {f["value"]: f for f in requirements}
    act = selected or next((a for a in acts if a["id"] == doc.get("act_id")), None)
    checks = []
    for req in (act or {}).get("requisitos", []):
        fact = found.get(req["id"])
        checks.append({"tipo": "CUMPLE" if fact else "ADVERTENCIA", "articulo": req.get("articulo", ""),
                       "requisito": req.get("descripcion", req["id"]),
                       "detalle": "Indicio literal localizado; su pertinencia requiere revisión." if fact else "No se localizó un indicio literal. Esto no demuestra incumplimiento jurídico.",
                       "evidencia": fact["fragment"] if fact else "", "fact": fact,
                       "norm": norm_for_rule(index, req.get("articulo", "")),
                       "recomendacion": "Verificar contexto y suficiencia del documento."})
    for finding in doc["findings"]:
        if finding.get("check") in {r.get("descripcion") for r in (act or {}).get("requisitos", [])}:
            continue
        checks.append({"tipo": "ADVERTENCIA", "articulo": finding.get("legal_basis", ""),
                       "requisito": finding.get("check"), "detalle": finding.get("detail"), "evidencia": ""})
    for fact in ocr_facts:
        checks.append({"tipo": "ADVERTENCIA", "articulo": "", "requisito": "Indicio reconocido por OCR",
                       "detalle": "Reconocimiento automático no verificado contra la imagen; requiere revisión humana.",
                       "evidencia": fact["fragment"], "fact": fact})
    coverage = round(100 * len(found) / len((act or {}).get("requisitos", [])), 1) if (act or {}).get("requisitos") else None
    return {"estado": "ANALIZADO" if doc["status"] == "PROCESSED" and act else "NO_EVALUABLE",
            "acto": {k: act.get(k) for k in ("id", "nombre", "articulo")} if act else None,
            "acto_detectado": doc.get("act_name"), "juez": None, "causa_documento": None,
            "fechas": [f["value"] for f in usable if f["factor"] == "pronouncement_datetime"],
            "termino": None, "conformidad": coverage, "score_kind": "KEYWORD_EVIDENCE_COVERAGE",
            "errores": 0, "advertencias": sum(c["tipo"] == "ADVERTENCIA" for c in checks), "cumplidos": len(found),
            "hallazgos": checks, "caracteres_analizados": doc.get("chars", 0),
            "dictamen": "Indicios documentales para revisión humana. La cobertura de palabras clave no mide validez jurídica. Para evaluar términos se requieren actos fechados de la causa; las fechas aisladas del texto no los sustituyen.",
            "motor": XAI_VERSION,
            "xai": {"type": "DOCUMENT_EVIDENCE_WITH_OCR" if ocr_facts else "VERIFIED_DOCUMENT_EVIDENCE", "xai_version": XAI_VERSION,
                    "decision_authority": "HUMAN_ONLY", "human_review_required": True,
                    "input_hash": doc.get("sha256"), "documents": [doc], "models": model_registry(index),
                    "trace": checks, "persistence": "NOT_PERSISTED"}}
