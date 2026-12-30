"""Adaptador HTTP del módulo 09 · Adaptativo (MAPE-K)."""

import json
import logging
from datetime import datetime

from fastapi import APIRouter, Body

from legaltechgov.compartido.datos import jload, jsave, utcnow_iso
from legaltechgov.compartido.rutas import ADAPT_CFG_PATH, FERIADOS_PATH, KB_CHANGELOG, KB_PATH, PESOS_AHP_PATH
from legaltechgov.modulos.adaptativo.aplicacion import (
    DISCLAIMER, SUPUESTOS_DEF, cfg_get, cfg_set, compute_salud_global, contexto_adaptacion, drift_causa,
    variabilidad_causa
)
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.causas.adaptadores.archivos import iter_causas
from legaltechgov.modulos.causas.aplicacion import abrir_expediente
from legaltechgov.modulos.cogep.adaptadores.archivos import load_adapt_cfg, load_feriados_doc, load_kb
from legaltechgov.modulos.cogep.aplicacion.plazos import razonar_expediente
from legaltechgov.modulos.cogep.dominio.reglas import detect_procedimiento, verdict
from legaltechgov.modulos.maltg.aplicacion import psi_weights


log = logging.getLogger(__name__)
router = APIRouter()


# ── Endpoints ────────────────────────────────────────────────────────
@router.get("/api/cogep/salud-global", summary="Índice empírico procesal (batch sobre /data/LegalCase)", tags=["Adaptativo (MAPE-K)"])
def get_salud_global():
    return compute_salud_global()


@router.get("/api/adaptativo/config", summary="Configuración de métricas del usuario (pesos/umbrales)", tags=["Adaptativo (MAPE-K)"])
def get_adapt_config():
    return load_adapt_cfg()


@router.post("/api/adaptativo/config", summary="Guardar configuración (normaliza pesos, asienta en bitácora)", tags=["Adaptativo (MAPE-K)"])
def post_adapt_config(payload: dict = Body(...)):
    cfg = load_adapt_cfg()
    for k in ("pesos_ranking", "puntos_drift", "umbrales"):
        if isinstance(payload.get(k), dict): cfg[k].update(payload[k])
    if "peso_empirico_radar" in payload:
        try: cfg["peso_empirico_radar"] = min(1.0, max(0.0, float(payload["peso_empirico_radar"])))
        except (TypeError, ValueError): pass
    tot = sum(max(0.0, float(v or 0)) for v in cfg["pesos_ranking"].values()) or 1.0
    cfg["pesos_ranking"] = {k: round(max(0.0, float(v or 0)) / tot, 4) for k, v in cfg["pesos_ranking"].items()}
    cfg["actualizado"] = utcnow_iso()
    cfg["actor"] = str(payload.get("actor", "usuario"))[:80]
    ADAPT_CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    bitacora_log(cfg["actor"], "config_metricas_adaptativas",
                 f"pesos_ranking={cfg['pesos_ranking']} peso_empirico_radar={cfg['peso_empirico_radar']} "
                 f"umbrales={cfg['umbrales']}", refs=["/api/adaptativo/config"], tipo="adaptacion")
    return {"ok": True, "config": cfg}


@router.get("/api/adaptativo/feriados", summary="Feriados y suspensiones de término (editable)", tags=["Adaptativo (MAPE-K)"])
def get_feriados():
    return load_feriados_doc()


@router.post("/api/adaptativo/feriados", summary="Guardar feriados/suspensiones (valida fechas, asienta en bitácora)", tags=["Adaptativo (MAPE-K)"])
def post_feriados(payload: dict = Body(...)):
    doc = load_feriados_doc()
    def _valid_date(s):
        try: datetime.strptime(str(s)[:10], "%Y-%m-%d"); return True
        except ValueError: return False
    if isinstance(payload.get("feriados"), list):
        fer = [f for f in payload["feriados"] if isinstance(f, dict) and _valid_date(f.get("fecha"))]
        doc["feriados"] = sorted(({"fecha": str(f["fecha"])[:10], "motivo": str(f.get("motivo", ""))[:120],
                                   "ambito": str(f.get("ambito", "nacional"))[:40],
                                   "fuente": str(f.get("fuente", "usuario"))[:120]} for f in fer),
                                 key=lambda x: x["fecha"])
    if isinstance(payload.get("suspensiones"), list):
        doc["suspensiones"] = [{"desde": str(s["desde"])[:10], "hasta": str(s["hasta"])[:10],
                                "motivo": str(s.get("motivo", ""))[:160]}
                               for s in payload["suspensiones"]
                               if isinstance(s, dict) and _valid_date(s.get("desde")) and _valid_date(s.get("hasta"))]
    meta = doc.setdefault("meta", {})
    meta["actualizado"] = utcnow_iso(); meta["actor"] = str(payload.get("actor", "usuario"))[:80]
    FERIADOS_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    bitacora_log(meta["actor"], "edicion_feriados_judiciales",
                 f"{len(doc.get('feriados', []))} feriados, {len(doc.get('suspensiones', []))} suspensiones. "
                 "Afecta el cómputo de días hábiles (Art. 77 COGEP) de todos los dictámenes.",
                 refs=["/api/adaptativo/feriados"], tipo="adaptacion")
    return {"ok": True, "feriados": len(doc.get("feriados", [])), "suspensiones": len(doc.get("suspensiones", []))}


@router.get("/api/adaptativo/variabilidad", summary="M1 · IVF de una causa (contexto fáctico vs flujo canónico)", tags=["Adaptativo (MAPE-K)"])
def get_variabilidad(file: str = ""):
    kb = load_kb()
    if "error" in kb: return kb
    d = abrir_expediente(file)
    if "error" in d: return d
    out = variabilidad_causa(kb, d)
    out["juicio"] = d.get("juicio"); out["contexto_adaptacion"] = contexto_adaptacion("variabilidad")
    return out


@router.get("/api/adaptativo/drift", summary="M2 · Deriva procesal de una causa (loops, ping-pong, estancamiento, retroceso)", tags=["Adaptativo (MAPE-K)"])
def get_drift(file: str = ""):
    kb, cfg = load_kb(), load_adapt_cfg()
    if "error" in kb: return kb
    d = abrir_expediente(file)
    if "error" in d: return d
    out = drift_causa(kb, d, cfg)
    out["juicio"] = d.get("juicio"); out["contexto_adaptacion"] = contexto_adaptacion("drift")
    return out


@router.get("/api/adaptativo/ranking", summary="Ranking de juicios por proceso según métricas del usuario", tags=["Adaptativo (MAPE-K)"])
def get_ranking(proc: str = ""):
    """Score de riesgo = w_salud·(100−salud) + w_var·IVF + w_drift·IDP, con pesos
    fijados por el usuario en /api/adaptativo/config. Peor score = primero."""
    cfg = load_adapt_cfg()
    sg  = compute_salud_global()
    if "error" in sg: return sg
    w = cfg["pesos_ranking"]
    rows = []
    for c in sg["causas"]:
        if proc and c["procedimiento"] != proc: continue
        salud = c["salud"] if c["salud"] is not None else 50.0
        riesgo = round(w.get("salud", .5) * (100 - salud) + w.get("variabilidad", .25) * c["ivf"]
                       + w.get("drift", .25) * c["idp"], 1)
        rows.append({**c, "riesgo": riesgo})
    rows.sort(key=lambda r: -r["riesgo"])
    for i, r in enumerate(rows, 1): r["rank"] = i
    procs = sorted({c["procedimiento"] for c in sg["causas"]})
    return {"proc": proc or "TODOS", "procedimientos": procs, "pesos": w,
            "n": len(rows), "ranking": rows, "indice_global": sg["indice_global"],
            "por_procedimiento": sg["por_procedimiento"],
            "contexto_adaptacion": sg["contexto_adaptacion"], "disclaimer": DISCLAIMER}


@router.get("/api/adaptativo/alertas", summary="M6 · Seguridad cognitiva: alertas de aspectos fuera de ley", tags=["Adaptativo (MAPE-K)"])
def get_alertas(file: str = ""):
    kb, cfg = load_kb(), load_adapt_cfg()
    if "error" in kb: return kb
    alertas = []
    for name, label, juicio, d in iter_causas():
        if file and name != file: continue
        r = razonar_expediente(d)
        if not isinstance(r, dict) or "error" in r: continue
        for res in r.get("resultados", []):
            if res.get("estado") == "INCUMPLE":
                alertas.append({"nivel": "critica", "tipo": "termino_vencido", "juicio": juicio, "file": name,
                                "articulo": res.get("articulo"), "titulo": f"Término legal vencido — {res.get('nombre')}",
                                "hecho": f"{res.get('dias')} días hábiles (término: {res.get('termino_dias')}) "
                                         f"entre {res.get('desde_fecha')} y {res.get('hasta_fecha')}.",
                                "fundamento": f"{res.get('articulo')} COGEP · Art. 93 COGEP (sanción por incumplimiento)"})
        dr = drift_causa(kb, d, cfg, r)
        for f in dr["findings"]:
            if f["tipo"] in ("loop", "pingpong", "retroceso"):
                alertas.append({"nivel": "alta", "tipo": f"drift_{f['tipo']}", "juicio": juicio, "file": name,
                                "titulo": "Patrón de tramitación con posible dilación",
                                "hecho": f["detalle"], "fundamento": "Detector M2 (process drift) — patrón, no conducta"})
        v = variabilidad_causa(kb, d)
        for x in v["fuera_de_frontera"]:
            alertas.append({"nivel": "media", "tipo": "fuera_de_frontera", "juicio": juicio, "file": name,
                            "titulo": "Actuación fuera de la frontera ontológica (guardrail M4)",
                            "hecho": f"'{x['actividad'][:90]}' ({x['veces']}×) no resuelve a ningún acto de la ontología COGEP.",
                            "fundamento": "Derivada a criterio humano — el sistema no clasifica fuera de su vocabulario"})
    orden = {"critica": 0, "alta": 1, "media": 2}
    alertas.sort(key=lambda a: (orden.get(a["nivel"], 3), a["juicio"]))
    return {"n": len(alertas),
            "por_nivel": {k: sum(1 for a in alertas if a["nivel"] == k) for k in ("critica", "alta", "media")},
            "alertas": alertas, "disclaimer": DISCLAIMER,
            "contexto_adaptacion": contexto_adaptacion("alertas")}


@router.get("/api/adaptativo/supuestos", summary="Supuestos del experimento (valor, min, max, procedencia)", tags=["Adaptativo (MAPE-K)"])
def get_supuestos():
    cfg = load_adapt_cfg()
    w_root, _ = psi_weights()
    ahp = jload(PESOS_AHP_PATH, {})
    out = []
    for s in SUPUESTOS_DEF:
        if s["clave"] == "psi.root":
            val, proc = w_root, ahp.get("procedencia", "default 0.40/0.60 (sin AHP)")
        else:
            val, proc = cfg_get(cfg, s["clave"]), ("configurado por " + str(cfg.get("actor", "sistema"))) if cfg.get("actualizado") else "default del sistema"
        out.append({**s, "valor": val, "procedencia": proc})
    return {"supuestos": out, "actualizado": cfg.get("actualizado"), "actor": cfg.get("actor"),
            "nota": "Todo valor asumido de la simulación es configurable aquí dentro de sus límites; cada cambio queda en bitácora."}


@router.post("/api/adaptativo/supuestos", summary="Fijar supuestos (valida min-max, asienta en bitácora)", tags=["Adaptativo (MAPE-K)"])
def post_supuestos(payload: dict = Body(...)):
    valores = payload.get("valores") or {}
    actor = str(payload.get("actor", "usuario-experto"))[:80]
    cfg = load_adapt_cfg()
    aplicados, rechazados = {}, {}
    for s in SUPUESTOS_DEF:
        k = s["clave"]
        if k not in valores: continue
        try: v = float(valores[k])
        except (TypeError, ValueError):
            rechazados[k] = "no numérico"; continue
        if v < s["min"] or v > s["max"]:
            rechazados[k] = f"fuera de rango [{s['min']}, {s['max']}]"; continue
        if s["paso"] == 1: v = int(round(v))
        if k == "psi.root":
            ahp = jload(PESOS_AHP_PATH, {})
            ahp["psi"] = {"root": round(v, 4), "subs": round(1 - v, 4)}
            ahp["procedencia"] = f"panel de supuestos ({actor})"
            jsave(PESOS_AHP_PATH, ahp)
        else:
            cfg_set(cfg, k, v)
        aplicados[k] = v
    if aplicados:
        tot = sum(max(0.0, float(v or 0)) for v in cfg["pesos_ranking"].values()) or 1.0
        cfg["pesos_ranking"] = {k: round(max(0.0, float(v or 0)) / tot, 4) for k, v in cfg["pesos_ranking"].items()}
        cfg["actualizado"] = utcnow_iso(); cfg["actor"] = actor
        ADAPT_CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        bitacora_log(actor, "supuestos_experimento", f"aplicados={aplicados} rechazados={rechazados}",
                     refs=["/api/adaptativo/supuestos"], tipo="adaptacion")
    return {"ok": True, "aplicados": aplicados, "rechazados": rechazados}


# ── A2 · Cambio normativo / jurisprudencial ──────────────────────────
@router.get("/api/adaptativo/kb-changelog", summary="A2 · Historial de cambios normativos de la KB", tags=["Adaptativo (MAPE-K)"])
def get_kb_changelog():
    kb = load_kb()
    return {"version": (kb.get("meta") or {}).get("version", "1.0"),
            "cambios": jload(KB_CHANGELOG, []),
            "reglas": [{"id": r["id"], "nombre": r["nombre"], "articulo": r["articulo"],
                        "termino_dias": r["termino_dias"], "procedimientos": r.get("procedimientos", []),
                        "versiones": len(r.get("historial", [])) or 1} for r in kb.get("reglas", [])]}


@router.post("/api/adaptativo/kb-cambio", summary="A2 · Registrar reforma/jurisprudencia sobre una regla (validado)", tags=["Adaptativo (MAPE-K)"])
def post_kb_cambio(payload: dict = Body(...)):
    kb = load_kb()
    if "error" in kb: return kb
    rid = str(payload.get("regla_id", ""))
    regla = next((r for r in kb.get("reglas", []) if r["id"] == rid), None)
    if not regla: return {"error": f"regla desconocida (guardrail ontológico): {rid}"}
    try:
        nuevo = int(payload.get("termino_dias_nuevo"))
        assert 1 <= nuevo <= 365
    except Exception:
        return {"error": "termino_dias_nuevo debe ser un entero entre 1 y 365"}
    vd = str(payload.get("vigencia_desde", ""))[:10]
    try: datetime.strptime(vd, "%Y-%m-%d")
    except ValueError: return {"error": "vigencia_desde inválida (YYYY-MM-DD)"}
    fuente = {"tipo": str(payload.get("fuente_tipo", "reforma"))[:30],
              "ref": str(payload.get("fuente_ref", ""))[:160], "url": str(payload.get("fuente_url", ""))[:300]}
    if not fuente["ref"]: return {"error": "se requiere la referencia de la fuente (Registro Oficial / sentencia)"}
    actor = str(payload.get("actor", "usuario-experto"))[:80]
    antes = regla["termino_dias"]
    if not regla.get("historial"):
        regla["historial"] = [{"termino_dias": antes, "vigencia_desde": "2016-05-22",
                               "fuente": {"tipo": "original", "ref": regla["articulo"] + " COGEP (RO-S 506)"}}]
    regla["historial"].append({"termino_dias": nuevo, "vigencia_desde": vd, "fuente": fuente})
    regla["termino_dias"] = nuevo
    meta = kb.setdefault("meta", {})
    try: meta["version"] = str(round(float(meta.get("version", "1.0")) + 0.1, 1))
    except Exception: meta["version"] = "1.1"
    KB_PATH.write_text(json.dumps(kb, ensure_ascii=False, indent=2), encoding="utf-8")
    log = jload(KB_CHANGELOG, [])
    cambio = {"id": len(log) + 1, "ts": utcnow_iso(), "regla_id": rid, "campo": "termino_dias",
              "antes": antes, "despues": nuevo, "vigencia_desde": vd, "fuente": fuente,
              "actor": actor, "motivo": str(payload.get("motivo", ""))[:300], "kb_version": meta["version"]}
    log.append(cambio); jsave(KB_CHANGELOG, log)
    bitacora_log(actor, "cambio_normativo",
                 f"Regla {rid}: término {antes}→{nuevo} días desde {vd} ({fuente['tipo']}: {fuente['ref']}). KB v{meta['version']}.",
                 refs=["/api/adaptativo/kb-cambio"], tipo="adaptacion")
    return {"ok": True, "cambio": cambio, "kb_version": meta["version"]}


@router.get("/api/adaptativo/impacto", summary="A2 · Delta de dictámenes de un cambio normativo sobre el corpus", tags=["Adaptativo (MAPE-K)"])
def get_impacto(cambio: int = 0):
    log = jload(KB_CHANGELOG, [])
    if not log: return {"error": "no hay cambios normativos registrados"}
    c = next((x for x in log if x["id"] == cambio), log[-1])
    kb = load_kb()
    umb = dict(kb.get("umbrales", {}))
    umb.update(load_adapt_cfg().get("umbrales_razonador") or {})
    deltas, n_eval = [], 0
    for name, label, juicio, d in iter_causas():
        r = razonar_expediente(d)
        if not isinstance(r, dict) or "error" in r: continue
        res = next((x for x in r.get("resultados", []) if x.get("regla") == c["regla_id"]
                    and x.get("estado") != "NO_EVALUABLE"), None)
        if not res: continue
        n_eval += 1
        e_antes  = verdict(res["dias"], c["antes"], umb)
        e_despues = verdict(res["dias"], c["despues"], umb)
        if e_antes != e_despues:
            deltas.append({"juicio": juicio, "file": name, "dias": res["dias"],
                           "antes": e_antes, "despues": e_despues})
    return {"cambio": c, "causas_evaluadas": n_eval, "causas_afectadas": len(deltas), "deltas": deltas,
            "contexto_adaptacion": contexto_adaptacion("impacto_normativo", {"cambio_id": c["id"]}),
            "disclaimer": DISCLAIMER}


# ── A5 · Caracterización de la muestra ───────────────────────────────
@router.get("/api/adaptativo/muestra", summary="A5 · Caracterización de la muestra de expedientes", tags=["Adaptativo (MAPE-K)"])
def get_muestra():
    kb = load_kb()
    filas = []
    for name, label, juicio, d in iter_causas():
        proc = detect_procedimiento(kb, d) if "error" not in kb else {}
        cab = d.get("cabecera") or {}
        j = str(juicio or "")
        filas.append({"juicio": j, "procedimiento": proc.get("id", "?"),
                      "provincia": j[:2] if len(j) >= 2 else "?",
                      "anio": j[5:9] if len(j) >= 9 and j[5:9].isdigit() else "?",
                      "materia": cab.get("Materia") or cab.get("Tipo Accion") or "?",
                      "n_actividades": len(d.get("actividades") or [])})
    def agg(key):
        c = {}
        for f in filas: c[f[key]] = c.get(f[key], 0) + 1
        return dict(sorted(c.items(), key=lambda x: -x[1]))
    return {"n": len(filas), "por_procedimiento": agg("procedimiento"), "por_provincia": agg("provincia"),
            "por_anio": agg("anio"), "por_materia": agg("materia"), "causas": filas,
            "declaracion": ("Muestreo intencional (no probabilístico) estratificado por procedimiento y provincia, "
                            "sobre causas COGEP consultables en el portal público SATJE. Permite generalización "
                            "analítica del método (detección de incumplimientos); NO habilita inferencia estadística "
                            "poblacional. El índice empírico global es un indicador sobre la muestra estudiada.")}
