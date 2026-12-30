"""Lectura de los gemelos digitales (.json en /digitalShadow y /data/sdt)."""

import json
from pathlib import Path

from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import DS_DIR, DT_PATH, SDT_DIR
from legaltechgov.modulos.ontologia.aplicacion import anotar_dominio_maltg


# ─── DT Parser ────────────────────────────────────────────────────────────────
def default_sdt_path():
    """Gemelo que se carga cuando no se pide uno explícito.

    Es el sintético (/data/sdt/SDT_Synthetic.json) mientras exista; si no está
    —por ejemplo porque /data/sdt se vació tras migrar todo a /digitalShadow—
    cae al .json más reciente de /digitalShadow, que es el que acaba de generar
    el botón "⟳ Get". Así la página nunca arranca con "SDT no encontrado"."""
    if DT_PATH.exists():
        return DT_PATH
    for base in (DS_DIR, SDT_DIR):
        if not base.exists():
            continue
        cands = sorted(base.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0]
    return DT_PATH


def resolve_sdt_path(file: str = ""):
    """Resuelve de forma segura un .json dentro de /data/sdt o /digitalShadow
    (sin path traversal). Los gemelos "clásicos" (SDT_Synthetic.json, .json
    subidos a mano) viven en /data/sdt; los generados por el scraping de
    "04 Get Digital Shadow" (DS_<dominio>_<fecha>.json) viven en /digitalShadow —
    ambos deben poder seleccionarse desde "05 Digital Shadow Maturity"."""
    if not file:
        return default_sdt_path()
    name = Path(file).name                       # descarta cualquier ruta
    if not name.endswith(".json"):
        name += ".json"
    candidates = []
    for base in (DS_DIR, SDT_DIR):          # /digitalShadow gana ante nombres homónimos
                                            # (p.ej. SDT_CJ.json, que el scraping regenera allí)
        p = (base / name).resolve()
        try:
            p.relative_to(base.resolve())        # debe quedar dentro de esa base
        except ValueError:
            continue
        candidates.append(p)
    for p in candidates:
        if p.exists():
            return p
    return candidates[0] if candidates else DT_PATH


def parse_dt(path=None):
    p = path or DT_PATH
    if not p.exists():
        return {"error": f"SDT no encontrado: {p}"}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        # Los gemelos generados ya traen la bandera; los anteriores a este cambio
        # no, así que se calcula al vuelo para que el tab 05 los pinte igual.
        if any("dominioMALTG" not in s for s in (data.get("services") or [])):
            anotar_dominio_maltg(data.get("services"))
        data["hash"] = file_hash(p)
        data["_file"] = p.name
        return data
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}"}
