"""Comparación de la providencia generada con la providencia real y cálculo de la efectividad.

Componentes (0–1) y pesos declarados; un componente que no aplica (p. ej., el documento real
no cita artículos) se excluye y los pesos restantes se renormalizan:

* decision (0,35)    — la familia procesal y las señales dispositivas coinciden con las del documento real.
* contenido (0,25)   — similitud léxica: media del coseno de frecuencias y ROUGE-L (F1) sobre palabras.
* normativa (0,15)   — artículos del COGEP citados en común (F1).
* hechos (0,15)      — datos del documento real presentes en el borrador (causa, judicatura, ciudad, partes, fechas).
* estructura (0,10)  — secciones comunes (vistos, considerandos, razón, disposición, cierre).
La distancia en días hábiles entre la fecha del borrador y la real se informa aparte (no pondera):
en el modo validación la fecha de la decisión es, por diseño, la de la actuación real.

Con «cross_case» la referencia es una providencia real de otra causa (efectividad frente al corpus):
los hechos son de otra causa y ese componente se excluye.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date, datetime
from typing import Callable

from legaltechgov.modulos.harness.dominio.catalogo import family_by_id as family_of_id
from legaltechgov.modulos.harness.dominio.documentos import citations, decision_signals, sections
from legaltechgov.modulos.harness.dominio.fechas import find_dates, fold
from legaltechgov.modulos.harness.dominio.ranking import dispositive


WEIGHTS = {"decision": 0.35, "contenido": 0.25, "normativa": 0.15, "hechos": 0.15, "estructura": 0.10}
DISPOSITIVE = {"ejecutoria", "abandono", "archivo", "inicio_ejecucion", "mandamiento", "perito", "desocupacion",
               "con_lugar", "sin_lugar", "conciliacion", "convocatoria", "apelacion", "remision"}
STOPWORDS = set("""a al ante bajo con contra de del desde en entre hacia hasta para por segun sin sobre tras el la los las
lo un una unos unas y o u e ni que se su sus le les es son ser como cuando donde este esta estos estas ese esa esos esas
no si ya mas muy tambien dicho dicha mismo misma cual quien fue han ha sido hay asi pues""".split())
MAX_LCS_TOKENS = 1500


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", fold(text)) if len(w) > 2 and w not in STOPWORDS]


def cosine(a: list[str], b: list[str]) -> float:
    ca, cb = Counter(a), Counter(b)
    dot = sum(ca[t] * cb[t] for t in ca.keys() & cb.keys())
    na, nb = math.sqrt(sum(v * v for v in ca.values())), math.sqrt(sum(v * v for v in cb.values()))
    return dot / (na * nb) if na and nb else 0.0


def rouge_l(a: list[str], b: list[str], limit: int = MAX_LCS_TOKENS) -> float:
    a, b = a[:limit], b[:limit]
    if not a or not b:
        return 0.0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, 1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    lcs = prev[-1]
    p, r = lcs / len(a), lcs / len(b)
    return 2 * p * r / (p + r) if p + r else 0.0


def _f1(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return 2 * inter / (len(a) + len(b))


def _facts(real_text: str, ctx: dict) -> dict[str, str]:
    """Datos verificables del documento real que un buen borrador debería contener."""
    folded = fold(real_text)
    out = {}
    num = re.sub(r"\W", "", ctx.get("juicio") or "")
    if num and num.lower() in re.sub(r"[\W\u00ad]", "", folded):
        out["causa"] = num
    for key in ("judicatura", "ciudad"):
        if ctx.get(key) and fold(ctx[key]) in folded:
            out[key] = ctx[key]
    for key in ("actor", "demandado"):
        if ctx.get(key):
            surname = fold(ctx[key]).split()[0]
            if len(surname) > 3 and surname in folded:
                out[key] = surname
    for d in find_dates(real_text)[1:8]:            # fechas mencionadas en el cuerpo (no la del encabezado)
        if d["rol"] == "mencion":
            out[f"fecha {d['fecha']}"] = d["fecha"]
    return out


def compare(generated: str, real: str, *, family: str, real_family: str, real_date: str | None, draft_date: str | None,
            ctx: dict, business_days: Callable[[datetime, datetime], int] | None = None, index=None,
            cross_case: bool = False, lcs_tokens: int = MAX_LCS_TOKENS) -> dict:
    tg, tr = tokens(generated), tokens(real)
    cos, rl = cosine(tg, tr), rouge_l(tg, tr, lcs_tokens)
    comp: dict[str, float | None] = {}
    detail: dict[str, object] = {}

    sig_g = set(decision_signals(dispositive(fold(generated)))) & DISPOSITIVE
    sig_r = set(decision_signals(dispositive(fold(real)))) & DISPOSITIVE
    sig = (len(sig_g & sig_r) / len(sig_g | sig_r)) if (sig_g or sig_r) else 1.0
    # La decisión coincide por la familia registrada en el SATJE o, si la etiqueta difiere, por el contenido:
    # la parte resolutiva del documento real contiene todas las señales propias de la familia elegida.
    own = set(family_of_id(family).get("senales") or []) & DISPOSITIVE
    by_content = bool(own) and own <= sig_r
    family_match = family == real_family or by_content
    comp["decision"] = round(0.7 * (1.0 if family_match else 0.0) + 0.3 * sig, 4)
    detail["decision"] = {"misma_familia": family == real_family, "coincide_por_contenido": by_content and family != real_family,
                          "senales_generadas": sorted(sig_g),
                          "senales_reales": sorted(sig_r), "comunes": sorted(sig_g & sig_r)}

    comp["contenido"] = round((cos + rl) / 2, 4)
    detail["contenido"] = {"coseno": round(cos, 4), "rouge_l_f1": round(rl, 4), "palabras_generadas": len(tg),
                           "palabras_reales": len(tr)}

    art_r = {c["numero"] for c in citations([real], index) if c["ley"] in ("COGEP", "Sin ley explícita")}
    art_g = {c["numero"] for c in citations([generated], index) if c["ley"] in ("COGEP", "Sin ley explícita")}
    if art_r:
        comp["normativa"] = round(_f1(art_g, art_r), 4)
    else:
        comp["normativa"] = None
    detail["normativa"] = {"reales": sorted(art_r), "generados": sorted(art_g), "comunes": sorted(art_g & art_r),
                           "faltantes": sorted(art_r - art_g), "adicionales": sorted(art_g - art_r),
                           **({} if art_r else {"nota": "El documento real no cita artículos: componente excluido."})}

    facts = {} if cross_case else _facts(real, ctx)
    gfold = re.sub(r"[\W\u00ad]", " ", fold(generated))
    present = {k: v for k, v in facts.items() if re.sub(r"[\W\u00ad]", " ", fold(v)) in gfold
               or re.sub(r"\W", "", fold(v)) in re.sub(r"\W", "", gfold)}
    if facts:
        # Las fechas del documento real se comparan también en su forma larga.
        for k, v in facts.items():
            if k.startswith("fecha") and k not in present:
                d = date.fromisoformat(v)
                if fold(f"{d.day} de") in gfold and str(d.year) in gfold:
                    present[k] = v
        comp["hechos"] = round(len(present) / len(facts), 4)
    else:
        comp["hechos"] = None
    detail["hechos"] = {"del_documento_real": sorted(facts), "presentes": sorted(present),
                        "faltantes": sorted(set(facts) - set(present)),
                        **({"nota": "Referencia de otra causa: los hechos no son comparables."} if cross_case else {})}

    sec_g, sec_r = set(sections(generated)), set(sections(real))
    comp["estructura"] = round(len(sec_g & sec_r) / len(sec_g | sec_r), 4) if (sec_g or sec_r) else None
    detail["estructura"] = {"reales": sorted(sec_r), "generadas": sorted(sec_g)}

    if real_date and draft_date and business_days:
        a, b = sorted([datetime.fromisoformat(real_date[:10]), datetime.fromisoformat(draft_date[:10])])
        gap = business_days(a, b)
        detail["oportunidad"] = {"fecha_real": real_date[:10], "fecha_propuesta": draft_date[:10], "dias_habiles_de_diferencia": gap}

    used = {k: v for k, v in comp.items() if v is not None}
    weight = sum(WEIGHTS[k] for k in used)
    score = sum(WEIGHTS[k] * v for k, v in used.items()) / weight if weight else 0.0
    return {"efectividad": round(score, 4), "componentes": comp, "pesos": WEIGHTS,
            "componentes_excluidos": sorted(k for k, v in comp.items() if v is None), "detalle": detail}
