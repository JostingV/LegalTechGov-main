"""Asistente COGEP: responde preguntas sobre la causa seleccionada sin LLM.

Cada respuesta sale de una fuente verificable y la declara en ``fuentes``:
el expediente del SATJE, el razonador de términos (cogep_kb.json), el análisis
documental y el Harness XAI, o el índice normativo del COGEP (BM25).

La pregunta se interpreta con palabras completas (no subcadenas: «solicitó» no
es «citó», «todavía» no es «vía», «parte 2» no es un artículo) y con dos ejes:
el acto procesal mencionado (sentencia, citación…) y lo que se pregunta de él
(si existe, cuándo, qué plazo tiene, qué es). Si no hay una respuesta en los
datos, lo dice; nunca inventa.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable

try:
    from pilot.xai.harness.drafting import nice_label
except Exception:                                   # pragma: no cover - el asistente funciona sin el harness
    def nice_label(label: str) -> str:
        t = str(label or "").strip().lower()
        return t[:1].upper() + t[1:]

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
ESTADO = {"CUMPLE": "a tiempo", "ALERTA": "con retraso leve", "INCUMPLE": "fuera de plazo", "NO_EVALUABLE": "no evaluable"}
ICONO = {"CUMPLE": "✅", "ALERTA": "🟡", "INCUMPLE": "🔴"}

# Acto procesal mencionado: «palabra» exacta o «prefijo*». El orden importa:
# «ejecutoriada» es ejecutoría (no ejecución) e «inadmisión» no es calificación.
ACTOS: list[tuple[str, tuple[str, ...]]] = [
    ("act_ejecutoria", ("ejecutori*",)),
    ("act_mandamiento", ("mandamiento*", "ejecucion", "ejecuciones", "ejecutar")),
    ("act_apelacion", ("apela*", "apelo", "recurso*", "recurri*", "impugn*")),
    ("act_inadmision", ("inadmi*",)),
    ("act_sentencia", ("sentencia*", "fallo", "fallar", "resolucion final")),
    ("act_convocatoria", ("convoca*",)),
    ("act_audiencia", ("audiencia*",)),
    ("act_contestacion", ("contest*",)),
    ("act_citacion", ("citacion*", "citar", "cito", "citado*", "citada*", "citaron")),
    ("act_calificacion", ("calific*", "admision", "admitio", "admitida", "admitido")),
    ("act_notificacion", ("notific*",)),
    ("act_embargo", ("embarg*", "apremio*")),
    ("act_oposicion", ("oposicion", "opuso", "excepciones")),
    ("act_pago", ("pago", "pagos", "pagar", "pago")),
    ("act_archivo", ("archivo", "archivada", "archivado", "archivar")),
    ("act_recepcion", ("recepcion",)),
]

# Cómo nombrar el acto en la sugerencia «¿Qué plazo hay para …?» (con una palabra que el detector reconoce).
PLAZO_DE = {"act_sentencia": "la sentencia", "act_apelacion": "apelar", "act_contestacion": "contestar la demanda",
            "act_citacion": "la citación", "act_audiencia": "la audiencia", "act_mandamiento": "cumplir el mandamiento",
            "act_calificacion": "calificar la demanda", "act_pago": "el pago"}

STOP = set("""a al algo alguna alguno algun ante como con cual cuales de del el en es esta este esto fue ha han hay la las le lo los
me mi muy no o para pero por que se si sin sobre su sus te tiene un una uno y ya causa juicio proceso expediente caso dime quiero
saber puedes podrias favor""".split())


def norm(text: str) -> str:
    text = unicodedata.normalize("NFD", str(text or "").lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def fecha(value: Any) -> str:
    d = _date(value)
    return f"{d.day} {MESES[d.month - 1]} {d.year}" if d else "—"


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"([A-Za-z]{3})\w*\s+(\d{1,2})\s+(\d{4})", s)          # SATJE: «Ene 18 2022  4:48PM»
    if m and norm(m[1]) in MESES:
        return date(int(m[3]), MESES.index(norm(m[1])) + 1, int(m[2]))
    return None


@dataclass
class ChatDeps:
    load_case: Callable[[str], dict | None]          # expediente SATJE: cabecera, actividades, label
    reason: Callable[[dict], dict]                    # razonador de términos COGEP
    kb: Callable[[], dict]
    match_act: Callable[[dict, str, str], dict | None]
    business_days: Callable[[datetime, datetime], int]
    harness: Any = None                               # módulo pilot.xai.harness.service
    harness_deps: Callable[[], Any] | None = None
    verify_ledger: Callable[[str], dict] | None = None
    today: Callable[[], date] = date.today


class Question:
    """Pregunta normalizada con detección por palabras completas."""

    def __init__(self, text: str):
        q = norm(text).strip()
        self.greeting = bool(re.match(r"^(hola|buen[oa]s(\s+(dias|tardes|noches))?|saludos|que tal)\b", q))
        q = re.sub(r"^(hola|buen[oa]s(\s+(dias|tardes|noches))?|saludos|que tal)\b[\s,.!¡]*", "", q)
        self.text = q
        self.words = re.findall(r"[a-z0-9]+", q)
        self.content = [w for w in self.words if w not in STOP]

    def has(self, *patterns: str) -> bool:
        for p in patterns:
            if " " in p:
                rx = r"\b" + re.escape(p).replace(r"\*", r"\w*") + (r"" if p.endswith("*") else r"\b")
                if re.search(rx, self.text):
                    return True
            elif p.endswith("*"):
                if any(w.startswith(p[:-1]) for w in self.words):
                    return True
            elif p in self.words:
                return True
        return False

    def act(self) -> str | None:
        return next((aid for aid, pats in ACTOS if self.has(*pats)), None)

    def article(self) -> tuple[int, str] | None:
        m = re.search(r"\bart(?:iculos?|s)?\b\.?\s*(\d{1,4})(?:\s*[.,]\s*(\d{1,2}))?", self.text)
        return (int(m[1]), m[2] or "") if m else None


def _reply(answer: str, intent: str, sugerencias: list[str], fuentes: list[str]) -> dict:
    return {"answer": answer.strip(), "intent": intent, "sugerencias": sugerencias[:3], "fuentes": fuentes}


class Case:
    """Datos de la causa que el asistente consulta, calculados solo cuando se necesitan."""

    def __init__(self, deps: ChatDeps, file: str, data: dict):
        self.deps, self.file, self.data = deps, file, data
        self.cab = data.get("cabecera") or {}
        self.kb = deps.kb()
        acts = data.get("actividades") or []
        self.acts = sorted(acts, key=lambda a: (str(a.get("FechaProvidencia") or ""), int(str(a.get("Secuencia") or 0) or 0)))
        self._reasoned = self._docs = self._hdeps = None

    @property
    def j(self) -> dict:
        if self._reasoned is None:
            self._reasoned = self.deps.reason(self.data)
        return self._reasoned

    @property
    def rules(self) -> list[dict]:
        return self.j.get("resultados") or []

    @property
    def proc(self) -> dict:
        return self.j.get("procedimiento") or {}

    def hdeps(self):
        if self._hdeps is None and self.deps.harness_deps:
            self._hdeps = self.deps.harness_deps()
        return self._hdeps

    def trajectory(self):
        """(modelo, pasos trazados, paso que conduce al FIN o None) según el Harness XAI; None si no está disponible."""
        if getattr(self, "_traj", False) is False:
            self._traj = None
            h, hd = self.deps.harness, self.hdeps()
            if h is not None and hd is not None:
                try:
                    from pilot.xai.harness.ranking import concluding_step
                    data = hd.load_case(self.file)
                    model = h.model_for(hd, data)
                    steps = model.trace(data.get("pasos") or [])
                    self._traj = (model, steps, concluding_step(model, steps)[0])
                except Exception:
                    self._traj = None
        return self._traj

    def docs(self) -> dict | None:
        if self._docs is None and self.deps.harness and self.hdeps() is not None:
            try:
                self._docs = self.deps.harness.case_documents(self.hdeps(), self.file, ocr=False)
            except Exception:
                self._docs = {}
        return self._docs or None

    def act_info(self, aid: str) -> dict:
        return next((a for a in self.kb.get("actos", []) if a["id"] == aid), {"id": aid, "nombre": aid})

    def act_name(self, aid: str) -> str:
        return self.act_info(aid).get("nombre", aid)

    def occurrences(self, aid: str) -> list[dict]:
        out = []
        for a in self.acts:
            m = self.deps.match_act(self.kb, a.get("NombreProvidencia"), a.get("TipoProvidencia"))
            if m and m.get("id") == aid:
                out.append(a)
        return out

    def rule_line(self, r: dict) -> str:
        days = f" — {r['dias']} de {r['termino_dias']} días hábiles" if r.get("dias") is not None else ""
        extra = f" (+{r['exceso']})" if r.get("exceso") else ""
        return f"{ICONO.get(r['estado'], '•')} {r['nombre']} ({r['articulo']}): {ESTADO.get(r['estado'], r['estado'])}{days}{extra}"

    def rule_def(self, r: dict) -> dict:
        return next((k for k in self.kb.get("reglas", []) if k["id"] == r.get("regla")), {})

    def rules_to(self, aid: str) -> list[dict]:
        """Términos evaluados cuyo acto final es aid."""
        return [r for r in self.rules if (r.get("acto_hasta") or self.rule_def(r).get("acto_hasta")) == aid]

    def missing_for(self, r: dict) -> str:
        """Por qué un término no es evaluable, en palabras: qué acto falta en el expediente."""
        d = self.rule_def(r)
        names = [self.act_name(a) for a in (d.get("acto_desde"), d.get("acto_hasta")) if a and not self.occurrences(a)]
        return f"no consta {' ni '.join(n.lower() for n in names)}" if names else "las fechas no permiten calcularlo"

    def applies(self, rule: dict) -> bool:
        procs = rule.get("procedimientos") or []
        return not procs or self.proc.get("id") in procs


# ── Respuestas ──────────────────────────────────────────────────────────────────

def answer(deps: ChatDeps, file: str, question: str) -> dict:
    q = Question(question[:1000])
    if not file:
        return _reply("Primero elija una causa en el selector «Causa / Expediente» y vuelva a preguntarme.", "sin_causa", [], [])
    data = deps.load_case(file)
    if not data:
        return _reply("No pude abrir el expediente de esta causa.", "error", [], [])
    c = Case(deps, file, data)

    if not q.words:
        return _help(c, q.greeting)
    if q.has("gracias", "ok", "vale", "perfecto", "listo") and len(q.content) <= 2:
        return _reply("Con gusto. ¿Algo más sobre la causa?", "gracias", ["¿Qué actuación sigue?", "¿Qué plazos se incumplieron?"], [])
    if q.has("ayuda", "puedes", "podrias hacer", "sabes", "funciona", "opciones") and not q.act():
        return _help(c, False)

    art = q.article()
    if art:
        return _article(c, *art)
    if q.has("siguiente", "sigue", "proxim*", "recomiend*", "recomendac*", "que hago", "que debo", "que corresponde", "que procede"):
        return _next(c)
    aid = q.act()
    if q.has("incumpl*", "retras*", "atras*", "alerta*", "vencid*", "demora*", "mora", "fuera de plazo") and not aid:
        return _breaches(c)
    if aid:
        return _act(c, q, aid)
    if q.has("salud", "diagnostic*", "como va", "como esta", "evaluacion general"):
        return _health(c)
    if q.has("actor", "actora", "demandad*", "demandant*", "partes", "accionante*", "quien demanda", "arrendatari*", "arrendador*"):
        return _parties(c)
    if q.has("juez", "jueza", "juzgador*", "judicatura", "unidad judicial", "quien tramit*", "secretari*", "responsable*"):
        return _court(c)
    if q.has("estado", "activa", "activo", "conclu*", "finaliz*", "terminad*", "etapa actual", "en que etapa", "en que va", "donde esta", "vigente"):
        return _status(c)
    if q.has("plazo*", "termino*", "terminos"):
        return _terms(c)
    if q.has("procedimiento", "via procesal", "sumario", "ordinario", "monitorio", "etapas", "tipo de proceso"):
        return _procedure(c)
    if q.has("historial", "actuaciones", "movimientos", "cronolog*", "providencias", "cuantas", "ultim*", "primera"):
        return _history(c, q)
    if q.has("inicio", "inicia*", "ingres*", "empez*", "duracion", "dura", "lleva", "cuanto tiempo", "antiguedad"):
        return _dates(c)
    if q.has("cuantia", "monto", "valor", "dinero", "cuanto reclama", "cuanto se reclama", "canon", "renta"):
        return _amount(c)
    if q.has("materia", "trata", "asunto", "sobre que", "tipo de juicio", "pretension", "pide", "reclama", "hechos"):
        return _subject(c)
    if q.has("documento*", "pdf*", "archivos", "escritos", "anexos", "ocr"):
        return _documents(c)
    if q.has("blockchain", "integridad", "ledger", "hash", "alterad*", "cadena", "fabric", "anclaj*", "anclad*", "manipul*"):
        return _integrity(c)
    return _legal(c, q)


def _help(c: Case, greeting: bool) -> dict:
    return _reply(
        f"{'Hola. ' if greeting else ''}Respondo sobre esta causa con datos verificables, sin inventar: plazos y su cumplimiento, "
        "cada actuación (sentencia, citación, apelación…), las partes, el estado y la etapa, la siguiente actuación sugerida "
        "por el Harness XAI, los documentos y lo que dice un artículo del COGEP.",
        "ayuda", ["¿En qué estado está la causa?", "¿Qué actuación sigue?", "¿Qué plazos se incumplieron?"], [])


def _health(c: Case) -> dict:
    j = c.j
    ev = [r for r in c.rules if r["estado"] != "NO_EVALUABLE"]
    lines = [j.get("resumen") or "Sin evaluación."]
    if ev:
        lines += [""] + [c.rule_line(r) for r in ev]
    off = len(c.rules) - len(ev)
    if off:
        lines.append(f"\n{off} término(s) no se evalúan porque esta causa aún no tiene los actos que los activan.")
    return _reply("\n".join(lines), "salud", ["¿Qué plazos se incumplieron?", "¿En qué estado está la causa?", "¿Qué actuación sigue?"],
                  ["Razonador COGEP (cogep_kb.json)", "Expediente SATJE"])


def _breaches(c: Case) -> dict:
    ev = [r for r in c.rules if r["estado"] != "NO_EVALUABLE"]
    bad = [r for r in ev if r["estado"] in ("INCUMPLE", "ALERTA")]
    if not ev:
        text = "Ningún término es evaluable todavía: faltan en el expediente los actos que los activan."
    elif not bad:
        text = f"Ninguno. Los {len(ev)} término(s) evaluables se cumplieron:\n" + "\n".join(c.rule_line(r) for r in ev)
    else:
        text = f"{len(bad)} término(s) con problemas:\n\n" + "\n\n".join(f"{c.rule_line(r)}\n{_span(r)}" for r in bad)
        text += "\n\nPregúnteme por un término concreto para ver la norma completa."
    return _reply(text, "incumplimientos", ["¿Cómo está la salud del juicio?", "¿En qué estado está la causa?"],
                  ["Razonador COGEP (cogep_kb.json)", "Expediente SATJE"])


def _span(r: dict) -> str:
    m = re.search(r"Entre el .*? d[ií]as h[aá]biles\.", r.get("dictamen") or "")
    return m[0] if m else ""


def _terms(c: Case) -> dict:
    ev = [r for r in c.rules if r["estado"] != "NO_EVALUABLE"]
    off = [r for r in c.rules if r["estado"] == "NO_EVALUABLE"]
    lines = [f"Términos del {c.proc.get('nombre', 'procedimiento')} evaluados en esta causa (días hábiles, Art. 73):"]
    lines += [c.rule_line(r) for r in ev] or ["Ninguno evaluable todavía."]
    if off:
        lines.append("\nSin evaluar (faltan sus actos): " + ", ".join(r["nombre"] for r in off) + ".")
    lines.append("\nPregúnteme por un acto concreto, por ejemplo «¿qué plazo hay para contestar la demanda?».")
    return _reply("\n".join(lines), "plazos", ["¿Qué plazo hay para contestar la demanda?", "¿Qué plazos se incumplieron?"],
                  ["Razonador COGEP (cogep_kb.json)"])


def _act(c: Case, q: Question, aid: str) -> dict:
    name = c.act_name(aid)
    info = c.act_info(aid)
    occ = c.occurrences(aid)
    rules = c.rules_to(aid)
    kb_rules = [r for r in c.kb.get("reglas", []) if r.get("acto_hasta") == aid and c.applies(r)]
    fuentes = ["Expediente SATJE", "Razonador COGEP (cogep_kb.json)"]
    sug = ["¿Qué actuación sigue?", "¿En qué estado está la causa?"]

    if q.has("que es", "que significa", "en que consiste", "para que sirve", "define", "definicion"):
        text = f"{name}: acto previsto en {info.get('articulo', 'el COGEP')} del COGEP."
        idx = _index(c)
        own = idx.resolve(info.get("articulo", "")) if idx is not None and info.get("articulo") else []
        extra = ([f"{a.label} — {a.title}: «{a.excerpt(n, limit=420)}»" for a, n in own[:1]]
                 or _legal_hits(c, f"{name} {' '.join(q.content)}", k=1))
        if extra:
            text += "\n\n" + extra[0]
            fuentes.append("COGEP (índice normativo)")
        return _reply(text, "acto_concepto:" + aid, sug, fuentes)

    if q.has("plazo*", "termino*", "dias", "cuanto tiempo", "vence*", "venci*"):
        if not kb_rules:
            return _reply(f"El COGEP parametrizado en el sistema no fija un término propio para {name.lower()}.",
                          "acto_plazo:" + aid, sug, fuentes)
        lines = []
        for kr in kb_rules:
            ev = next((r for r in rules if r.get("regla") == kr["id"]), None)
            lines.append(f"{kr['nombre']}: {kr['termino_dias']} días hábiles ({kr['articulo']}), contados desde "
                         f"{c.act_name(kr.get('acto_desde')).lower()}.")
            if kr.get("texto_norma"):
                lines.append(f"«{kr['texto_norma']}»")
            if ev and ev["estado"] != "NO_EVALUABLE":
                lines.append(f"En esta causa: {ev['dias']} de {ev['termino_dias']} días → {ESTADO[ev['estado']]}.")
            elif ev:
                lines.append(f"En esta causa no se puede evaluar: {c.missing_for(ev)}.")
            lines.append("")
        return _reply("\n".join(lines), "acto_plazo:" + aid, ["¿Qué plazos se incumplieron?"] + sug, fuentes)

    # ¿consta?, ¿cuándo?: lo que hay en el expediente
    sentencia = c.occurrences("act_sentencia")
    if aid == "act_ejecutoria":
        if not occ:
            text = "No consta razón de ejecutoria en el expediente."
        else:
            e = occ[-1]
            prev = [a for a in c.acts if str(a.get("FechaProvidencia")) <= str(e.get("FechaProvidencia")) and a is not e
                    and str(a.get("TipoProvidencia") or "").upper().startswith(("AUTO", "RESOLUCION", "SENTENCIA"))]
            what = "la sentencia" if sentencia else (f"«{nice_label(prev[-1].get('NombreProvidencia'))}»" if prev else "la última resolución")
            text = f"Sí. Consta la ejecutoria de {what}: «{nice_label(e.get('NombreProvidencia'))}» del {fecha(e.get('FechaProvidencia'))}."
            if not sentencia:
                text += " La causa no tiene sentencia."
    elif occ:
        first = occ[0]
        if len(occ) == 1:
            text = f"Sí. {name}: «{nice_label(first.get('NombreProvidencia'))}» del {fecha(first.get('FechaProvidencia'))}."
        else:
            text = f"Sí. Constan {len(occ)} actuaciones de {name.lower()}:\n" + "\n".join(
                f"• {fecha(a.get('FechaProvidencia'))} — {nice_label(a.get('NombreProvidencia'))}" for a in occ[:6])
    else:
        text = f"No consta {name.lower()} en el expediente."
        if aid == "act_apelacion" and sentencia and c.occurrences("act_ejecutoria"):
            e = c.occurrences("act_ejecutoria")[-1]
            text += f" La sentencia quedó ejecutoriada el {fecha(e.get('FechaProvidencia'))}, así que ya no cabe apelarla."
    for r in rules:
        if r["estado"] != "NO_EVALUABLE":
            text += f"\n\nTérmino ({r['articulo']}): {r['dias']} de {r['termino_dias']} días hábiles → {ESTADO[r['estado']]}."
    first = [f"¿Qué plazo hay para {PLAZO_DE.get(aid, 'este acto')}?"] if kb_rules and aid in PLAZO_DE else []
    return _reply(text, "acto:" + aid, first + sug, fuentes)


def _parties(c: Case) -> dict:
    d = c.docs()
    p = (d or {}).get("partes") or {}
    if not (p.get("actor") or p.get("demandado")):
        return _reply("No pude identificar las partes en los documentos de esta causa (el SATJE no las registra).",
                      "partes", ["¿De qué trata la causa?"], ["Documentos de la causa"])
    text = f"Actor: {p.get('actor') or 'no identificado'}\nDemandado: {p.get('demandado') or 'no identificado'}"
    return _reply(text, "partes", ["¿De qué trata la causa?", "¿Se citó al demandado?"], ["Documentos de la causa (acta de sorteo y escritos)"])


def _court(c: Case) -> dict:
    users = list(dict.fromkeys(a.get("Login") for a in c.acts if a.get("Login")))
    text = f"Judicatura: {c.cab.get('NombreJudicatura', '—')}."
    text += (f"\nUsuarios que registraron actuaciones: {', '.join(users)}." if users
             else "\nEl SATJE no registra en las actuaciones el nombre del juzgador ni del secretario.")
    return _reply(text, "juez", ["¿En qué estado está la causa?"], ["Expediente SATJE"])


def _harness_state(c: Case) -> dict | None:
    if not (c.deps.harness and c.hdeps() is not None):
        return None
    try:
        return c.deps.harness.case_overview(c.hdeps(), c.file)
    except Exception:
        return None


SENTENCIAS = {"sentencia", "sentencia_aceptar", "sentencia_negar"}


def _stage(name: str | None) -> str:
    m = re.match(r"\s*([\d.]+?)\.?\s+(.*)", str(name or ""))
    return f"{m[1]} {nice_label(m[2])}" if m else nice_label(name or "")


def _status(c: Case) -> dict:
    """Estado procesal desde la trayectoria del Harness (familias de actuación), no desde nombres sueltos."""
    lines, fuentes = [], ["Expediente SATJE"]
    tr = c.trajectory()
    if tr:
        from pilot.xai.harness.catalog import EXECUTION_FAMILIES, FINAL_FAMILIES
        model, steps, done = tr
        fuentes.append("Harness XAI")
        reached = model.reached(steps)
        if reached is not None:
            lines.append(f"Etapa alcanzada: {_stage(model.stage_name(reached))} (flujo {model.codigo}).")
        fam = lambda ids: [s for s in steps if s.family["id"] in ids]
        eje = [s for s in fam({"ejecutoria", "ejecutoria_superior"})]
        if done:
            lines.append(f"El proceso puede darse por concluido: «{nice_label(done.label)}» ({fecha(done.fecha)}) conduce al evento FIN del flujo.")
            after = [s for s in eje if s.fecha >= done.fecha]
            if after:
                lines.append(f"Esa decisión quedó ejecutoriada el {fecha(after[0].fecha)}.")
        elif fam(EXECUTION_FAMILIES):
            first = fam(EXECUTION_FAMILIES)[0]
            lines.append(f"La causa está en ejecución desde «{nice_label(first.nombre)}» ({fecha(first.fecha)}).")
        elif fam(SENTENCIAS):
            sent = fam(SENTENCIAS)[-1]
            later = [s for s in eje if s.fecha >= sent.fecha]
            lines.append(f"Hay sentencia del {fecha(sent.fecha)}" + (f", ejecutoriada el {fecha(later[0].fecha)}; no consta inicio de la ejecución."
                                                                   if later else "; no consta razón de ejecutoria."))
        elif fam(FINAL_FAMILIES - SENTENCIAS):
            fin = fam(FINAL_FAMILIES - SENTENCIAS)[-1]
            later = [s for s in eje if s.fecha >= fin.fecha]
            lines.append(f"Sin sentencia: la instancia terminó con «{nice_label(fin.nombre)}» ({fecha(fin.fecha)})"
                         + (f", ejecutoriada el {fecha(later[0].fecha)}." if later else "."))
        else:
            dec = [s for s in steps if s.decisive]
            lines.append("Aún no hay sentencia." + (f" Última decisión: «{nice_label(dec[-1].nombre)}» ({fecha(dec[-1].fecha)})." if dec else ""))
    if c.acts:
        last = c.acts[-1]
        lines.append(f"Última actuación registrada: «{nice_label(last.get('NombreProvidencia'))}» del {fecha(last.get('FechaProvidencia'))}.")
    if not tr:
        lines.append("No pude trazar la causa sobre el flujo BPMN para precisar su estado.")
    return _reply("\n".join(lines), "estado", ["¿Qué actuación sigue?", "¿Cuánto tiempo lleva la causa?"], fuentes)


def _procedure(c: Case) -> dict:
    p = c.proc
    pk = next((x for x in c.kb.get("procedimientos", []) if x["id"] == p.get("id")), {})
    etapas = " → ".join(e["nombre"] for e in pk.get("etapas", []))
    text = (f"Se tramita en {p.get('nombre', '—')} ({p.get('articulos', '')} COGEP).\n"
            f"Materia: {c.cab.get('Materia', '—')} · acción: {c.cab.get('Tipo Accion', '—')}."
            + (f"\nEtapas: {etapas}." if etapas else ""))
    return _reply(text, "procedimiento", ["¿En qué estado está la causa?", "¿Qué plazos se incumplieron?"], ["Razonador COGEP (cogep_kb.json)"])


def _history(c: Case, q: Question) -> dict:
    if not c.acts:
        return _reply("El expediente no registra actuaciones.", "historial", [], ["Expediente SATJE"])
    if q.has("ultim*") and not q.has("ultimas", "actuaciones"):
        a = c.acts[-1]
        return _reply(f"La última actuación es «{nice_label(a.get('NombreProvidencia'))}» del {fecha(a.get('FechaProvidencia'))}.",
                      "historial", ["¿Qué actuación sigue?", "Historial de actuaciones"], ["Expediente SATJE"])
    if q.has("primera"):
        a = c.acts[0]
        return _reply(f"La primera actuación es «{nice_label(a.get('NombreProvidencia'))}» del {fecha(a.get('FechaProvidencia'))}.",
                      "historial", ["Historial de actuaciones"], ["Expediente SATJE"])
    rows = [f"• {fecha(a.get('FechaProvidencia'))} — {nice_label(a.get('NombreProvidencia'))}" for a in c.acts]
    shown = rows if len(rows) <= 12 else rows[:3] + [f"  … {len(rows) - 8} más …"] + rows[-5:]
    return _reply(f"{len(c.acts)} actuaciones, en orden cronológico:\n" + "\n".join(shown) +
                  "\n\n«▶ Recorrido» las anima sobre el diagrama.", "historial",
                  ["¿En qué estado está la causa?", "¿Qué actuación sigue?"], ["Expediente SATJE"])


def _dates(c: Case) -> dict:
    start = _date(c.cab.get("FechaIngreso"))
    last = _date(c.acts[-1].get("FechaProvidencia")) if c.acts else None
    if not start:
        return _reply("El SATJE no registra la fecha de ingreso de esta causa.", "fechas", [], ["Expediente SATJE"])
    lines = [f"Ingresó el {fecha(start)}."]
    if last:
        bd = c.deps.business_days(datetime.combine(start, datetime.min.time()), datetime.combine(last, datetime.min.time()))
        lines.append(f"Última actuación: {fecha(last)} — {(last - start).days} días calendario ({bd} hábiles) desde el ingreso.")
    return _reply("\n".join(lines), "fechas", ["¿En qué estado está la causa?", "Historial de actuaciones"], ["Expediente SATJE"])


def _subject(c: Case) -> dict:
    text = (f"Asunto: {c.cab.get('Delito') or '—'}.\nMateria: {c.cab.get('Materia', '—')} · "
            f"procedimiento {c.cab.get('Tipo Accion', '—').lower()}.")
    dem = _demanda(c)
    fuentes = ["Expediente SATJE"]
    if dem.get("pretension"):
        text += f"\n\nPretensión (demanda): «{_cut(dem['pretension'], 350)}»"
        fuentes.append("Demanda (documentos de la causa)")
    elif dem.get("hechos"):
        text += f"\n\nHechos (demanda): «{_cut(dem['hechos'], 350)}»"
        fuentes.append("Demanda (documentos de la causa)")
    return _reply(text, "materia", ["¿Quiénes son las partes?", "¿En qué estado está la causa?"], fuentes)


def _amount(c: Case) -> dict:
    dem = _demanda(c)
    body = " ".join(filter(None, [dem.get("hechos"), dem.get("pretension")]))
    hits = re.findall(r"[^.;]*?(?:usd|us\$|\$|dolares|dólares)\s*[\d.,]+[^.;]*|[^.;]*?[\d.,]+\s*(?:usd|dolares|dólares)[^.;]*", body, re.I)
    if not hits:
        return _reply("El SATJE no registra la cuantía y no la encontré en el texto extraído de la demanda.", "cuantia",
                      ["¿De qué trata la causa?"], ["Expediente SATJE", "Demanda (documentos de la causa)"])
    text = "El SATJE no registra la cuantía. En la demanda se mencionan estos valores (verifique en el documento):\n" + \
        "\n".join(f"• «{_cut(h.strip(), 160)}»" for h in hits[:3])
    return _reply(text, "cuantia", ["¿De qué trata la causa?"], ["Demanda (documentos de la causa)"])


def _demanda(c: Case) -> dict:
    d = c.docs() or {}
    return next((x["demanda"] for x in d.get("documentos", []) if x.get("demanda")), {})


def _documents(c: Case) -> dict:
    d = c.docs()
    if not d:
        return _reply("La causa no tiene documentos en el expediente local.", "documentos", [], ["Documentos de la causa"])
    r = d["resumen"]
    tipos = ", ".join(f"{k.replace('_', ' ')} ({v})" for k, v in list((r.get("por_tipo") or {}).items())[:5])
    text = (f"{r['archivos']} archivos ({r['documentos_unicos']} únicos, {r['duplicados']} duplicados), {r['paginas']} páginas; "
            f"{r.get('paginas_ocr', 0)} leídas con OCR.\nTipos principales: {tipos}.\n"
            f"{r.get('actuaciones_con_documento', 0)} de {r.get('actuaciones', 0)} actuaciones tienen su documento.")
    if r.get("fechas_inconsistentes"):
        text += f"\n⚠ {r['fechas_inconsistentes']} documento(s) con fecha distinta a la del SATJE."
    text += "\n\nEl detalle está en «Análisis de la causa → Evidencia»."
    return _reply(text, "documentos", ["¿Quiénes son las partes?", "¿De qué trata la causa?"], ["Documentos de la causa"])


def _integrity(c: Case) -> dict:
    text = ("Las evaluaciones de la causa se registran en lotes Merkle anclados en Hyperledger Fabric. "
            "El estado del anclaje y la verificación están en «Análisis de la causa → Integridad».")
    if c.deps.verify_ledger:
        try:
            v = c.deps.verify_ledger(c.file)
            if "error" not in v:
                text += (f"\n\nHuella local de las {v.get('checked_blocks')} actuaciones: "
                         f"{'íntegra' if v.get('valid') else 'NO coincide'} (verificada ahora).")
        except Exception:
            pass
    return _reply(text, "integridad", ["¿En qué estado está la causa?"], ["Registro de integridad"])


def _next(c: Case) -> dict:
    h = c.deps.harness
    if not (h and c.hdeps() is not None):
        return _reply("El Harness XAI no está disponible.", "siguiente", [], [])
    try:
        o = h.options(c.hdeps(), c.file, "continuacion", limit=4)
    except Exception as exc:
        return _reply(f"El Harness XAI no pudo evaluar esta causa: {exc}", "siguiente", [], ["Harness XAI"])
    ok = [x for x in o["opciones"] if x.get("procede") is not False]
    if not ok:
        return _reply("No hay una actuación que proceda en este punto según el flujo y los antecedentes.", "siguiente", [], ["Harness XAI"])
    best, alt = ok[0], ok[1:3]
    name = "Concluir el proceso (evento FIN)" if best.get("grupo") == "fin" else nice_label(best["actividad"])
    text = (f"La actuación mejor sustentada es «{name}» ({round(best['puntaje'] * 100)}% de sustento).\n"
            f"{best.get('flujo_detalle', '')}")
    if best.get("articulos"):
        text += f"\nBase legal: {', '.join(best['articulos'])} COGEP."
    if alt:
        text += "\n\nAlternativas: " + "; ".join(f"{'Concluir el proceso (FIN)' if x.get('grupo') == 'fin' else nice_label(x['actividad'])} ({round(x['puntaje'] * 100)}%)" for x in alt) + "."
    text += "\n\nEn el diagrama, el modo «Continuación» muestra la justificación y la providencia de cada opción."
    return _reply(text, "siguiente", ["¿En qué estado está la causa?", "¿Qué plazos se incumplieron?"], ["Harness XAI (determinista)"])


def _article(c: Case, number: int, numeral: str) -> dict:
    hits = []
    idx = _index(c)
    if idx is not None:
        for art, num in idx.resolve(f"Art. {number}{'.' + numeral if numeral else ''}")[:1]:
            hits.append(f"{art.label}{' num. ' + num if num else ''} — {art.title}\n«{art.excerpt(num, limit=600)}»")
    rules = [r for r in c.kb.get("reglas", []) if number in _numbers(r.get("articulo", ""))]
    if rules:
        hits.append("El sistema lo aplica en: " + "; ".join(
            f"{r['nombre']} ({r['articulo']}, {r['termino_dias']} días hábiles)" for r in rules) + ".")
    if not idx and rules:                           # sin índice normativo: al menos el texto de la regla
        hits[-1:-1] = [f"«{r['texto_norma']}»" for r in rules if r.get("texto_norma")]
    if not hits:
        return _reply(f"No encontré el Art. {number} en el COGEP indexado ni en las reglas del sistema.", "articulo",
                      ["¿Qué dice el Art. 333?"], [])
    return _reply("\n\n".join(dict.fromkeys(hits)), "articulo", ["¿Qué plazos se incumplieron?"],
                  ["COGEP (índice normativo)", "Reglas COGEP (cogep_kb.json)"])


def _numbers(ref: str) -> set[int]:
    out: set[int] = set()
    for a, b in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", re.sub(r"\.\d+", "", ref)):
        out.update(range(int(a), int(b) + 1) if b else [int(a)])
    return out


def _index(c: Case):
    hd = c.hdeps()
    return getattr(hd, "legal_index", None) if hd is not None else None


def _legal_hits(c: Case, query: str, k: int = 2, min_score: float = 6.0) -> list[str]:
    idx = _index(c)
    if idx is None:
        return []
    return [f"{h['article']} — {h['title']}: «{h['excerpt']}»" for h in idx.search(query, k=k) if h["score"] >= min_score]


def _legal(c: Case, q: Question) -> dict:
    hits = _legal_hits(c, " ".join(q.content)) if len(q.content) >= 1 else []
    if hits:
        return _reply("No es un dato de la causa; esto es lo más relacionado en el COGEP:\n\n" + "\n\n".join(hits) +
                      "\n\n(Búsqueda por términos: verifique el artículo completo.)", "normativa",
                      ["¿Qué actuación sigue?", "¿En qué estado está la causa?"], ["COGEP (índice normativo, BM25)"])
    return _reply("No tengo ese dato en el expediente, los documentos ni el COGEP indexado. Puedo responder sobre plazos, "
                  "actuaciones, partes, estado, la siguiente actuación, documentos o un artículo del COGEP.", "fallback",
                  ["¿En qué estado está la causa?", "¿Qué actuación sigue?", "¿Qué plazos se incumplieron?"], [])


def _cut(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"
