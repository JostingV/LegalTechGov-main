"""Explicación automática de cada actuación del expediente, sin subir documentos.

Responde, sólo con hechos que ya existen, a tres preguntas:

* ¿Qué es? — el acto procesal (mismo mapeo determinista que usa el razonador,
  ``match_activity``), quién lo realiza y en qué etapa del procedimiento está.
* ¿Por qué se hizo? — el acto anterior que lo origina según las reglas de la
  base COGEP y el artículo que lo respalda, citado literalmente del texto
  oficial del COGEP (índice normativo). Nunca se redacta texto legal propio.
* ¿Cuándo? — su posición en la cronología y los plazos que cierra o abre.

No lee el contenido del documento ni emite un dictamen: el cumplimiento de
los términos lo decide el razonador.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable

from legaltechgov.modulos.cogep.dominio.actos import match_activity


EXPLAINER_VERSION = "activity-explainer@2.0.0"
SCOPE = ("Generado automáticamente con el expediente y el texto oficial del COGEP. "
         "No sustituye la valoración del juzgador.")
_OTHER_LAWS = ("COFJ", "CRE", "LOSEP", "COIP")
# Notas editoriales de reforma al inicio del artículo: "(Sustituido por … 2019).- Texto"
_REFORM_PREFIX = re.compile(r"^.{0,1200}?\)\s*\.?\s*-\s*", re.S)
_REFORM_WORDS = re.compile(r"reformad|sustituid|agregad|derogad|renumerad|incorporad|interpretad", re.I)
QUOTE_LIMIT = 260
FULL_LIMIT = 1600


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def _legal_ref(article: str) -> str:
    article = (article or "").strip()
    if not article:
        return ""
    return article if any(law in article for law in _OTHER_LAWS) else f"{article} COGEP"


def clean_article_text(text: str) -> str:
    """Quita la nota editorial de reforma que precede al texto normativo."""
    text = re.sub(r"\s+", " ", text or "").strip()
    match = _REFORM_PREFIX.match(text)
    if match and _REFORM_WORDS.search(match.group(0)):
        text = text[match.end():].strip()
    return text


def _quote(text: str, limit: int = QUOTE_LIMIT) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # fin de frase real: no el punto de un numeral ("1. ", "2. ")
    ends = [m.end() - 1 for m in re.finditer(r"(?<![\s\d])[.:](?=\s)", cut)]
    if ends and ends[-1] >= limit * 0.5:
        return cut[: ends[-1] + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def legal_basis(article_ref: str, legal_index: Any | None) -> dict[str, Any] | None:
    """Artículo que respalda el acto, con cita literal del texto oficial."""
    if not article_ref:
        return None
    basis: dict[str, Any] = {"referencia": _legal_ref(article_ref), "articulo": None, "titulo": "",
                             "cita": "", "texto": "", "pagina": None, "relacionados": [], "fuente": None}
    if any(law in article_ref for law in _OTHER_LAWS):
        basis["nota"] = "Norma de otro cuerpo legal: su texto no forma parte de la fuente oficial cargada (COGEP)."
        return basis
    found = legal_index.resolve(article_ref) if legal_index is not None else []
    if not found:
        basis["nota"] = "El texto oficial del artículo no está disponible en la fuente cargada."
        return basis
    article, numeral = found[0]
    body = clean_article_text(article.excerpt(numeral, limit=100_000))
    basis.update(
        articulo=article.label + (f", num. {numeral}" if numeral else ""),
        titulo=article.title.split("(")[0].strip(),
        cita=_quote(body),
        texto=body if len(body) <= FULL_LIMIT else body[:FULL_LIMIT].rsplit(" ", 1)[0] + "…",
        pagina=article.excerpt_page(numeral),
        relacionados=[a.label + (f".{n}" if n else "") for a, n in found[1:]],
        fuente=getattr(legal_index, "source", None),
    )
    return basis


def explain_steps(
    pasos: list[dict[str, Any]],
    *,
    kb: dict[str, Any],
    procedure: dict[str, Any],
    business_days: Callable[[datetime, datetime], int],
    parse_date: Callable[[Any], datetime | None],
    filing_date: datetime | None = None,
    legal_index: Any | None = None,
) -> list[dict[str, Any]]:
    """Devuelve una explicación por paso, en el mismo orden que ``pasos``."""

    acts = kb.get("actos", []) or []
    acts_by_id = {a["id"]: a for a in acts}
    subjects = {s["id"]: s for s in kb.get("sujetos", []) or []}
    procedure = procedure or {}
    rules = [r for r in kb.get("reglas", []) or [] if procedure.get("id") in (r.get("procedimientos") or [])]
    stages: dict[str, list[str]] = {}
    for stage in procedure.get("etapas", []) or []:
        for act_id in stage.get("actos", []) or []:
            stages.setdefault(act_id, []).append(stage.get("nombre", ""))

    facts, first = [], {}
    for paso in pasos:
        match = match_activity(acts, paso.get("NombreProvidencia"), paso.get("TipoProvidencia"))
        date = parse_date(paso.get("FechaProvidencia"))
        act = match["act"]
        facts.append({"paso": paso, "match": match, "act": act, "date": date})
        if act and date and act["id"] not in first:   # primera ocurrencia, como el razonador
            first[act["id"]] = {"seq": paso.get("seq"), "date": date}
    if "act_recepcion" not in first and filing_date:
        first["act_recepcion"] = {"seq": None, "date": filing_date}

    basis_cache: dict[str, Any] = {}
    start = filing_date or next((f["date"] for f in facts if f["date"]), None)
    ctx = {"facts": facts, "first": first, "acts": acts_by_id, "subjects": subjects, "rules": rules,
           "stages": stages, "procedure": procedure, "days": business_days, "start": start,
           "basis": lambda ref: basis_cache.setdefault(ref, legal_basis(ref, legal_index))}
    return [_explain_one(i, ctx) for i in range(len(facts))]


def _neighbour(other, date, days, acts_by_id):
    if not other:
        return None
    info = {"seq": other["paso"].get("seq"), "nombre": other["paso"].get("NombreProvidencia") or "",
            "acto": other["act"]["nombre"] if other["act"] else None, "fecha": _fmt(other["date"])}
    if date and other["date"]:
        a, b = sorted((date, other["date"]))
        info["dias_habiles"] = days(a, b)
    return info


def _explain_one(index: int, ctx: dict[str, Any]) -> dict[str, Any]:
    facts, first, days = ctx["facts"], ctx["first"], ctx["days"]
    item = facts[index]
    paso, match, act, date = item["paso"], item["match"], item["act"], item["date"]
    seq = paso.get("seq")
    previous = facts[index - 1] if index > 0 else None
    following = facts[index + 1] if index + 1 < len(facts) else None

    out: dict[str, Any] = {
        "metodo": EXPLAINER_VERSION, "alcance": SCOPE,
        "registro": {"nombre": paso.get("NombreProvidencia") or "", "tipo": paso.get("TipoProvidencia") or "",
                     "estado": paso.get("Estado") or "", "fecha": _fmt(date)},
        "cronologia": {
            "posicion": seq, "total": len(facts),
            "anterior": _neighbour(previous, date, days, ctx["acts"]),
            "siguiente": _neighbour(following, date, days, ctx["acts"]),
            "dias_habiles_desde_inicio": days(ctx["start"], date) if ctx["start"] and date and date > ctx["start"] else 0,
        },
        "acto": None, "etapas": [], "porque": {"origen": None, "fundamento": None},
        "terminos": [], "requisitos": [],
    }

    if not act:
        out["resumen"] = ("Actuación de trámite o informativa: no corresponde a un acto procesal del vocabulario "
                          "COGEP, por lo que no tiene un artículo específico ni plazos asociados.")
        return out

    subject = ctx["subjects"].get(act.get("sujeto") or "", {})
    out["acto"] = {"id": act["id"], "nombre": act.get("nombre", ""), "articulo": act.get("articulo", ""),
                   "sujeto": subject.get("nombre", ""), "rol": subject.get("rol", ""),
                   "evidencia": match.get("selected_keyword"),
                   "alternativas": [ctx["acts"][c["act_id"]]["nombre"] for c in match.get("candidates", [])[1:]
                                    if c["act_id"] in ctx["acts"]]}
    out["etapas"] = ctx["stages"].get(act["id"], [])
    out["requisitos"] = [{"descripcion": q.get("descripcion", ""), "articulo": q.get("articulo", "")}
                         for q in act.get("requisitos", []) or []]
    out["porque"]["fundamento"] = ctx["basis"](act.get("articulo", ""))

    is_first = first.get(act["id"], {}).get("seq") == seq
    for rule in ctx["rules"]:
        if rule.get("acto_hasta") == act["id"]:
            term = _closing_term(rule, act, first, is_first, ctx)
            out["terminos"].append(term)
            origin = first.get(rule.get("acto_desde"))
            if out["porque"]["origen"] is None and origin and date and origin["date"] < date:
                out["porque"]["origen"] = {"acto": term["acto_relacionado"], "paso": origin["seq"],
                                           "fecha": _fmt(origin["date"]), "regla": rule.get("id"),
                                           "termino_dias": rule.get("termino_dias"),
                                           "articulo": rule.get("articulo")}
        if rule.get("acto_desde") == act["id"] and is_first:
            out["terminos"].append(_opening_term(rule, first, ctx))

    summary = f"{act.get('nombre', '')} ({_legal_ref(act.get('articulo', ''))})"
    if subject:
        summary += f", a cargo del {subject.get('nombre', '').lower()}"
    origin = out["porque"]["origen"]
    if origin:
        summary += f". Sigue a «{origin['acto']}»" + (f" (paso {origin['paso']})" if origin["paso"] else "")
    out["resumen"] = summary + "."
    return out


def _rule_entry(rule, role, related):
    return {"regla": rule.get("id"), "nombre": rule.get("nombre", ""), "rol": role,
            "articulo": rule.get("articulo"), "termino_dias": rule.get("termino_dias"),
            "indicador": bool(rule.get("indicador")), "texto_norma": rule.get("texto_norma", ""),
            "acto_relacionado": related}


def _closing_term(rule, act, first, is_first, ctx) -> dict[str, Any]:
    origin_id = rule.get("acto_desde")
    entry = _rule_entry(rule, "cierra", ctx["acts"].get(origin_id, {}).get("nombre", origin_id))
    if not is_first:
        entry["evaluado_en_paso"] = first.get(act["id"], {}).get("seq")
    entry["evaluable"] = is_first and origin_id in first
    return entry


def _opening_term(rule, first, ctx) -> dict[str, Any]:
    target_id = rule.get("acto_hasta")
    entry = _rule_entry(rule, "abre", ctx["acts"].get(target_id, {}).get("nombre", target_id))
    origin, reached = first.get(rule.get("acto_desde")), first.get(target_id)
    if reached and origin and reached["date"] > origin["date"]:
        entry["paso_acto"] = reached["seq"]
        entry["dias_habiles_hasta_acto"] = ctx["days"](origin["date"], reached["date"])
    return entry
