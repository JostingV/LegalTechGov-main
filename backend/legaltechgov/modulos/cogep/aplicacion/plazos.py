"""Razonador de plazos COGEP: dictamen de cada regla de la causa y explicación de cada actuación."""

import logging

from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import COGEP_PDF, KB_PATH
from legaltechgov.modulos.causas.dominio import grafo_node, ordered_activities
from legaltechgov.modulos.cogep.adaptadores.archivos import load_adapt_cfg, load_kb
from legaltechgov.modulos.cogep.aplicacion.calendario import business_days, parse_dt_str
from legaltechgov.modulos.cogep.dominio.reglas import (
    detect_procedimiento, dictamen_regla, match_acto, regla_efectiva, verdict
)
from legaltechgov.modulos.workflow import puertos as workflow_ports
from legaltechgov.modulos.xai.dominio.sobre import build_xai_envelope


log = logging.getLogger(__name__)


def razonar_expediente(data):
    """Motor de reglas: evalúa cada término COGEP sobre las actividades reales."""
    kb = load_kb()
    if "error" in kb: return kb
    umbrales = dict(kb.get("umbrales", {}))
    try:   # override del usuario-experto (panel de supuestos, con límites min-max)
        umbrales.update({k: v for k, v in (load_adapt_cfg().get("umbrales_razonador") or {}).items() if v is not None})
    except Exception: pass
    proc = detect_procedimiento(kb, data)

    acts = data.get("actividades") or []
    ordered = ordered_activities(data)

    # primera ocurrencia de cada acto procesal
    primera, pasos_eval = {}, []
    for seq, a in enumerate(ordered, 1):
        acto = match_acto(kb, a.get("NombreProvidencia"), a.get("TipoProvidencia"))
        fecha = parse_dt_str(a.get("FechaProvidencia"))
        node  = grafo_node(a.get("IdGrafoFlujoEstructura"))
        pasos_eval.append({"actividad": a.get("NombreProvidencia"), "fecha": str(a.get("FechaProvidencia") or ""),
                           "acto": acto["id"] if acto else None, "nodeId": node,
                           "juez": a.get("Login") or ""})
        if acto and fecha and acto["id"] not in primera:
            primera[acto["id"]] = {"fecha": fecha, "node": node, "juez": a.get("Login") or "",
                                   "actividad": a.get("NombreProvidencia"), "seq": seq}
    # fallback: recepción = FechaIngreso de la cabecera
    fi = parse_dt_str((data.get("cabecera") or {}).get("FechaIngreso"))
    if "act_recepcion" not in primera and fi:
        primera["act_recepcion"] = {"fecha": fi, "node": None, "juez": "", "actividad": "Ingreso de la causa", "seq": None}

    resultados, node_alerts = [], {}
    for regla in kb.get("reglas", []):
        if proc.get("id") not in regla.get("procedimientos", []): continue
        d, h = primera.get(regla["acto_desde"]), primera.get(regla["acto_hasta"])
        source_facts = {
            side: ({"seq": event.get("seq"), "date": event["fecha"].isoformat(),
                    "activity": event["actividad"], "act_id": act_id,
                    "source": "SATJE" if event.get("seq") else "SATJE#cabecera.FechaIngreso"} if event else None)
            for side, event, act_id in (("from", d, regla["acto_desde"]), ("to", h, regla["acto_hasta"]))
        }
        if not d or not h or h["fecha"] <= d["fecha"]:
            resultados.append({"regla": regla["id"], "nombre": regla["nombre"], "articulo": regla["articulo"],
                               "estado": "NO_EVALUABLE", "termino_dias": regla["termino_dias"],
                               "dias": None, "exceso": 0, "indicador": regla.get("indicador", False),
                               "acto_desde": regla["acto_desde"], "acto_hasta": regla["acto_hasta"],
                               "source_facts": source_facts,
                               "not_evaluable_reason": "MISSING_EVENTS" if not d or not h else "INVALID_CHRONOLOGY",
                               "dictamen": "Faltan actos procesales o sus fechas no están en orden cronológico."})
            continue
        regla  = regla_efectiva(regla, h["fecha"])   # M3: versión de la regla vigente a la fecha del acto
        dias   = business_days(d["fecha"], h["fecha"])
        estado = verdict(dias, regla["termino_dias"], umbrales)
        res = {"regla": regla["id"], "nombre": regla["nombre"], "articulo": regla["articulo"],
               "estado": estado, "dias": dias, "termino_dias": regla["termino_dias"],
               "exceso": max(0, dias - regla["termino_dias"]),
               "indicador": regla.get("indicador", False),
               "source_facts": source_facts, "thresholds": dict(umbrales),
               "effective_rule": {k: regla.get(k) for k in ("id", "articulo", "texto_norma", "termino_dias", "_version_vigente_desde")},
               "acto_desde": regla["acto_desde"], "acto_hasta": regla["acto_hasta"],
               "desde_fecha": d["fecha"].strftime("%Y-%m-%d"), "hasta_fecha": h["fecha"].strftime("%Y-%m-%d"),
               "actividad": h["actividad"], "nodeId": h["node"], "juez": h["juez"],
               "dictamen": dictamen_regla(regla, estado, dias, d["fecha"], h["fecha"], h["juez"])}
        resultados.append(res)
        if h["node"]:
            prev = node_alerts.get(h["node"])
            if not prev or ["CUMPLE","ALERTA","INCUMPLE"].index(estado) > ["CUMPLE","ALERTA","INCUMPLE"].index(prev["estado"]):
                node_alerts[h["node"]] = {"estado": estado, "exceso": res["exceso"],
                                          "regla": regla["id"], "articulo": regla["articulo"]}

    evaluadas = [r for r in resultados if r["estado"] != "NO_EVALUABLE"]
    pts = {"CUMPLE": 100, "ALERTA": 60, "INCUMPLE": 0}
    salud = round(sum(pts[r["estado"]] for r in evaluadas) / max(1, len(evaluadas)), 1) if evaluadas else None
    n_inc = sum(1 for r in evaluadas if r["estado"] == "INCUMPLE")
    n_ale = sum(1 for r in evaluadas if r["estado"] == "ALERTA")

    if salud is None:
        resumen = "El expediente no contiene actos procesales suficientes para un dictamen de términos."
    elif salud >= 90:
        resumen = (f"Salud procesal {salud}/100 — EXCELENTE. {len(evaluadas)} término(s) evaluado(s): "
                   f"la tramitación respeta los términos del COGEP.")
    elif salud >= 60:
        resumen = (f"Salud procesal {salud}/100 — ACEPTABLE CON OBSERVACIONES. "
                   f"{n_ale} alerta(s) y {n_inc} incumplimiento(s) sobre {len(evaluadas)} término(s) evaluado(s).")
    else:
        resumen = (f"Salud procesal {salud}/100 — DEFICIENTE. {n_inc} incumplimiento(s) de término legal "
                   f"sobre {len(evaluadas)} evaluado(s); amerita revisión disciplinaria de gestión (Art. 93 COGEP).")

    response = {"juicio": data.get("juicio"), "label": data.get("label", ""),
                "procedimiento": {"id": proc.get("id"), "nombre": proc.get("nombre"), "articulos": proc.get("articulos")},
                "salud": salud, "resumen": resumen,
                "evaluadas": len(evaluadas), "cumple": sum(1 for r in evaluadas if r["estado"]=="CUMPLE"),
                "alertas": n_ale, "incumplimientos": n_inc,
                "resultados": resultados, "node_alerts": node_alerts,
                "motor": "Razonador simbólico COGEP v1.2 — determinista y explicable (cogep_kb.json)",
                "kb_hash": file_hash(KB_PATH)}
    response["xai"] = build_xai_envelope(
        response,
        input_payload={"juicio": data.get("juicio"), "cabecera": data.get("cabecera"), "actividades": acts},
        knowledge_hash=response["kb_hash"],
        engine_version=workflow_ports.PORTS.engine_version,
    )
    return response


def attach_explanations(data, pasos):
    """Añade a cada paso una explicación automática (base COGEP + cronología).
    Un fallo aquí no impide mostrar la causa: el paso queda sin explicación."""
    from legaltechgov.modulos.xai.aplicacion.indice_legal import get_index
    from legaltechgov.modulos.xai.dominio.explicacion_actuacion import explain_steps
    kb = load_kb()
    if "error" in kb:
        return
    try:
        explanations = explain_steps(
            pasos, kb=kb, procedure=detect_procedimiento(kb, data),
            business_days=business_days, parse_date=parse_dt_str,
            filing_date=parse_dt_str((data.get("cabecera") or {}).get("FechaIngreso")),
            legal_index=get_index(COGEP_PDF) if COGEP_PDF else None)
    except Exception:
        log.exception("no se pudo generar la explicación automática de las actuaciones")
        return
    for paso, explanation in zip(pasos, explanations):
        paso["explicacion"] = explanation
