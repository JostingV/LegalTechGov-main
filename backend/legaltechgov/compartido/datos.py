"""Lectura y escritura de archivos JSON, fecha de modificación en caché y conversiones seguras."""

import json
import time
from datetime import datetime


def safe_int(v, d=0):
    try: return int(str(v).strip())
    except: return d


_MTIMES: dict = {}


def mtime(path, ttl=30.0):
    """Fecha de modificación de un archivo, consultada en disco como máximo cada ``ttl`` segundos
    (en un volumen de Windows cada consulta cuesta milisegundos y se hace en cada cálculo)."""
    now = time.monotonic()
    hit = _MTIMES.get(str(path))
    if hit and now - hit[0] < ttl:
        return hit[1]
    m = path.stat().st_mtime_ns if path.exists() else None
    _MTIMES[str(path)] = (now, m)
    return m


def utcnow_iso():
    # Nota: en este módulo `datetime` es la CLASE (from datetime import datetime, línea superior)
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(p, default):
    try: return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception: return default


def jsave(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
