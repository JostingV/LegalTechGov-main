"""Lectura del conocimiento COGEP: base de conocimiento, feriados judiciales y configuración del razonador (umbrales y pesos)."""

import json

from legaltechgov.compartido.rutas import ADAPT_CFG_PATH, FERIADOS_PATH, KB_PATH


def load_kb():
    if not KB_PATH.exists():
        return {"error": f"cogep_kb.json not found: {KB_PATH}"}
    try:
        return json.loads(KB_PATH.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}"}


def load_feriados_doc():
    if not FERIADOS_PATH.exists():
        return {"meta": {}, "feriados": [], "suspensiones": []}
    try:
        return json.loads(FERIADOS_PATH.read_text(encoding="utf-8-sig"))
    except Exception as e:
        return {"meta": {"error": str(e)}, "feriados": [], "suspensiones": []}


DEFAULT_ADAPT_CFG = {
    "version": 1,
    "pesos_ranking": {"salud": 0.50, "variabilidad": 0.25, "drift": 0.25},
    "peso_empirico_radar": 0.50,
    "puntos_drift": {"loop": 20, "pingpong": 15, "estancamiento_legal": 25,
                     "estancamiento_ref": 10, "retroceso": 20},
    "umbrales": {"loop_k": 3, "gap_referencial_dias": 60},
    "f1_min": 0.85,
    "umbrales_razonador": {"incumple_factor": 1.25},
    "actualizado": None, "actor": "sistema",
}


def load_adapt_cfg():
    cfg = json.loads(json.dumps(DEFAULT_ADAPT_CFG))  # deep copy
    if ADAPT_CFG_PATH.exists():
        try:
            user = json.loads(ADAPT_CFG_PATH.read_text(encoding="utf-8-sig"))
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict): cfg[k].update(v)
                else: cfg[k] = v
        except Exception: pass
    return cfg
