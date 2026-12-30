"""Adaptador HTTP de los módulos 04 y 05 (gemelo digital) y de la evidencia del módulo 08."""

import hashlib
import json
from pathlib import Path

from fastapi import APIRouter

from legaltechgov.compartido.datos import utcnow_iso
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import DS_DIR, EV_DIR, PROTOCOL_PATH, SDT_CJ_PATH, SDT_DIR
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.gemelo_digital.adaptadores.archivos import default_sdt_path, parse_dt, resolve_sdt_path
from legaltechgov.modulos.gemelo_digital.adaptadores.web import CJ_TARGETS, scrape_cj
from legaltechgov.modulos.gemelo_digital.aplicacion.evidencia import (
    capture_evidence, ds_domain, ds_run_prefix, resolve_run, run_sort_key
)
from legaltechgov.modulos.gemelo_digital.aplicacion.sdt_cj import build_sdt_cj


router = APIRouter()


@router.get("/api/dt-arch",     summary="Gemelo digital (.json en data/sdt) with hash", tags=["MALTG Data"])
def get_dt_arch(file: str = ""):  return parse_dt(resolve_sdt_path(file))


@router.get("/api/sdt-files", summary="Lista los gemelos digitales (.json) en /data/sdt y /digitalShadow", tags=["MALTG Data"])
def get_sdt_files(dir: str = ""):
    """`dir=digitalShadow` → solo los gemelos generados por "04 Get Digital Shadow"
    (selector del tab 05). `dir=sdt` → solo /data/sdt. Vacío → ambos directorios.
    Si un mismo nombre existe en los dos, gana /digitalShadow (igual que
    `resolve_sdt_path`), de modo que el selector no muestre duplicados."""
    want = (dir or "").strip().lower()
    bases = {"digitalshadow": (DS_DIR,), "sdt": (SDT_DIR,)}.get(want, (DS_DIR, SDT_DIR))
    seen, files = set(), []
    for base in bases:                      # DS_DIR primero → su copia prevalece
        if not base.exists():
            continue
        for p in sorted(base.glob("*.json")):
            if p.name in seen:
                continue
            seen.add(p.name)
            title = ""
            try:
                j = json.loads(p.read_text(encoding="utf-8"))
                title = (j.get("meta") or {}).get("title", "")
            except Exception:
                pass
            files.append({"file": p.name, "title": title, "stem": p.stem,
                          "default": False, "dir": str(base),
                          "mtime": int(p.stat().st_mtime)})
    files.sort(key=lambda f: f["file"])
    # Por defecto el gemelo sintético; si no está en este listado (p.ej. dir=digitalShadow),
    # el más reciente, que es el que acaba de generar el scraping.
    names = [f["file"] for f in files]
    default = default_sdt_path().name
    if default not in names:
        default = max(files, key=lambda f: f["mtime"])["file"] if files else ""
    for f in files:
        f["default"] = (f["file"] == default)
    label = {"digitalshadow": "/digitalShadow", "sdt": "/data/sdt"}.get(want, "/data/sdt + /digitalShadow")
    return {"dir": label, "files": files, "default": default}


@router.post("/api/sdt-cj/scrape", summary="Scraping del portal CJ → genera SDT_CJ.json (JSON-LD)", tags=["SDT_CJ"])
def post_sdt_cj_scrape(base: str = ""):
    """Ejecuta scraping en vivo del ecosistema CJ, recalcula la madurez y persiste /data/SDT_CJ.json.

    Blindado: nunca propaga una excepción (siempre devuelve JSON válido), de modo que el
    frontend no reciba un 'Internal Server Error' en texto plano.
    """
    import traceback
    rep = None
    try:
        rep = scrape_cj()
    except Exception as e:
        rep = {"scanned_at": utcnow_iso(),
               "online": False, "signals": {}, "targets": {},
               "errors": [f"scrape_cj: {e}"]}
    # Dominio auditado — fija la nomenclatura común de la corrida y del gemelo digital
    _host, _dom = ds_domain(base)
    # Protocolo reproducible: snapshots verificables de TODAS las fuentes semilla
    evidence_run = None
    try:
        manifest = capture_evidence(dom=_dom)
        evidence_run = manifest.get("run_id")
    except Exception as e:
        rep.setdefault("errors", []).append(f"capture_evidence: {e}")
    try:
        rep["base"] = base or CJ_TARGETS["portal"]   # el descubrimiento necesita el dominio auditado
        doc = build_sdt_cj(rep, evidence_run=evidence_run)
    except Exception as e:
        return {"error": f"build_sdt_cj fallo: {e}", "trace": traceback.format_exc()[-600:],
                "scrape_report": rep}
    try:
        SDT_CJ_PATH.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        doc["_written"] = str(SDT_CJ_PATH)
        bitacora_log("sistema/scraper", "regeneracion_sdt_cj",
                     f"SDT_CJ.json regenerado (madurez {doc['maturity']['overall_score']}/100); evidencia: {evidence_run or 'sin snapshots'}",
                     refs=[r for r in [evidence_run, "SDT_CJ.json"] if r])
    except Exception as e:
        doc["_write_error"] = str(e)
    # Persistir copia JSON-LD en /digitalShadow/DS_<dominio>_<fecha>.json
    # (dominio de la URL objetivo del tab "04 Get Digital Shadow": funcionjudicial, corteconstitucional, ...)
    try:
        import copy as _copy
        host, dom = _host, _dom
        base_url = base or "https://www.funcionjudicial.gob.ec/"

        # El archivo por dominio hereda el análisis pero con metadatos coherentes
        # con el sitio realmente auditado (no siempre el CJ).
        sdt_doc = _copy.deepcopy(doc)
        for k in ("_written", "_write_error", "_saved_sdt", "_sdt_save_error"):
            sdt_doc.pop(k, None)
        DOMAIN_LABELS = {
            "funcionjudicial":    "Consejo de la Judicatura del Ecuador",
            "corteconstitucional":"Corte Constitucional del Ecuador",
            "procesosjudiciales": "SATJE — Procesos Judiciales (Función Judicial)",
        }
        ent = DOMAIN_LABELS.get(dom, host)
        sdt_doc["@id"] = f"sdt:SDT_{dom}"
        m = sdt_doc.setdefault("meta", {})
        m["title"] = f"SDT_{dom} — Modelo Digital Estructural (SDT) del Ecosistema Tecnologico de {ent}"
        m["subject"] = f"{ent} ({host})"
        m["primary_source"] = base_url
        m["domain"] = dom
        m["scraping_target"] = base_url

        # El nombre del .json se deriva del run_id de la corrida para que
        # DS_<dominio>_<YYYYMMDD>.json y scraping/DS_<dominio>_<YYYYMMDD>_<HHMMSS>/
        # coincidan siempre (aunque la captura cruce la medianoche UTC).
        fecha = utcnow_iso()[:10].replace("-", "")
        stem = ds_run_prefix(evidence_run) if evidence_run else f"DS_{dom}_{fecha}"
        m["evidence_run"] = evidence_run
        m["evidence_dir"] = f"/digitalShadow/scraping/{evidence_run}" if evidence_run else None
        DS_DIR.mkdir(parents=True, exist_ok=True)
        out = DS_DIR / f"{stem}.json"
        raw = json.dumps(sdt_doc, ensure_ascii=False, indent=2)
        sdt_doc["meta"]["self_hash"] = "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:16]
        out.write_text(json.dumps(sdt_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        # Devolver el doc con metadatos del dominio para que el tab Simulación
        # muestre las secciones coherentes con el sitio auditado. También queda
        # disponible en el selector de "05 Digital Shadow Maturity" (/api/sdt-files),
        # que ahora lista tanto /data/sdt como /digitalShadow.
        doc = sdt_doc
        doc["_saved_sdt"] = f"/digitalShadow/{out.name}"
    except Exception as e:
        doc["_sdt_save_error"] = str(e)
    return doc


@router.get("/api/sdt-cj", summary="Lee /digitalShadow/SDT_CJ.json (gemelo digital estructural del dominio auditado)", tags=["SDT_CJ"])
def get_sdt_cj():
    if SDT_CJ_PATH.exists():
        try:
            doc = json.loads(SDT_CJ_PATH.read_text(encoding="utf-8"))
            doc.setdefault("meta", {})["file_hash"] = file_hash(SDT_CJ_PATH)
            return doc
        except Exception as e:
            return {"error": f"SDT_CJ.json invalido: {e}"}
    # Si aún no existe, devolver el modelo experto (sin verificación en vivo)
    return build_sdt_cj(None)


# ── Endpoints de evidencia ───────────────────────────────────────────
@router.get("/api/evidence/runs", summary="Corridas de captura de evidencia", tags=["Evidencia & Bitácora"])
def get_evidence_runs():
    out = []
    if EV_DIR.exists():
        for d in sorted(EV_DIR.iterdir(), key=lambda p: run_sort_key(p.name)):
            mf = d / "manifest.json"
            if d.is_dir() and mf.exists():
                try:
                    m = json.loads(mf.read_text(encoding="utf-8"))
                    out.append({"run_id": m.get("run_id", d.name), "captured_at": m.get("captured_at"),
                                "domain": m.get("domain"), "sdt_file": m.get("sdt_file"),
                                "n_total": m.get("n_total"), "n_ok": m.get("n_ok")})
                except Exception:
                    out.append({"run_id": d.name, "error": "manifest ilegible"})
    return {"runs": out, "count": len(out)}


@router.get("/api/evidence/manifest", summary="Manifest de una corrida (última por defecto)", tags=["Evidencia & Bitácora"])
def get_evidence_manifest(run: str = ""):
    d = resolve_run(run)
    if not d:
        return {"error": "no hay corridas de evidencia", "runs": 0}
    try:
        return json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"manifest ilegible: {e}"}


@router.get("/api/evidence/verify", summary="Verifica SHA-256 de los snapshots vs manifest", tags=["Evidencia & Bitácora"])
def get_evidence_verify(run: str = ""):
    d = resolve_run(run)
    if not d:
        return {"error": "no hay corridas de evidencia"}
    try:
        m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": f"manifest ilegible: {e}"}
    results, ok_all = [], True
    for e in m.get("entries", []):
        if not e.get("ok"):
            results.append({"slug": e.get("slug"), "estado": "SIN_SNAPSHOT"})
            continue
        f = EV_DIR / e["file"]
        if not f.exists():
            results.append({"slug": e["slug"], "estado": "FALTANTE"}); ok_all = False; continue
        sha = hashlib.sha256(f.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
        intact = sha == e.get("sha256")
        ok_all = ok_all and intact
        results.append({"slug": e["slug"], "estado": "INTEGRO" if intact else "ALTERADO",
                        "sha256_manifest": e.get("sha256", "")[:16], "sha256_actual": sha[:16]})
    verdict = "INTEGRA" if ok_all else "COMPROMETIDA"
    bitacora_log("sistema/verificador", "verificacion_integridad",
                 f"Corrida {m.get('run_id')}: evidencia {verdict}.", refs=[m.get("run_id")])
    return {"run_id": m.get("run_id"), "integra": ok_all, "resultados": results}


@router.get("/api/evidence/snapshot", summary="Vista previa de un snapshot capturado", tags=["Evidencia & Bitácora"])
def get_evidence_snapshot(run: str = "", slug: str = "", chars: int = 4000):
    d = resolve_run(run)
    if not d:
        return {"error": "no hay corridas de evidencia"}
    name = Path(slug).name + ".html"
    f = (d / name).resolve()
    if f.parent != d.resolve() or not f.exists():
        return {"error": f"snapshot no encontrado: {slug}"}
    txt = f.read_text(encoding="utf-8")
    return {"run_id": d.name, "slug": slug, "bytes": len(txt.encode('utf-8')),
            "sha256": hashlib.sha256(txt.encode("utf-8")).hexdigest(),
            "preview": txt[:max(200, min(chars, 20000))]}


@router.post("/api/evidence/capture", summary="Ejecuta una captura de evidencia (snapshots + manifest)", tags=["Evidencia & Bitácora"])
def post_evidence_capture():
    try:
        return capture_evidence()
    except Exception as e:
        return {"error": f"capture_evidence: {e}"}


@router.get("/api/evidence/protocolo", summary="Texto del protocolo de recolección", tags=["Evidencia & Bitácora"])
def get_evidence_protocolo():
    if PROTOCOL_PATH.exists():
        return {"path": "/digitalShadow/PROTOCOLO.md", "text": PROTOCOL_PATH.read_text(encoding="utf-8")}
    return {"error": "PROTOCOLO.md no encontrado en /digitalShadow"}
