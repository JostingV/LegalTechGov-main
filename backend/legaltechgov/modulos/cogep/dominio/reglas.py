"""Reglas del COGEP sin estado: acto de cada actuación, procedimiento, veredicto de un plazo y versión de regla vigente a la fecha."""

from legaltechgov.modulos.causas.dominio import causa_flujo
from legaltechgov.modulos.cogep.dominio.actos import match_activity


def match_acto(kb, nombre, tipo=""):
    return match_activity(kb.get("actos", []), nombre, tipo)["act"]


def detect_procedimiento(kb, data):
    flujo = causa_flujo(data)
    tipo  = str((data.get("cabecera") or {}).get("Tipo Accion") or "").upper()
    # 1) por código de flujo (acepta 'flujo' único o lista 'flujos')
    for p in kb.get("procedimientos", []):
        if flujo and (p.get("flujo") == flujo or flujo in (p.get("flujos") or [])):
            return p
    # 2) por nombre del tipo de acción
    for p in kb.get("procedimientos", []):
        if p["id"] in tipo:
            return p
    return kb.get("procedimientos", [{}])[0]


def verdict(dias, termino, umbrales):
    inc = umbrales.get("incumple_factor", 1.25)
    if dias <= termino:            return "CUMPLE"
    if dias <= termino * inc:      return "ALERTA"
    return "INCUMPLE"


def dictamen_regla(regla, estado, dias, desde_fecha, hasta_fecha, juez=""):
    t   = regla["termino_dias"]
    exc = max(0, dias - t)
    quien = f" La actuación corresponde a {juez}." if juez else ""
    base = (f"Conforme al {regla['articulo']} COGEP — “{regla['texto_norma']}” — "
            f"el término es de {t} días hábiles. Entre el {desde_fecha:%d-%m-%Y} y el "
            f"{hasta_fecha:%d-%m-%Y} transcurrieron {dias} días hábiles.")
    if estado == "CUMPLE":
        return base + f" DICTAMEN: la actuación se realizó DENTRO del término legal.{quien}"
    if estado == "ALERTA":
        return base + (f" DICTAMEN: el término se excedió en {exc} día(s) hábil(es) — desviación leve "
                       f"que amerita observación de gestión.{quien}")
    return base + (f" DICTAMEN: INCUMPLIMIENTO del término legal por {exc} día(s) hábil(es). "
                   f"Art. 93 COGEP: el incumplimiento del término será sancionado conforme con la ley.{quien}")


# ── M3 · versión de regla vigente a la fecha del acto ───────────────
def regla_efectiva(regla, fecha):
    hist = regla.get("historial") or []
    if not hist or not fecha: return regla
    fd = fecha.strftime("%Y-%m-%d") if hasattr(fecha, "strftime") else str(fecha)[:10]
    best = None
    for h in hist:
        vd = str(h.get("vigencia_desde", ""))[:10]
        vh = str(h.get("vigencia_hasta") or "9999-12-31")[:10]
        if vd and vd <= fd <= vh and (best is None or vd >= str(best.get("vigencia_desde", ""))[:10]):
            best = h
    if not best: return regla
    r = dict(regla)
    r.update({k: v for k, v in best.items() if k in ("termino_dias", "texto_norma", "articulo")})
    r["_version_vigente_desde"] = best.get("vigencia_desde")
    return r
