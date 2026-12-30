"""Verificación de la providencia generada: la hace el código, no el modelo.

1. Artículos citados: los que el modelo declara y los que aparecen en el texto. De cada uno se dice si
   existe en el índice oficial del COGEP, si estaba entre los textos entregados y si fue reformado
   después de la fecha de la actuación. Las citas de otras leyes se listan aparte (no verificables).
2. Elementos exigidos según la clase de documento (art. 90 para autos; art. 95 más el art. 90 num. 7
   para sentencias; razones, actas y oficios según la práctica de las secretarías): cada uno se marca
   presente, con datos por completar (corchetes) o ausente, con el fragmento que lo evidencia.
3. Datos faltantes: todo lo que quedó entre [corchetes].
4. Seudónimos que el modelo escribió y que no corresponden a ningún dato de la causa.
"""

from __future__ import annotations

import re

from legaltechgov.modulos.harness.dominio import norma
from legaltechgov.modulos.harness.dominio.documentos import citations
from legaltechgov.modulos.harness.dominio.fechas import find_dates, fold


CORCHETE_RE = re.compile(r"\[[^\[\]\n]{1,120}\]")
CITA_RE = re.compile(r"\bart(?:[ií]culo|\.|s\.|[ií]culos)\s*\d+", re.I)

PRESENTE, FALTAN, AUSENTE = "presente", "faltan_datos", "ausente"
VALOR = {PRESENTE: 1.0, FALTAN: 0.5, AUSENTE: 0.0}

_JUZGADOR = r"\b(?:juez|jueza|juzgador[a]?|unidad judicial|juzgado|tribunal)\b"
_PARTES = r"\b(?:persona_\d+|actor[a]?|accionante|demandad[oa]|accionad[oa]|parte actora|parte demandada|ejecutad[oa]|requirente)\b"
_ANTECEDENTES = r"\b(?:antecedente|vistos|en lo principal|por cuanto|consta|agregu|atento|revisad|mediante escrito|presentad[oa]|comparec)"
_MOTIVACION = r"\b(?:por cuanto|en virtud|considerando|conforme|de conformidad|toda vez|por lo expuesto|motiv|en aplicacion|al amparo)"
_DECISION = (r"\b(?:dispongo|se dispone|dispone|resuelv\w*|ordeno|se ordena|declar\w*|acept\w*|rechaz\w*|tengase|agreguese|convoc\w*|"
             r"califica\w*|admit\w*|inadmit\w*|aprueb\w*|aprob\w*|se concede|notifiquese|archiv\w*)")
_FIRMA_JUEZ = r"(?:juez|jueza|juzgador|persona_\d+|\[(?:nombre|firma)[^\]]*\])"
_FIRMA_SECRETARIA = r"(?:secretari[oa]|actuari[oa]|\[(?:nombre|firma)[^\]]*secretari[^\]]*\])"


def _buscar(rx: str, texto: str, original: str | None = None) -> str | None:
    """Fragmento alrededor de la coincidencia. Se busca en ``texto`` (plegado) y, si se da, se corta de
    ``original``: ``fold`` conserva la longitud, así la evidencia se muestra con sus mayúsculas y tildes."""
    m = re.search(rx, texto)
    if not m:
        return None
    a, b = max(0, m.start() - 50), min(len(texto), m.end() + 50)
    fuente = original if original is not None and len(original) == len(texto) else texto
    return fuente[a:b]


def _item(id_: str, descripcion: str, fuente: str, estado: str, evidencia: str | None = None) -> dict:
    return {"id": id_, "descripcion": descripcion, "fuente": fuente, "estado": estado, "valor": VALOR[estado],
            "evidencia": re.sub(r"\s+", " ", evidencia).strip() if evidencia else None}


def elementos(documento: str, clase: str) -> list[dict]:
    """Checklist de los elementos exigidos, marcado por expresiones sobre el texto (sin tildes ni mayúsculas)."""
    doc = documento or ""
    f = fold(doc)
    cabeza, pie = f[:700], f[-400:]
    fechas = [d for d in find_dates(doc[:700]) if d.get("rol") != "referencia_normativa"]

    def presencia(rx, texto=f):
        ev = _buscar(rx, texto, doc)
        return (PRESENTE, ev) if ev else (AUSENTE, None)

    def fecha_lugar():
        lugar = re.search(r"\b(?:unidad judicial|juzgado|tribunal|corte)\b", cabeza) or re.search(r"[a-z]+,\s+(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|\d)", cabeza)
        if fechas and lugar:
            return PRESENTE, doc[:200]
        if re.search(r"\[(?:fecha|ciudad|lugar|judicatura)[^\]]*\]", cabeza):
            return FALTAN, doc[:200]
        return AUSENTE, None

    def firma(rx):
        if re.search(r"\[(?:nombre|firma)[^\]]*\]", pie):
            return FALTAN, doc[-160:]
        return (PRESENTE, doc[-160:]) if re.search(rx, pie) else (AUSENTE, None)

    def motivacion():
        if CITA_RE.search(doc) and re.search(_MOTIVACION, f):
            return PRESENTE, _buscar(_MOTIVACION, f, doc)
        if CITA_RE.search(doc) or re.search(_MOTIVACION, f):
            return FALTAN, _buscar(_MOTIVACION, f, doc) or _buscar(r"\bart", f, doc)
        return AUSENTE, None

    items: list[tuple] = []
    if clase == "sentencia":
        dem, defensa = re.search(r"\bdemanda", f), re.search(r"\b(?:contest|excepcion|defensa|rebeldia|no comparec)", f)
        items = [
            ("juzgador", "Mención del juzgador que la pronuncia", "Art. 95 num. 1", *presencia(_JUZGADOR)),
            ("fecha_lugar", "Fecha y lugar de emisión", "Art. 95 num. 2", *fecha_lugar()),
            ("partes", "Identificación de las partes", "Art. 95 num. 3", *presencia(_PARTES)),
            ("hechos", "Hechos de la demanda y de la defensa", "Art. 95 num. 4",
             PRESENTE if dem and defensa else FALTAN if dem or defensa else AUSENTE, _buscar(r"\bdemanda", f, doc)),
            ("excepciones", "Decisión sobre las excepciones", "Art. 95 num. 5", *presencia(r"\bexcepci")),
            ("hechos_probados", "Relación de los hechos probados", "Art. 95 num. 6", *presencia(r"\b(?:prueba|probad|acredit|valoraci)")),
            ("motivacion", "Motivación", "Art. 95 num. 7", *motivacion()),
            ("decision", "Decisión sobre el fondo", "Art. 95 num. 8",
             *presencia(r"\b(?:administrando justicia|se acepta|se rechaza|con lugar|sin lugar|se declara|se aprueba|aceptar|rechazar)")),
            ("costas", "Indemnizaciones, intereses y costas", "Art. 95 num. 9", *presencia(r"\b(?:costas|indemniz|interes|honorario)")),
            ("firma", "Firma del juzgador", "Art. 90 num. 7", *firma(_FIRMA_JUEZ)),
        ]
    elif clase == "razon":
        items = [
            ("razon", "Encabezado de razón y certificación", "Práctica de secretaría",
             *presencia(r"\b(?:razon|siento|certifico|sentar)")),
            ("fecha", "Fecha de la razón", "Práctica de secretaría",
             *((PRESENTE, doc[:200]) if find_dates(doc) else (FALTAN, None) if re.search(r"\[fecha", f) else (AUSENTE, None))),
            ("actuacion", "Actuación a la que se refiere", "Práctica de secretaría",
             *presencia(r"\b(?:providencia|auto|sentencia|resolucion|notific|citaci|ejecutori|proceso|causa|juicio)")),
            ("firma", "Firma de la secretaria o el secretario", "Art. 90 num. 7 (por analogía)", *firma(_FIRMA_SECRETARIA)),
        ]
    elif clase == "acta":
        items = [
            ("lugar_fecha_hora", "Lugar, fecha y hora de la audiencia", "Art. 79",
             PRESENTE if fechas and re.search(r"\d{1,2}\s*(?:h|:)\s*\d{2}|horas", f) else FALTAN if fechas or re.search(r"\[(?:hora|fecha)", f) else AUSENTE,
             doc[:200]),
            ("juzgador", "Juzgador que la dirige", "Art. 79", *presencia(_JUZGADOR)),
            ("comparecientes", "Comparecientes", "Art. 79",
             *presencia(r"\b(?:comparec|presente|asiste|parte actora|parte demandada|abogad|defensa tecnica|persona_\d+)")),
            ("desarrollo", "Desarrollo de la audiencia", "Art. 79",
             *presencia(r"\b(?:audiencia|instal|fase|alegat|prueba|concilia|saneamiento)")),
            ("decision", "Decisión anunciada o acuerdo", "Art. 79", *presencia(_DECISION)),
            ("firma", "Firmas", "Art. 90 num. 7 (por analogía)", *firma(r"(?:juez|jueza|secretari[oa]|persona_\d+)")),
        ]
    elif clase == "oficio":
        items = [
            ("numero", "Número de oficio", "Práctica de secretaría", *presencia(r"\boficio\s*(?:n[o°º.]|nro|no\.|#)")),
            ("fecha_lugar", "Lugar y fecha", "Práctica de secretaría", *fecha_lugar()),
            ("destinatario", "Destinatario", "Práctica de secretaría",
             *presencia(r"\b(?:senor|senora|senores|director|directora|jefe|gerente|registrador|a:|para:)")),
            ("requerimiento", "Lo que se comunica o solicita, con la referencia del juicio", "Práctica de secretaría",
             *presencia(r"\b(?:solicit|dispuesto|ordenado|requier|comunic|remit|a fin de)")),
            ("firma", "Firma", "Práctica de secretaría", *firma(r"(?:secretari[oa]|juez|jueza|atentamente|persona_\d+)")),
        ]
    else:   # auto
        items = [
            ("juzgador", "Mención del juzgador que la pronuncia", "Art. 90 num. 1", *presencia(_JUZGADOR)),
            ("fecha_lugar", "Fecha y lugar de emisión", "Art. 90 num. 2", *fecha_lugar()),
            ("partes", "Identificación de las partes", "Art. 90 num. 3", *presencia(_PARTES)),
            ("antecedentes", "Enunciación resumida de los antecedentes de hecho", "Art. 90 num. 4", *presencia(_ANTECEDENTES)),
            ("motivacion", "Motivación de la decisión", "Art. 90 num. 5", *motivacion()),
            ("decision", "Decisión adoptada con precisión de lo que se ordena", "Art. 90 num. 6", *presencia(_DECISION)),
            ("firma", "Firma del juzgador", "Art. 90 num. 7", *firma(_FIRMA_JUEZ)),
        ]
    return [_item(i, d, fu, e, ev if isinstance(ev, str) else None) for i, d, fu, e, ev in items]


def articulos(documento: str, declarados: list[dict], entregados: list[dict], index, fecha) -> dict:
    """Citas del texto y de la respuesta, contrastadas con el índice oficial y con los artículos entregados."""
    por_num = {a["numero"]: a for a in entregados}
    vistos: dict[int, dict] = {}
    otras = []
    for c in citations([documento or ""], index):
        if c["ley"] in ("COGEP", "Sin ley explícita"):
            vistos.setdefault(c["numero"], {"numero": c["numero"], "en_texto": True, "declarado": False})
        else:
            otras.append({"articulo": c["articulo"], "ley": c["ley"]})
    for d in declarados or []:
        n = norma.numero(d.get("articulo"))
        if n is not None:
            v = vistos.setdefault(n, {"numero": n, "en_texto": False, "declarado": True})
            v["declarado"] = True
            v["motivo"] = d.get("motivo") or v.get("motivo")
    filas = []
    for n in sorted(vistos):
        v = vistos[n]
        existe = index.get(n) is not None if index is not None else None
        entregado = n in por_num
        texto = por_num.get(n) or (norma.articulo(index, n) if existe else None)
        reformas = norma.reformas_posteriores(texto, fecha) if texto else []
        avisos = []
        if existe is False:
            avisos.append("No existe en el índice oficial del COGEP.")
        elif not entregado:
            avisos.append("Existe, pero no estaba entre los artículos entregados para esta actuación.")
        if reformas:
            avisos.append("Reformado el " + ", ".join(reformas) + ", después de la fecha de la actuación: el texto vigente al dictarla pudo ser otro.")
        if v["declarado"] and not v["en_texto"]:
            avisos.append("Declarado por el modelo, pero no aparece citado en el texto.")
        filas.append({"articulo": f"Art. {n}", "numero": n, "titulo": (texto or {}).get("titulo"), "motivo": v.get("motivo"),
                      "existe": existe, "entregado": entregado, "en_texto": v["en_texto"], "declarado": v["declarado"],
                      "valido": bool(existe and entregado), "reformas_posteriores": reformas,
                      "pagina": (texto or {}).get("pagina"), "avisos": avisos})
    validos = sum(1 for f in filas if f["valido"])
    return {"citados": filas, "otras_leyes": otras, "validos": validos, "total": len(filas),
            "fraccion": round(validos / len(filas), 4) if filas else None}


def corchetes(documento: str) -> list[str]:
    vistos, out = set(), []
    for m in CORCHETE_RE.finditer(documento or ""):
        if m.group(0) not in vistos:
            vistos.add(m.group(0))
            out.append(m.group(0))
    return out
