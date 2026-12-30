"""Cobertura jerárquica Ψ con pesos AHP y motor de validación del gemelo digital frente a MALTG."""

import json

from legaltechgov.compartido.datos import safe_int
from legaltechgov.compartido.rutas import PESOS_AHP_PATH, SALUD_CACHE
from legaltechgov.modulos.cogep.adaptadores.archivos import load_adapt_cfg
from legaltechgov.modulos.gemelo_digital.adaptadores.archivos import parse_dt, resolve_sdt_path
from legaltechgov.modulos.maltg.dominio import DIMENSIONS
from legaltechgov.modulos.ontologia.adaptadores.archivos import parse_ontology


PSI_OVERRIDE = {"w": None}   # usado por /api/sensibilidad para perturbar sin persistir


def psi_weights():
    """Pesos de Ψ: AHP / panel de supuestos (pesos_ahp.json) o default 0.40/0.60."""
    if PSI_OVERRIDE["w"]: return PSI_OVERRIDE["w"]
    try:
        d = json.loads(PESOS_AHP_PATH.read_text(encoding="utf-8-sig"))
        r = min(0.9, max(0.1, float((d.get("psi") or {}).get("root", 0.40))))
        return (round(r, 4), round(1.0 - r, 4))
    except Exception:
        return (0.40, 0.60)


def psi(svc_refs_set: set, dt_refs: list) -> float:
    """
    Ψ(d) = w_root·𝟙[root_d ∈ R] + w_subs·(|sub_d ∩ R| / |sub_d|)
    w_root/w_subs configurables (AHP o panel de supuestos); default 0.40/0.60.
    """
    if not dt_refs: return 0.0
    W_ROOT, W_SUBS = psi_weights()
    root, subs = dt_refs[0], dt_refs[1:]
    root_ok    = W_ROOT if root in svc_refs_set else 0.0
    sub_score  = W_SUBS * (sum(1 for r in subs if r in svc_refs_set) / max(1, len(subs))) if subs \
                 else (W_SUBS if root in svc_refs_set else 0.0)
    return round(root_ok + sub_score, 4)


# ─── Validation Engine ────────────────────────────────────────────────────────
def compute_validation(dt_file: str = ""):
    onto = parse_ontology()
    dt   = parse_dt(resolve_sdt_path(dt_file))
    if "error" in onto: return {"error": onto["error"]}
    if "error" in dt:   return {"error": dt["error"]}

    nodes    = onto["nodes"]
    services = dt.get("services", [])
    links    = onto["links"]
    cross_n  = sum(1 for l in links if l.get("dash"))

    # Build coverage set R from all maltg_ref values (string OR list)
    R: set = set()
    for s in services:
        ref = s.get("maltg_ref","")
        if isinstance(ref, list): R.update(r for r in ref if r)
        elif ref: R.add(ref)

    results = []
    for dim in DIMENSIONS:
        key, owl_types, dt_refs = dim["key"], dim["owl_types"], dim["dt_refs"]

        scored = [n for n in nodes if n["type"] in owl_types and safe_int(n["score"]) > 0]

        if key == "INTEROP":
            od  = [n for n in nodes if n["type"]=="opendata"  and safe_int(n["score"])>0]
            sec = [n for n in nodes if n["type"]=="security"  and safe_int(n["score"])>0]
            od_avg  = sum(safe_int(n["score"]) for n in od)  / max(1,len(od))
            sec_avg = sum(safe_int(n["score"]) for n in sec) / max(1,len(sec))
            onto_score = round(od_avg*0.60 + sec_avg*0.30 + min(10.0, cross_n*1.25), 1)
        else:
            onto_score = round(sum(safe_int(n["score"]) for n in scored)/max(1,len(scored)),1) if scored else 0.0

        coverage   = psi(R, dt_refs)
        dt_score   = round(onto_score * coverage, 1)
        gap        = round(onto_score - dt_score, 1)

        covered_subs = [r for r in dt_refs[1:] if r in R]
        missing_subs = [r for r in dt_refs[1:] if r not in R]

        results.append({
            "key":          key,
            "label":        dim["label"],
            "bar_color":    dim["bar_color"],
            "onto_score":   onto_score,
            "dt_score":     dt_score,
            "coverage_pct": round(coverage*100, 1),
            "gap":          gap,
            "root_covered": (dt_refs[0] if dt_refs else "") in R,
            "covered_subs": covered_subs,
            "missing_subs": missing_subs,
            "owl_nodes":    len(scored),
        })

    # ── Cierre del ciclo adaptativo (MAPE-K · Execute) ────────────────
    # Para el gemelo del CJ, la dimensión LEGALTECH mezcla el score declarado
    # con el índice empírico de /api/cogep/salud-global (expedientes reales).
    adaptativo = None
    if dt.get("_file") == "SDT_CJ.json":
        try:
            cache = json.loads(SALUD_CACHE.read_text(encoding="utf-8")) if SALUD_CACHE.exists() else None
            if cache and cache.get("indice_global") is not None:
                w  = float(load_adapt_cfg().get("peso_empirico_radar", 0.5))
                lt = next((r for r in results if r["key"] == "LEGALTECH"), None)
                if lt:
                    emp_score = round(float(cache["indice_global"]), 1)  # escala 0–100 del radar
                    lt["dt_score_declarado"] = lt["dt_score"]
                    lt["dt_score"] = round((1 - w) * lt["dt_score"] + w * emp_score, 1)
                    lt["empirico"] = {"indice": cache["indice_global"], "score": emp_score,
                                      "peso": w, "n_causas": cache.get("n_causas"),
                                      "ts": (cache.get("contexto_adaptacion") or {}).get("timestamp")}
                    adaptativo = {"aplicado": True, "dimension": "LEGALTECH", **lt["empirico"]}
        except Exception:
            pass

    # Pesos de dimensiones del panel de expertos (Delphi); sin panel → promedio simple
    wdims, wdims_src = {}, None
    try:
        _pa = json.loads(PESOS_AHP_PATH.read_text(encoding="utf-8-sig"))
        wdims = _pa.get("dimensiones") or {}
        wdims_src = _pa.get("procedencia_dim")
    except Exception:
        pass
    if wdims and sum(wdims.get(r["key"], 0) for r in results) > 0:
        tot = sum(wdims.get(r["key"], 0) for r in results)
        overall_onto = round(sum(r["onto_score"] * wdims.get(r["key"], 0) for r in results) / tot, 1)
        overall_dt   = round(sum(r["dt_score"]   * wdims.get(r["key"], 0) for r in results) / tot, 1)
    else:
        onto_vals    = [r["onto_score"] for r in results]
        dt_vals      = [r["dt_score"]   for r in results]
        overall_onto = round(sum(onto_vals)/max(1,len(onto_vals)), 1)
        overall_dt   = round(sum(dt_vals)/max(1,len(dt_vals)),     1)
    overall_gap  = round(overall_onto - overall_dt, 1)
    gap_pct      = round((overall_gap / max(1, overall_onto))*100, 1)
    top_gaps     = sorted(results, key=lambda r: r["gap"], reverse=True)[:3]

    return {
        "dimensions":     results,
        "overall_onto":   overall_onto,
        "overall_dt":     overall_dt,
        "overall_gap":    overall_gap,
        "gap_pct":        gap_pct,
        "top_gaps":       [{"label":r["label"],"gap":r["gap"],"key":r["key"]} for r in top_gaps],
        "total_services": len(services),
        "cross_links":    cross_n,
        "legaltech_dim":  next((r for r in results if r["key"]=="LEGALTECH"), None),
        "owl_hash":       onto["hash"],
        "dt_hash":        dt.get("hash",""),
        "dt_file":        dt.get("_file",""),
        "dt_title":       (dt.get("meta") or {}).get("title",""),
        "adaptativo":     adaptativo,
        "pesos_dimensiones": ({"pesos": wdims, "procedencia": wdims_src} if wdims else None),
    }
