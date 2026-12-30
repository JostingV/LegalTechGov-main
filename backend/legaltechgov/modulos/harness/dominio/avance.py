"""«¿En qué va esta causa?»: avance de la causa en el flujo, explicado en lenguaje llano.

Determinista: lo calcula el código con el flujo BPMN y el catálogo de familias; no llama a ningún
modelo de lenguaje (0 tokens). Lo usa la tarjeta que está sobre el diagrama del módulo 06.

* Grupos, como se ven en el diagrama:
  - «avanzan»: actuaciones en una actividad de un recuadro de etapa (o equivalente a una, como la
    conciliación total del catálogo inferior). Son las que mueven la causa de una etapa a otra.
  - «apoyo»: actuaciones del catálogo inferior (avisos, constancias, oficios, peticiones). Pueden
    ocurrir en cualquier etapa y no la cambian.
  - «sin_ubicar»: actuaciones sin IdGrafoFlujoEstructura: la Función Judicial no indicó a qué
    actividad del flujo pertenecen.
* Cierre: la primera actuación de cierre (archivo, inadmisión, retiro, abandono…) posterior a la
  última que hizo avanzar la causa. Un archivo seguido de más avance (p. ej., revocado en apelación)
  no la cierra.
* Explicación: qué pasó desde el último hito de la etapa anterior (cuántas actuaciones, cuántas
  hicieron avanzar la causa y de qué tipo son las demás) y qué exige el catálogo para entrar en la
  etapa siguiente. Los requisitos se enuncian; no se comprueba aquí si ya se cumplen.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from legaltechgov.modulos.harness.dominio.catalogo import CHECKS, family_of
from legaltechgov.modulos.harness.dominio.etiquetas import nice_label
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel, Step, norm_label


MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")

# Familias que cierran el proceso: frase corta (estado) y frase de la explicación.
CIERRES = {
    "archivo_no_completar": ("se archivó porque no se completó la demanda",
                             "El juez pidió completar la demanda{previo} y, como no se completó, la archivó el {fecha}{art}."),
    "inadmision": ("el juez no admitió la demanda", "El juez no admitió la demanda (inadmisión) el {fecha}{art}."),
    "retiro": ("se archivó porque el actor retiró la demanda", "El actor retiró la demanda y el juez la archivó el {fecha}{art}."),
    "desistimiento": ("el actor desistió del proceso", "El actor desistió del proceso y el juez lo aceptó el {fecha}{art}."),
    "abandono_245": ("se declaró el abandono: nadie impulsó el proceso en seis meses",
                     "Nadie impulsó el proceso durante seis meses y el juez declaró el abandono el {fecha}{art}."),
    "abandono_87": ("se declaró el abandono porque el actor no asistió a la audiencia",
                    "El actor no asistió a la audiencia y el juez declaró el abandono el {fecha}{art}."),
    "transaccion": ("las partes llegaron a una transacción", "Las partes llegaron a una transacción, aprobada el {fecha}{art}."),
    "mediacion": ("las partes llegaron a un acuerdo de mediación", "Las partes llegaron a un acuerdo de mediación el {fecha}{art}."),
    "pago": ("se pagó o se extinguió la obligación", "Se pagó o se extinguió la obligación el {fecha}{art}."),
    "conclusion_ejecucion": ("concluyó la ejecución y se archivó", "Concluyó la ejecución y el proceso se archivó el {fecha}{art}."),
    "fin": ("se declaró concluido el proceso", "El juez declaró concluido el proceso el {fecha}{art}."),
    "archivo_general": ("se envió el proceso al archivo", "El proceso se envió al archivo general el {fecha}."),
    "archivo": ("se archivó el proceso", "El proceso se archivó el {fecha}."),
}
SIN_ARTICULO = {"archivo_general", "archivo"}
ARCHIVO_RE = re.compile(r"^archivo\b")

# Resoluciones que deciden el conflicto sin cerrar el proceso (siguen ejecutoria y ejecución).
RESOLUCIONES = {
    "sentencia_aceptar": ("CON SENTENCIA", "se dictó sentencia que acepta la demanda"),
    "sentencia_negar": ("CON SENTENCIA", "se dictó sentencia que niega la demanda"),
    "sentencia": ("CON SENTENCIA", "se dictó sentencia"),
    "conciliacion": ("CON CONCILIACIÓN", "las partes conciliaron y el juez aprobó el acuerdo"),
    "allanamiento": ("CON ALLANAMIENTO", "el demandado aceptó la demanda (allanamiento)"),
}

# «Desde que …»: el último hito de la etapa anterior.
HITOS = {
    "calificacion": "que se calificó la demanda",
    "completar_demanda": "que el juez pidió completar la demanda",
    "inadmision": "que el juez inadmitió la demanda",
    "citacion": "que se citó al demandado",
    "citacion_fallida": "que no se pudo citar al demandado",
    "calificacion_contestacion": "que se calificó la contestación",
    "convocatoria": "que se convocó a la audiencia",
    "convocatoria_sin_contestacion": "que se convocó a la audiencia",
    "completar_contestacion": "que se pidió completar la contestación",
    "acta_audiencia": "que se realizó la audiencia",
    "sentencia_aceptar": "que se dictó sentencia",
    "sentencia_negar": "que se dictó sentencia",
    "sentencia": "que se dictó sentencia",
    "conciliacion": "que se aprobó la conciliación",
    "ejecutoria": "que la sentencia quedó ejecutoriada",
    "ejecutoria_superior": "que volvió el proceso con la ejecutoria del superior",
}

# Qué es cada actuación de apoyo, en palabras llanas: (patrón sobre el nombre plegado, singular, plural, artículo).
TIPOS = (
    (r"^notificacion", "aviso a las partes", "avisos a las partes", "un"),
    (r"^(?:sentar )?razon", "constancia del secretario", "constancias del secretario", "una"),
    (r"^oficio", "oficio a otra institución", "oficios a otras instituciones", "un"),
    (r"^atender peticion", "petición atendida", "peticiones atendidas", "una"),
    (r"^acta resumen|^acta de audiencia", "acta de audiencia", "actas de audiencia", "un"),
    (r"^acta general", "acta", "actas", "un"),
    (r"convocatoria|nuevo senalamiento|senalamiento de audiencia", "convocatoria a audiencia", "convocatorias a audiencia", "una"),
    (r"apelacion", "recurso de apelación", "recursos de apelación", "un"),
    (r"^desglose", "devolución de documentos", "devoluciones de documentos", "una"),
    (r"^copias certificadas", "entrega de copias certificadas", "entregas de copias certificadas", "una"),
    (r"^recepcion", "recepción del proceso", "recepciones del proceso", "una"),
    (r"^senalamiento de dia y hora", "señalamiento de una diligencia", "señalamientos de diligencias", "un"),
    (r"excusa", "excusa del juez", "excusas del juez", "una"),
    (r"^envio", "envío del proceso", "envíos del proceso", "un"),
    (r"^archivo", "archivo", "archivos", "un"),
)
OTRO = ("trámite", "otros trámites", "otro")


# ── formato ──────────────────────────────────────────────────────────────────────

def _d(iso: str) -> date | None:
    try:
        return date.fromisoformat(str(iso or "")[:10])
    except ValueError:
        return None


def fecha_corta(iso: str) -> str:
    """«2025-09-15» → «15 sep 2025»."""
    d = _d(iso)
    return f"{d.day} {MESES[d.month - 1]} {d.year}" if d else ""


def mes_anio(iso: str) -> str:
    d = _d(iso)
    return f"{MESES[d.month - 1]} {d.year}" if d else ""


def _meses(a: date, b: date) -> int:
    return max(0, (b.year - a.year) * 12 + b.month - a.month - (b.day < a.day))


def lapso(a: str, b: str) -> str:
    """Tiempo entre dos fechas: «4 años y 3 meses», «13 meses», «1 mes», «12 días», «el mismo día»."""
    da, db = _d(a), _d(b)
    if not da or not db:
        return ""
    m = _meses(da, db)
    if m >= 24:
        return f"{m // 12} años" + (f" y {m % 12} mes{'es' if m % 12 > 1 else ''}" if m % 12 else "")
    if m:
        return "1 mes" if m == 1 else f"{m} meses"
    dias = (db - da).days
    return "el mismo día" if dias <= 0 else ("1 día" if dias == 1 else f"{dias} días")


def _hace(iso: str, hoy: date) -> str:
    t = lapso(iso, hoy.isoformat())
    return "hoy" if t in ("", "el mismo día") else f"hace {t}"


def _minus(texto: str) -> str:
    return texto[:1].lower() + texto[1:]


def llano(texto: str) -> str:
    """nice_label con las tildes de «-sión» («Audiencia y decisión»)."""
    return re.sub(r"sion\b", "sión", nice_label(texto))


def _nombre(s: Step) -> str:
    """Nombre registrado de la actuación, en minúsculas de oración."""
    return llano(s.nombre or s.label)


def _lista(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " y " + partes[-1]


def _art(fam: dict) -> str:
    arts = fam.get("articulos") or []
    return arts[0] if arts else ""


# ── clasificación ────────────────────────────────────────────────────────────────

def grupo(s: Step) -> str:
    if s.stage_idx is not None:
        return "avanzan"
    return "apoyo" if s.node_id else "sin_ubicar"


def tipo(s: Step) -> tuple[str, str, str]:
    """(singular, plural, artículo) de lo que es una actuación de apoyo."""
    t = norm_label(s.nombre or s.label)
    return next(((sg, pl, art) for rx, sg, pl, art in TIPOS if re.search(rx, t)), OTRO)


def cierre_de(s: Step) -> str | None:
    """Familia de cierre de la actuación (por su nombre registrado o por su actividad), si cierra el proceso."""
    for fid in (family_of(s.nombre)["id"], s.family["id"]):
        if fid in CIERRES:
            return fid
    return "archivo" if ARCHIVO_RE.search(norm_label(s.nombre)) else None


def resolucion_de(s: Step) -> str | None:
    for fid in (s.family["id"], family_of(s.nombre)["id"]):
        if fid in RESOLUCIONES:
            return fid
    return None


def composicion(steps: list[Step]) -> str:
    """«5 avisos a las partes, 4 oficios a otras instituciones y 1 acta»; una sola: «una constancia del secretario»."""
    if len(steps) == 1:
        sg, _, art = tipo(steps[0])
        return f"{art} {sg}"
    cuenta: Counter = Counter()
    orden: dict[tuple, int] = {}
    for i, s in enumerate(steps):
        t = tipo(s)
        cuenta[t] += 1
        orden.setdefault(t, i)
    partes = [f"{n} {t[0] if n == 1 else t[1]}" for t, n in sorted(cuenta.items(), key=lambda kv: (-kv[1], orden[kv[0]]))]
    return _lista(partes) if partes else ""


# ── etapas ───────────────────────────────────────────────────────────────────────

def nombres_etapas(model: ProcessModel) -> list[str]:
    """Nombre llano de cada etapa. Si dos etapas se llaman igual (1.1 y 1.3 «Calificación»), se toma el
    nombre del catálogo de su primera actividad que empiece igual («Calificación de la demanda»)."""
    base = [llano(re.sub(r"^\s*[\d.]+\s*", "", s.get("label") or "")) for s in model.stages]
    out = []
    for i, nombre in enumerate(base):
        if base.count(nombre) > 1:
            pref = norm_label(nombre)
            fam = next((f for f in (family_of(n["label"]) for n in model.stage_nodes(i))
                        if norm_label(f["nombre"]).startswith(pref) and norm_label(f["nombre"]) != pref), None)
            if fam:
                nombre = fam["nombre"]
        out.append(nombre)
    return out


def _entradas(model: ProcessModel, idx: int) -> list[dict]:
    """Familias decisivas de las actividades por las que el flujo entra en la etapa ``idx``."""
    previas = {n_id for n_id, n in model.nodes.items()
               if model.stage_index.get(n.get("stage")) is not None and model.stage_index[n["stage"]] < idx}
    destino = {n["id"] for n in model.stage_nodes(idx)}
    vistos, fams = set(), []
    for src, targets in model.out.items():
        if src not in previas:
            continue
        for t in targets:
            if t in destino:
                fam = family_of(model.nodes[t]["label"])
                if fam.get("decisiva") and fam["id"] not in vistos:
                    vistos.add(fam["id"])
                    fams.append(fam)
    return fams


def _positivos(fam: dict) -> list[str]:
    """Requisitos que piden que algo conste (no los que piden que algo aún no haya ocurrido)."""
    return [c for c in fam.get("requiere") or [] if c in CHECKS and not c.startswith(("sin_", "no_")) and c != "plazo_apelacion_vigente"]


def _req(check: str) -> dict:
    desc, art = CHECKS[check]
    return {"id": check, "descripcion": desc, "articulo": art}


def requisitos(model: ProcessModel, idx: int | None, nombres: list[str]) -> dict | None:
    """Lo que el catálogo exige para entrar en la etapa ``idx`` (comunes a todas sus entradas o, si no
    hay comunes, por entrada). None si no se puede determinar."""
    if idx is None or not 0 <= idx < len(model.stages):
        return None
    fams = _entradas(model, idx)
    listas = [_positivos(f) for f in fams]
    if not fams or not any(listas):
        return None
    comunes = [c for c in listas[0] if all(c in l for l in listas[1:])]
    opciones = [] if comunes else [{"actividad": f["nombre"], "exige": [_req(c) for c in l]}
                                   for f, l in zip(fams, listas) if l][:4]
    return {"etapa": idx + 1, "codigo": model.stage_num(idx), "nombre": nombres[idx],
            "comunes": [_req(c) for c in comunes], "opciones": opciones}


def _siguiente_etapa(model: ProcessModel, ultimo: Step | None, alcanzada: int | None) -> int | None:
    """Etapa que sigue en el flujo: la menor posterior a la alcanzada entre las sucesoras de la última
    actividad que hizo avanzar la causa (p. ej., de la conciliación se pasa a la ejecución); si no
    hay, la siguiente en orden."""
    n = len(model.stages)
    if alcanzada is None:
        return 0 if n else None
    if ultimo and ultimo.node_id:
        ids = model.label_ids.get(norm_label(model.nodes[ultimo.node_id]["label"]), {ultimo.node_id})
        candidatas = {model.stage_index.get(model.nodes[t].get("stage")) for i in ids for t in model.successors(i)}
        candidatas = {c for c in candidatas if c is not None and c > alcanzada}
        if candidatas:
            return min(candidatas)
    return alcanzada + 1 if alcanzada + 1 < n else None


def _cierres_del_flujo(model: ProcessModel, idx: int) -> list[str]:
    """Actividades de la etapa que el flujo conecta con un evento FIN."""
    return [llano(n["label"]) for n in model.stage_nodes(idx) if model.ends_from(n["id"])]


# ── resumen ──────────────────────────────────────────────────────────────────────

def _item(model: ProcessModel, s: Step, g: str) -> dict:
    out = {"seq": s.seq, "fecha": s.fecha, "nombre": _nombre(s), "nodeId": s.node_id,
           "actividad": llano(s.node_label) if s.node_label else None,
           "etapa": model.stage_num(s.stage_idx)}
    if g != "avanzan":
        out["tipo"] = tipo(s)[0]
    u = (s.raw or {}).get("ubicacion")
    if u:                                   # SATJE no la ubicó: la ubicó ubicacion.py por su nombre
        out["ubicacion"] = {"por": u.get("por"), "corto": u.get("corto"), "nota": u.get("nota")}
    return out


def _actividad(ventana: list[Step], hito: Step | None, primero: Step, ultimo: Step, hoy: date) -> str:
    """Párrafo: actuaciones desde el hito, cuántas hicieron avanzar la causa y qué fueron las demás."""
    n = len(ventana)
    if hito:
        desde = f"Desde {HITOS.get(hito.family['id']) or 'la actuación «' + _nombre(hito) + '»'} ({fecha_corta(hito.fecha)})"
        if not n:
            return f"{desde} no hay más actuaciones. La última es del {fecha_corta(hito.fecha)} ({_hace(hito.fecha, hoy)})."
        t = lapso(hito.fecha, ultimo.fecha)
        frase = f"{desde} hubo {n} actuaci{'ón' if n == 1 else 'ones'}" + (f" en {t}" if t and t != "el mismo día" else " el mismo día" if t else "") + "."
    else:
        t = lapso(primero.fecha, ultimo.fecha)
        frase = (f"La causa tiene {n} actuaci{'ón' if n == 1 else 'ones'}" + (f" en {t}" if t and t != "el mismo día" else "") +
                 f" (desde el {fecha_corta(primero.fecha)}).")
    avanzan = [s for s in ventana if s.stage_idx is not None]
    otras = [s for s in ventana if s.stage_idx is None]
    k = len(avanzan)
    nombres = [f"{_minus(_nombre(s))} ({fecha_corta(s.fecha)})" for s in avanzan[:3]]
    if len(avanzan) > 3:
        nombres.append(f"{len(avanzan) - 3} más")
    if not k:
        frase += " Ninguna hizo avanzar el proceso."
    elif k == n:
        frase += f" {'Hizo' if n == 1 else 'Todas hicieron'} avanzar el proceso: {_lista(nombres)}."
    else:
        cuantas = ("una" if k == 1 else str(k)) if k * 2 >= n else ("solo una" if k == 1 else f"solo {k}")
        frase += f" {cuantas[:1].upper() + cuantas[1:]} hi{'zo' if k == 1 else 'cieron'} avanzar el proceso: {_lista(nombres)}."
    if otras:
        m = len(otras)
        sujeto = ("La otra fue" if m == 1 else f"Las otras {m} fueron") if k else ("Fue" if m == 1 else "Fueron")
        frase += f" {sujeto} {composicion(otras)}, que no cambia{'' if m == 1 else 'n'} de etapa."
    frase += f" La última actuación es del {fecha_corta(ultimo.fecha)} ({_hace(ultimo.fecha, hoy)})."
    return frase


def resumen(model: ProcessModel, steps: list[Step], hoy: date) -> dict:
    total = len(model.stages)
    nombres = nombres_etapas(model)
    grupos: dict[str, list[dict]] = {"avanzan": [], "apoyo": [], "sin_ubicar": []}
    for s in steps:
        g = grupo(s)
        grupos[g].append(_item(model, s, g))
    base = {"total": len(steps), "etapas_total": total, "grupos": grupos,
            "actividades": {g: len({i["nodeId"] for i in grupos[g] if i["nodeId"]}) for g in grupos},
            "ubicadas": sorted((i for g in ("avanzan", "apoyo") for i in grupos[g] if i.get("ubicacion")), key=lambda i: i["seq"])}
    if not steps:
        return base | {"estado": {"clave": "sin_actuaciones", "titulo": "SIN ACTUACIONES", "detalle": "", "nota": ""},
                       "etapas": [{"numero": i + 1, "codigo": model.stage_num(i), "nombre": nombres[i], "estado": "pendiente",
                                   "desde": None} for i in range(total)],
                       "explicacion": None}

    # Última actuación que hizo avanzar la causa (sin contar las de cierre) y cierre posterior.
    adv = [i for i, s in enumerate(steps) if s.stage_idx is not None and not cierre_de(s)]
    ultimo_i = adv[-1] if adv else -1
    cierre_i = next((i for i in range(ultimo_i + 1, len(steps)) if cierre_de(steps[i])), None)
    cierre = steps[cierre_i] if cierre_i is not None else None
    limite = cierre_i if cierre is not None else len(steps) - 1
    alcanzadas = [s.stage_idx for s in steps[:limite + 1] if s.stage_idx is not None]
    alcanzada = max(alcanzadas) if alcanzadas else None
    visitadas = set(alcanzadas)
    desde = {}
    for s in steps[:limite + 1]:
        if s.stage_idx is not None:
            desde.setdefault(s.stage_idx, s.fecha)

    etapa_txt = (f"etapa {alcanzada + 1} de {total}: {nombres[alcanzada]}" if alcanzada is not None
                 else "aún no entra en las etapas del flujo")
    parrafos: list[str] = []
    req = None
    if cierre is not None:
        fid = cierre_de(cierre)
        fam = family_of(cierre.nombre) if family_of(cierre.nombre)["id"] == fid else cierre.family
        art = "" if fid in SIN_ARTICULO else _art(fam)
        corto, largo = CIERRES[fid]
        previo = next((s for s in reversed(steps[:cierre_i]) if s.family["id"] == "completar_demanda"), None)
        parrafos.append(largo.format(fecha=fecha_corta(cierre.fecha), art=f" ({art} COGEP)" if art else "",
                                     previo=f" ({fecha_corta(previo.fecha)})" if previo else ""))
        despues = steps[cierre_i + 1:]
        cola = "Ahí terminó el proceso."
        if len(despues) == 1:
            cola += f" Lo que vino después ({composicion(despues)}) es un trámite de cierre: no lo reabre."
        elif despues:
            cola += f" Lo que vino después ({composicion(despues)}) son trámites de cierre: no lo reabren."
        parrafos.append(cola)
        k = alcanzada + 1 if alcanzada is not None else 0
        titulo = f"TERMINÓ EN LA ETAPA {k} DE {total}" if k else "TERMINÓ AL INICIO"
        detalle = corto + (f" ({art} COGEP · {mes_anio(cierre.fecha)})" if art else f" ({mes_anio(cierre.fecha)})")
        if k < total:
            no_rec = (f"La etapa {total} no se recorrió" if k + 1 == total else f"Las etapas {k + 1} a {total} no se recorrieron")
            no_rec += ": el proceso terminó antes."
        else:
            no_rec = None
        estado = {"clave": "terminada", "titulo": titulo, "detalle": detalle, "nota": "", "no_recorridas": no_rec,
                  "cierre": {"seq": cierre.seq, "fecha": cierre.fecha, "nombre": _nombre(cierre), "nodeId": cierre.node_id,
                             "motivo": corto, "articulo": art or None}}
        pregunta = "¿Por qué terminó?"
    else:
        res = [(i, resolucion_de(s)) for i, s in enumerate(steps) if resolucion_de(s)]
        ultimo = steps[ultimo_i] if ultimo_i >= 0 else None
        if res:
            ri, rid = res[-1]
            rs = steps[ri]
            titulo = RESOLUCIONES[rid][0]
            frase = f"Ya {RESOLUCIONES[rid][1]} ({fecha_corta(rs.fecha)})"
            eje = next((s for s in steps[ri + 1:] if s.family["id"] in ("ejecutoria", "ejecutoria_superior")), None)
            ini = next((s for s in steps[ri + 1:] if s.family["id"] == "inicio_ejecucion"), None)
            extras = []
            if eje:
                extras.append(f"quedó ejecutoriada ({fecha_corta(eje.fecha)})")
            if ini:
                extras.append(f"la ejecución inició el {fecha_corta(ini.fecha)}")
            parrafos.append(frase + ("; " + _lista(extras) if extras else "") + ".")
            estado_nota = f"{'sentencia' if rid.startswith('sentencia') else RESOLUCIONES[rid][0][4:].lower()} del {fecha_corta(rs.fecha)} · no consta ninguna actuación que cierre el proceso"
            clave, pregunta = "resuelta", "¿Qué falta?"
        else:
            titulo, clave, pregunta = "SIGUE ABIERTA", "abierta", "¿Por qué no avanza?"
            estado_nota = "no consta ninguna actuación que la termine"
        # Un cierre anterior que no cerró la causa (p. ej., archivo revocado en apelación).
        previo = next((i for i in range(ultimo_i - 1, -1, -1) if cierre_de(steps[i])), None) if ultimo_i > 0 else None
        if previo is not None:
            ps = steps[previo]
            sigue_i = next((i for i in range(previo + 1, len(steps))
                            if steps[i].stage_idx is not None and not cierre_de(steps[i])), None)
            if sigue_i is not None:
                sigue = steps[sigue_i]
                apelo = any(s.family["id"] == "apelacion" for s in steps[previo + 1:sigue_i])
                parrafos.append(f"El {fecha_corta(ps.fecha)} {CIERRES[cierre_de(ps)][0]}, pero eso no cerró la causa: "
                                f"{'hubo un recurso de apelación y ' if apelo else ''}el proceso continuó con "
                                f"{_minus(_nombre(sigue))} ({fecha_corta(sigue.fecha)}).")
        # Actuaciones desde el último hito de la etapa anterior.
        hito_i = max((i for i, s in enumerate(steps) if s.stage_idx is not None and alcanzada is not None
                      and s.stage_idx < alcanzada), default=None)
        ventana = steps[hito_i + 1:] if hito_i is not None else steps
        parrafos.append(_actividad(ventana, steps[hito_i] if hito_i is not None else None, steps[0], steps[-1], hoy))
        siguiente = _siguiente_etapa(model, ultimo, alcanzada)
        if siguiente is None and alcanzada is not None:
            fin = _cierres_del_flujo(model, alcanzada)
            parrafos.append("Es la última etapa del flujo" +
                            (f": la cierra «{_lista(fin)}», que aún no consta." if 0 < len(fin) <= 2 else "; aún no consta la actuación que la cierra."))
        req = requisitos(model, siguiente, nombres)
        estado = {"clave": clave, "titulo": titulo, "detalle": etapa_txt, "nota": estado_nota, "no_recorridas": None, "cierre": None}

    etapas = []
    for i in range(total):
        if cierre is not None:
            st = "hecha" if i in visitadas else ("saltada" if alcanzada is not None and i < alcanzada else "no_recorrida")
            if i == alcanzada:
                st = "fin"
        else:
            st = ("actual" if i == alcanzada else "hecha" if i in visitadas else
                  "saltada" if alcanzada is not None and i < alcanzada else "pendiente")
        etapas.append({"numero": i + 1, "codigo": model.stage_num(i), "nombre": nombres[i], "estado": st, "desde": desde.get(i)})

    return base | {"estado": estado, "etapas": etapas,
                   "explicacion": {"pregunta": pregunta, "parrafos": parrafos, "requisitos": req}}
