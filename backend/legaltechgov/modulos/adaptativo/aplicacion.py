"""Capa adaptativa MAPE-K: variabilidad del contexto (IVF), deriva procesal (IDP) e índice empírico global sobre las causas."""

import json
import re

from legaltechgov.compartido.datos import safe_int, utcnow_iso
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import ADAPT_CFG_PATH, FERIADOS_PATH, KB_PATH, OWL_PATH, SALUD_CACHE
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.causas.adaptadores.archivos import iter_causas
from legaltechgov.modulos.cogep.adaptadores.archivos import load_adapt_cfg, load_kb
from legaltechgov.modulos.cogep.aplicacion.calendario import business_days, parse_dt_str
from legaltechgov.modulos.cogep.aplicacion.plazos import razonar_expediente
from legaltechgov.modulos.cogep.dominio.reglas import detect_procedimiento, match_acto


RAZONADOR_VERSION = "v3-adaptativo"


DISCLAIMER = ("Indicador de apoyo generado por razonamiento simbólico sobre la ontología COGEP — "
              "no constituye asesoría jurídica ni prejuzga la conducta procesal de los intervinientes.")


def contexto_adaptacion(trigger, extra=None):
    """M5 — metadatos de contexto: con qué conocimiento/configuración se produjo la salida."""
    ctx = {"kb_hash": file_hash(KB_PATH), "feriados_hash": file_hash(FERIADOS_PATH),
           "config_hash": file_hash(ADAPT_CFG_PATH), "ontologia_hash": file_hash(OWL_PATH),
           "razonador_version": RAZONADOR_VERSION, "timestamp": utcnow_iso(), "trigger": trigger}
    if extra: ctx.update(extra)
    return ctx


def _norm_prov(s):
    return re.sub(r"\s+", " ", str(s or "").strip().upper())


# ── M1 · Variabilidad del Contexto Fáctico (IVF) ─────────────────────
def variabilidad_causa(kb, data):
    """IVF = 100·(actos_no_canónicos + actos_faltantes)/(canónicos + no_canónicos).
    'No canónico' = actividad que no resuelve a ningún acto de la ontología
    (fuera de frontera de vocabulario — guardrail M4)."""
    proc = detect_procedimiento(kb, data)
    canon = []
    for e in proc.get("etapas", []):
        for a in e.get("actos", []):
            if a not in canon: canon.append(a)
    matched, extra = set(), {}
    for a in (data.get("actividades") or []):
        acto = match_acto(kb, a.get("NombreProvidencia"), a.get("TipoProvidencia"))
        if acto: matched.add(acto["id"])
        else:
            k = _norm_prov(a.get("NombreProvidencia"))
            if k: extra[k] = extra.get(k, 0) + 1
    faltantes = [c for c in canon if c not in matched]
    ivf = round(min(100.0, 100.0 * (len(extra) + len(faltantes)) / max(1, len(canon) + len(extra))), 1)
    return {"procedimiento": proc.get("id"), "actos_canonicos": len(canon),
            "actos_presentes": sorted(matched), "actos_faltantes": faltantes,
            "fuera_de_frontera": [{"actividad": k, "veces": v} for k, v in sorted(extra.items())],
            "ivf": ivf}


# ── M2 · Deriva del Proceso (IDP) ────────────────────────────────────
_DRIFT_EXCLUDE_RETRO = {"act_notificacion"}


def drift_causa(kb, data, cfg, razon=None):
    """Detectores de dilación: loops, ping-pong, estancamiento (criterio legal COGEP
    primero; umbral referencial solo sin término aplicable) y retroceso de etapa."""
    umb, pts = cfg.get("umbrales", {}), cfg.get("puntos_drift", {})
    proc = detect_procedimiento(kb, data)
    acts = sorted((data.get("actividades") or []), key=lambda a: str(a.get("FechaProvidencia") or ""))
    findings = []

    # 1) Loops — misma providencia repetida ≥ k veces
    loop_k = safe_int(umb.get("loop_k", 3), 3)
    counts = {}
    for a in acts:
        k = _norm_prov(a.get("NombreProvidencia"))
        if k: counts[k] = counts.get(k, 0) + 1
    for k, n in counts.items():
        if n >= loop_k:
            findings.append({"tipo": "loop", "severidad": "alta", "puntos": pts.get("loop", 20),
                             "detalle": f"'{k[:80]}' se repite {n} veces (umbral configurado: {loop_k}). Posible patrón dilatorio."})

    # 2) Ping-pong — alternancia A→B→A→B de actos ontológicos
    seq = []
    for a in acts:
        m = match_acto(kb, a.get("NombreProvidencia"), a.get("TipoProvidencia"))
        seq.append(m["id"] if m else None)
    i = 0
    while i + 3 < len(seq):
        a1, b1, a2, b2 = seq[i:i+4]
        if a1 and b1 and a1 != b1 and a1 == a2 and b1 == b2:
            findings.append({"tipo": "pingpong", "severidad": "alta", "puntos": pts.get("pingpong", 15),
                             "detalle": f"Alternancia {a1} ↔ {b1} desde la actuación #{i+1}."})
            i += 4
        else:
            i += 1

    # 3) Estancamiento — criterio primario: término legal COGEP incumplido (razonador)
    razon = razon or razonar_expediente(data)
    reglas_eval = razon.get("resultados", []) if isinstance(razon, dict) else []
    actos_con_regla = set()
    for r in reglas_eval:
        if r.get("estado") == "NO_EVALUABLE": continue
        actos_con_regla.update([r.get("acto_desde"), r.get("acto_hasta")])
        if r.get("estado") == "INCUMPLE":
            findings.append({"tipo": "estancamiento_legal", "severidad": "critica",
                             "puntos": pts.get("estancamiento_legal", 25), "articulo": r.get("articulo"),
                             "detalle": (f"{r.get('nombre')}: {r.get('dias')} días hábiles frente a un término de "
                                         f"{r.get('termino_dias')} ({r.get('articulo')} COGEP).")})
    # criterio de respaldo (sin fundamento normativo — solo referencial)
    gap_ref = safe_int(umb.get("gap_referencial_dias", 60), 60)
    prev_f, prev_n = None, ""
    for a in acts:
        f = parse_dt_str(a.get("FechaProvidencia"))
        if not f: continue
        if prev_f:
            gap = business_days(prev_f, f)
            m = match_acto(kb, a.get("NombreProvidencia"), a.get("TipoProvidencia"))
            if gap > gap_ref and (not m or m["id"] not in actos_con_regla):
                findings.append({"tipo": "estancamiento_ref", "severidad": "media",
                                 "puntos": pts.get("estancamiento_ref", 10),
                                 "detalle": (f"{gap} días hábiles sin término COGEP aplicable entre '{prev_n[:50]}' y "
                                             f"'{_norm_prov(a.get('NombreProvidencia'))[:50]}' "
                                             f"(umbral referencial configurado: {gap_ref}; sin fundamento normativo).")})
        prev_f, prev_n = f, _norm_prov(a.get("NombreProvidencia"))

    # 4) Retroceso de etapa
    etapa_idx = {}
    for i_e, e in enumerate(proc.get("etapas", [])):
        for aid in e.get("actos", []):
            etapa_idx.setdefault(aid, i_e)
    max_idx, retros = -1, 0
    for s in seq:
        if not s or s in _DRIFT_EXCLUDE_RETRO or s not in etapa_idx: continue
        idx = etapa_idx[s]
        if idx < max_idx and retros < 3:
            retros += 1
            findings.append({"tipo": "retroceso", "severidad": "alta", "puntos": pts.get("retroceso", 20),
                             "detalle": f"Acto '{s}' (etapa {idx+1}) posterior a actos de la etapa {max_idx+1}."})
        max_idx = max(max_idx, idx)

    idp = min(100, sum(f.get("puntos", 0) for f in findings))
    return {"procedimiento": proc.get("id"), "idp": idp, "n_findings": len(findings),
            "findings": findings, "disclaimer": DISCLAIMER}


# ── Analyze: corrida batch sobre todo /data/LegalCase ────────────────
def compute_salud_global():
    kb, cfg = load_kb(), load_adapt_cfg()
    if "error" in kb: return kb
    causas, por_proc = [], {}
    tot_eval, tot_cumple = 0, 0
    for name, label, juicio, d in iter_causas():
        r = razonar_expediente(d)
        if not isinstance(r, dict) or "error" in r: continue
        v  = variabilidad_causa(kb, d)
        dr = drift_causa(kb, d, cfg, r)
        pid = r.get("procedimiento", {}).get("id") or "?"
        row = {"file": name, "juicio": juicio, "label": label, "procedimiento": pid,
               "salud": r.get("salud"), "evaluadas": r.get("evaluadas", 0),
               "cumple": r.get("cumple", 0), "alertas": r.get("alertas", 0),
               "incumplimientos": r.get("incumplimientos", 0),
               "ivf": v["ivf"], "idp": dr["idp"], "drift_findings": dr["n_findings"],
               "fuera_de_frontera": len(v["fuera_de_frontera"])}
        causas.append(row)
        tot_eval += row["evaluadas"]; tot_cumple += row["cumple"]
        pp = por_proc.setdefault(pid, {"procedimiento": pid, "n_causas": 0, "evaluadas": 0,
                                       "cumple": 0, "incumplimientos": 0, "salud_sum": 0.0, "salud_n": 0})
        pp["n_causas"] += 1; pp["evaluadas"] += row["evaluadas"]; pp["cumple"] += row["cumple"]
        pp["incumplimientos"] += row["incumplimientos"]
        if row["salud"] is not None: pp["salud_sum"] += row["salud"]; pp["salud_n"] += 1
    for pp in por_proc.values():
        pp["indice"] = round(100.0 * pp["cumple"] / max(1, pp["evaluadas"]), 1)
        pp["salud_media"] = round(pp["salud_sum"] / pp["salud_n"], 1) if pp["salud_n"] else None
        pp.pop("salud_sum"); pp.pop("salud_n")
    con_salud = [c["salud"] for c in causas if c["salud"] is not None]
    indice = round(100.0 * tot_cumple / max(1, tot_eval), 1)
    out = {"indice_global": indice,
           "salud_media": round(sum(con_salud) / len(con_salud), 1) if con_salud else None,
           "actos_en_plazo": tot_cumple, "actos_evaluables": tot_eval,
           "n_causas": len(causas), "por_procedimiento": sorted(por_proc.values(), key=lambda x: -x["n_causas"]),
           "causas": causas, "disclaimer": DISCLAIMER,
           "contexto_adaptacion": contexto_adaptacion("salud_global", {"n_causas": len(causas)})}
    # Execute + M5: persistir y asentar en bitácora solo si el índice cambió
    try:
        prev = json.loads(SALUD_CACHE.read_text(encoding="utf-8")) if SALUD_CACHE.exists() else {}
        if prev.get("indice_global") != indice:
            bitacora_log("sistema-adaptativo", "recalculo_salud_global",
                         f"Índice empírico {prev.get('indice_global', '—')} → {indice} "
                         f"({tot_cumple}/{tot_eval} actos en plazo, {len(causas)} causas). "
                         f"kb={out['contexto_adaptacion']['kb_hash'][:8]} feriados={out['contexto_adaptacion']['feriados_hash'][:8]}",
                         refs=["/api/cogep/salud-global"], tipo="adaptacion")
        SALUD_CACHE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception: pass
    return out


# ── Panel de Supuestos del experto (todo valor asumido, con min-max) ─
SUPUESTOS_DEF = [
    {"clave": "pesos_ranking.salud",        "grupo": "Ranking", "nombre": "Peso: salud procesal",      "min": 0,   "max": 1,   "paso": 0.05, "descripcion": "Peso de (100−salud) en el score de riesgo. Se normaliza con los otros dos."},
    {"clave": "pesos_ranking.variabilidad", "grupo": "Ranking", "nombre": "Peso: variabilidad (IVF)",  "min": 0,   "max": 1,   "paso": 0.05, "descripcion": "Peso del Índice de Variabilidad Fáctica en el riesgo."},
    {"clave": "pesos_ranking.drift",        "grupo": "Ranking", "nombre": "Peso: deriva (IDP)",        "min": 0,   "max": 1,   "paso": 0.05, "descripcion": "Peso del Índice de Deriva Procesal en el riesgo."},
    {"clave": "peso_empirico_radar",        "grupo": "Radar",   "nombre": "Peso empírico en el radar", "min": 0,   "max": 1,   "paso": 0.05, "descripcion": "Mezcla del índice empírico con el score declarado en la dimensión LegalTech."},
    {"clave": "psi.root",                   "grupo": "Radar",   "nombre": "Ψ: peso del concepto raíz", "min": 0.1, "max": 0.9, "paso": 0.05, "descripcion": "w_root en Ψ(d); subs = 1 − root. Justificable vía AHP (tab Validación)."},
    {"clave": "puntos_drift.loop",          "grupo": "Drift",   "nombre": "Puntos: loop",              "min": 0,   "max": 50,  "paso": 1,    "descripcion": "Puntos de IDP por providencia repetida ≥ k veces."},
    {"clave": "puntos_drift.pingpong",      "grupo": "Drift",   "nombre": "Puntos: ping-pong",         "min": 0,   "max": 50,  "paso": 1,    "descripcion": "Puntos de IDP por alternancia A→B→A→B."},
    {"clave": "puntos_drift.estancamiento_legal", "grupo": "Drift", "nombre": "Puntos: estancamiento legal", "min": 0, "max": 50, "paso": 1, "descripcion": "Puntos por término COGEP incumplido (criterio normativo)."},
    {"clave": "puntos_drift.estancamiento_ref",   "grupo": "Drift", "nombre": "Puntos: estancamiento referencial", "min": 0, "max": 50, "paso": 1, "descripcion": "Puntos por gap sin término aplicable (criterio referencial, no normativo)."},
    {"clave": "puntos_drift.retroceso",     "grupo": "Drift",   "nombre": "Puntos: retroceso de etapa","min": 0,   "max": 50,  "paso": 1,    "descripcion": "Puntos por acto de etapa anterior tras etapa posterior."},
    {"clave": "umbrales.loop_k",            "grupo": "Drift",   "nombre": "Umbral: repeticiones (k)",  "min": 2,   "max": 10,  "paso": 1,    "descripcion": "Repeticiones mínimas de una providencia para marcar loop."},
    {"clave": "umbrales.gap_referencial_dias", "grupo": "Drift","nombre": "Umbral: gap referencial",   "min": 5,   "max": 365, "paso": 5,    "descripcion": "Días hábiles sin término aplicable para marcar estancamiento referencial."},
    {"clave": "umbrales_razonador.incumple_factor", "grupo": "Razonador", "nombre": "Factor ALERTA→INCUMPLE", "min": 1.0, "max": 2.0, "paso": 0.05, "descripcion": "días ≤ término ⇒ CUMPLE · ≤ término×factor ⇒ ALERTA · mayor ⇒ INCUMPLE."},
    {"clave": "f1_min",                     "grupo": "Validez IA", "nombre": "Umbral de aceptación F1", "min": 0.5, "max": 1.0, "paso": 0.01, "descripcion": "F1 mínimo del mapeo providencia→acto para considerar el razonador apto como indicador agregado."},
]


def cfg_get(cfg, dotted):
    cur = cfg
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur: return None
        cur = cur[k]
    return cur


def cfg_set(cfg, dotted, v):
    ks = dotted.split(".")
    cur = cfg
    for k in ks[:-1]: cur = cur.setdefault(k, {})
    cur[ks[-1]] = v
