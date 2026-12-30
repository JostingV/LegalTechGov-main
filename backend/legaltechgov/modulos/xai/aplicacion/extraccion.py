"""Extracción de evidencia documental con cita verificable (documento, página, fragmento).

Extractor basado en reglas (sin modelo de lenguaje): cada hecho se obtiene con un
patrón explícito, conserva el fragmento literal y su posición, y un verificador
independiente lo vuelve a comprobar contra el archivo original (por hash).
Las instrucciones que pudiera contener un documento se tratan como texto: el
extractor no ejecuta nada, por lo que no es susceptible a inyección de prompts.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from legaltechgov.modulos.xai.adaptadores.ocr import MAX_PAGES, evidence_pages, ocr_engine
from legaltechgov.modulos.xai.adaptadores.pdf import document_pages
from legaltechgov.modulos.xai.aplicacion.indice_legal import LegalIndex
from legaltechgov.modulos.xai.dominio.texto import normalize, sentence_window, strip_accents


EXTRACTOR_ID = "rule-extractor"
EXTRACTOR_VERSION = "2.2.0"
MAX_FILE_BYTES = 15 * 1024 * 1024

MONTHS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
          "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
WEEKDAYS = r"(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)"
PRONOUNCEMENT_RE = re.compile(
    rf"(?P<city>[A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ .]{{2,40}}),\s*(?:{WEEKDAYS}\s*,?\s*)?"
    r"(?P<d>\d{1,2})\s+de\s+(?P<m>[A-Za-zÁÉÍÓÚáéíóú]+)\s+de(?:l)?\s+(?P<y>\d{4})"
    r"(?:\s*,?\s*a\s+las\s+(?P<h>\d{1,2})\s*[h:Hh]\s*(?P<mi>\d{2}))?",
    re.I,
)
CASE_RE = re.compile(r"(?:juicio|proceso|causa)\s*(?:n(?:o|ro|°|º)?\.?)?\s*:?\s*(\d{5}\s*-?\s*\d{4}\s*-?\s*\d{5}[A-Z]?)", re.I)
CITATION_RE = re.compile(
    r"\b(?:art[ií]culos?|arts?\.)\s*(?P<nums>\d{1,6}(?!\d)(?:\s*(?:,|y|e)\s*\d{1,6}(?!\d))*)"
    r"(?:\s*(?:,\s*)?(?:numeral|num\.|nro\.)\s*(?P<numeral>\d{1,2}))?",
    re.I,
)
COGEP_CONTEXT = ("codigo organico general de procesos", "cogep")
OTHER_LAW_RE = re.compile(
    r"(ley(?: organica)?(?: de| del| para la| sobre)? [a-z ]{3,40}|codigo civil|codigo organico de la funcion judicial|"
    r"constitucion(?: de la republica)?|codigo de trabajo|coip|codigo organico integral penal)"
)


@dataclass
class Fact:
    fact_id: str
    document: str
    document_hash: str
    page: int
    factor: str
    value: str
    fragment: str
    start: int
    end: int
    method: str
    confidence: float
    literal_verified: bool = False
    extractor: str = EXTRACTOR_ID
    extractor_version: str = EXTRACTOR_VERSION
    human_status: str = "PENDING"
    details: dict[str, Any] = field(default_factory=dict)


def _fact_id(doc_hash: str, factor: str, page: int, start: int) -> str:
    return "f-" + hashlib.sha256(f"{doc_hash}|{factor}|{page}|{start}".encode()).hexdigest()[:14]


def _make(doc: str, doc_hash: str, pages: list[str], page_idx: int, start: int, end: int, factor: str,
          value: str, method: str, confidence: float, **details) -> Fact:
    text = pages[page_idx]
    left, right = sentence_window(text, start, end)
    fragment = text[left:right].strip()
    offset = text.find(fragment, left)
    # Posición del hallazgo dentro del fragmento, para resaltarlo en la interfaz.
    details["highlight"] = [max(0, start - offset), max(0, min(len(fragment), end - offset))]
    return Fact(_fact_id(doc_hash, factor + value, page_idx + 1, start), doc, doc_hash, page_idx + 1, factor,
                value, fragment, offset, offset + len(fragment), method, confidence, details=details)


def _act_for(text: str, acts: list[dict]) -> dict | None:
    from legaltechgov.modulos.cogep.dominio.actos import match_activity
    return match_activity(acts, text.replace(" YO ", " Y/O "))["act"]


def unavailable_document(path: Path, status: str) -> dict:
    try:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        digest = None
    return {"document_id": "d-" + (digest or hashlib.sha256(path.name.encode()).hexdigest())[:14],
            "file": path.name, "sha256": digest, "status": status, "has_text": False,
            "facts": [], "findings": [{"type": "NOT_EVALUABLE", "check": "Lectura documental",
                                       "detail": f"Documento no analizado: {status}. Requiere revisión."}]}


def extract_document(path: Path, *, acts: list[dict], index: LegalIndex | None, case_number: str, selected_act: dict | None = None,
                     cache_dir: Path | None = None) -> dict[str, Any]:
    if path.stat().st_size > MAX_FILE_BYTES:
        return unavailable_document(path, "SKIPPED_TOO_LARGE")
    pages, digest, reading = evidence_pages(path, cache_dir)
    truncated = reading["truncated"]
    total_chars = sum(len(p.strip()) for p in pages)
    ocr_pages = [i + 1 for i, source in enumerate(reading["page_sources"]) if source == "ocr"]
    empty_pages = [i + 1 for i, text in enumerate(pages) if len(text.strip()) < 40]
    record: dict[str, Any] = {
        "document_id": "d-" + digest[:14], "file": path.name, "sha256": digest, "pages": len(pages),
        "total_pages": reading["total_pages"], "page_sources": reading["page_sources"],
        "ocr_pages": ocr_pages, "ocr_errors": reading["ocr_errors"], "empty_pages": empty_pages,
        "ocr_engine": ocr_engine() if ocr_pages or reading["ocr_errors"] else None,
        "chars": total_chars, "has_text": total_chars > 40, "facts": [], "findings": [],
    }
    if truncated:
        record["findings"].append({"type": "NOT_EVALUABLE", "check": "Límite de páginas",
                                   "detail": f"Solo se analizaron las primeras {MAX_PAGES} de {reading['total_pages']} páginas."})
    if reading["ocr_errors"]:
        record["findings"].append({"type": "NOT_EVALUABLE", "check": "OCR",
                                   "detail": "OCR no disponible o fallido en una o más páginas; revise o instale los componentes y el idioma español."})
    if ocr_pages:
        record["findings"].append({"type": "ADVERTENCIA", "check": "Texto OCR",
                                   "detail": "El texto reconocido es orientativo y debe cotejarse con la imagen original."})
    if empty_pages:
        record["findings"].append({"type": "NOT_EVALUABLE", "check": "Páginas sin texto suficiente",
                                   "detail": "Una o más páginas requieren revisión visual; pueden contener imágenes, firmas o texto no reconocido."})
    if not record["has_text"]:
        record["status"] = "NO_TEXT_LAYER"
        record["findings"].append({"type": "NOT_EVALUABLE", "check": "Capa de texto",
                                   "detail": "No se obtuvo texto suficiente del documento; requiere revisión visual."})
        return record
    record["status"] = ("PARTIAL" if truncated or empty_pages or reading["ocr_errors"]
                        else "OCR_REVIEW" if ocr_pages else "PROCESSED")
    facts: list[Fact] = []

    # 1 · Acto procesal del documento (nombre del archivo y primera página)
    act = _act_for(path.stem, acts)
    method = "nombre del archivo"
    if act is None:
        act, method = _act_for(pages[0][:1500], acts), "texto de la primera página"
    if selected_act:
        if act and act["id"] != selected_act["id"]:
            record["findings"].append({"type": "ADVERTENCIA", "check": "Selección del acto",
                                       "detail": "El acto seleccionado difiere del sugerido por el documento."})
        act, method = selected_act, "selección humana (sin validar)"
    record["act_id"] = act["id"] if act else None
    record["act_name"] = act.get("nombre") if act else None
    record["act_method"] = method if act else "no identificado"

    # 2 · Fecha y hora del pronunciamiento (encabezado)
    for page_idx, text in enumerate(pages[:2]):
        match = PRONOUNCEMENT_RE.search(text)
        if not match:
            continue
        month = MONTHS.get(strip_accents(match["m"]).lower())
        if not month:
            continue
        try:
            moment = datetime(int(match["y"]), month, int(match["d"]),
                              int(match["h"] or 0), int(match["mi"] or 0))
        except ValueError:
            continue
        has_time = bool(match["h"])
        value = moment.strftime("%Y-%m-%dT%H:%M" if has_time else "%Y-%m-%d")
        facts.append(_make(path.name, digest, pages, page_idx, match.start(), match.end(), "pronouncement_datetime",
                           value, "patrón de encabezado judicial", 0.95 if has_time else 0.85,
                           city=match["city"].strip()))
        break

    # 3 · Número de causa citado en el documento
    for page_idx, text in enumerate(pages[:2]):
        match = CASE_RE.search(text)
        if match:
            digits = re.sub(r"\D", "", match.group(1))
            facts.append(_make(path.name, digest, pages, page_idx, match.start(), match.end(), "case_number",
                               digits, "patrón 'Juicio No.'", 0.95, matches_case=(digits == re.sub(r"\D", "", case_number)) if case_number else None))
            break

    # 4 · Citas normativas y su verificación contra el índice del COGEP
    for page_idx, text in enumerate(pages):
        for match in CITATION_RE.finditer(text):
            # Contexto: solo la cláusula que sigue a la cita (hasta el fin de oración) y
            # gana la ley mencionada primero, para no atribuir la cita a otra oración.
            context = normalize(text[match.end(): match.end() + 140])
            stop = min([p for p in (context.find(". "), context.find(";")) if p >= 0] or [len(context)])
            context = context[:max(stop, 0)]
            cogep_pos = min([context.find(k) for k in COGEP_CONTEXT if k in context] or [10_000])
            other = OTHER_LAW_RE.search(context)
            other_pos = other.start() if other and not any(k in other.group(1) for k in COGEP_CONTEXT) else 10_000
            if cogep_pos < other_pos:
                law = "COGEP"
            elif other_pos < 10_000:
                law = other.group(1).strip().title()
            else:
                law = "SIN_LEY_EXPLICITA"
            numbers = re.findall(r"\d+", match["nums"])
            for number in numbers[:6]:
                label = f"Art. {number}" + (f" num. {match['numeral']}" if match["numeral"] and number == numbers[-1] else "")
                exists = None
                if law == "COGEP" and index is not None:
                    exists = index.get(int(number)) is not None
                numeral_exists = None
                if exists and match["numeral"] and number == numbers[-1]:
                    numeral_exists = index.get(int(number)).numeral_start(match["numeral"]) is not None
                facts.append(_make(path.name, digest, pages, page_idx, match.start(), match.end(), "legal_citation",
                                   label, "patrón de cita normativa", 0.9 if law == "COGEP" else 0.7,
                                   law=law, article_exists=exists, numeral_exists=numeral_exists))

    # 5 · Requisitos del acto (ontología COGEP) con evidencia literal
    if act:
        normalized_pages = [normalize(p) for p in pages]
        for req in act.get("requisitos", []):
            hit = None
            for kw in req.get("evidencia_any", []):
                nkw = normalize(str(kw))
                for page_idx, npage in enumerate(normalized_pages):
                    pos = npage.find(nkw)
                    if pos >= 0:
                        hit = (page_idx, nkw)
                        break
                if hit:
                    break
            if hit:
                page_idx, nkw = hit
                original = pages[page_idx]
                rx = re.compile(r"\s+".join(re.escape(w) for w in nkw.split()), re.I)
                found = rx.search(strip_accents(original))
                if found:
                    facts.append(_make(path.name, digest, pages, page_idx, found.start(), found.end(),
                                       "requirement", req.get("id", ""), "palabra clave de la ontología", 0.7,
                                       requirement=req.get("descripcion", ""), legal_basis=req.get("articulo", "")))
                    continue
            record["findings"].append({"type": req.get("severidad", "ADVERTENCIA"), "check": req.get("descripcion", ""),
                                       "legal_basis": req.get("articulo", ""),
                                       "detail": "No se encontró evidencia literal de este requisito en el documento."})

    for fact in facts:
        source = reading["page_sources"][fact.page - 1]
        fact.details["text_source"] = source
        if source == "ocr":
            fact.confidence = min(fact.confidence, 0.5)
            fact.details["review_required"] = True
        fact.literal_verified = (source == "native" and
                                 pages[fact.page - 1][fact.start:fact.end] == fact.fragment and bool(fact.fragment))
    record["facts"] = [asdict(f) for f in facts]

    for fact in record["facts"]:
        from_ocr = fact["details"].get("text_source") == "ocr"
        if fact["factor"] == "legal_citation" and (fact["details"].get("article_exists") is False or fact["details"].get("numeral_exists") is False):
            record["findings"].append({"type": "ADVERTENCIA" if from_ocr else "ERROR", "check": "Cita normativa", "legal_basis": fact["value"],
                                       "detail": (f"OCR reconoce {fact['value']}, ausente del índice; cotejar con la página." if from_ocr else
                                                  f"El documento cita el {fact['value']} del COGEP, que no existe en el índice normativo."),
                                       "evidence": fact["fact_id"]})
        if fact["factor"] == "case_number" and fact["details"].get("matches_case") is False:
            record["findings"].append({"type": "ADVERTENCIA" if from_ocr else "ERROR", "check": "Identidad de la causa",
                                       "detail": (f"OCR reconoce la causa {fact['value']}; cotejar con la página." if from_ocr else
                                                  f"El documento menciona la causa {fact['value']}, distinta de la evaluada."),
                                       "evidence": fact["fact_id"]})
    return record


def verify_facts(path: Path, facts: list[dict]) -> dict[str, bool]:
    """Verificador literal independiente: reabre el archivo y compara hash y fragmento."""
    try:
        pages, digest = document_pages(path)
    except Exception:
        return {f["fact_id"]: False for f in facts}
    out = {}
    for fact in facts:
        ok = (fact.get("details", {}).get("text_source", "native") == "native"
              and digest == fact["document_hash"] and 0 < fact["page"] <= len(pages)
              and 0 <= fact["start"] < fact["end"] and bool(fact["fragment"]))
        out[fact["fact_id"]] = ok and pages[fact["page"] - 1][fact["start"]:fact["end"]] == fact["fragment"]
    return out


def case_documents(cases_dir: Path, case_number: str) -> list[Path]:
    folder = (cases_dir / case_number).resolve()
    if folder.parent != cases_dir.resolve() or not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in {".pdf", ".txt"}
                  and p.is_file() and p.resolve().parent == folder)


def link_activity(document: dict, activities: list[dict], mapped_events: list[dict]) -> dict | None:
    """Asocia el documento con la actuación del SATJE por nombre y, si no, por acto procesal."""
    stem = set(re.findall(r"[a-z]+", normalize(Path(document["file"]).stem.replace(" YO ", " Y/O "))))
    stem -= {"y", "o", "yo", "de", "la", "el"}
    if any(f["factor"] == "case_number" and not f.get("details", {}).get("matches_case") for f in document.get("facts", [])):
        document["link_reason"] = "CASE_MISMATCH"
        return None
    candidates = []
    for seq, activity in enumerate(activities, 1):
        name = set(re.findall(r"[a-z]+", normalize(str(activity.get("NombreProvidencia") or "")))) - {"y", "o", "de", "la", "el"}
        if not name or not stem:
            continue
        score = len(stem & name) / len(stem | name)
        if score >= 0.6:
            candidates.append({"seq": seq, "activity": activity, "similarity": round(score, 2), "method": "nombre de la actuación"})
    if not candidates and document.get("act_id"):
        candidates = [{"seq": e["seq"], "activity": activities[e["seq"] - 1], "method": "acto procesal", "similarity": None}
                      for e in mapped_events if e.get("act_id") == document["act_id"]]
    if len(candidates) > 1:
        matches = [c for c in candidates if date_consistency(document, c)["status"] == "CONSISTENT"]
        if len(matches) == 1:
            document["link_reason"] = "UNIQUE_DATE_MATCH"
            return matches[0]
        document["link_reason"] = "AMBIGUOUS"
        return None
    if candidates:
        document["link_reason"] = "UNIQUE_CANDIDATE"
        return candidates[0]
    document["link_reason"] = "NO_MATCH"
    return None


def date_consistency(document: dict, linked: dict | None) -> dict[str, Any]:
    fact = next((f for f in document.get("facts", []) if f["factor"] == "pronouncement_datetime"), None)
    if not fact or not fact.get("literal_verified") or not linked:
        return {"status": "NOT_VERIFIABLE", "detail": "Sin fecha de pronunciamiento o sin actuación asociada."}
    satje = str(linked["activity"].get("FechaProvidencia") or "")
    satje_value = satje[:16].replace(" ", "T") if "T" in fact["value"] else satje[:10]
    same = satje_value == fact["value"]
    return {
        "status": "CONSISTENT" if same else "INCONSISTENT",
        "document_value": fact["value"], "satje_value": satje_value, "evidence": fact["fact_id"],
        "detail": ("La fecha del documento coincide con la registrada en el SATJE." if same
                   else "La fecha del documento difiere de la registrada en el SATJE."),
    }
