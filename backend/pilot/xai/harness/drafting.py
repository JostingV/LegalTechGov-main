"""Redacción determinista de la providencia: plantillas por familia procesal con datos de la causa.

Las plantillas reproducen la estructura de las providencias ecuatorianas (encabezado con
número de juicio, judicatura, ciudad y fecha; cuerpo; disposición; cierre) y solo insertan
hechos verificados en los antecedentes y citas literales del texto oficial del COGEP.
Los nombres de funcionarios no se insertan: la firma queda como espacio para el juzgador.
"""

from __future__ import annotations

import re
from datetime import date

from .catalog import family_of
from .dates import fold

AVISO = ("Borrador generado por el Harness XAI (demostración académica). No constituye actuación judicial "
         "ni sustituye la decisión del juzgador: requiere revisión, motivación adicional y firma.")
WEEKDAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre"]


def fecha_larga(d: date | str | None, weekday: bool = True) -> str:
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    if not d:
        return "[fecha]"
    return (f"{WEEKDAYS[d.weekday()]} " if weekday else "") + f"{d.day} de {MONTHS[d.month - 1]} del {d.year}"


def juicio_fmt(number: str) -> str:
    n = re.sub(r"\W", "", number or "")
    return f"{n[:5]}-{n[5:9]}-{n[9:]}" if len(n) == 14 else number


def _quote(basis: dict | None, limit: int = 600) -> str:
    text = (basis or {}).get("texto") or (basis or {}).get("cita") or ""
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _name(person: str | None, fallback: str) -> str:
    return person.upper() if person else fallback


def _resolution_word(final: dict | None) -> str:
    fam = (final or {}).get("familia", "")
    if fam in ("abandono_245", "abandono_87", "inadmision", "desistimiento"):
        return "auto definitivo"
    return "sentencia"


def _obligation(ctx: dict) -> str:
    text = fold(ctx.get("texto_resolucion") or "")
    actor, dem = _name(ctx.get("actor"), "la parte actora"), _name(ctx.get("demandado"), "la parte demandada")
    if re.search(r"desocup|lanzamiento|restitu\w+ (?:del|el) inmueble|entreg\w+ (?:el|del) (?:bien|inmueble)", text):
        return (f"En la {_resolution_word(ctx.get('final'))} ejecutoriada se ha declarado con lugar la demanda y se ha ordenado que la parte "
                f"demandada, {dem}, desocupe y entregue a la parte actora, {actor}, el bien inmueble materia de la litis; "
                "en consecuencia, previo a ordenar el lanzamiento, se dispone que por secretaría se notifique a la parte demandada "
                "o a quien se encuentre habitando el inmueble, mediante oficio al que se anexará copia certificada de la sentencia, "
                "de la razón de ejecutoria y de este auto, para que desocupe el inmueble en forma inmediata, bajo prevenciones de ley.")
    if re.search(r"\$\s?\d|dolares|pago de|pensiones|canones", text):
        return ("Por tratarse de obligaciones dinerarias, la parte actora presentará en el término de cinco días los comprobantes de "
                "respaldo de gastos, y se designará perito para la liquidación de capital, intereses y costas, conforme al "
                "artículo 371 del COGEP.")
    if ctx.get("final", {}).get("familia") == "conciliacion":
        return ("Cúmplase lo acordado por las partes en el acta de conciliación aprobada, que tiene fuerza de sentencia "
                "ejecutoriada; la parte obligada dará cumplimiento a lo convenido en los términos allí establecidos.")
    return ("Cúmplase lo resuelto en la sentencia ejecutoriada en los términos en ella establecidos; la parte obligada "
            "dará cumplimiento voluntario en forma inmediata, bajo prevenciones de ley.")


def _agreement(text: str) -> str:
    """Acuerdo del acta en redacción corriente: sin la frase introductoria repetida y en minúsculas de oración."""
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"^en\s+la\s+fase\s+de\s+conciliaci[oó]n\s+las\s+partes\s+arrib\w+\s+a\s+un\s+acuerdo[.,:]?\s*(?:esto\s+es\s*,?\s*)?", "",
               t, flags=re.I)
    t = re.sub(r"\.\s*la\s+sentencia\s+motivada.*$", ".", t, flags=re.I)        # aviso de notificación, no es parte del acuerdo
    t = t.lower().strip(" .")
    t = re.sub(r"([.;]\s+)([a-záéíóúñ])", lambda m: m.group(1) + m.group(2).upper(), t)
    return (t[:1].lower() + t[1:] + ".") if t else ""


def _sentence_cut(text: str, limit: int) -> str:
    """Recorte en el último fin de oración antes de limit (cita literal, sin frases truncadas)."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return _drop_trailing_ordinal(text)
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return _drop_trailing_ordinal((cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…").strip())


ORDINAL_TAIL = re.compile(r"\s*\b(?:PRIMERO|SEGUNDO|TERCERO|CUARTO|QUINTO|SEXTO|S[ÉE]PTIMO|OCTAVO|NOVENO|D[ÉE]CIMO)\s*[.:]?\s*-?\s*$")


def _drop_trailing_ordinal(text: str) -> str:
    """Una cita que termina en el ordinal del apartado siguiente («… CUARTO.») queda sin él."""
    return ORDINAL_TAIL.sub("", text).strip()


def _sentencia(template: str, option: dict, ctx: dict) -> str:
    """Sentencia escrita con los nueve elementos del Art. 95 COGEP, a partir del acta resumen de la audiencia."""
    q = ctx.get("citas", {})
    acta = ctx.get("acta") or {}
    actor, dem = _name(ctx.get("actor"), "la parte actora"), _name(ctx.get("demandado"), "la parte demandada")
    accion = (acta.get("accion") or ctx.get("asunto") or "la acción propuesta").upper()
    materia = (acta.get("materia") or ctx.get("materia") or "").upper()
    when = f" el {fecha_larga(acta['fecha'], weekday=False)}" if acta.get("fecha") else ""
    exc = acta.get("excepciones") or []
    answer = ctx.get("contestacion") or {}
    nums = answer.get("art153_numerales") or []
    art153 = (f"artículo 153 numeral {', '.join(map(str, nums))} del COGEP" if nums else "artículo 153 del COGEP")
    excepciones = ("La parte demandada propuso la excepción previa de " + ", ".join(e.lower() for e in exc) +
                   f" ({art153}), que fue resuelta en la fase de saneamiento de la audiencia, en la que se declaró la validez del proceso."
                   if exc else "No se presentaron excepciones previas; en la fase de saneamiento se declaró la validez del proceso.")
    pruebas = acta.get("pruebas_actor") or []
    probados = ("La parte actora aportó como prueba: " + ", ".join(p.lower() for p in pruebas) + "." if pruebas else
                "Los hechos relevantes constan en la demanda, la contestación y lo actuado en la audiencia única.")
    objeto = f" El objeto de la controversia se fijó así: {acta['objeto'].capitalize()}." if acta.get("objeto") else ""
    dem_doc = ctx.get("demanda") or {}
    if dem_doc.get("hechos"):
        objeto = (f" En su demanda manifiesta: «{_sentence_cut(dem_doc['hechos'], 650)}»"
                  + (f" y pretende: «{_sentence_cut(dem_doc['pretension'], 420)}»." if dem_doc.get("pretension") else ".")
                  + objeto)
    if answer.get("defensa"):
        objeto += f" La parte demandada, {dem}, dio contestación a la demanda en la que expresa: «{_sentence_cut(answer['defensa'], 700)}»"
    if template == "conciliacion":
        acuerdo = _agreement(acta.get("resolucion") or "")
        motivacion = ("En la fase de conciliación de la audiencia única las partes arribaron a un acuerdo"
                      + (f": {acuerdo}" if acuerdo else ".") + " El artículo 234 del COGEP dispone: "
                      f"“{_quote(q.get('Art. 234'), 260)}”. Verificado que el acuerdo versa sobre derechos transigibles, "
                      "fue celebrado libremente y no vulnera derechos de las partes ni de terceros, procede su aprobación.")
        handover = re.search(r"entreg\w*\s+(?:la\s+casa|el\s+(?:bien|inmueble|local|departamento))|desocup", fold(acuerdo))
        obligation = (f", en virtud del cual la parte demandada, {dem}, desocupará y entregará el inmueble materia de la litis "
                      f"a la parte actora, {actor}" if handover else "")
        decision = (f"se APRUEBA el acuerdo conciliatorio total celebrado por las partes en la audiencia única{obligation}, "
                    "y se declara terminado el juicio. En caso de incumplimiento se procederá a su ejecución forzosa, pues el "
                    "acuerdo aprobado constituye título de ejecución (artículos 233, 234 y 363 del COGEP)")
    else:
        aceptar = option.get("familia") != "sentencia_negar"
        motivacion = (f"Conforme al artículo 89 del COGEP, “{_quote(q.get('Art. 89'), 300)}”. Valorada la prueba en su "
                      "conjunto conforme a las reglas de la sana crítica, " + ("se ha justificado la pretensión de la parte actora."
                      if aceptar else "la parte actora no ha justificado los fundamentos de su pretensión."))
        decision = (f"se declara CON LUGAR la demanda propuesta por {actor} en contra de {dem}" if aceptar else
                    f"se declara SIN LUGAR la demanda propuesta por {actor} en contra de {dem}")
        if aceptar and "INQUILINATO" in materia and "TERMINACI" in fold(accion).upper():
            decision += ("; en consecuencia, se declara terminado el contrato de arrendamiento y se dispone que la parte "
                         "demandada desocupe y entregue el inmueble a la parte actora en el plazo que la ley señala, contado "
                         "desde la ejecutoria de esta sentencia")
    return ("VISTOS: Una vez que se ha cumplido con el trámite procesal de la causa, efectuada la audiencia única"
            f"{when} de acuerdo al procedimiento sumario, y luego de haber emitido la resolución oral en la respectiva "
            "audiencia, corresponde emitir la sentencia escrita siguiendo los artículos 93 y 95 del Código Orgánico General "
            "de Procesos, y para hacerlo se considera: PRIMERO: La mención de la o del juzgador que la pronuncie: la o el "
            f"juez de la {ctx.get('judicatura') or 'Unidad Judicial'}. SEGUNDO: La fecha y lugar de su emisión: "
            f"{ctx.get('ciudad') or 'esta ciudad'}, en la fecha indicada en el encabezado. TERCERO: Identificación de las partes: "
            f"parte actora, {actor}; parte demandada, {dem}. CUARTO: La enunciación breve de los hechos y circunstancias "
            f"objeto de la demanda y defensa de la o del demandado: la parte actora propuso demanda de {accion}"
            f"{(' en materia de ' + materia) if materia else ''}.{objeto} QUINTO: La decisión sobre las excepciones "
            f"presentadas: {excepciones} SEXTO: La relación de los hechos probados, relevantes para la resolución: {probados} "
            f"SÉPTIMO: La motivación: {motivacion} OCTAVO: La decisión: ADMINISTRANDO JUSTICIA, EN NOMBRE DEL PUEBLO "
            f"SOBERANO DEL ECUADOR, Y POR AUTORIDAD DE LA CONSTITUCIÓN Y LAS LEYES DE LA REPÚBLICA, {decision}. NOVENO: "
            "Sin costas ni honorarios que regular.- NOTIFÍQUESE.")


ART_153 = {1: "Incompetencia del juez", 2: "Incapacidad de la parte actora o de su representante",
           3: "Falta de legitimación en la causa",
           4: "Error en la forma de proponer la demanda, inadecuación del procedimiento o indebida acumulación de pretensiones",
           5: "Litispendencia", 6: "Prescripción", 7: "Caducidad", 8: "Cosa juzgada", 9: "Transacción",
           10: "Existencia de convenio, compromiso arbitral o convenio de mediación"}
PENDING = "[se registra en la audiencia]"


def _acta_resumen(ctx: dict) -> str:
    """Acta resumen de la audiencia única (formato SATJE) prellenada con lo que consta antes de la audiencia.

    Los resultados de la audiencia (validez, objeto, conciliación, pruebas, resolución) no existen todavía: quedan
    como campos a registrar, nunca se suponen.
    """
    call = ctx.get("audiencia_convocada") or {}
    fecha = ("-".join(reversed(call["fecha"].split("-"))) if call.get("fecha") else PENDING)
    answer = ctx.get("contestacion") or {}
    raised = set(answer.get("art153_numerales") or [])
    exc_rows = "\n".join(f"{name}. {'SI' if n in raised else 'NO'} {PENDING if n in raised else 'NO'} NO"
                         for n, name in ART_153.items())
    dem = ctx.get("demanda") or {}
    objeto = (f"{PENDING} (pretensión de la demanda: «{_sentence_cut(dem['pretension'], 300)}»)" if dem.get("pretension") else PENDING)
    return "\n".join([
        "ACTA RESUMEN AUDIENCIA ÚNICA",
        f"1. Identificación de la dependencia jurisdiccional: {ctx.get('judicatura') or PENDING}",
        "Cargo Nombres y apellidos Ponente", "JUEZ [titular del despacho] SÍ", "SECRETARIO [titular de la secretaría] NO",
        "2. Identificación del proceso:",
        f"No. de proceso: {ctx.get('juicio') or ''}", f"Materia: {(ctx.get('materia') or PENDING).upper()}",
        f"Tipo de procedimiento: {(ctx.get('procedimiento') or PENDING).upper()}", f"Acción: {(ctx.get('asunto') or PENDING).upper()}",
        "3. Desarrollo de la audiencia:", "a. Tipo audiencia: AUDIENCIA ÚNICA",
        f"1. Lugar y fecha: {(ctx.get('ciudad') or PENDING).upper()} , {fecha}",
        f"2. Hora programada inicio: {call.get('hora') or PENDING}",
        f"b. Participantes en la audiencia: {PENDING}",
        "4. Primera fase - Saneamiento del proceso, conciliación y puntos de debate",
        "4.1 Excepciones", "Excepciones previas presentadas Presentada Resuelta Impugnada", exc_rows,
        f"4.2 Validez del proceso (Resolución del juzgador): {PENDING}",
        f"4.3 Determinación del objeto de controversia: {objeto}",
        f"Conciliación parcial / Conciliación total / Derivación a mediación / Reconvención: {PENDING}",
        f"4.4 Decisión o resolución del juzgador: {PENDING}",
        f"5. Segunda fase - Práctica de pruebas, alegatos y resolución: {PENDING}",
    ])


# Cómo concluyó el proceso, según la actuación que conecta con el evento FIN del BPMN.
CONCLUSIONES = {
    "conclusion_ejecucion": "Ejecución cumplida", "remate": "Ejecución cumplida con remate y adjudicación",
    "audiencia_ejecucion": "Ejecución resuelta en audiencia", "pago": "Pago o extinción de la obligación",
    "sentencia_negar": "Sentencia que niega la demanda", "sentencia": "Sentencia",
    "conciliacion": "Conciliación aprobada", "transaccion": "Transacción", "allanamiento": "Allanamiento",
    "desistimiento": "Desistimiento", "retiro": "Retiro de la demanda", "mediacion": "Acuerdo de mediación",
    "abandono_245": "Abandono del proceso", "abandono_87": "Abandono por inasistencia de la parte actora",
    "inadmision": "Inadmisión de la demanda", "archivo_no_completar": "Archivo por no completar la demanda",
}
EXECUTION_ENDINGS = {"conclusion_ejecucion", "remate", "audiencia_ejecucion", "pago"}


def conclusion_type(family: str | None, label: str | None) -> str:
    return CONCLUSIONES.get(family or "") or nice_label(label or "Conclusión del proceso")


def nice_label(label: str) -> str:
    """Nombre de actividad en minúsculas de oración y con las tildes más frecuentes («Resolución de…»)."""
    t = (label or "").strip().lower()
    t = re.sub(r"cion\b", "ción", t)
    for a, b in (("unica", "única"), ("razon", "razón"), ("peticion", "petición"), ("avaluo", "avalúo"),
                 ("tramite", "trámite"), ("envio", "envío"), ("dia ", "día ")):
        t = re.sub(rf"\b{a}", b, t)
    return t[:1].upper() + t[1:]


def _cierre(ctx: dict) -> str:
    """Auto que declara concluido el proceso y ordena su archivo (evento FIN del flujo)."""
    c = ctx.get("conclusion") or {}
    fam = c.get("familia") or ""
    act = nice_label(c.get("actividad") or "la última actuación")
    when = f" de {fecha_larga(c['fecha'], weekday=False)}" if c.get("fecha") else ""
    if fam in EXECUTION_ENDINGS:
        extra = (", con la cual se verificó el cumplimiento de lo dispuesto en la sentencia ejecutoriada, sin que existan "
                 "valores ni diligencias de ejecución pendientes")
    elif fam in ("sentencia_negar", "sentencia"):
        eje = ctx.get("ejecutoria") or {}
        extra = (f", y la sentencia se encuentra ejecutoriada desde el {fecha_larga(eje['fecha'], weekday=False)}"
                 if eje.get("fecha") and eje["fecha"] >= (c.get("fecha") or "") else
                 ", sin que se haya interpuesto recurso alguno dentro del término previsto en el artículo 257 del COGEP")
    elif fam == "conciliacion":
        extra = ("; el acuerdo aprobado puso fin al litigio y constituye título de ejecución "
                 "(artículos 233, 234 y 363 del COGEP)")
    else:
        arts = [a.replace("Art. ", "") for a in (c.get("articulos") or [])]
        extra = (f", conforme a lo previsto en {'los artículos' if len(arts) > 1 else 'el artículo'} "
                 f"{', '.join(arts)} del COGEP" if arts else "")
    return ("VISTOS: Revisado el expediente, se constata que la causa concluyó mediante la actuación "
            f"«{act}»{when}{extra}. Por cuanto no existen diligencias pendientes de cumplimiento ni recursos por "
            "resolver, se DECLARA CONCLUIDO EL PROCESO y se dispone su ARCHIVO DEFINITIVO, previas las anotaciones "
            "correspondientes en el sistema informático y en los libros de la Unidad Judicial. Devuélvanse a las partes "
            "que lo soliciten los documentos originales aparejados, dejando copias certificadas en autos.- "
            "NOTIFÍQUESE Y CÚMPLASE.")


def _body(template: str, option: dict, ctx: dict) -> tuple[str, str]:
    """(cuerpo, firma)."""
    q = ctx.get("citas", {})
    final = ctx.get("final") or {}
    res = _resolution_word(final)
    if template == "cierre":
        return _cierre(ctx), "JUEZ(A)"
    if template == "razon_ejecutoria":
        # La razón secretarial certifica un hecho; su fundamento (Arts. 99 y 257) va en la explicación, no en el texto.
        return (f"RAZÓN: Siento como tal, señor Juez, que la {res} dictada en la presente causa el "
                f"{fecha_larga(final.get('fecha'), weekday=False)} se encuentra ejecutoriada por el Ministerio de la Ley.- "
                "Particular que comunico para los fines de ley.- Lo certifico.-", "SECRETARIO(A)")
    if template == "acta_resumen":
        return _acta_resumen(ctx), "JUEZ(A)"
    if template == "razon_citacion_fallida":
        fail = ctx.get("citacion_fallida") or {}
        dem = _name(ctx.get("demandado"), "la parte demandada")
        when = f" el {fecha_larga(fail['fecha'], weekday=False)}" if fail.get("fecha") else ""
        why = f": «{fail['motivo']}»" if fail.get("motivo") else ""
        return ("RAZÓN: Siento como tal, señor Juez, que en esta fecha se recibe el Acta de Citación NO realizada dentro de la "
                f"presente causa, remitida por el citador judicial, en la que deja constancia de que no procedió a citar a la "
                f"parte demandada, {dem}{when}{why}.- Lo que pongo en su despacho para los fines de ley.- Lo certifico.-",
                "SECRETARIO(A)")
    if template == "razon_citacion":
        # Certifica la citación practicada y el estado del término para contestar (Art. 333 num. 3 / Art. 291 COGEP).
        cit = ctx.get("citacion") or {}
        who = _name(cit.get("citado") or ctx.get("demandado"), "la parte demandada")
        how = f" mediante {cit['modalidad']}" if cit.get("modalidad") else ""
        when = f" el {fecha_larga(cit['fecha'], weekday=False)}" if cit.get("fecha") else ""
        text = (f"RAZÓN: Siento como tal, señor Juez, que revisado el proceso consta el acta de citación a la parte "
                f"demandada, {who}, practicada en legal y debida forma{how}{when}")
        if cit.get("vence"):
            verb = "feneció" if cit.get("vencido") else "fenece"
            basis = "artículo 333 numeral 3" if cit.get("articulo_termino") == "Art. 333" else "artículo 291"
            text += (f"; el término de {cit['termino_contestacion']} días que tiene para contestar la demanda, previsto en "
                     f"el {basis} del COGEP, {verb} el {fecha_larga(cit['vence'], weekday=False)}")
            if cit.get("contestacion_en_termino"):
                text += ", habiendo dado contestación a la demanda dentro del término de ley"
            elif cit.get("vencido"):
                text += ", encontrándose cumplido el término"
        return text + ".- Lo que informo y certifico.-", "SECRETARIO(A)"
    if template == "inicio_ejecucion":
        eje = ctx.get("ejecutoria") or {}
        return ("VISTOS.- Continuando con la sustanciación de la presente causa se dispone: 1.- Vista la razón sentada por "
                f"la secretaría de la Unidad Judicial que antecede, de fecha {fecha_larga(eje.get('fecha'), weekday=False)}, "
                f"de la que se desprende que la {res} emitida dentro de la presente causa se encuentra ejecutoriada por "
                "el Ministerio de la Ley; al tenor de lo que dispone el Art. 371 del COGEP, que textualmente dice: "
                f"“{_quote(q.get('Art. 371'))}”; le corresponde a este juzgador proceder con la ejecución de lo juzgado, "
                "conforme a los artículos 362 y 363 del Código Orgánico General de Procesos.- 2.- "
                f"{_obligation(ctx)}- 3.- Hecho que fuere lo dispuesto, se sentará la debida razón actuarial; hecho "
                "que fuere, vuelvan los autos para proveer lo que en derecho sea procedente.- Actúe la o el secretario "
                "titular de la Unidad Judicial.- CÚMPLASE Y NOTIFÍQUESE.", "JUEZ(A)")
    if template == "abandono_245":
        last = ctx.get("ultima_util") or {}
        razon = ctx.get("razon_inactividad") or {}
        months = ctx.get("meses_inactividad")
        return ("VISTOS: En virtud de la razón sentada por la secretaría del despacho, se considera y se dispone lo "
                "siguiente: PRIMERO: El Art. 245 del Código Orgánico General de Procesos, sobre el abandono del proceso, "
                f"determina: “{_quote(q.get('Art. 245'), 700)}”; SEGUNDO: El Art. 246 del mismo cuerpo legal establece "
                f"que: “{_quote(q.get('Art. 246'))}”; TERCERO: En el presente caso, conforme al Art. 248 ibídem, la "
                "secretaría ha sentado razón de la que consta que desde el "
                f"{fecha_larga(last.get('fecha'), weekday=False)}, fecha de la última providencia útil, a la fecha de "
                f"la razón, esto es, {fecha_larga(razon.get('fecha') or ctx.get('fecha'), weekday=False)}, han transcurrido más de seis "
                f"meses{f' ({months:.0f} meses)' if months else ''} sin actividad procesal de las partes.- En tal virtud, "
                "conforme a lo establecido en el citado Art. 245 del Código Orgánico General de Procesos, y habiendo "
                "transcurrido más de seis meses desde la última actividad procesal útil, SE DECLARA EL ABANDONO DEL PROCESO "
                "Y CONSECUENTEMENTE SE ORDENA EL ARCHIVO DE LA CAUSA, con cancelación de las providencias preventivas que "
                "se hubieren dictado (Art. 249 COGEP).- Ejecutoriado este auto, entréguese a la parte actora los documentos "
                "aparejados a la demanda, dejando copias certificadas en autos.- Notifíquese.", "JUEZ(A)")
    if template == "perito":
        return ("VISTOS.- Ejecutoriada la sentencia, de conformidad con el artículo 371 del COGEP, que dispone: "
                f"“{_quote(q.get('Art. 371'))}”, se designa perito para la liquidación de capital, intereses y costas, "
                "quien será sorteado de entre los peritos acreditados por el Consejo de la Judicatura y presentará su informe "
                "en el término que se le conceda. La parte actora presentará en el término de cinco días los comprobantes de "
                "respaldo de gastos.- NOTIFÍQUESE.", "JUEZ(A)")
    if template == "mandamiento":
        dem = _name(ctx.get("demandado"), "la parte ejecutada")
        return ("VISTOS.- Recibida la liquidación, de conformidad con el artículo 372 del COGEP, se expide el siguiente "
                f"MANDAMIENTO DE EJECUCIÓN: 1. La parte ejecutada, {dem}, deberá cumplir la obligación determinada en la "
                "sentencia ejecutoriada y en la liquidación que se adjunta. 2. Se le concede el término de cinco días para que "
                "pague o dimita bienes suficientes para el pago, bajo prevención de embargo. 3. Se dispone el registro de las "
                "medidas que correspondan.- NOTIFÍQUESE.", "JUEZ(A)")
    if template in ("conciliacion", "sentencia"):
        return _sentencia(template, option, ctx), "JUEZ(A)"
    if template in ("convocatoria_sin_contestacion", "calificacion_contestacion"):
        cit = ctx.get("citacion") or {}
        dem = _name(cit.get("citado") or ctx.get("demandado"), "la parte demandada")
        how = (f" mediante {cit['modalidad']}" if cit.get("modalidad") else "") + (
            f" el {fecha_larga(cit['fecha'], weekday=False)}" if cit.get("fecha") else "")
        term = cit.get("termino_contestacion") or 15
        hearing = ("De conformidad con lo que establece el artículo 333 numeral 4 del COGEP, se señala para el día [fecha], a "
                   "las [hora], la AUDIENCIA ÚNICA, que se llevará a cabo en la sala de audiencias de esta Unidad Judicial; "
                   "diligencia a la cual deberán comparecer las partes procesales personalmente o por intermedio de un "
                   "procurador judicial, con la advertencia de los efectos de su inasistencia previstos en el artículo 87 del "
                   "COGEP.- NOTIFÍQUESE.")
        if template == "convocatoria_sin_contestacion":
            return (f"VISTOS: Agréguese al proceso la razón actuarial que antecede, de la que se desprende que la parte "
                    f"demandada, {dem}, fue citada{how} y no ha dado contestación a la demanda dentro del término de {term} "
                    "días. Conforme al artículo 157 del COGEP, la falta de contestación se tendrá como negativa de los "
                    f"fundamentos de la demanda. {hearing}", "JUEZ(A)")
        answer = ctx.get("contestacion") or {}
        filed = f" el {fecha_larga(answer['fecha_recepcion'], weekday=False)}" if answer.get("fecha_recepcion") else ""
        return (f"VISTOS: 1) Agréguese al proceso el escrito de contestación a la demanda presentado por la parte demandada, "
                f"{dem}{filed}. Por cuanto reúne los requisitos de los artículos 151 y 152 del COGEP, se la califica de clara, "
                "completa y precisa y se la admite a trámite. Con la contestación y los documentos que la acompañan, córrase "
                "traslado a la parte actora, quien en el término de diez días podrá anunciar prueba nueva referente a los "
                f"hechos expuestos en la contestación a la demanda.- 2) {hearing}", "JUEZ(A)")
    if template == "convocatoria":
        return ("VISTOS: Agréguese al proceso la razón de citación que antecede. Por cuanto la parte demandada ha sido "
                "citada, conforme al artículo 333 del COGEP, se convoca a las partes a la AUDIENCIA ÚNICA, que se llevará a "
                "cabo el día y hora que se señalen por secretaría, en la sala de audiencias de esta Unidad Judicial. Se advierte "
                "a las partes de los efectos de su inasistencia previstos en el artículo 87 del COGEP.- NOTIFÍQUESE.", "JUEZ(A)")
    if template == "tramite":
        label = option["actividad"].capitalize()
        if fold(option["actividad"]).startswith(("razon", "sentar razon")):
            return (f"RAZÓN: Siento como tal, señor Juez, que en esta fecha se cumple lo dispuesto en la providencia que "
                    "antecede.- Lo certifico.-", "SECRETARIO(A)")
        return (f"Agréguese al proceso el escrito y los documentos que anteceden. En lo principal, atendiendo el estado de la "
                f"causa, se dispone: {label.lower()}, conforme al artículo 65 del COGEP.- NOTIFÍQUESE.", "JUEZ(A)")
    # genérica: cualquier otra actividad del flujo
    arts = ", ".join(option.get("articulos") or []) or "las normas pertinentes"
    first = (option.get("articulos") or [None])[0]
    cita = f" que dispone: “{_quote(q.get(first), 380)}”" if first and q.get(first) else ""
    return (f"VISTOS: Atendiendo el estado de la causa y de conformidad con {arts} del Código Orgánico General de Procesos"
            f"{cita}, se dispone: {option['actividad'].lower()}.- NOTIFÍQUESE.",
            "SECRETARIO(A)" if option.get("emisor") == "secretario" else "JUEZ(A)")


def draft(option: dict, ctx: dict) -> dict:
    fam = family_of(option["actividad"])
    template = fam.get("plantilla", "generica")
    body, signer = _body(template, {**option, "familia": fam["id"]}, ctx)
    head = (f"Juicio No. {juicio_fmt(ctx.get('juicio', ''))}\n"
            f"{ctx.get('judicatura') or '[JUDICATURA]'}. {ctx.get('ciudad') or '[Ciudad]'}, {fecha_larga(ctx.get('fecha'))}, a las [hora].")
    if template == "acta_resumen":   # el formulario SATJE lleva su propia identificación del proceso
        head = ""
    text = (f"{head}\n" if head else "") + f"{body}\n\n[Firma electrónica]\n{signer}"
    return {"plantilla": template, "familia": fam["id"], "tipo": fam["tipo"], "emisor": fam["emisor"],
            "fecha": str(ctx.get("fecha") or "")[:10], "aviso": AVISO, "texto": text,
            "secciones": {"encabezado": head, "cuerpo": body, "firma": signer},
            "datos_usados": {k: v for k, v in {
                "juicio": ctx.get("juicio"), "judicatura": ctx.get("judicatura"), "ciudad": ctx.get("ciudad"),
                "actor": ctx.get("actor"), "demandado": ctx.get("demandado"),
                "resolucion_final": (ctx.get("final") or {}).get("nombre"),
                "fecha_resolucion_final": (ctx.get("final") or {}).get("fecha"),
                "ejecutoria": (ctx.get("ejecutoria") or {}).get("fecha"),
                "ultima_providencia_util": (ctx.get("ultima_util") or {}).get("fecha"),
            }.items() if v},
            "normas_citadas": [a for a in (option.get("articulos") or []) if (ctx.get("citas") or {}).get(a)]}
