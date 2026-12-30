"""Análisis documental de una causa: cada PDF con su tipo, fechas, acto y vínculo con la actuación.

El expediente electrónico del SATJE («expel_*.pdf») se segmenta en sus actuaciones para recuperar
el texto de providencias que no tienen PDF propio. Los duplicados (mismo SHA-256) se analizan una vez.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from legaltechgov.modulos.harness.adaptadores.pdf import read_pages
from legaltechgov.modulos.harness.dominio.documentos import (
    acta_citacion, acta_citacion_fallida, acta_resumen, case_numbers, citations, clean_stem, contestacion, date_check,
    decision_signals, document_kind, expel_entries, header, initial_claim, jaccard, link_paso, parties, paso_date,
    sections, type_in_name, words
)
from legaltechgov.modulos.harness.dominio.fechas import date_in_filename, find_dates
from legaltechgov.modulos.xai.adaptadores.ocr import MIN_TEXT_CHARS


def analyze_document(path: Path, *, case_number: str, pasos: list[dict], acts: list[dict], index=None,
                     cache_dir: Path | None = None, ocr: bool = True, match_activity=None) -> dict:
    reading = read_pages(path, cache_dir=cache_dir, ocr=ocr)
    pages, sources = reading.get("pages", []), reading.get("sources", [])
    text = "\n".join(pages)
    chars = len(text.strip())
    ocr_pages = [i + 1 for i, s in enumerate(sources) if s == "ocr"]
    pending = [i + 1 for i, s in enumerate(sources) if s == "pending"]
    native = [i + 1 for i, s in enumerate(sources) if s == "native"]
    method = ("ilegible" if reading.get("error") else "ocr_pendiente" if pending and not native and not ocr_pages
              else "sin_texto" if chars < MIN_TEXT_CHARS else "mixto" if ocr_pages and native
              else "ocr" if ocr_pages else "nativo")
    kind, emitter = document_kind(path.name, text, scanned=bool(ocr_pages) and len(ocr_pages) >= len(native))
    head = header(text) if kind not in ("expediente_electronico", "caratula") else {"fecha": None}
    numbers = case_numbers(text[:2500])
    target = re.sub(r"\W", "", case_number).upper()
    all_dates = []
    for p, page_text in enumerate(pages, 1):
        all_dates.extend(find_dates(page_text, page=p))
    name_date = date_in_filename(path.stem)
    pron = head.get("fecha")
    if pron:
        pron = {**pron, "rol": "pronunciamiento", "pagina": 1}
    doc_date = (pron or {}).get("fecha") or (name_date or {}).get("fecha")
    act = None
    if match_activity and kind not in ("expediente_electronico", "caratula", "acta_sorteo", "fe_presentacion"):
        res = match_activity(acts, clean_stem(path.name), type_in_name(path.name))
        act = res["act"]
        act_method = "nombre del archivo"
        if act is None and text:
            act, act_method = match_activity(acts, text[:1500], "")["act"], "texto de la primera página"
    linked = (link_paso(path.name, kind, doc_date, pasos)
              if kind not in ("expediente_electronico", "caratula", "acta_sorteo", "fe_presentacion", "escrito_parte", "anexo")
              else None)
    findings = []
    if reading.get("error"):
        findings.append({"tipo": "NO_EVALUABLE", "detalle": reading["error"]})
    if pending:
        findings.append({"tipo": "NO_EVALUABLE", "detalle": f"{len(pending)} página(s) escaneadas aún sin OCR; ejecute el análisis con OCR."})
    if ocr_pages:
        findings.append({"tipo": "ADVERTENCIA", "detalle": "Texto obtenido por OCR: orientativo, cotejar con la imagen."})
    if reading.get("ocr_errors"):
        findings.append({"tipo": "NO_EVALUABLE", "detalle": "OCR fallido en una o más páginas."})
    if numbers and target and target not in numbers:
        findings.append({"tipo": "ERROR", "detalle": f"El documento cita la causa {numbers[0]}, distinta de la evaluada."})
    check = date_check(pron, linked, pasos)
    if check["estado"] == "INCONSISTENTE":
        findings.append({"tipo": "ADVERTENCIA", "detalle": check["detalle"]})
    summary = re.sub(r"\s+", " ", text).strip()
    answer = contestacion(text) if kind in ("escrito_parte", "anexo") else None
    if answer and kind == "anexo":            # escaneo con nombre equívoco que en realidad es la contestación
        kind, emitter = "escrito_parte", "parte"
    return {
        "archivo": path.name, "sha256": reading.get("sha256"), "bytes": reading.get("bytes"),
        "paginas": reading.get("total_pages", 0), "paginas_texto_nativo": len(native), "paginas_ocr": ocr_pages,
        "paginas_pendientes_ocr": pending, "paginas_sin_texto": [i + 1 for i, s in enumerate(sources) if s == "empty"],
        "caracteres": chars, "lectura": method, "motor_ocr": reading.get("ocr_engine") if ocr_pages else None,
        "tipo_documental": kind, "emisor": emitter,
        "juicio_citado": numbers[0] if numbers else None,
        "juicio_coincide": (target in numbers) if numbers and target else None,
        "judicatura": head.get("judicatura"), "ciudad": head.get("ciudad"),
        "fecha_pronunciamiento": pron, "fecha_nombre_archivo": name_date,
        "fechas": all_dates[:40], "formatos_fecha": sorted({d["formato"] for d in all_dates}),
        "acto": {"id": act["id"], "nombre": act.get("nombre"), "metodo": act_method} if act else None,
        "actuacion_vinculada": linked, "consistencia_fecha": check,
        "secciones": sections(text), "senales_decision": decision_signals(text),
        "citas": citations(pages, index),
        "extracto": summary[:420], "hallazgos": findings,
        "acta_resumen": acta_resumen(text) if kind == "acta_audiencia" else None,
        "demanda": initial_claim(path.name, text) if kind == "escrito_parte" else None,
        "contestacion": answer,
        "citacion": acta_citacion(text) if kind == "boleta_citacion" else None,
        "citacion_fallida": acta_citacion_fallida(text) if kind == "boleta_citacion" else None,
        "_texto": text,
    }


def analyze_case(case_dir: Path, *, case_number: str, pasos: list[dict], acts: list[dict], index=None,
                 cache_dir: Path | None = None, ocr: bool = True, match_activity=None) -> dict:
    """Todos los PDF de la causa, sin repetir duplicados, más el expediente electrónico segmentado."""
    files = sorted(p for p in case_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in (".pdf", ".txt")) if case_dir.is_dir() else []
    by_hash: dict[str, list[Path]] = {}
    for f in files:
        by_hash.setdefault(hashlib.sha256(f.read_bytes()).hexdigest(), []).append(f)
    docs, expel, partes = [], [], {}
    for digest, group in by_hash.items():
        # el representante es el nombre más informativo (trae el tipo entre paréntesis y no es copia «(1)»)
        group.sort(key=lambda p: (not type_in_name(p.name), bool(re.search(r"\(\d+\)", p.name)), len(p.name)))
        doc = analyze_document(group[0], case_number=case_number, pasos=pasos, acts=acts, index=index,
                               cache_dir=cache_dir, ocr=ocr, match_activity=match_activity)
        doc["duplicados"] = [p.name for p in group[1:]]
        if doc["tipo_documental"] == "expediente_electronico":
            expel = expel_entries(doc["_texto"])
            partes.update(parties(doc["_texto"]))
        elif doc["tipo_documental"] == "caratula":
            for k, v in parties(doc["_texto"]).items():
                partes.setdefault(k, v)
        docs.append(doc)
    docs.sort(key=lambda d: ((d.get("fecha_pronunciamiento") or d.get("fecha_nombre_archivo") or {}).get("fecha") or "9999", d["archivo"]))
    for entry in expel:
        best = None
        for paso in pasos:
            if entry["fecha"] != paso_date(paso):
                continue
            sim = jaccard(words(entry["nombre"]), words(str(paso.get("NombreProvidencia") or "")))
            if sim >= 0.5 and (best is None or sim > best[0]):
                best = (sim, paso)
        entry["seq"] = best[1].get("seq") if best else None
    judicaturas = [d["judicatura"] for d in docs if d.get("judicatura")]
    ciudades = [d["ciudad"] for d in docs if d.get("ciudad") and d["tipo_documental"] in ("auto", "sentencia", "razon")]
    resumen = {
        "archivos": len(files), "documentos_unicos": len(docs), "duplicados": len(files) - len(docs),
        "paginas": sum(d["paginas"] for d in docs),
        "paginas_ocr": sum(len(d["paginas_ocr"]) for d in docs),
        "paginas_pendientes_ocr": sum(len(d["paginas_pendientes_ocr"]) for d in docs),
        "por_lectura": _count(d["lectura"] for d in docs),
        "por_tipo": _count(d["tipo_documental"] for d in docs),
        "formatos_fecha": sorted({f for d in docs for f in d["formatos_fecha"]}),
        "vinculados": sum(1 for d in docs if d.get("actuacion_vinculada")),
        "fechas_inconsistentes": sum(1 for d in docs if d["consistencia_fecha"]["estado"] == "INCONSISTENTE"),
        "actuaciones_con_documento": len({d["actuacion_vinculada"]["seq"] for d in docs if d.get("actuacion_vinculada")}),
        "actuaciones_en_expediente_electronico": len({e["seq"] for e in expel if e.get("seq")}),
        "actuaciones": len(pasos),
    }
    return {"resumen": resumen, "documentos": docs, "expediente_electronico": expel, "partes": partes,
            "judicatura": max(set(judicaturas), key=judicaturas.count) if judicaturas else None,
            "ciudad": max(set(ciudades), key=ciudades.count) if ciudades else None}


def _count(values) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
