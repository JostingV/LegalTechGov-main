"""Explicación por regla: norma recuperada, hechos, evidencia documental, cálculo y contrafactual.

La "generación" es restringida y determinista: cada frase de la narrativa se
compone solo con hechos verificados y con texto normativo recuperado del índice,
y referencia la evidencia que la sustenta. No se usa un modelo de lenguaje, por
lo que la explicación no puede inventar fuentes ni modificar el resultado de las
reglas (RA-16, invariante 3).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from legaltechgov.modulos.xai.aplicacion.indice_legal import REFERENCE_RE, LegalIndex


BusinessDays = Callable[[datetime, datetime], int]
Holidays = Callable[[], set]


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value)[:26], fmt)
        except ValueError:
            continue
    return None


def _selected_event(mapped: list[dict], result: dict, side: str, act_id: str | None) -> dict | None:
    if "source_facts" in result:
        source = result["source_facts"].get(side)
        if not source:
            return None
        mapping = next((e.get("mapping", {}) for e in mapped if e["seq"] == source.get("seq")), {})
        return {**source, "mapping": mapping}
    # Compatibilidad con adaptadores antiguos: nunca tomar una fecha distinta al cálculo.
    date = result.get("desde_fecha" if side == "from" else "hasta_fecha")
    return next((e for e in mapped if e.get("act_id") == act_id and _date(e.get("date"))
                 and (not date or e["date"][:10] == date[:10])), None) if act_id else None


def norm_for_rule(index: LegalIndex | None, reference: str) -> dict[str, Any]:
    if index is None:
        return {"reference": reference, "found": False, "articles": [], "retrieval": "índice normativo no disponible"}
    resolved = index.resolve(reference)
    expected = sum(min(440, max(0, int(m[2]) - int(m[1]) + 1)) if m[2] else 1
                   for m in REFERENCE_RE.finditer(reference or ""))
    return {
        "reference": reference,
        "found": bool(resolved) and len(resolved) == expected,
        "source": index.source, "source_hash": index.source_hash,
        "temporal_validation": "NOT_VALIDATED",
        "temporal_note": "Texto del PDF configurado; su vigencia para la fecha del acto requiere validación experta.",
        "retrieval": "referencia directa de la regla",
        "articles": [
            {"label": a.label + (f" num. {n}" if n else ""), "title": a.title, "page": a.excerpt_page(n), "excerpt": a.excerpt(n)}
            for a, n in resolved
        ],
        "articles_in_range": len(resolved),
    }


def _calendar(from_d: datetime, to_d: datetime, term: int, business_days: BusinessDays, holidays: Holidays) -> dict:
    bd = business_days(from_d, to_d)
    calendar_days = max(0, (to_d.date() - from_d.date()).days)
    excluded_calendar = frozenset(holidays())
    is_working = lambda moment: moment.weekday() < 5 and moment.date() not in excluded_calendar
    hol = sorted(d for d in excluded_calendar if from_d.date() < d <= to_d.date())
    deadline, cursor, counted = from_d if term == 0 else None, from_d, 0
    for _ in range(max(800, term * 3 + len(excluded_calendar)) if term > 0 else 0):
        cursor += timedelta(days=1)
        counted += int(is_working(cursor))
        if counted >= term:
            deadline = cursor
            break
    excluded = []
    cursor = from_d
    while cursor.date() < to_d.date():
        nxt = cursor + timedelta(days=1)
        if not is_working(nxt):
            excluded.append({"date": nxt.date().isoformat(),
                             "reason": "feriado o suspensión" if nxt.date() in excluded_calendar else "fin de semana"})
        cursor = nxt
    first_exceedance = deadline
    if first_exceedance:
        for _ in range(800 + len(excluded_calendar)):
            first_exceedance += timedelta(days=1)
            if is_working(first_exceedance):
                break
    return {
        "from_date": from_d.strftime("%Y-%m-%d"),
        "to_date": to_d.strftime("%Y-%m-%d"),
        "calendar_days": calendar_days,
        "business_days": bd,
        "non_working_days": max(0, calendar_days - bd),
        "holidays_in_range": [d.isoformat() for d in hol],
        "excluded_dates": excluded,
        "counting_convention": "Se excluye el día inicial y se incluye el final si es hábil.",
        "deadline_days": term,
        "deadline_date": deadline.strftime("%Y-%m-%d") if deadline else None,
        "first_exceedance_date": first_exceedance.strftime("%Y-%m-%d") if first_exceedance else None,
        "excess_days": max(0, bd - term),
        "margin_days": max(0, term - bd),
    }


def _counterfactual(status: str, calc: dict | None, from_name: str, to_name: str, missing: list[str]) -> str:
    if status == "NO_EVALUABLE":
        return ("La regla sería evaluable si el expediente registrara " + " y ".join(f"«{m}»" for m in missing) + "."
                if missing else "La regla sería evaluable con ambos actos registrados en orden cronológico.")
    if not calc:
        return ""
    if status == "CUMPLE":
        return (f"Se cumplió con {calc['margin_days']} día(s) hábil(es) de margen; habría excedido el término si «{to_name}» "
                f"se realizaba a partir del {calc['first_exceedance_date']}, manteniendo el acto inicial y el calendario.")
    return (f"Habría cumplido si «{to_name}» se realizaba hasta el {calc['deadline_date']}, es decir, "
            f"{calc['excess_days']} día(s) hábil(es) antes.")


def explain_rules(
    *,
    rule_results: list[dict],
    rules_kb: list[dict],
    acts_kb: list[dict],
    mapped_events: list[dict],
    documents: list[dict],
    index: LegalIndex | None,
    business_days: BusinessDays,
    holidays: Holidays,
) -> list[dict]:
    from legaltechgov.modulos.cogep.dominio.actos import match_activity
    rules_by_id = {r["id"]: r for r in rules_kb}
    act_names = {a["id"]: a.get("nombre", a["id"]) for a in acts_kb}
    docs_by_seq: dict[int, list[dict]] = {}
    for doc in documents:
        if doc.get("linked_seq"):
            docs_by_seq.setdefault(doc["linked_seq"], []).append(doc)

    explanations = []
    for result in rule_results:
        rule = rules_by_id.get(result.get("regla"), {})
        status = result.get("estado", "NO_EVALUABLE")
        from_id = result.get("acto_desde") or rule.get("acto_desde")
        to_id = result.get("acto_hasta") or rule.get("acto_hasta")
        from_name, to_name = act_names.get(from_id, from_id or "—"), act_names.get(to_id, to_id or "—")
        norm = norm_for_rule(index, result.get("articulo", ""))
        related = []
        if index is not None:
            query = " ".join([rule.get("nombre", ""), rule.get("texto_norma", ""), from_name, to_name])
            exclude = {int(a["label"].split()[1].split(".")[0]) for a in norm["articles"]} if norm["articles"] else set()
            related = index.search(query, k=2, exclude=exclude)

        events = {side: _selected_event(mapped_events, result, side, aid) for side, aid in (("from", from_id), ("to", to_id))}
        facts = {}
        evidence = []
        for side, act_id, name in (("from", from_id, from_name), ("to", to_id, to_name)):
            event = events[side]
            facts[side] = {
                "act_id": act_id, "act_name": name,
                "date": event["date"] if event else None,
                "satje_activity": event["activity"] if event else None,
                "satje_seq": event.get("seq") if event else None,
                "source": event.get("source", "SATJE (actuación registrada)") if event else "no registrado",
                "mapping": event.get("mapping", {}) if event else {},
            }
            if act_id == "act_recepcion" and not event and status != "NO_EVALUABLE":
                facts[side].update({"date": result.get("desde_fecha"), "source": "fecha de ingreso de la causa (cabecera SATJE)"})
            for doc in docs_by_seq.get(event.get("seq") if event else -1, []):
                date_fact = next((f for f in doc["facts"] if f["factor"] == "pronouncement_datetime"), None)
                evidence.append({
                    "side": side, "document_id": doc["document_id"], "file": doc["file"],
                    "fact": date_fact, "consistency": doc.get("date_consistency", {}),
                    "usable": bool(date_fact and date_fact.get("literal_verified") and doc.get("status") == "PROCESSED"
                                   and not any(f["factor"] == "case_number" and not f.get("details", {}).get("matches_case") for f in doc["facts"])),
                    "document_status": doc.get("status"),
                    "findings": doc.get("findings", []),
                })

        calc = None
        if status != "NO_EVALUABLE":
            d1, d2 = _date(result.get("desde_fecha")), _date(result.get("hasta_fecha"))
            if d1 and d2 and d2 >= d1 and result.get("termino_dias") is not None and int(result["termino_dias"]) >= 0:
                calc = _calendar(d1, d2, int(result.get("termino_dias") or 0), business_days, holidays)
                factor = float(result.get("thresholds", {}).get("incumple_factor", 1.25))
                days, term = calc["business_days"], calc["deadline_days"]
                expected_status = "CUMPLE" if days <= term else "ALERTA" if days <= term * factor else "INCUMPLE"
                calc.update({"alert_factor": factor, "expected_status": expected_status,
                             "matches_engine": expected_status == status and (result.get("dias") is None or result["dias"] == days)})
        missing = [facts[s]["act_name"] for s in ("from", "to") if not facts[s]["date"]]

        reasons, score = [], 1.0
        if status == "NO_EVALUABLE":
            score, reasons = 0.0, ["Faltan actos procesales para evaluar el término." if missing else "El orden cronológico de los actos no permite evaluar el término."]
        else:
            reasons.append("Fechas tomadas de actuaciones estructuradas del SATJE.")
            score -= 0.1
            reasons.append("Actos asociados por palabras clave de la ontología COGEP (revisables).")
            consistent = [e for e in evidence if e["usable"] and e["consistency"].get("status") == "CONSISTENT"]
            inconsistent = [e for e in evidence if e["consistency"].get("status") == "INCONSISTENT"]
            if consistent:
                score = min(1.0, score + 0.05)
                reasons.append(f"{len(consistent)} documento(s) confirman la fecha registrada (verificación literal).")
            if inconsistent:
                score -= 0.3
                reasons.append(f"{len(inconsistent)} documento(s) muestran una fecha distinta a la del SATJE.")
            if not evidence:
                score -= 0.2
                reasons.append("Sin documento de respaldo disponible para estos actos.")
            elif {e["side"] for e in consistent} != {"from", "to"}:
                score -= 0.2
                reasons.append("No están corroborados documentalmente ambos extremos del cálculo.")
            if any(not e["usable"] for e in evidence):
                score -= 0.3
                reasons.append("Hay evidencia no verificada, parcial o no utilizable; no confirma los hechos.")
            if any(f.get("type") == "ERROR" for e in evidence for f in e["findings"]):
                score -= 0.2
                reasons.append("Los documentos asociados contienen hallazgos que requieren revisión.")
            if not calc or not calc["matches_engine"]:
                score = 0.0
                reasons.append("No se pudo reproducir el cálculo o no coincide con el resultado del motor.")
            for side in ("from", "to"):
                if facts[side]["mapping"].get("ambiguous"):
                    score -= 0.2
                    reasons.append(f"Existen varios candidatos de mapeo para «{facts[side]['act_name']}».")
                activity = facts[side]["satje_activity"] or ""
                rejected = match_activity(acts_kb, activity)["rejected"]
                if any(candidate["act_id"] == facts[side]["act_id"] for candidate in rejected):
                    score -= 0.3
                    reasons.append(f"La actuación usada como «{facts[side]['act_name']}» («{activity}») declara la ausencia "
                                   "del acto: posible asociación errónea, verifique el mapeo.")
            if not norm["found"]:
                score -= 0.2
                reasons.append("No se recuperó el texto del artículo citado por la regla.")
        level = "ALTA" if score >= 0.85 else "MEDIA" if score >= 0.6 else "BAJA" if status != "NO_EVALUABLE" else "NO_APLICA"

        narrative = []
        first_norm = norm["articles"][0] if norm["articles"] else None
        narrative.append({
            "text": f"Regla «{rule.get('nombre', result.get('nombre'))}» ({result.get('articulo')} COGEP): "
                    + (f"«{first_norm['excerpt'][:230]}{'…' if len(first_norm['excerpt']) > 230 else ''}»" if first_norm
                       else f"«{rule.get('texto_norma', '')}»"),
            "refs": [first_norm["label"]] if first_norm else [f"regla:{result.get('regla')}"],
        })
        if status == "NO_EVALUABLE":
            cause = ("No consta en el expediente " + " ni ".join(f"«{m}»" for m in missing)) if missing else "Las fechas no permiten evaluar el orden cronológico de los actos"
            narrative.append({"text": cause + ": la regla no se evalúa y no se infiere ninguna conclusión.", "refs": [f"regla:{result.get('regla')}"]})
        else:
            narrative.append({
                "text": f"Hechos: «{from_name}» el {facts['from']['date'] or result.get('desde_fecha', 'fecha no válida')}"
                        + (f" (actuación n.º {facts['from']['satje_seq']} del SATJE)" if facts['from']['satje_seq'] else "")
                        + f" y «{to_name}» el {facts['to']['date'] or result.get('hasta_fecha', 'fecha no válida')}"
                        + (f" (actuación n.º {facts['to']['satje_seq']})." if facts['to']['satje_seq'] else "."),
                "refs": [f"SATJE#{facts[s]['satje_seq']}" if facts[s]["satje_seq"] else facts[s]["source"] for s in ("from", "to")],
            })
            for ev in evidence:
                if not ev["usable"]:
                    narrative.append({"text": f"El documento «{ev['file']}» no aporta una fecha verificada utilizable para esta regla.",
                                      "refs": [ev["document_id"]]})
                    continue
                if not ev["fact"]:
                    narrative.append({"text": f"Documento asociado «{ev['file']}»: no contiene una fecha de pronunciamiento "
                                              "extraíble, por lo que no confirma ni contradice la fecha del SATJE.",
                                      "refs": [ev["document_id"]]})
                    continue
                if ev["fact"]:
                    narrative.append({
                        "text": f"El documento «{ev['file']}», página {ev['fact']['page']}, registra el pronunciamiento el "
                                f"{ev['fact']['value'].replace('T', ' a las ')}: "
                                + ("coincide con el SATJE." if ev["consistency"].get("status") == "CONSISTENT"
                                   else "difiere del SATJE; requiere revisión." if ev["consistency"].get("status") == "INCONSISTENT"
                                   else "no permite verificar la fecha del SATJE."),
                        "refs": [ev["fact"]["fact_id"]],
                    })
            if calc:
                narrative.append({
                    "text": f"Cálculo: {calc['business_days']} día(s) hábil(es) entre {calc['from_date']} y {calc['to_date']} "
                            f"({calc['calendar_days']} días calendario; {calc['non_working_days']} no laborables excluidos) "
                            f"frente a un término de {calc['deadline_days']} días (vence el {calc['deadline_date']}).",
                    "refs": ["calendario judicial"],
                })
        counterfactual = _counterfactual(status, calc, from_name, to_name, missing)
        if calc and not calc["matches_engine"]:
            counterfactual = "Contrafactual no fiable: el cálculo reconstruido no coincide con el motor; requiere revisión."
        narrative.append({"text": f"Resultado registrado por el motor: {status}. " + counterfactual, "refs": [f"regla:{result.get('regla')}"]})
        narrative.append({"text": "Apoyo técnico explicable: la decisión corresponde a la persona revisora.", "refs": ["method:human-review"]})
        scenario = None
        if calc and calc["matches_engine"]:
            target = calc["first_exceedance_date"] if status == "CUMPLE" else calc["deadline_date"]
            if target:
                days = business_days(_date(calc["from_date"]), _date(target))
                term = calc["deadline_days"]
                expected = "CUMPLE" if days <= term else "ALERTA" if days <= term * calc["alert_factor"] else "INCUMPLE"
                scenario = {"change": "hasta_fecha", "value": target, "business_days": days, "expected_status": expected,
                            "changes_status": expected != status, "assumptions": "Mismo acto inicial, reglas y calendario; escenario hipotético."}
        references = {f"regla:{result.get('regla')}": {"type": "engine_result", "result": result},
                      "calendario judicial": {"type": "calculation", "value": calc},
                      "method:human-review": {"type": "policy", "decision_authority": "HUMAN_ONLY"}}
        references.update({a["label"]: {"type": "norm", **a, "source_hash": norm.get("source_hash")} for a in norm["articles"]})
        for f in facts.values():
            references[f"SATJE#{f['satje_seq']}" if f["satje_seq"] else f["source"]] = {"type": "input_fact", **f}
        for ev in evidence:
            references[ev["document_id"]] = {"type": "document", "file": ev["file"]}
            if ev["fact"]:
                references[ev["fact"]["fact_id"]] = {"type": "document_fact", **ev["fact"]}

        explanations.append({
            "rule_id": result.get("regla"),
            "name": result.get("nombre"),
            "status": status,
            "norm": norm,
            "related_articles": related,
            "facts": facts,
            "document_evidence": evidence,
            "calculation": calc,
            "counterfactual": counterfactual,
            "counterfactual_scenario": scenario,
            "effective_rule": result.get("effective_rule", rule),
            "not_evaluable_reason": result.get("not_evaluable_reason"),
            "confidence": {"level": level, "score": round(max(0.0, score), 2), "reasons": reasons,
                           "kind": "HEURISTIC_NOT_PROBABILITY", "calibrated": False},
            "narrative": narrative,
            "references": references,
            "human_review_required": status in {"ALERTA", "INCUMPLE", "NO_EVALUABLE"} or level in {"MEDIA", "BAJA"},
        })
    return explanations


def summarize(explanations: list[dict], documents: list[dict]) -> dict[str, Any]:
    facts = [f for d in documents for f in d.get("facts", [])]
    citations = [f for f in facts if f["factor"] == "legal_citation"]
    consistency = [d.get("date_consistency", {}).get("status") for d in documents]
    evaluable = [e for e in explanations if e["status"] != "NO_EVALUABLE"]
    return {
        "rules": len(explanations),
        "rules_evaluated": len(evaluable),
        "rules_with_norm_text": sum(1 for e in explanations if e["norm"]["found"]),
        "rules_with_document_evidence": sum(1 for e in evaluable if any(v.get("usable") for v in e["document_evidence"])),
        "rules_with_both_dates_verified": sum(1 for e in evaluable if {v["side"] for v in e["document_evidence"] if v.get("usable") and v["consistency"].get("status") == "CONSISTENT"} == {"from", "to"}),
        "rules_with_reproducible_calculation": sum(1 for e in evaluable if (e.get("calculation") or {}).get("matches_engine")),
        "documents": len(documents),
        "documents_with_text": sum(1 for d in documents if d.get("has_text")),
        "documents_not_fully_processed": sum(1 for d in documents if d.get("status") != "PROCESSED"),
        "documents_ambiguous": sum(1 for d in documents if d.get("link_reason") == "AMBIGUOUS"),
        "facts": len(facts),
        "facts_literally_verified": sum(1 for f in facts if f.get("literal_verified")),
        "date_consistent": consistency.count("CONSISTENT"),
        "date_inconsistent": consistency.count("INCONSISTENT"),
        "citations": len(citations),
        "citations_cogep_valid": sum(1 for f in citations if f["details"].get("article_exists") is True and f["details"].get("numeral_exists") is not False),
        "citations_cogep_invalid": sum(1 for f in citations if f["details"].get("article_exists") is False or f["details"].get("numeral_exists") is False),
        "citations_other_law": sum(1 for f in citations if f["details"].get("law") not in {"COGEP", "SIN_LEY_EXPLICITA"}),
        "citations_unattributed": sum(1 for f in citations if f["details"].get("law") == "SIN_LEY_EXPLICITA"),
        "confidence": {lvl: sum(1 for e in explanations if e["confidence"]["level"] == lvl)
                       for lvl in ("ALTA", "MEDIA", "BAJA", "NO_APLICA")},
    }
