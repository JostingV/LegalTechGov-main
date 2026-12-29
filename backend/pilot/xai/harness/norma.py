"""Norma aplicable: texto oficial de los artículos del COGEP que se entregan al modelo y se muestran al juez.

Del índice oficial (``pilot.xai.legal_index``) se toma cada artículo y se separa:
  · el texto normativo, con sus saltos de línea (numerales);
  · la nota de reforma que lo precede («(Sustituido por …, R.O. 517-S, 26-VI-2019; Reformado …).-»),
    de la que se extraen las fechas de reforma;
  · las notas del editor (resoluciones de la Corte Nacional, «clic aquí») y los encabezados de
    capítulo que el PDF deja pegados al final del artículo.

El modelo solo puede citar los artículos entregados; la verificación compara sus citas contra
este conjunto y contra el índice completo. Las reformas posteriores a la fecha de la actuación
se advierten: el texto vigente al dictarla pudo ser otro.
"""

from __future__ import annotations

import re
from datetime import date

ROMANOS = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
FECHA_RO = re.compile(r"\b(\d{1,2})-(XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)-(\d{4})\b")
_NOTA_REFORMA = re.compile(r"^\s*\((?P<nota>[^()]*(?:\([^()]*\)[^()]*)*)\)\s*\.?\s*-\s*", re.S)
_PALABRAS_REFORMA = re.compile(r"reformad|sustituid|agregad|derogad|renumerad|incorporad|interpretad|suprimid", re.I)
_PARENTESIS = re.compile(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)")
_ESTRUCTURA = re.compile(r"(?m)^[ \t]*(?:LIBRO|Libro|T[ÍI]TULO|T[íi]tulo|CAP[ÍI]TULO|Cap[íi]tulo|SECCI[ÓO]N|Secci[óo]n|"
                         r"PAR[ÁA]GRAFO|Par[áa]grafo)\s+(?:[IVXLC]+|\d+|[ÚU]NICO|[ÚU]nico|PRIMER[OA]?|Primer[oa]?)\b.*$")
_NOTA_EDITOR = re.compile(r"(?m)^[ \t]*(?:Nota\s*:|NOTA\s*:|De conformidad con la Resoluci[óo]n\b|Mediante (?:la )?Res(?:\.|oluci[óo]n)\b)")
_MAYUSCULAS = re.compile(r"^[ \t]*[A-ZÁÉÍÓÚÑ ,.\-]{3,}[ \t]*$")

# Contenido mínimo de cada clase de documento (arts. 88, 90 y 95 del COGEP; razones, actas y oficios
# por la práctica de las secretarías). Lo usa la verificación (paso 4 de la hoja).
CLASES = ("auto", "sentencia", "razon", "acta", "oficio")
ARTICULOS_POR_CLASE = {
    "auto": ["Art. 88", "Art. 89", "Art. 90"],
    "sentencia": ["Art. 88", "Art. 89", "Art. 90", "Art. 93", "Art. 95"],
    "razon": [],
    "acta": ["Art. 79"],
    "oficio": [],
}


def clase_documento(tipo_providencia: str, actividad: str = "") -> str:
    """Clase de documento según el tipo de providencia del catálogo y el nombre de la actividad."""
    t = (tipo_providencia or "").upper()
    a = (actividad or "").upper()
    if "OFICIO" in a or t.startswith("OFICIO"):
        return "oficio"
    if t.startswith("RAZON") or a.startswith("RAZON"):
        return "razon"
    if t.startswith("ACTA"):
        return "acta"
    if t.startswith(("SENTENCIA", "RESOLUCION")):
        return "sentencia"
    return "auto"


def numero(ref) -> int | None:
    """«Art. 99 num. 3» → 99; 146 → 146."""
    if isinstance(ref, int):
        return ref
    m = re.search(r"(\d+)", str(ref or ""))
    return int(m.group(1)) if m else None


def fecha_ro(texto: str) -> list[date]:
    """Fechas del Registro Oficial con mes en romanos («26-VI-2025»)."""
    out = []
    for d, m, y in FECHA_RO.findall(texto or ""):
        try:
            out.append(date(int(y), ROMANOS[m], int(d)))
        except ValueError:
            continue
    return out


def _separar(texto: str) -> tuple[str, str, list[str]]:
    """(texto normativo, nota de reforma, notas del editor)."""
    body = (texto or "").replace("\r", "")
    reforma = ""
    m = _NOTA_REFORMA.match(body)
    if m and _PALABRAS_REFORMA.search(m.group("nota")):
        reforma = re.sub(r"\s+", " ", m.group("nota")).strip()
        body = body[m.end():]
    est = _ESTRUCTURA.search(body)
    if est:
        body = body[:est.start()]
    notas = []
    nota = _NOTA_EDITOR.search(body)
    if nota:
        notas = [re.sub(r"\s+", " ", body[nota.start():]).strip()]
        body = body[:nota.start()]
    lines = body.rstrip().splitlines()
    while lines and _MAYUSCULAS.match(lines[-1]) and len(lines) > 1:   # título de la sección siguiente
        lines.pop()
    body = "\n".join(_unir(lines)).strip()
    return body, reforma, notas


def _unir(lines: list[str]) -> list[str]:
    """Une las líneas cortadas por el ancho de página; conserva los numerales y los párrafos."""
    out: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        starts = re.match(r"^(?:\d+\.|[a-z]\)|[ivx]+\.)\s", line)
        if out and not starts and not re.search(r"[.:;]$", out[-1]):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
    return out


def articulo(index, ref) -> dict | None:
    """Artículo del COGEP listo para entregar y mostrar, o None si no existe en el índice oficial."""
    n = numero(ref)
    art = index.get(n) if index is not None and n is not None else None
    if art is None:
        return None
    texto, reforma, notas = _separar(art.text)
    paginas = sorted({p for _, p in art.page_offsets} | {art.page})
    # Además de la nota del encabezado, las reformas de un numeral van entre paréntesis dentro del texto
    # («3. (Sustituido por el Art. 41 de la Ley s/n, R.O. 517-S, 26-VI-2019).- …»): también cuentan.
    internas = [n for n in _PARENTESIS.findall(texto) if _PALABRAS_REFORMA.search(n)]
    fechas = sorted({d.isoformat() for d in fecha_ro(" ".join([reforma, *internas]))})
    return {"articulo": art.label, "numero": art.number, "titulo": art.title.split("(")[0].strip(),
            "texto": texto, "pagina": art.page, "paginas": paginas,
            "reformas": fechas, "nota_reforma": reforma, "notas": notas,
            "fuente": getattr(index, "source", None)}


def reformas_posteriores(norma: dict, fecha: str | date | None) -> list[str]:
    """Fechas de reforma del artículo posteriores a la fecha de la actuación."""
    if not norma or not fecha:
        return []
    ref = fecha if isinstance(fecha, date) else date.fromisoformat(str(fecha)[:10])
    return [d for d in norma.get("reformas") or [] if date.fromisoformat(d) > ref]


def aplicables(option: dict, clase: str) -> list[str]:
    """Artículos que se entregan al modelo: los de la actividad, los de sus precondiciones y los de la clase."""
    refs = list(option.get("articulos") or [])
    refs += [c.get("articulo") or "" for c in option.get("precondiciones") or []]
    refs += ARTICULOS_POR_CLASE.get(clase, [])
    seen, out = set(), []
    for r in refs:
        n = numero(r)
        if n is not None and n not in seen and not re.search(r"\b(?:cofj|coip|constituci|ley|c[oó]digo civil)\b", str(r), re.I):
            seen.add(n)
            out.append(f"Art. {n}")
    return sorted(out, key=numero)


def textos(index, refs: list[str]) -> list[dict]:
    """Artículos entregados, sin repetir, en orden numérico; omite los que no están en el índice."""
    out, seen = [], set()
    for r in refs:
        a = articulo(index, r)
        if a and a["numero"] not in seen:
            seen.add(a["numero"])
            out.append(a)
    return sorted(out, key=lambda a: a["numero"])
