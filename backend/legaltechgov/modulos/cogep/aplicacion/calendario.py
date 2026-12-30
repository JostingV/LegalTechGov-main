"""Calendario judicial: días hábiles entre dos fechas con feriados y suspensiones (Art. 77 COGEP)."""

import functools
from datetime import datetime, timedelta

from legaltechgov.compartido.datos import mtime
from legaltechgov.compartido.rutas import FERIADOS_PATH
from legaltechgov.modulos.cogep.adaptadores.archivos import load_feriados_doc


def parse_dt_str(s):
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try: return datetime.strptime(s[:26], fmt)
        except ValueError: continue
    return None


_FERIADOS_CACHE = {"mtime": None, "dias": set()}


def feriados_set():
    """Set de fechas no computables (feriados + rangos de suspensión), cacheado por mtime."""
    m = mtime(FERIADOS_PATH)
    if m is None: return set()
    if _FERIADOS_CACHE["mtime"] == m: return _FERIADOS_CACHE["dias"]
    dias = set()
    doc = load_feriados_doc()
    for f in doc.get("feriados", []):
        try: dias.add(datetime.strptime(str(f.get("fecha", ""))[:10], "%Y-%m-%d").date())
        except ValueError: pass
    for s in doc.get("suspensiones", []):
        try:
            a = datetime.strptime(str(s.get("desde", ""))[:10], "%Y-%m-%d").date()
            b = datetime.strptime(str(s.get("hasta", ""))[:10], "%Y-%m-%d").date()
            cur = a
            while cur <= b:
                dias.add(cur); cur += timedelta(days=1)
        except ValueError: pass
    _FERIADOS_CACHE.update(mtime=m, dias=dias)
    return dias


def business_days(d1: datetime, d2: datetime) -> int:
    """Días hábiles transcurridos (Arts. 73 y 77 COGEP — excluye sáb/dom,
    feriados y suspensiones de término de /data/feriados_judiciales.json)."""
    if not d1 or not d2 or d2 <= d1: return 0
    fer = feriados_set()
    return _business_days_between(d1.date(), d2.date(), _FERIADOS_CACHE["mtime"]) if fer is _FERIADOS_CACHE["dias"] \
        else _count_business_days(d1.date(), d2.date(), fer)


@functools.lru_cache(maxsize=8192)
def _business_days_between(a, b, version):
    """Una sola cuenta por par de fechas y versión (fecha de modificación) del calendario de feriados."""
    return _count_business_days(a, b, _FERIADOS_CACHE["dias"])


def _count_business_days(a, b, fer):
    days, cur = 0, a
    while cur < b:
        cur += timedelta(days=1)
        if cur.weekday() < 5 and cur not in fer: days += 1
    return days
