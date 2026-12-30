"""Contexto de la causa en el punto de decisión y carga que se envía al modelo.

Regla de corte: solo entra lo que antecede a la decisión. En Verificar (``validacion``) eso es
``sc["state"]`` (actuaciones anteriores al corte y documentos fechados hasta la decisión real); las
actuaciones ocultas, sus textos y sus documentos nunca se leen aquí. En Continuar entran también las
actuaciones especuladas de la ruta, con su señal mínima o con la providencia generada que el juez aceptó.

La carga se arma con campos permitidos (nunca el usuario que registró la actuación —Login— ni el estado
de la causa de la cabecera, que revela su desenlace) y pasa entera por el seudonimizador antes de salir.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from legaltechgov.modulos.harness.dominio.etiquetas import juicio_fmt
from legaltechgov.modulos.harness.dominio.fechas import find_dates, fold
from legaltechgov.modulos.harness.dominio.ranking import CaseState, months_between
from legaltechgov.modulos.harness.dominio.seudonimos import Seudonimos


ANSWER_TERMS = ((r"ninez|adolescencia", 10, "Art. 333"), (r"sumario", 15, "Art. 333"), (r"ordinario", 30, "Art. 291"))
TEXTO_MAX = 15000           # caracteres por antecedente
ANTECEDENTES_INICIALES = 2   # los primeros con texto (calificación…) van completos
ANTECEDENTES_FINALES = 10    # y los últimos; los del medio, solo fecha, tipo y actividad
EJEMPLOS = 2
EJEMPLO_MAX = 6000


def add_business_days(deps, start: date, n: int) -> date:
    a = datetime.combine(start, datetime.min.time())
    cur = start
    for _ in range(n * 3 + 30):
        cur += timedelta(days=1)
        if deps.business_days(a, datetime.combine(cur, datetime.min.time())) >= n:
            return cur
    return cur


def hearing_call(st: CaseState) -> dict | None:
    """Fecha y hora de la audiencia única señaladas en la última convocatoria anterior al corte."""
    calls = [s for s in st.steps if s.family["id"] == "convocatoria" or re.search(r"convoca", fold(s.nombre))]
    for step in reversed(calls):
        # En una convocatoria la única fecha futura respecto de su propia emisión es la de la audiencia.
        for d in find_dates(st.texts.get(step.seq, "")):
            if d["fecha"] > step.fecha[:10] and d.get("rol") != "referencia_normativa":
                return {"fecha": d["fecha"], "hora": d.get("hora"), "seq": step.seq}
    return None


def citation_context(sc: dict, partes: dict, answer: dict | None, docs: list[dict] | None = None) -> dict | None:
    """Última citación realizada antes del corte y término para contestar según el procedimiento."""
    acts = [d["citacion"] for d in (sc["state"].docs if docs is None else docs) if d.get("citacion") and d["citacion"].get("fecha")]
    if not acts:
        return None
    cit = max(acts, key=lambda c: c["fecha"])
    out = dict(cit)
    kind = fold(f"{partes.get('procedimiento') or ''} {partes.get('materia') or ''} {sc['model'].nombre or ''}")
    term = next(((days, art) for rx, days, art in ANSWER_TERMS if re.search(rx, kind)), None)
    if term:
        due = add_business_days(sc["deps"], date.fromisoformat(cit["fecha"]), term[0])
        out.update(termino_contestacion=term[0], articulo_termino=term[1], vence=due.isoformat(),
                   vencido=sc["reference"] > due)
        filed = (answer or {}).get("fecha_recepcion")
        out["contestacion_en_termino"] = (filed <= due.isoformat()) if filed else None
    return out


def docs_previos(sc: dict) -> list[dict]:
    """Documentos que anteceden a la decisión, con criterio estricto en Verificar: vinculados a una actuación
    anterior al corte o, sin vínculo, fechados antes del día de la decisión real (nunca ese mismo día)."""
    st: CaseState = sc["state"]
    if not sc.get("hidden"):
        return st.docs
    seqs = {s.seq for s in st.steps}
    ref = sc["reference"].isoformat()
    out = []
    for d in st.docs:
        when = (d.get("fecha_pronunciamiento") or d.get("fecha_nombre_archivo") or {}).get("fecha") or "9999"
        link = (d.get("actuacion_vinculada") or {}).get("seq")
        if link in seqs or (link is None and (d.get("demanda") or when < ref)) \
                or (d["tipo_documental"] == "boleta_citacion" and when < ref):
            out.append(d)
    return out


def contexto(sc: dict, option: dict, *, estricto: bool = False) -> dict:
    """Hechos de la causa antes de la decisión (los usan la señal mínima, la carga y la comparación).

    ``estricto``: solo los documentos de ``docs_previos`` (lo que se envía al modelo en Verificar)."""
    st: CaseState = sc["state"]
    docs = sc["docs"]
    previos = docs_previos(sc) if estricto else st.docs
    final = st.final_resolution()
    eje = st.last("ejecutoria", "ejecutoria_superior")
    useful = [s for s in st.steps if s.tipo.upper().startswith(("AUTO", "RESOLUCION", "SENTENCIA"))]
    last_useful = max(useful, key=lambda s: (s.fecha, s.seq)) if useful else None
    inact = None
    for s in reversed(st.steps):
        text = st.texts.get(s.seq, "")
        if re.search(r"han\s+transcurrido\s+(?:mas|m[aá]s)\s+de\s+(?:6|seis)\s+meses", fold(text)):
            inact = s
            break
    partes = docs.get("partes", {})
    actas = [d for d in previos if d.get("acta_resumen")]
    acta = max(actas, key=lambda d: (d.get("acta_resumen") or {}).get("fecha") or "")["acta_resumen"] if actas else None
    # La sentencia resume la petición inicial: la demanda más antigua que no sea aclaración o complemento.
    claims = sorted((d["demanda"] for d in previos if d.get("demanda")),
                    key=lambda c: (c.get("complemento", False), c.get("fecha_recepcion") or "9999"))
    dem = claims[0] if claims else None
    answers = sorted((d["contestacion"] for d in previos if d.get("contestacion")),
                     key=lambda c: c.get("fecha_recepcion") or "9999")
    citation = citation_context(sc, partes, answers[0] if answers else None, previos)
    hearing = hearing_call(st)
    failed = [d["citacion_fallida"] for d in previos if (d.get("citacion_fallida") or {}).get("fecha")]
    return {"acta": acta, "demanda": dem, "contestacion": answers[0] if answers else None, "citacion": citation,
            "audiencia_convocada": hearing, "citacion_fallida": max(failed, key=lambda c: c["fecha"]) if failed else None,
            "procedimiento": partes.get("procedimiento") or sc["model"].nombre, "juicio": sc["number"],
            "judicatura": docs.get("judicatura"), "ciudad": docs.get("ciudad"),
            "fecha": sc["reference"], "actor": partes.get("actor"), "demandado": partes.get("demandado"),
            "materia": partes.get("materia"), "asunto": partes.get("asunto"),
            "final": {"seq": final.seq, "fecha": final.fecha, "nombre": final.nombre, "familia": final.family["id"]} if final else None,
            "texto_resolucion": st.texts.get(final.seq, "") if final else "",
            "ejecutoria": {"fecha": eje.fecha, "seq": eje.seq} if eje else None,
            "ultima_util": {"fecha": last_useful.fecha, "seq": last_useful.seq} if last_useful else None,
            "razon_inactividad": {"fecha": inact.fecha, "seq": inact.seq} if inact else None,
            "meses_inactividad": months_between(date.fromisoformat(last_useful.fecha), sc["reference"]) if last_useful else None}


# ── Carga para el modelo ─────────────────────────────────────────────────────────

def _recorte(texto: str, limite: int) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= limite else texto[:limite].rsplit(" ", 1)[0] + " [… texto recortado]"


def antecedentes(sc: dict) -> list[dict]:
    """Actuaciones anteriores a la decisión, en orden, con su texto cuando lo hay."""
    st: CaseState = sc["state"]
    con_texto = [s.seq for s in st.steps if (sc["texts"].get(s.seq) or ("", ""))[0].strip()]
    completos = set(con_texto[:ANTECEDENTES_INICIALES] + con_texto[-ANTECEDENTES_FINALES:])
    out = []
    for i, s in enumerate(st.steps, 1):
        texto, fuente = sc["texts"].get(s.seq) or ("", "")
        item = {"n": i, "fecha": s.fecha[:10], "tipo": s.tipo, "actividad": s.nombre}
        if s.raw.get("_hipotetica"):
            item["especulada"] = True
        if texto.strip() and s.seq in completos:
            item["texto"] = _recorte(texto, TEXTO_MAX)
            item["fuente"] = _fuente(fuente)
        elif texto.strip():
            item["texto"] = None
            item["nota"] = "texto omitido por extensión (consta en el expediente)"
        out.append(item)
    return out


def _fuente(fuente: str) -> str:
    """Origen del texto sin nombres de archivo (pueden traer datos de las partes)."""
    f = fold(fuente or "")
    if "satje" in f or "providencia" in f and "texto" in f:
        return "texto de la providencia (SATJE)"
    if "expediente electronico" in f:
        return "expediente electrónico (SATJE)"
    if "senal" in f:
        return "señal de la actuación especulada"
    if "generada" in f:
        return "providencia generada y aceptada por el juez"
    return "documento PDF de la causa"


def _limpiar_hechos(h: dict) -> dict:
    out = {}
    for k, v in h.items():
        if k in ("texto_resolucion", "fecha") or v in (None, "", [], {}):
            continue
        if isinstance(v, dict):
            v = {kk: vv for kk, vv in v.items() if vv not in (None, "", [], {}) and kk not in ("seq", "archivo", "fuente")}
        out[k] = v
    return out


def carga(sc: dict, option: dict, *, clase: str, normas: list[dict], ejemplos: list[dict], hechos: dict) -> dict:
    """Todo lo que verá el modelo, antes de seudonimizar."""
    tarea = {"actividad": option["actividad"], "naturaleza": option.get("familia_nombre"), "clase": clase,
             "tipo_providencia": option.get("tipo_providencia"),
             "emite": "secretaría" if option.get("emisor") == "secretario" else "juez",
             "fecha": sc["reference"].isoformat(),
             "precondiciones": [{"descripcion": c.get("descripcion"), "articulo": c.get("articulo"),
                                 "cumple": {True: "sí", False: "no", None: "no verificable"}.get(c.get("cumple"))}
                                for c in option.get("precondiciones") or []]}
    if option.get("grupo") == "fin" and option.get("conclusion"):
        tarea["conclusion"] = {k: option["conclusion"].get(k) for k in ("actividad", "familia_nombre", "fecha")}
        tarea["nota"] = "Auto que declara concluido el proceso y dispone su archivo."
    causa = {"juicio": juicio_fmt(sc["number"]), "procedimiento": hechos.get("procedimiento"),
             "materia": hechos.get("materia"), "asunto": hechos.get("asunto"),
             "judicatura": hechos.get("judicatura"), "ciudad": hechos.get("ciudad"),
             "actor": hechos.get("actor"), "demandado": hechos.get("demandado")}
    return {"tarea": tarea,
            "expediente": {"causa": {k: v for k, v in causa.items() if v},
                           "hechos": _limpiar_hechos({k: v for k, v in hechos.items() if k not in causa}),
                           "antecedentes": antecedentes(sc)},
            "normas": [{"articulo": n["articulo"], "titulo": n["titulo"], "texto": n["texto"],
                        **({"notas": n["notas"]} if n.get("notas") else {})} for n in normas],
            "ejemplos": ejemplos}


def seudonimizar(c: dict) -> tuple[dict, Seudonimos]:
    """Reemplaza los datos personales de la tarea y el expediente (los ejemplos ya vienen anonimizados)."""
    s = Seudonimos()
    # Actor y demandado de la cabecera son nombres por definición: se registran completos antes que nada,
    # para que la forma de los escritos («Martha Fabiola Saquicela») no deje fuera un apellido («Jara»).
    causa = (c.get("expediente") or {}).get("causa") or {}
    for campo in ("actor", "demandado"):
        for parte in re.split(r"\s*[;,/]\s*|\s+[yY]\s+", causa.get(campo) or ""):
            if len(re.findall(r"\w{2,}", parte)) >= 2:
                s.persona(parte)
    textos = list(_cadenas({"tarea": c["tarea"], "expediente": c["expediente"]}))
    s.aprender(textos)
    salida = dict(c)
    salida["tarea"] = _mapear(c["tarea"], s.aplicar)
    salida["expediente"] = _mapear(c["expediente"], s.aplicar)
    return salida, s


def _cadenas(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _cadenas(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _cadenas(v)


def _mapear(obj, fn):
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, dict):
        return {k: _mapear(v, fn) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_mapear(v, fn) for v in obj]
    return obj


def ejemplos(textos_por_familia: dict[str, list[tuple[str, str]]], numero: str, familia: str, tipo: str,
             familias_del_tipo: list[str]) -> list[dict]:
    """Providencias reales del mismo tipo de OTRAS causas, anonimizadas (N.N.), elegidas de forma determinista:
    las de extensión más cercana a la mediana, primero de la misma familia y, si faltan, del mismo tipo."""
    def elegir(pares):
        pares = [(c, t) for c, t in pares if c != numero and t and len(t.strip()) > 200]
        if not pares:
            return []
        largos = sorted(len(t) for _, t in pares)
        mediana = largos[len(largos) // 2]
        return sorted(pares, key=lambda p: (abs(len(p[1]) - mediana), p[0]))
    elegidos = elegir(textos_por_familia.get(familia, []))
    if len(elegidos) < EJEMPLOS:
        otros = [p for f in familias_del_tipo if f != familia for p in textos_por_familia.get(f, [])]
        elegidos += [p for p in elegir(otros) if p not in elegidos]
    out, causas = [], set()
    for c, t in elegidos:
        if c in causas:
            continue                       # a lo sumo un ejemplo por causa
        causas.add(c)
        s = Seudonimos(generico=True)
        s.aprender([t])
        out.append({"tipo": tipo, "texto": _recorte(s.aplicar(t), EJEMPLO_MAX)})
        if len(out) >= EJEMPLOS:
            break
    return out
