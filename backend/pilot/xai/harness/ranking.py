"""Estado procesal en el corte y ordenamiento explicable de las opciones disponibles.

Puntaje de una opción (0–1), con pesos declarados y sin aprendizaje:

* flujo (0,30)     — arco BPMN desde una actividad ya cumplida, o pertenencia a la etapa desbloqueada.
* norma (0,35)     — precondiciones legales de la familia (cada una con su artículo).
* corpus (0,20)    — frecuencia con que otras causas, en la misma etapa, siguieron con esa opción
                     (se excluye la causa evaluada: dejar-uno-fuera).
* evidencia (0,15) — indicios literales en los documentos anteriores al corte.

Una precondición incumplida es bloqueante: el puntaje se multiplica por 0,4 y la opción se
declara «no procede». Ninguna ponderación se ajusta para favorecer un resultado.

El evento FIN se ofrece cuando la última actuación decisiva conecta con él en el BPMN; se puntúa
con los mismos cuatro componentes (el corpus cuenta las causas reales que concluyeron igual).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

from .catalog import CHECKS, EXECUTION_FAMILIES, FIN_LABEL, FINAL_FAMILIES, family_by_id, family_of
from .dates import fold
from .flow import ProcessModel, Step, norm_label

WEIGHTS = {"flujo": 0.30, "norma": 0.35, "corpus": 0.20, "evidencia": 0.15}
BLOCK_FACTOR = 0.4
APPEAL_TERM = 10          # Art. 257: diez días (término: días hábiles)
ABANDON_MONTHS = 6        # Art. 245: seis meses (plazo: calendario)
MONEY_RE = re.compile(r"\$\s?\d|\bdolares\b|\busd\b|pago\s+de\s+(?:la\s+)?(?:suma|cantidad|valor|pensiones|canones)|liquidacion\s+de\s+capital")
JUDGE_TYPES = ("AUTO", "RESOLUCION", "SENTENCIA", "DECRETO")


def _d(value: str) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def dispositive(folded: str) -> str:
    """Parte resolutiva de una providencia (tras «administrando justicia», «resuelve» o «decisión»)."""
    strong = re.search(r"administrando\s+justicia", folded)
    if strong:
        return folded[strong.end():]
    marks = [m.end() for m in re.finditer(r"\bresuelv[eo]\b|\bdecision\s*[:.-]|se\s+dispone", folded)]
    return folded[marks[0]:] if marks else folded


def months_between(a: date, b: date) -> float:
    return (b.year - a.year) * 12 + (b.month - a.month) + (b.day - a.day) / 31


@dataclass
class CaseState:
    steps: list[Step]                       # antecedentes (antes del corte)
    docs: list[dict]                        # documentos anteriores o iguales al corte
    texts: dict[int, str]                   # texto disponible por seq (PDF o expediente electrónico)
    reference: date                         # fecha de la decisión evaluada
    business_days: Callable[[datetime, datetime], int]
    materia: str = ""
    families: dict[str, list[Step]] = field(default_factory=dict)

    def __post_init__(self):
        for s in self.steps:
            self.families.setdefault(s.family["id"], []).append(s)

    def has(self, *fams: str) -> list[Step]:
        return [s for f in fams for s in self.families.get(f, [])]

    def last(self, *fams: str) -> Step | None:
        found = self.has(*fams)
        return max(found, key=lambda s: (s.fecha, s.seq)) if found else None

    def label_has(self, pattern: str) -> list[Step]:
        return [s for s in self.steps if re.search(pattern, norm_label(s.label + " " + s.nombre))]

    def final_resolution(self) -> Step | None:
        finals = [s for s in self.steps if s.family["id"] in FINAL_FAMILIES]
        return max(finals, key=lambda s: (s.fecha, s.seq)) if finals else None

    def bdays(self, start: str, end: date) -> int | None:
        a = _d(start)
        return self.business_days(datetime.combine(a, datetime.min.time()), datetime.combine(end, datetime.min.time())) if a else None


def _ev(step: Step | None, extra: str = "") -> str:
    if not step:
        return extra
    return f"Actuación {step.seq}: «{step.nombre}» ({step.fecha})" + (f"; {extra}" if extra else "")


ANSWER_TERM = 15        # Art. 333 num. 3 COGEP (procedimiento sumario)
ANSWERED_RE = re.compile(r"(?:ha|habiendo)\s+(?:dado\s+contestacion|comparecido)|contest\w+\s+(?:a\s+)?la\s+demanda\s+dentro")
EXPIRED_RE = re.compile(r"cumplido\s+el\s+termino|termino\s+[^.]{0,80}?(?:se\s+encuentra\s+)?(?:fenecido|vencido|feneci)")


def _answer_state(st: CaseState) -> tuple[str | None, str | None]:
    """(evidencia de contestación, evidencia de término vencido) con lo que consta antes del corte."""
    doc = next((d for d in st.docs if d.get("contestacion")), None)
    if doc:
        when = doc["contestacion"].get("fecha_recepcion")
        return f"Escrito de contestación «{doc['archivo']}»" + (f" recibido el {when}" if when else ""), None
    for s in reversed(st.steps):
        text = fold(st.texts.get(s.seq, ""))
        if ANSWERED_RE.search(text):
            return _ev(s, "la razón certifica que la parte demandada compareció o contestó"), None
    for s in reversed(st.steps):
        if EXPIRED_RE.search(fold(st.texts.get(s.seq, ""))):
            return None, _ev(s, "certifica cumplido el término")
    cits = [d["citacion"]["fecha"] for d in st.docs if (d.get("citacion") or {}).get("fecha")]
    if cits:
        days = st.bdays(max(cits), st.reference)
        if days is not None and days > ANSWER_TERM:
            return None, f"Desde la citación del {max(cits)} transcurrieron {days} días hábiles (término de {ANSWER_TERM})"
    return None, None


def evaluate_check(check: str, st: CaseState) -> dict[str, Any]:
    """Una precondición con su resultado (True/False/None) y la evidencia que lo sustenta."""
    desc, article = CHECKS[check]
    ok, ev = None, ""
    final = st.final_resolution()
    if check == "resolucion_final":
        ok, ev = final is not None, _ev(final, "pone fin a la instancia") if final else "No consta sentencia, conciliación ni auto definitivo."
    elif check == "sin_resolucion_final":
        ok, ev = final is None, _ev(final, "ya resolvió la instancia") if final else "No consta resolución que ponga fin a la instancia."
    elif check in ("sin_apelacion", "apelacion"):
        # Solo cuenta el recurso interpuesto contra la resolución final vigente; uno anterior ya fue resuelto.
        ap = st.last("apelacion")
        if ap and final and (ap.fecha, ap.seq) < (final.fecha, final.seq):
            ap = None
        ok = (ap is None) if check == "sin_apelacion" else (ap is not None)
        ev = _ev(ap, "recurso registrado") if ap else "No consta recurso de apelación en las actuaciones."
    elif check in ("plazo_apelacion_vencido", "plazo_apelacion_vigente"):
        if final:
            notif = next((d for d in st.docs if d.get("tipo_documental") == "razon_notificacion"
                          and (d.get("actuacion_vinculada") or {}).get("seq") == final.seq), None)
            start = ((notif or {}).get("fecha_pronunciamiento") or {}).get("fecha") or final.fecha
            days = st.bdays(start, st.reference)
            if days is not None:
                expired = days > APPEAL_TERM
                ok = expired if check == "plazo_apelacion_vencido" else not expired
                ev = (f"Desde la notificación del {start} hasta el {st.reference.isoformat()} transcurrieron {days} días hábiles "
                      f"(término de {APPEAL_TERM}){'; notificación verificada en ' + notif['archivo'] if notif else ''}.")
        else:
            ok, ev = False, "No hay resolución final cuyo término de apelación pueda correr."
    elif check == "sin_ejecutoria":
        eje = st.last("ejecutoria", "ejecutoria_superior")
        done = eje is not None and (final is None or (eje.fecha, eje.seq) >= (final.fecha, final.seq))
        ok = not done
        ev = _ev(eje, "la resolución ya está ejecutoriada") if done else "No consta razón de ejecutoria posterior a la resolución final."
    elif check == "titulo_ejecucion":
        eje = st.last("ejecutoria", "ejecutoria_superior")
        conc = st.last("conciliacion", "transaccion")
        ok = bool(eje or conc)
        ev = _ev(eje or conc, "constituye título de ejecución") if ok else "Ni ejecutoria ni conciliación/transacción aprobada."
    elif check in ("no_ejecucion_iniciada", "ejecucion_iniciada"):
        started = st.has(*EXECUTION_FAMILIES)
        ok = (not started) if check == "no_ejecucion_iniciada" else bool(started)
        ev = _ev(started[0], "la ejecución está en curso") if started else "No consta actuación de ejecución."
    elif check == "obligacion_dineraria":
        if final and st.texts.get(final.seq):
            text = dispositive(fold(st.texts[final.seq]))
            ok = bool(MONEY_RE.search(text)) and not re.search(r"desocup|lanzamiento|restitu", text)
            ev = (f"La resolución de la actuación {final.seq} " + ("contiene una condena de pago." if ok else
                  "no impone un pago liquidable (p. ej., obligación de hacer o desocupación)."))
        else:
            ev = "Sin texto de la resolución final para verificar el tipo de obligación."
    elif check == "mandamiento":
        m = st.last("mandamiento")
        ok, ev = m is not None, _ev(m) if m else "No consta mandamiento de ejecución."
    elif check == "inactividad_seis_meses":
        useful = [s for s in st.steps if s.tipo.upper().startswith(JUDGE_TYPES)]
        last = max(useful, key=lambda s: (s.fecha, s.seq)) if useful else None
        if last and _d(last.fecha):
            months = months_between(_d(last.fecha), st.reference)
            ok = months >= ABANDON_MONTHS
            ev = _ev(last, f"última providencia; {months:.1f} meses hasta el {st.reference.isoformat()} (plazo de {ABANDON_MONTHS} meses)")
        else:
            ev = "No se identificó la última providencia útil."
    elif check == "abandono_procedente":
        started = st.has(*EXECUTION_FAMILIES)
        materia = fold(st.materia)
        excluded = re.search(r"nin|adolesc|alimentos|laboral|trabaj|voluntari", materia)
        ok = not started and not excluded
        ev = ("La causa está en etapa de ejecución (Art. 247 num. 5)." if started else
              f"Materia «{st.materia}» excluida por el Art. 247." if excluded else
              f"Materia «{st.materia or 'no determinada'}», fuera de ejecución: ningún supuesto del Art. 247.")
    elif check in ("acta_citacion_realizada", "acta_citacion_fallida"):
        done = [(d["citacion"]["fecha"], d["archivo"]) for d in st.docs if (d.get("citacion") or {}).get("fecha")]
        failed = [(d["citacion_fallida"]["fecha"], d["archivo"]) for d in st.docs if (d.get("citacion_fallida") or {}).get("fecha")]
        if done or failed:
            last_done, last_failed = max(done, default=("", "")), max(failed, default=("", ""))
            realized = last_done[0] >= last_failed[0]
            ok = realized if check == "acta_citacion_realizada" else not realized
            src = last_done if realized else last_failed
            ev = f"Acta del citador «{src[1]}» ({src[0]}): citación {'practicada' if realized else 'no realizada'}."
        else:
            ev = "No constan actas del citador antes del corte."
    elif check in ("contestacion_presentada", "sin_contestacion"):
        answered, expired = _answer_state(st)
        if answered:
            ok, ev = check == "contestacion_presentada", answered
        elif expired:
            ok, ev = check == "sin_contestacion", expired + "; no consta contestación a la demanda en las actuaciones ni en los escritos"
        else:
            ev = "No consta contestación y el término para contestar no consta vencido."
    elif check == "convocatoria":
        c = st.label_has(r"convocatoria")
        ok, ev = bool(c), _ev(c[-1]) if c else "No consta convocatoria a audiencia."
    elif check in ("audiencia", "sin_audiencia"):
        a = st.label_has(r"acta resumen|acta de audiencia")
        ok = bool(a) if check == "audiencia" else not a
        ev = _ev(a[-1], "acta de audiencia") if a else "No consta acta de audiencia."
    elif check == "citacion":
        c = st.label_has(r"citacion (?:telematica )?realizada|citacion por")
        ok, ev = bool(c), _ev(c[-1]) if c else "No consta citación realizada."
    elif check == "calificacion":
        c = st.has("calificacion")
        ok, ev = bool(c), _ev(c[-1]) if c else "No consta calificación de la demanda."
    elif check == "completar_ordenado":
        c = st.has("completar_demanda")
        ok, ev = bool(c), _ev(c[-1]) if c else "No se ordenó completar la demanda."
    elif check == "ejecutoriada":
        e = st.last("ejecutoria")
        ok = bool(e and final and (e.fecha, e.seq) > (final.fecha, final.seq))
        ev = _ev(e) if e else "No consta razón de ejecutoria."
    return {"id": check, "descripcion": desc, "articulo": article, "cumple": ok, "evidencia": ev}


# ── Corpus: transiciones observadas en otras causas del mismo procedimiento ──────

def concluding_step(model: ProcessModel, steps: list[Step]) -> tuple[Step | None, list[str]]:
    """Última actuación decisiva si el flujo la conecta con un evento FIN (y los eventos alcanzables)."""
    last = next((s for s in reversed(steps) if s.node_id and s.decisive), None)
    ends = model.ends_from(last.node_id) if last else []
    return (last, ends) if ends else (None, [])


def _cid(name: str) -> str:
    """Identificador de causa: el mismo para «01333202200577.json» y «01333202200577»."""
    return re.sub(r"\.json$", "", str(name or ""))


@dataclass
class Corpus:
    records: list[tuple[str, int, str, str]]   # (causa, etapa del corte, nombre, familia)
    endings: list[tuple[str, str]] = field(default_factory=list)            # (causa, familia con que concluyó)
    paths: list[tuple[str, list[tuple[int | None, str]]]] = field(default_factory=list)  # (causa, [(etapa, familia)])
    transitions: list[tuple[str, str, str]] = field(default_factory=list)    # (causa, familia previa, familia siguiente)
    # (causa, [(familia, fecha ISO, actividad BPMN)] de sus actuaciones decisivas, ¿concluyó?): base del planificador
    timelines: list[tuple[str, list[tuple[str, str, str]], bool]] = field(default_factory=list)

    @classmethod
    def build(cls, cases: list[tuple[str, list[Step]]], model: ProcessModel) -> "Corpus":
        records, endings, paths, transitions, timelines = [], [], [], [], []
        for name, steps in cases:
            name = _cid(name)
            done, _ = concluding_step(model, steps)
            if done:
                endings.append((name, done.family["id"]))
            decisive = [s for s in steps if s.node_id and s.decisive]
            paths.append((name, [(s.stage_idx, s.family["id"]) for s in decisive] + ([(None, "fin")] if done else [])))
            transitions.extend((name, a.family["id"], b.family["id"]) for a, b in zip(decisive, decisive[1:])
                               if a.family["id"] != b.family["id"])
            timelines.append((name, [(s.family["id"], s.fecha, s.label) for s in decisive], bool(done)))
            reached = model.reached(steps)
            if reached is None:
                continue
            for idx in range(reached + 1):
                cut = model.cut_at_stage(steps, idx)
                nxt = model.next_decisive(steps, cut)
                if nxt:
                    records.append((name, idx, norm_label(nxt.label), nxt.family["id"]))
        return cls(records, endings, paths, transitions, timelines)

    def support(self, stage_idx: int | None, label: str, family: str, exclude: str, previous: str | None = None) -> dict:
        exclude = _cid(exclude)
        rows = [r for r in self.records if r[1] == stage_idx and _cid(r[0]) != exclude]
        total = len({r[0] for r in rows})
        same = len({r[0] for r in rows if r[2] == norm_label(label)})
        fam = len({r[0] for r in rows if r[3] == family})
        freq = max(same / total, 0.8 * fam / total) if total else 0.0
        out = {"causas": total, "misma_actividad": same, "misma_familia": fam, "frecuencia": round(freq, 3)}
        if previous:
            # Transición observada: tras la misma actuación previa, qué dictaron los juzgados en otras causas.
            after = {(r[0], r[2]) for r in self.transitions if r[1] == previous and _cid(r[0]) != exclude}
            n_after = len({c for c, _ in after})
            hits = len({c for c, f in after if f == family})
            if n_after:
                out.update(tras=previous, causas_tras=n_after, siguieron_igual=hits)
                out["frecuencia"] = round(max(freq, hits / n_after), 3)
        return out

    def ending_support(self, family: str, exclude: str) -> dict:
        exclude = _cid(exclude)
        rows = [r for r in self.endings if _cid(r[0]) != exclude]
        same = sum(1 for r in rows if r[1] == family)
        return {"tipo": "fin", "causas": len(rows), "misma_actividad": same, "misma_familia": same,
                "frecuencia": round(same / len(rows), 3) if rows else 0.0}

    def trajectory_similarity(self, start_stage: int | None, route: list[str], exclude: str) -> dict | None:
        """Parecido de la ruta especulada con lo que hicieron las causas reales desde la misma etapa.

        Por causa: familias decisivas posteriores a la etapa de partida (y «fin» si concluyó); se mide
        la subsecuencia común más larga (F1) con la ruta y se informa la causa real más parecida."""
        complete = bool(route) and route[-1] == "fin"
        best, compared = 0.0, 0
        last_stage = max((st for _, seq in self.paths for st, _ in seq if st is not None), default=None)
        for name, seq in self.paths:
            if _cid(name) == _cid(exclude) or start_stage is None:
                continue
            # Desde la etapa siguiente a la de partida; si ya era la última, desde esa misma etapa.
            want = (lambda st: st == start_stage) if start_stage == last_stage else (lambda st: st > start_stage)
            idx = next((i for i, (stage, _) in enumerate(seq) if stage is not None and want(stage)), None)
            if idx is None:
                continue
            real = [fam for _, fam in seq[idx:]]
            compared += 1
            # Ruta completa (hasta FIN): F1 frente a toda la trayectoria real.
            # Ruta parcial: qué parte de lo especulado hizo la causa real, en el mismo orden.
            best = max(best, _lcs_f1(route, real) if complete else _lcs_precision(route, real))
        return {"similitud": round(best, 4), "causas_comparadas": compared, "ruta_completa": complete} if compared else None


def _lcs(a: list[str], b: list[str]) -> int:
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, 1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def _lcs_f1(a: list[str], b: list[str]) -> float:
    return 2 * _lcs(a, b) / (len(a) + len(b)) if a and b else 0.0


def _lcs_precision(route: list[str], real: list[str]) -> float:
    """Parte de la ruta que una causa real recorrió en el mismo orden (la ruta aún no termina)."""
    return _lcs(route, real) / len(route) if route and real else 0.0


# ── Opciones y puntaje ────────────────────────────────────────────────────────────

def options_for(model: ProcessModel, steps: list[Step], unlocked: int | None) -> list[dict]:
    """Etapa desbloqueada + catálogo transversal; sin repetir nombres ni actividades ya cumplidas como decisivas."""
    visited = {s.node_id for s in steps if s.node_id}
    staged = []
    if unlocked is not None:
        staged = [{**n, "_grupo": "etapa"} for n in model.stage_nodes(unlocked)]
    else:  # última etapa: siguientes actividades aún no cumplidas dentro de ella
        cur = model.reached(steps)
        if cur is not None:
            staged = [{**n, "_grupo": "etapa"} for n in model.stage_nodes(cur) if n["id"] not in visited]
    names = {norm_label(n["label"]) for n in staged}
    trans = [{**n, "_grupo": "transversal"} for n in model.transversal_nodes() if norm_label(n["label"]) not in names]
    return staged + trans


def score_option(node: dict, *, model: ProcessModel, state: CaseState, corpus: Corpus | None, case_name: str,
                 cut_stage: int | None, unlocked: int | None, evidence_texts: list[tuple[str, str]]) -> dict:
    fam = family_of(node["label"])
    visited = [s for s in state.steps if s.node_id]
    # flujo
    preds = [s for s in visited if node["id"] in model.successors(s.node_id)]
    if preds:
        flujo, flujo_ev = 1.0, f"El flujo BPMN conecta «{preds[-1].label}» (actuación {preds[-1].seq}) con esta actividad."
    elif node["_grupo"] == "etapa":
        flujo, flujo_ev = 0.6, f"Pertenece a la etapa {model.stage_num(unlocked) or model.stage_num(model.reached(state.steps))}, sin arco directo desde lo ya cumplido."
    else:
        flujo, flujo_ev = 0.4, "Actividad transversal: admisible en cualquier etapa, sin arco del flujo principal."
    # norma
    checks = [evaluate_check(c, state) for c in fam.get("requiere", [])]
    norma = (sum(1.0 if c["cumple"] else 0.5 if c["cumple"] is None else 0.0 for c in checks) / len(checks)) if checks else 0.5
    blocked = [c for c in checks if c["cumple"] is False]
    # corpus
    prev = next((s.family["id"] for s in reversed(state.steps) if s.node_id and s.decisive), None)
    sup = corpus.support(cut_stage, node["label"], fam["id"], case_name, previous=prev) if corpus else None
    corp = sup["frecuencia"] if sup else 0.0
    # evidencia documental
    hits = []
    for rx in fam.get("indicios", []):
        for source, text in evidence_texts:
            folded = fold(text)
            # Se descarta la coincidencia negada por un formulario («Conciliación total NO»).
            m = next((m for m in re.finditer(rx, folded) if not re.match(r"\s*(?:no|\(no\))\b", folded[m.end():m.end() + 8])), None)
            if m:
                a, b = max(0, m.start() - 90), min(len(text), m.end() + 90)
                hits.append({"documento": source, "fragmento": re.sub(r"\s+", " ", text[a:b]).strip()})
                break
    documented = [c for c in checks if c["cumple"] and "Actuación" in c["evidencia"]]
    evid = 1.0 if hits else (0.6 if documented else 0.3 if not checks else 0.2)
    parts = {"flujo": flujo, "norma": round(norma, 3), "corpus": corp, "evidencia": evid}
    total = sum(WEIGHTS[k] * v for k, v in parts.items())
    if blocked:
        total *= BLOCK_FACTOR
    return {
        "nodeId": node["id"], "actividad": node["label"], "grupo": node["_grupo"],
        "etapa": model.stage_name(model.stage_index.get(node.get("stage"))) if node.get("stage") else None,
        "familia": fam["id"], "familia_nombre": fam["nombre"], "decisiva": fam["decisiva"],
        "tipo_providencia": fam["tipo"], "emisor": fam["emisor"], "articulos": fam["articulos"],
        "puntaje": round(total, 4), "componentes": parts, "pesos": WEIGHTS,
        "procede": not blocked, "precondiciones": checks, "bloqueos": [c["id"] for c in blocked],
        "flujo_detalle": flujo_ev, "corpus_detalle": sup, "indicios": hits,
    }


# Resoluciones contra las que corre el término de apelación antes de archivar.
APPEALABLE_ENDINGS = {"sentencia_negar", "sentencia", "abandono_245", "abandono_87", "inadmision", "archivo_no_completar"}


def end_options(model: ProcessModel, state: CaseState, corpus: Corpus | None, case_name: str) -> list[dict]:
    """Evento FIN como opción: solo si la última actuación decisiva conecta con él en el flujo."""
    done, ends = concluding_step(model, state.steps)
    if not done:
        return []
    fam = family_by_id("fin")
    checks = [evaluate_check(c, state) for c in
              ["sin_apelacion"] + (["plazo_apelacion_vencido"] if done.family["id"] in APPEALABLE_ENDINGS else [])]
    norma = sum(1.0 if c["cumple"] else 0.5 if c["cumple"] is None else 0.0 for c in checks) / len(checks)
    blocked = [c for c in checks if c["cumple"] is False]
    sup = corpus.ending_support(done.family["id"], case_name) if corpus else None
    evid = 1.0 if state.texts.get(done.seq) else 0.6
    parts = {"flujo": 1.0, "norma": round(norma, 3), "corpus": sup["frecuencia"] if sup else 0.0, "evidencia": evid}
    total = sum(WEIGHTS[k] * v for k, v in parts.items()) * (BLOCK_FACTOR if blocked else 1.0)
    hyp = bool(done.raw.get("_hipotetica"))
    return [{
        "nodeId": end_id, "actividad": FIN_LABEL, "grupo": "fin", "etapa": None,
        "familia": fam["id"], "familia_nombre": fam["nombre"], "decisiva": True,
        "tipo_providencia": fam["tipo"], "emisor": fam["emisor"], "articulos": done.family.get("articulos") or [],
        "puntaje": round(total, 4), "componentes": parts, "pesos": WEIGHTS,
        "procede": not blocked, "precondiciones": checks, "bloqueos": [c["id"] for c in blocked],
        "flujo_detalle": (f"El flujo BPMN conecta «{done.label}» ({'actuación especulada' if hyp else 'actuación ' + str(done.seq)}) "
                          "con el evento FIN: el proceso puede concluir."),
        "corpus_detalle": sup, "indicios": [],
        "conclusion": {"seq": done.seq, "actividad": done.label, "familia": done.family["id"],
                       "familia_nombre": done.family.get("nombre"), "fecha": done.fecha, "hipotetica": hyp},
    } for end_id in ends[:1]]


def rank(model: ProcessModel, state: CaseState, *, corpus: Corpus | None, case_name: str, cut_stage: int | None,
         unlocked: int | None, evidence_texts: list[tuple[str, str]]) -> list[dict]:
    ranked = [score_option(n, model=model, state=state, corpus=corpus, case_name=case_name, cut_stage=cut_stage,
                           unlocked=unlocked, evidence_texts=evidence_texts)
              for n in options_for(model, state.steps, unlocked)]
    ranked += end_options(model, state, corpus, case_name)
    ranked.sort(key=lambda o: (-o["puntaje"], o["grupo"] not in ("fin", "etapa"), o["actividad"]))
    for i, o in enumerate(ranked, 1):
        o["posicion"] = i
    return ranked


def why(option: dict, best: dict, model_code: str) -> str:
    """Explicación en lenguaje llano, solo con hechos de la traza."""
    parts = [option["flujo_detalle"]]
    ok = [c for c in option["precondiciones"] if c["cumple"]]
    bad = [c for c in option["precondiciones"] if c["cumple"] is False]
    if ok:
        parts.append("Se cumple: " + "; ".join(f"{c['descripcion'].lower()} ({c['articulo']} COGEP)" for c in ok) + ".")
    if bad:
        parts.append("No se cumple: " + "; ".join(f"{c['descripcion'].lower()} ({c['articulo']} COGEP) — {c['evidencia']}" for c in bad) + ".")
    sup = option.get("corpus_detalle")
    if sup and sup.get("tipo") == "fin":
        if sup["causas"]:
            parts.append(f"En el corpus, {sup['misma_actividad']} de {sup['causas']} causas concluidas del flujo {model_code} "
                         f"terminaron con «{option['conclusion']['familia_nombre']}».")
    elif sup and sup.get("causas_tras"):
        parts.append(f"En el corpus, tras «{sup['tras'].replace('_', ' ')}», {sup['siguieron_igual']} de {sup['causas_tras']} causas "
                     "continuaron con una actuación de esta misma naturaleza.")
    elif sup and sup["causas"]:
        parts.append(f"En el corpus, {sup['misma_actividad']} de {sup['causas']} causas del flujo {model_code} que llegaron a esta etapa "
                     f"continuaron con esta actividad ({sup['misma_familia']} con la misma familia procesal).")
    if option["indicios"]:
        parts.append(f"Indicio documental en «{option['indicios'][0]['documento']}»: «{option['indicios'][0]['fragmento']}».")
    if option is best or option["nodeId"] == best["nodeId"]:
        parts.insert(0, "Es la opción mejor sustentada entre las disponibles.")
    elif option.get("posicion") is None:          # elegida fuera del orden del flujo (etapa posterior)
        parts.insert(0, f"Está fuera del orden del flujo; la mejor sustentada en este punto es «{best['actividad']}».")
    else:
        parts.insert(0, f"Ocupa la posición {option['posicion']}; la mejor sustentada es «{best['actividad']}» "
                        f"({best['puntaje']:.0%} frente a {option['puntaje']:.0%}).")
    return " ".join(parts)
