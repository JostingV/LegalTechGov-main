"""Captura de evidencia verificable: corridas de snapshots con manifiesto SHA-256."""

import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path

from legaltechgov.compartido.datos import utcnow_iso
from legaltechgov.compartido.rutas import EV_DIR, SEED_PATH
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.gemelo_digital.adaptadores.web import SCRAPER_UA, http_get
from legaltechgov.modulos.gemelo_digital.dominio import cj_model


def load_seeds():
    """Fuentes semilla del protocolo. Si no existe el archivo, lo crea desde el modelo experto."""
    if SEED_PATH.exists():
        try:
            return json.loads(SEED_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    _, _, _, _, _, _, sources = cj_model()
    seeds = [{"slug": s["slug"], "label": s["label"], "url": s["url"],
              "dimensiones": s.get("dimensiones", []), "incluida": True,
              "criterio": "Fuente oficial declarada como semilla del dominio auditado"} for s in sources]
    EV_DIR.mkdir(parents=True, exist_ok=True)
    SEED_PATH.write_text(json.dumps(seeds, ensure_ascii=False, indent=2), encoding="utf-8")
    return seeds


# ── Nomenclatura homogénea corrida ↔ gemelo digital ──────────────────
#  El directorio de snapshots y el .json generado comparten el mismo prefijo:
#      storage/digitalShadow/scraping/DS_<dominio>_<YYYYMMDD>_<HHMMSS>/   (corrida)
#      storage/digitalShadow/DS_<dominio>_<YYYYMMDD>.json                 (gemelo)
#  Así la trazabilidad snapshot ↔ SDT es evidente por el nombre.
DS_DEFAULT_DOMAIN = "funcionjudicial"


def ds_domain(base: str = ""):
    """Dominio normalizado del sitio auditado (funcionjudicial, corteconstitucional, …)."""
    from urllib.parse import urlparse
    host = (urlparse(base).hostname or "") if base else ""
    host = (host or "www.funcionjudicial.gob.ec").lower()
    if host.startswith("www."):
        host = host[4:]
    return host, (re.sub(r"[^a-z0-9]", "", host.split(".")[0]) or "sitio")


def ds_run_prefix(run_id: str):
    """DS_<dominio>_<YYYYMMDD> a partir de un run_id DS_<dominio>_<YYYYMMDD>_<HHMMSS>[-vN]."""
    return run_id.split("-v")[0].rsplit("_", 1)[0]


_RUN_TS_RE = re.compile(r"(\d{8})_(\d{6})")


def run_sort_key(name: str):
    """Ordena las corridas por su marca temporal, no alfabéticamente por dominio."""
    m = _RUN_TS_RE.search(name)
    return (m.group(1) + m.group(2)) if m else name


# ── Captura de snapshots verificables ────────────────────────────────
def capture_evidence(fecha_corte=None, dom=None):
    """Descarga cada fuente semilla, guarda el HTML como snapshot y escribe manifest.json
    con URL, timestamp, bytes y SHA-256. La corrida queda en
    /digitalShadow/scraping/DS_<dominio>_<YYYYMMDD>_<HHMMSS>/ — mismo prefijo que el
    DS_<dominio>_<YYYYMMDD>.json que genera el botón "⟳ Get"."""
    seeds = load_seeds()
    stamp = datetime.utcnow()
    dom = dom or DS_DEFAULT_DOMAIN
    fecha = (fecha_corte or stamp.strftime("%Y-%m-%d")).replace("-", "")
    run_id = f"DS_{dom}_{fecha}_{stamp.strftime('%H%M%S')}"
    n = 1
    while (EV_DIR / run_id).exists():
        n += 1
        run_id = run_id.split("-v")[0] + f"-v{n}"
    run_dir = EV_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for s in seeds:
        if not s.get("incluida", True):
            entries.append({"slug": s["slug"], "url": s["url"], "ok": False, "excluida": True,
                            "criterio": s.get("criterio", "")})
            continue
        t0 = time.time()
        try:
            status, html, headers = http_get(s["url"], timeout=10)
            fname = s["slug"] + ".html"
            (run_dir / fname).write_text(html, encoding="utf-8")
            entries.append({
                "slug": s["slug"], "label": s["label"], "url": s["url"],
                "ok": 200 <= status < 400, "status": status,
                "bytes": len(html.encode("utf-8")),
                "sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
                "file": f"{run_id}/{fname}", "ms": int((time.time() - t0) * 1000),
                "captured_at": utcnow_iso(),
                "dimensiones": s.get("dimensiones", []),
            })
        except Exception as e:
            entries.append({"slug": s["slug"], "label": s.get("label",""), "url": s["url"],
                            "ok": False, "error": str(e)[:160]})
    n_ok = sum(1 for e in entries if e.get("ok"))
    manifest = {
        "run_id": run_id, "captured_at": utcnow_iso(),
        "domain": dom,
        "sdt_file": f"/digitalShadow/{ds_run_prefix(run_id)}.json",  # gemelo digital homónimo
        "user_agent": SCRAPER_UA,
        "seed_file": "/digitalShadow/scraping/sources_semilla.json",
        "protocol": "/digitalShadow/PROTOCOLO.md",
        "n_total": len(entries), "n_ok": n_ok,
        "entries": entries,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    bitacora_log("sistema/scraper", "captura_evidencia",
                 f"Corrida {run_id}: {n_ok}/{len(entries)} fuentes capturadas con snapshot + SHA-256.",
                 refs=[run_id])
    return manifest


def resolve_run(run: str = ""):
    """Resuelve un run_id de forma segura dentro de /digitalShadow/scraping (sin traversal)."""
    if run:
        name = Path(run).name
        d = (EV_DIR / name).resolve()
        if d.parent == EV_DIR.resolve() and d.is_dir() and (d / "manifest.json").exists():
            return d
        return None
    runs = sorted([d for d in EV_DIR.iterdir() if d.is_dir() and (d / "manifest.json").exists()],
                  key=lambda d: run_sort_key(d.name)) if EV_DIR.exists() else []
    return runs[-1] if runs else None
