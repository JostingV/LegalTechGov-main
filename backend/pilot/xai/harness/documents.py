"""Análisis documental por PDF de una causa: lectura nativa u OCR, tipo, fechas, acto y vínculo.

Cada documento se lee página por página. Una página sin capa de texto se reconoce con
Tesseract en el propio equipo y su resultado queda en caché por hash del archivo (el
original nunca se modifica ni sale del contenedor). Los duplicados (mismo SHA-256) se
analizan una sola vez. El expediente electrónico del SATJE («expel_*.pdf») se segmenta en
sus actuaciones para recuperar el texto de providencias que no tienen PDF propio.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from ..ocr import MIN_TEXT_CHARS, OCR_DPI, _ocr_page, ocr_engine
from .dates import date_in_filename, find_dates, fold

CACHE_VERSION = 1
MAX_PAGES = 200
OCR_WORKERS = max(1, min(6, (os.cpu_count() or 2) // 2))
STOP = {"y", "o", "yo", "de", "del", "la", "el", "los", "las", "a", "en", "por", "para", "con", "al"}

CASE_NO_RE = re.compile(r"(?<![0-9A-Z])(\d{2}[0-9A-Z]{3})\s*[-\u00ad]?\s*(\d{4})\s*[-\u00ad]?\s*(\d{5})(?!\d)")
CITATION_RE = re.compile(
    r"\b(?:art[ií]culos?|arts?\.)\s*(?P<nums>\d{1,3}(?!\d)(?:\s*(?:,|y|e)\s*\d{1,3}(?!\d))*)"
    r"(?:\s*(?:,\s*)?(?:numeral|num\.|nro\.|#)\s*(?P<numeral>\d{1,2}))?", re.I)
OTHER_LAW_RE = re.compile(r"(codigo civil|codigo organico de la funcion judicial|constitucion|ley de inquilinato|"
                          r"codigo del trabajo|codigo de trabajo|coip|codigo organico integral penal|"
                          r"ley organica [a-z ]{3,40})")
SECTION_MARKERS = (
    ("vistos", r"\bvistos?\b"),
    ("considerando", r"\bconsiderando\b|\bprimero\s*[:.\-]"),
    ("razon", r"\braz[oò]n\s*[:.\-]|siento\s+(?:como\s+tal|razon)"),
    ("dispone", r"se\s+dispone|dispongo|se\s+resuelve|\bresuelve\b|administrando\s+justicia|se\s+declara|se\s+ordena"),
    ("cierre", r"notifiquese|cumplase|lo\s+certifico|particular\s+que\s+comunico|el\s+secretario"),
)
DECISION_SIGNALS = {
    "ejecutoria": r"ejecutoriad[oa]",
    "abandono": r"declara\w*\s+el\s+abandono|abandono\s+del\s+proceso|ha\s+operado\s+el\s+abandono",
    "archivo": r"archivo\s+de\s+la\s+causa|archivese|archivo\s+del\s+proceso|ordena\s+el\s+archivo|archivo\s+general",
    "inicio_ejecucion": r"ejecucion\s+de\s+lo\s+juzgado|inicio\s+de\s+la\s+ejecucion|proceder\s+con\s+la\s+ejecucion|cumplimiento\s+(?:de|con)\s+lo\s+dispuesto\s+en\s+sentencia",
    "mandamiento": r"mandamiento\s+de\s+ejecucion",
    "perito": r"design\w*\s+(?:una?\s+|al?\s+)?perit|nombramiento\s+de\s+perit",
    "desocupacion": r"desocup|lanzamiento",
    "con_lugar": r"con\s+lugar\s+la\s+demanda|acept\w*\s+(?:parcialmente\s+)?la\s+demanda",
    "sin_lugar": r"sin\s+lugar\s+la\s+demanda|rechaz\w*\s+la\s+demanda|neg\w*\s+la\s+demanda",
    "conciliacion": r"aprueb\w*\s+(?:el\s+acuerdo|la\s+conciliacion)|acuerdo\s+conciliatorio|conciliacion\s+total",
    "convocatoria": r"convoc\w*\s+a\s+(?:las\s+partes\s+a\s+)?(?:la\s+)?audiencia|(?:senal|fija)\w*\s+(?:para\s+)?el\s+dia",
    "citacion": r"\bcitese\b|\bcit\w*\s+(?:al|a\s+la)\s+demandad|citacion",
    "notificacion": r"notifiqu|notifique",
    "apelacion": r"recurso\s+de\s+apelacion|concede\w*\s+(?:el\s+)?recurso",
    "oficio": r"oficiese|\boficio\b",
    "remision": r"remit\w*\s+(?:el\s+expediente|el\s+proceso|a\s+la\s+oficina)|se\s+remite",
}


# ── Lectura ──────────────────────────────────────────────────────────────────────

def _cache_path(cache_dir: Path | None, digest: str) -> Path | None:
    return (cache_dir / f"{digest}.json") if cache_dir else None


def read_pages(path: Path, *, cache_dir: Path | None = None, ocr: bool = True,
               ocr_runner: Callable[[Path, int, Path], tuple[str, str | None]] = _ocr_page) -> dict:
    """Texto por página con su origen (``native``/``ocr``/``empty``/``pending``) y caché por hash."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cached = _cache_path(cache_dir, digest)
    state = None
    if cached and cached.exists():
        try:
            state = json.loads(cached.read_text(encoding="utf-8"))
            if state.get("version") != CACHE_VERSION:
                state = None
        except (OSError, ValueError):
            state = None
    if state is None:
        if path.suffix.lower() == ".txt":
            pages = raw.decode("utf-8", errors="replace").split("\f")
            state = {"pages": pages, "sources": ["native"] * len(pages), "total_pages": len(pages)}
        else:
            from pypdf import PdfReader
            try:
                reader = PdfReader(io.BytesIO(raw))
                total = len(reader.pages)
                pages = [(reader.pages[i].extract_text() or "") for i in range(min(total, MAX_PAGES))]
            except Exception as exc:  # PDF dañado o cifrado: se declara, no se adivina
                return {"sha256": digest, "pages": [], "sources": [], "total_pages": 0, "ocr_errors": {},
                        "error": f"PDF ilegible: {type(exc).__name__}", "bytes": len(raw)}
            sources = ["native" if len(p.strip()) >= MIN_TEXT_CHARS else "pending" for p in pages]
            state = {"pages": pages, "sources": sources, "total_pages": total}
        state.update(version=CACHE_VERSION, ocr_errors={})
    pending = [i for i, s in enumerate(state["sources"]) if s == "pending"]
    if ocr and pending and path.suffix.lower() == ".pdf":
        def work(i: int) -> tuple[int, str, str | None]:
            with tempfile.TemporaryDirectory(prefix="ltg-harness-ocr-") as tmp:
                text, error = ocr_runner(path, i + 1, Path(tmp))
            return i, text, error
        with ThreadPoolExecutor(max_workers=OCR_WORKERS) as pool:
            for i, text, error in pool.map(work, pending):
                native = state["pages"][i]
                if error:
                    state["ocr_errors"][str(i + 1)] = error
                    state["sources"][i] = "empty" if not native.strip() else "native"
                elif len(text.strip()) > len(native.strip()):
                    state["pages"][i], state["sources"][i] = text, "ocr"
                else:
                    state["sources"][i] = "empty" if not native.strip() else "native"
        state["ocr_engine"] = {**ocr_engine(), "dpi": OCR_DPI}
    if cached and (pending or not cached.exists()):
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return {"sha256": digest, "bytes": len(raw), **state}


# ── Utilidades de texto ──────────────────────────────────────────────────────────

def clean_stem(stem: str) -> str:
    """Nombre del archivo sin el tipo entre paréntesis, fechas ni numeraciones de copia."""
    s = re.sub(r"\.pdf$", "", stem, flags=re.I)
    s = re.sub(r"\((?:AUTO|RAZON|RESOLUCION|ACTA|SENTENCIA|DECRETO|OFICIO)[^)]*\)?", " ", s, flags=re.I)
    s = re.sub(r"\(\d+\)|_\d+|\b\d{6,8}\b", " ", s)
    s = re.sub(r"\bY-O\b|\bYO\b", "Y/O", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" -_")


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", fold(text)) if w not in STOP and len(w) > 1}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _type_in_name(stem: str) -> str:
    m = re.search(r"\(((?:AUTO|RAZON|RESOLUCION|ACTA|SENTENCIA|DECRETO|OFICIO)[^)]*)\)?", stem, re.I)
    return re.sub(r"\s+", " ", m.group(1)).strip().upper() if m else ""


def case_numbers(text: str) -> list[str]:
    return ["".join(m.groups()) for m in CASE_NO_RE.finditer(text.upper())]


def citations(pages: list[str], index=None) -> list[dict]:
    """Artículos citados con la ley a la que pertenecen y su existencia en el índice oficial."""
    found: dict[tuple, dict] = {}
    for p, text in enumerate(pages, 1):
        folded = fold(text)
        for m in CITATION_RE.finditer(folded):
            context = folded[m.end(): m.end() + 160]
            stop = min([i for i in (context.find(". "), context.find(";")) if i >= 0] or [len(context)])
            context = context[:stop]
            other = OTHER_LAW_RE.search(context)
            cogep = min([context.find(k) for k in ("codigo organico general de procesos", "cogep", "codigo general de procesos", "ibidem", "mismo cuerpo legal") if k in context] or [10_000])
            law = "COGEP" if cogep < (other.start() if other else 10_000) else (other.group(1).strip().title() if other else "Sin ley explícita")
            for n in re.findall(r"\d+", m["nums"])[:6]:
                key = (law, int(n))
                if key in found:
                    continue
                exists = None
                if law in ("COGEP", "Sin ley explícita") and index is not None:
                    exists = index.get(int(n)) is not None
                found[key] = {"articulo": f"Art. {int(n)}", "numero": int(n), "ley": law, "pagina": p,
                              "numeral": m["numeral"], "en_indice_oficial": exists}
    return list(found.values())


def sections(text: str) -> list[str]:
    folded = fold(text)
    return [name for name, rx in SECTION_MARKERS if re.search(rx, folded)]


def decision_signals(text: str) -> list[str]:
    folded = fold(text)
    return [name for name, rx in DECISION_SIGNALS.items() if re.search(rx, folded)]


# ── Clasificación ────────────────────────────────────────────────────────────────

SALUTATION_RE = re.compile(r"\b(?:senor|senora|sr|sra)\.?\s*(?:\(a\)\s*)?(?:juez|jueza|doctor|doctora|abogad)")


def document_kind(name: str, text: str, scanned: bool = False) -> tuple[str, str]:
    """(tipo documental, emisor) a partir del nombre y del encabezado del documento.

    scanned: el texto viene sobre todo de OCR. Los actos del juzgado se generan firmados en SATJE (texto
    nativo); un escaneo sin tipo de acto en el nombre es un escrito o un anexo de parte, aunque cite el juicio.
    """
    n, head, tail = fold(name), fold(text[:700]), fold(text[-400:])
    signer = "secretario" if re.search(r"secretari[oa]", tail) else "juez" if re.search(r"\bjuez[a]?\b|juez\(", tail) else ""
    if n.startswith("expel_"):
        return "expediente_electronico", "sistema"
    if "caratula" in n:
        return "caratula", "sistema"
    if n.startswith("escrito") or "peticion inicial" in n:   # el escaneo puede empezar con el acta de sorteo
        return "escrito_parte", "parte"
    if "acta de sorteo" in n or "sala de sorteos" in head or "oficina de sorteo" in head:
        return "acta_sorteo", "sistema"
    if "fe presentacion" in n or "ventanilla de ingreso" in head:
        return "fe_presentacion", "sistema"
    if "constancia de no digitalizacion" in head:
        return "constancia_no_digitalizacion", "sistema"
    lead = re.sub(r"\s+", " ", head).strip()[:90]
    if (lead.startswith("providencia del juicio") or re.match(r"republica del ecuador (?:acta de citacion|citacion no realizada)", lead)
            or (n.startswith("citacion -") or n.startswith("acta de citacion"))):
        return "boleta_citacion", "citador"
    if "razon de notificacion" in n or re.match(r"\s*en\s+[a-z ]+,\s*(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo)", head):
        return "razon_notificacion", "secretario"
    if "acta resumen" in head or "acta resumen" in n:
        return "acta_audiencia", "juez"
    if head.lstrip().startswith("acta correspondiente") or "acta general" in n:
        return "acta_general", "secretario"
    party_lead = SALUTATION_RE.search(head[:350]) and not re.search(r"\braz[oò]n\b|siento\s+(?:como\s+tal|por\s+tal|razon)", head[:250])
    if party_lead:
        return "escrito_parte", "parte"
    if scanned and not _type_in_name(name):
        return "anexo", "parte"
    if "juicio no" in head or CASE_NO_RE.search(text[:300].upper()):
        if re.search(r"\braz[oò]n\b|siento\s+(?:como\s+tal|razon)", head) and signer != "juez":
            return "razon", "secretario"
        kind = "sentencia" if re.search(r"sentencia|resolucion", n) or "sentencia" in head[:400] else "auto"
        return kind, signer or "juez"
    if n.startswith("escrito") or "peticion inicial" in n or "senor juez" in head or "senora jueza" in head:
        return "escrito_parte", "parte"
    return "anexo", "parte"


def header(text: str) -> dict[str, Any]:
    """Judicatura, ciudad y fecha de pronunciamiento del encabezado («… Cuenca, miércoles 8 de junio…»)."""
    head = text[:1000]
    dates = [d for d in find_dates(head) if d["formato"] in ("larga", "letras", "numerica")]
    out: dict[str, Any] = {"fecha": None, "judicatura": None, "ciudad": None}
    if not dates:
        return out
    d = dates[0]
    out["fecha"] = d
    pre = head[:d["inicio"]]
    m = re.search(r"(?P<jud>(?:UNIDAD|JUZGADO|TRIBUNAL|SALA|CORTE)[^.]*?)\.\s*(?P<city>[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ ]{2,40}?),\s*$", pre, re.S)
    if m:
        out["judicatura"] = re.sub(r"\s+", " ", m["jud"]).strip()
        out["ciudad"] = m["city"].strip()
    else:
        c = re.search(r"\bEn\s+(?P<city>[A-ZÁÉÍÓÚÑ][\wáéíóúñ ]{2,40}?),\s*$", pre)
        if c:
            out["ciudad"] = c["city"].strip()
    return out


def parties(text: str) -> dict[str, Any]:
    """Partes y datos de la causa desde la carátula o el expediente electrónico."""
    t = re.sub(r"[ \t]+", " ", text)
    def grab(rx):
        m = re.search(rx, t, re.I | re.S)
        return re.sub(r"\s+", " ", m.group(1)).strip(" :") if m else None
    return {k: v for k, v in {
        "actor": grab(r"Actor(?:\(es\))?(?:/Ofendido\(s\))?\s*:\s*([^\n]+)"),
        "demandado": grab(r"Demandado(?:\(s\))?\s*(?:/\s*Procesado\(s\))?\s*:\s*\n?\s*([^\n]+)"),
        "materia": grab(r"(?:Tipo de materia|Materia)\s*:\s*([^\n]+)"),
        "procedimiento": grab(r"(?:Tipo acci[oó]n/procedimiento|Tipo de\s+procedimiento)\s*:?\s*\n?\s*([A-ZÁÉÍÓÚ ]{4,40})"),
        "asunto": grab(r"(?:Tipo asunto/delito|Asunto)\s*:\s*([^\n]+)"),
        "fecha_ingreso": grab(r"Fecha de ingreso\s*:\s*([^\n]+)"),
    }.items() if v}


# ── Acta resumen de audiencia (formulario del SATJE) ─────────────────────────────

PROOF_LABELS = ("Declaración de parte", "Declaración de Testigos", "Documentos privados", "Documentos públicos",
                "Informe Pericial", "Juramento decisorio", "Juramento diferido", "Inspección judicial")
EXCEPTION_LABELS = ("Caducidad", "Cosa juzgada", "Litispendencia", "Prescripción", "Transacción",
                    "Incompetencia del Juez", "Incapacidad de la parte actora",
                    "Error en la forma de proponer la demanda", "Falta de legitimización en la causa de la parte actora",
                    "Falta de legitimización en la causa de la parte demandada", "Existencia de convenio")


def acta_resumen(text: str) -> dict[str, Any]:
    """Campos del acta resumen: fecha y lugar, objeto, excepciones, pruebas, conciliación y decisión."""
    flat = re.sub(r"\s+", " ", text)
    out: dict[str, Any] = {}
    m = re.search(r"([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ ]{2,40}?)\s*,\s*(\d{2})-(\d{2})-(\d{4})", text)
    if m:
        out["lugar"], out["fecha"] = m.group(1).strip().title(), f"{m.group(4)}-{m.group(3)}-{m.group(2)}"
    for key, rx in (("materia", r"\n(INQUILINATO|CIVIL|FAMILIA[^\n]*|LABORAL|MERCANTIL|[A-ZÁÉÍÓÚ]{5,25})\n(?:SUMARIO|ORDINARIO|EJECUTIVO|MONITORIO)"),
                    ("procedimiento", r"\n(SUMARIO|ORDINARIO|EJECUTIVO|MONITORIO|VOLUNTARIO)\n"),
                    ("accion", r"\n(?:SUMARIO|ORDINARIO|EJECUTIVO|MONITORIO|VOLUNTARIO)\n([A-ZÁÉÍÓÚÑ ,]{6,80})\n")):
        mm = re.search(rx, text)
        if mm:
            out[key] = mm.group(1).strip()
    mm = re.search(r"objeto de controversia\s+(.+?)\s+Conciliaci[oó]n parcial", flat, re.I)
    if mm:
        out["objeto"] = mm.group(1).strip()
    for key, label in (("conciliacion_total", "Conciliación total"), ("conciliacion_parcial", "Conciliación parcial"),
                       ("mediacion", "Derivación a mediación"), ("reconvencion", "Reconvención"), ("valido", "Válido")):
        mm = re.search(re.escape(label) + r"\s+(S[IÍ]|NO)\b", flat, re.I)
        if mm:
            out[key] = fold(mm.group(1)) == "si"
    mm = re.search(r"4\.4\s+Decisi[oó]n o resoluci[oó]n del juzgador\s+(.+?)\s+IMPUGNACION", flat, re.I)
    if mm:
        out["decision_saneamiento"] = mm.group(1).strip()
    out["excepciones"] = [lab for lab in EXCEPTION_LABELS
                          if re.search(re.escape(lab) + r"[^.]{0,120}?\.\s+SI\s+(?:SI|NO)\s+(?:SI|NO)", flat, re.I)]
    out["pruebas_actor"] = [lab for lab in PROOF_LABELS if re.search(re.escape(lab) + r"\.?\s+SI\b", flat, re.I)]
    tail = text.split("5. Segunda fase", 1)[-1] if "5. Segunda fase" in text else ""
    tail = re.split(r"\n\s*RAZ[OÓ]N\b", tail)[0]          # la razón de la audiencia no es parte de la decisión
    lines = [ln.strip() for ln in tail.splitlines()]
    free = [ln for ln in lines if len(ln) > 25 and ln == ln.upper() and re.search(r"[A-ZÁÉÍÓÚÑ]{4}", ln)
            and not re.search(r"\b(?:SI|NO)\s*(?:SI|NO)\b|IMPUGNACION|^SECRETARIO|^\d+\.|PRUEBA\s+(?:TESTIMONIAL|DOCUMENTAL|PERICIAL)", ln)]
    sentences, seen = [], set()
    for sentence in re.split(r"(?<=\.)\s*", re.sub(r"\s+", " ", " ".join(free))):
        key = fold(sentence).strip(" .-")
        if len(key) > 8 and key not in seen:
            seen.add(key)
            sentences.append(sentence.strip())
    out["resolucion"] = " ".join(sentences)[:900]
    return out


NEXT_HEADING = re.compile(r"\n\s*(?:[IVX]+|\d{1,2}|[A-Z])\s*[.\-)]+\s*-?\s*[A-ZÁÉÍÓÚÑ]{4,}[^\n]{0,80}\n")
FACTS_HEADING = re.compile(r"(?:narraci[oó]n\s+de\s+los\s+hechos|fundamentos?\s+de\s+hecho|los\s+hechos)[^\n]*\n", re.I)
# Encabezado de la pretensión: en su propia línea o numerado en línea («V.- PRETENSIÓN.- Demando…»);
# nunca la mención corriente «…fundamento a mis pretensiones».
CLAIM_HEADING = re.compile(
    r"(?:(?:^|\n)[ \t]*(?:(?:[IVXL]+|\d{1,2})[ \t]*[.\-)]+[ \t]*-?[ \t]*)?|(?<=[\s,.;])(?:[IVXL]+|\d{1,2})[ \t]*[.\-)]+[ \t]*-?[ \t]*)"
    r"(?:LA\s+|La\s+)?(?:PRETENSI[OÓ]N|Pretensi[oó]n)(?:ES|es)?\b[^\n.:]{0,60}[.:\-]*")
FACTS_BOILERPLATE = re.compile(r"^(?:en\s+l[ií]neas\s+inferiores|a\s+continuaci[oó]n)[^.]{0,250}\.\s*(?:\d{1,2}\s*[.)\-]+\s*)?", re.I)
# Inicio de la defensa, por prioridad: fórmula expresa de contestación, encabezado del pronunciamiento sobre las
# pretensiones (Art. 151) y, en último caso, la oración que alude a la demanda «propuesta en mi contra».
ANSWER_START = (
    re.compile(r"t[eé]ngase\s+(?:en\s+cuenta\s+)?mi\s+contestaci|negativa\s+pura\s+y\s+simple|contesto\s+(?:la|a\s+la)\s+demanda|"
               r"doy\s+contestaci|dando\s+contestaci\w*\s+a\s+la\s+demanda", re.I),
    re.compile(r"pronuncia\s*miento\s+expreso[^.\n]*?\.\s*-?\s*", re.I),
    re.compile(r"(?:propuest[oa]|planteada|presentada|deducida)\s+en\s+m[ií]\s+contra", re.I),
)


def _section(text: str, heading: re.Pattern, limit: int) -> str:
    m = heading.search(text)
    if not m:
        return ""
    nxt = NEXT_HEADING.search(text, m.end())
    body = text[m.end(): nxt.start() if nxt else m.end() + limit]
    return re.sub(r"\s+", " ", body).strip()[:limit]


def _initial_claim(name: str, text: str) -> dict | None:
    """Hechos y pretensión si el escrito es una demanda (Art. 142 COGEP).

    En SATJE los anexos escaneados suelen llevar nombres que no corresponden a su contenido («CHEQUES.pdf» con la
    demanda), así que se decide por el texto: la demanda la redacta la parte actora en primera persona
    («comparezco y deduzco…»), trae hechos y pretensión y no propone excepciones (eso es la contestación).
    Se marca si es aclaración o complemento y se toma la fecha del sello de recepción.
    """
    out = demanda(text)
    if not out.get("hechos"):
        return None
    head = fold(text[:8000])
    by_name = re.search(r"peticion inicial|demanda", fold(name))
    first_person = re.search(r"(?:deduzco|presento|propongo|interpongo)\s+(?:la\s+)?(?:presente\s+)?demanda", head[:4000])
    # una demanda no propone excepciones ni alude a la contestación, que aún no existe
    answer = re.search(r"excepci\w+\s+previa|contestaci\w*\s+(?:a\s+)?(?:la\s+)?(?:presente\s+)?demanda", head)
    if answer or not (by_name or (first_person and out.get("pretension"))):
        return None
    stamp = next((d for d in find_dates(text[:1500]) if d["formato"] in ("numerica", "larga", "iso")), None)
    out["fecha_recepcion"] = stamp["fecha"] if stamp else None
    out["complemento"] = bool(re.search(r"aclar\w*\s+y\s+complet|complet\w*\s+(?:y\s+aclar\w*\s+)?(?:la|mi)\s+demanda|reform\w*\s+(?:la|mi)\s+demanda", head))
    return out


def acta_citacion(text: str) -> dict | None:
    """Acta de citación del citador: persona citada, modalidad y fecha de la diligencia (Arts. 53-61 COGEP)."""
    lead = re.sub(r"\s+", " ", text[:2500])
    folded = fold(lead)
    if not re.search(r"acta de citacion", folded) or "no realizada" in folded[:300]:
        return None
    who = re.search(r"CIT[ÉE]\s+al?\s+(?:demandado/a,?\s*)?(?:Sr\./Sra\.:?\s*)?(?P<n>[A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ ]{4,80}?)\s*,", lead)
    how = re.search(r"mediante\s+(?P<m>[A-ZÁÉÍÓÚÑ ]{4,40}?)\s+en\s+la\s+cual", lead)
    when = header(text).get("fecha")
    # Citación por boletas (Art. 55 COGEP): se perfecciona con la última boleta, no con el registro del acta.
    boletas = [d["fecha"] for m in re.finditer(r"boleta\s+no\.?\s*\d+[^.]{0,40}?\s+el\s+dia\s+", folded)
               for d in find_dates(folded[m.end():m.end() + 60])[:1]]
    return {"citado": who["n"].strip() if who else None, "modalidad": how["m"].strip().lower() if how else None,
            "fecha": max(boletas) if boletas else (when["fecha"] if when else None),
            "fecha_registro": when["fecha"] if when else None, "boletas": boletas}


def acta_citacion_fallida(text: str) -> dict | None:
    """Acta de citación no realizada: fecha de la gestión y motivo literal registrado por el citador."""
    lead = re.sub(r"\s+", " ", text[:3000])
    if "citacion no realizada" not in fold(lead[:300]):
        return None
    when = header(text).get("fecha")
    why = re.search(r"(NO\s+PROCEDO\s+A\s+CITAR[^.]{10,300}\.)", lead)
    return {"fecha": when["fecha"] if when else None, "motivo": why.group(1).strip() if why else None}


def contestacion(text: str) -> dict | None:
    """Defensa de la parte demandada (Art. 95 num. 4) y excepciones previas con su numeral del Art. 153 COGEP."""
    head = text[:12000]
    folded = fold(head)
    if not re.search(r"excepci\w+\s+previa|contestaci\w*\s+(?:a\s+)?(?:la\s+)?(?:presente\s+)?demanda|negativa\s+pura\s+y\s+simple|"
                     r"(?:propuest[oa]|planteada|presentada|deducida)\s+en\s+mi\s+contra", folded):
        return None
    if re.search(r"(?:deduzco|presento|propongo|interpongo)\s+(?:la\s+)?(?:presente\s+)?demanda", folded[:4000]):
        return None                                   # es una demanda (o su complemento), no la contestación
    m = next((hit for rx in ANSWER_START if (hit := rx.search(head))), None)
    if not m:
        return None
    # Tras el encabezado «pronunciamiento expreso…» empieza la defensa; en los demás casos, la oración que lo contiene.
    start = m.end() if re.match(r"pronuncia", m.group(0), re.I) else max(head.rfind(". ", 0, m.start()) + 2, m.start() - 160, 0)
    defensa = re.sub(r"\s+", " ", head[start:start + 1400]).strip()
    numerals = sorted({int(n) for n in re.findall(r"art[ií]culo\s+153\s+numeral\s+(\d{1,2})", head, re.I)})
    stamp = next((d for d in find_dates(text[:1500]) if d["formato"] in ("numerica", "larga", "iso")), None)
    return {"defensa": defensa, "art153_numerales": numerals, "fecha_recepcion": stamp["fecha"] if stamp else None}


def demanda(text: str) -> dict[str, str]:
    """Hechos y pretensión de la demanda (extractivo, sin reescribir): base del numeral 4 del Art. 95."""
    out = {}
    hechos = FACTS_BOILERPLATE.sub("", _section(text, FACTS_HEADING, 1100))[:900]
    if len(hechos) > 60:
        out["hechos"] = hechos
    pretension = _section(text, CLAIM_HEADING, 600)
    if len(pretension) > 30:
        out["pretension"] = pretension
    return out


# ── Expediente electrónico del SATJE ─────────────────────────────────────────────

EXPEL_ENTRY_RE = re.compile(r"(?m)^\s*(?P<d>\d{2}/\d{2}/\d{4})\s+(?P<h>\d{1,2}:\d{2})\s+(?P<name>.+)\((?P<tipo>[^()\n]+)\)\s*$")
EXPEL_NOISE_RE = re.compile(r"(?m)^\s*(?:REPÚBLICA DEL ECUADOR|www\.funcionjudicial\.gob\.ec|\d+\s*)\s*$")


def expel_entries(text: str) -> list[dict]:
    """Actuaciones del expediente electrónico con su fecha, hora, nombre, tipo y texto."""
    matches = list(EXPEL_ENTRY_RE.finditer(text))
    out = []
    for i, m in enumerate(matches):
        body = text[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        body = EXPEL_NOISE_RE.sub("", body).strip()
        d, mo, y = m["d"].split("/")
        out.append({"fecha": f"{y}-{mo}-{d}", "hora": m["h"].zfill(5), "nombre": m["name"].strip(),
                    "tipo": m["tipo"].strip(), "texto": body})
    return out


# ── Vínculo con las actuaciones del SATJE ────────────────────────────────────────

def _paso_date(paso: dict) -> str:
    return str(paso.get("FechaProvidencia") or "")[:10]


def link_paso(name: str, kind: str, doc_date: str | None, pasos: list[dict]) -> dict | None:
    """Actuación del SATJE a la que corresponde el documento: nombre y fecha, con su relación."""
    stem_words = words(clean_stem(name))
    tipo = _type_in_name(name)
    best = None
    for paso in pasos:
        sim = jaccard(stem_words, words(str(paso.get("NombreProvidencia") or "")))
        same_date = bool(doc_date) and doc_date == _paso_date(paso)
        score = sim + (0.6 if same_date else 0) + (0.2 if tipo and tipo.startswith(str(paso.get("TipoProvidencia") or "").upper()[:5]) else 0)
        if (sim >= 0.6 or (same_date and sim >= 0.3)) and (best is None or score > best["_score"]):
            best = {"seq": paso.get("seq"), "nombre": paso.get("NombreProvidencia"), "fecha": _paso_date(paso),
                    "nodeId": paso.get("nodeId"), "similitud_nombre": round(sim, 2), "misma_fecha": same_date,
                    "_score": score}
    if best:
        best.pop("_score")
        best["relacion"] = "notificacion_de" if kind == "razon_notificacion" else "documento_de"
        best["metodo"] = "nombre y fecha" if best["misma_fecha"] else "nombre del archivo"
    return best


def date_check(doc_date: dict | None, linked: dict | None, pasos: list[dict]) -> dict:
    if not doc_date or not linked:
        return {"estado": "NO_VERIFICABLE", "detalle": "Sin fecha de pronunciamiento o sin actuación vinculada."}
    paso = next((p for p in pasos if p.get("seq") == linked["seq"]), {})
    satje = _paso_date(paso)
    from datetime import date
    try:
        diff = (date.fromisoformat(doc_date["fecha"]) - date.fromisoformat(satje)).days
    except ValueError:
        return {"estado": "NO_VERIFICABLE", "detalle": "Fecha del SATJE ilegible."}
    return {"estado": "CONSISTENTE" if diff == 0 else "INCONSISTENTE", "documento": doc_date["fecha"],
            "satje": satje, "diferencia_dias": diff,
            "detalle": "La fecha del documento coincide con la del SATJE." if diff == 0 else
                       f"La fecha del documento difiere {abs(diff)} día(s) de la registrada en el SATJE."}


# ── Análisis de un documento y de la causa ───────────────────────────────────────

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
        res = match_activity(acts, clean_stem(path.name), _type_in_name(path.name))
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
        "demanda": _initial_claim(path.name, text) if kind == "escrito_parte" else None,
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
        group.sort(key=lambda p: (not _type_in_name(p.name), bool(re.search(r"\(\d+\)", p.name)), len(p.name)))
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
            if entry["fecha"] != _paso_date(paso):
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


def public(doc: dict) -> dict:
    """Vista del documento para la API: sin el texto completo."""
    return {k: v for k, v in doc.items() if not k.startswith("_")}
