"""Adaptador HTTP del módulo 10 · Validación experta: gold standard, rúbrica, AHP, sensibilidad, OWL y sesión simulada."""

from pathlib import Path

from fastapi import APIRouter, Body

from legaltechgov.compartido.datos import jload, jsave, safe_int, utcnow_iso
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import (
    COGEP_OWL_PATH, CQ_PATH, EVAL_REPORT, EVID_DIM_PATH, GOLD_PATH, PESOS_AHP_PATH, RUBRICA_EVAL_PATH, RUBRICA_PATH,
    SALUD_CACHE, VERIF_EXT_PATH
)
from legaltechgov.modulos.adaptativo.aplicacion import compute_salud_global, contexto_adaptacion
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.causas.adaptadores.archivos import iter_causas
from legaltechgov.modulos.causas.aplicacion import abrir_expediente
from legaltechgov.modulos.cogep.adaptadores.archivos import load_adapt_cfg, load_kb
from legaltechgov.modulos.cogep.aplicacion.plazos import razonar_expediente
from legaltechgov.modulos.cogep.dominio.reglas import detect_procedimiento, match_acto
from legaltechgov.modulos.experto.aplicacion import (
    LKIF_ALINEACION, SIM_TAG, ahp_eigen, cq_resolver, kb_to_owl, median, prf, spearman
)
from legaltechgov.modulos.maltg.aplicacion import PSI_OVERRIDE, compute_validation, psi_weights
from legaltechgov.modulos.maltg.dominio import DIMENSIONS


router = APIRouter()


# ── A1 · Gold standard + evaluación del razonador ────────────────────
@router.get("/api/eval/gold", summary="A1 · Anotaciones gold standard + progreso", tags=["Validez IA"])
def get_gold():
    g = jload(GOLD_PATH, {"anotaciones": []})
    an = g.get("anotaciones", [])
    por_proc, anotadores = {}, {}
    kbp = load_kb()
    for a in an:
        por_proc[a.get("procedimiento", "?")] = por_proc.get(a.get("procedimiento", "?"), 0) + 1
        anotadores[a.get("anotador", "?")] = anotadores.get(a.get("anotador", "?"), 0) + 1
    actos = [{"id": x["id"], "nombre": x["nombre"], "articulo": x.get("articulo", "")} for x in kbp.get("actos", [])] if "error" not in kbp else []
    return {"n": len(an), "por_procedimiento": por_proc, "anotadores": anotadores,
            "anotaciones": an, "actos_catalogo": actos,
            "veredictos": ["CUMPLE", "ALERTA", "INCUMPLE", "NO_EVALUABLE"]}


@router.get("/api/eval/causa", summary="A1 · Actuaciones de una causa para anotar (con predicción actual)", tags=["Validez IA"])
def get_eval_causa(file: str = ""):
    kb = load_kb()
    if "error" in kb: return kb
    d = abrir_expediente(file)
    if "error" in d: return d
    proc = detect_procedimiento(kb, d)
    g = jload(GOLD_PATH, {"anotaciones": []})
    previas = {(a.get("seq")): a for a in g.get("anotaciones", []) if a.get("file") == Path(file).name}
    filas = []
    for p in d.get("pasos", []):
        m = match_acto(kb, p.get("NombreProvidencia"), p.get("TipoProvidencia"))
        filas.append({"seq": p["seq"], "actividad": p.get("NombreProvidencia"), "tipo": p.get("TipoProvidencia"),
                      "fecha": str(p.get("FechaProvidencia") or "")[:10],
                      "acto_predicho": m["id"] if m else "ninguno",
                      "anotacion": previas.get(p["seq"])})
    return {"file": Path(file).name, "juicio": d.get("juicio"), "procedimiento": proc.get("id"), "filas": filas}


@router.post("/api/eval/gold", summary="A1 · Guardar anotaciones del abogado (upsert)", tags=["Validez IA"])
def post_gold(payload: dict = Body(...)):
    nuevas = payload.get("anotaciones") or []
    anotador = str(payload.get("anotador", "")).strip()
    if not anotador: return {"error": "se requiere 'anotador'"}
    g = jload(GOLD_PATH, {"anotaciones": []})
    idx = {(a.get("file"), a.get("seq"), a.get("anotador")): i for i, a in enumerate(g["anotaciones"])}
    n_up = 0
    for a in nuevas:
        if not a.get("file") or a.get("seq") is None or not a.get("acto_correcto"): continue
        e = {"file": str(a["file"]), "seq": int(a["seq"]), "actividad": str(a.get("actividad", ""))[:160],
             "procedimiento": str(a.get("procedimiento", ""))[:20],
             "acto_correcto": str(a["acto_correcto"])[:40],
             "veredicto_correcto": str(a.get("veredicto_correcto", ""))[:14] or None,
             "anotador": anotador[:80], "fecha": utcnow_iso(), "notas": str(a.get("notas", ""))[:300]}
        key = (e["file"], e["seq"], anotador)
        if key in idx: g["anotaciones"][idx[key]] = e
        else: idx[key] = len(g["anotaciones"]); g["anotaciones"].append(e)
        n_up += 1
    jsave(GOLD_PATH, g)
    bitacora_log(anotador, "anotacion_gold_standard", f"{n_up} actuaciones anotadas/actualizadas (total {len(g['anotaciones'])}).",
                 refs=["/api/eval/gold"], tipo="adaptacion")
    return {"ok": True, "guardadas": n_up, "total": len(g["anotaciones"])}


@router.post("/api/eval/run", summary="A1 · Evaluar el razonador contra el gold standard (F1, matriz, kappa)", tags=["Validez IA"])
def post_eval_run(payload: dict = Body(default={})):
    kb = load_kb()
    if "error" in kb: return kb
    g = jload(GOLD_PATH, {"anotaciones": []})
    an = g.get("anotaciones", [])
    if not an: return {"error": "no hay anotaciones gold; anote actuaciones primero"}
    causas_cache, razon_cache = {}, {}
    conf, errores, aciertos, total = {}, [], 0, 0
    v_conf, v_tot, v_ok = {}, 0, 0
    for a in an:
        f = a["file"]
        if f not in causas_cache:
            causas_cache[f] = abrir_expediente(f)
        d = causas_cache[f]
        if "error" in d: continue
        paso = next((p for p in d.get("pasos", []) if p["seq"] == a["seq"]), None)
        if not paso: continue
        m = match_acto(kb, paso.get("NombreProvidencia"), paso.get("TipoProvidencia"))
        pred, gold = (m["id"] if m else "ninguno"), a["acto_correcto"]
        conf.setdefault(gold, {}); conf[gold][pred] = conf[gold].get(pred, 0) + 1
        total += 1
        if pred == gold: aciertos += 1
        else: errores.append({"file": f, "seq": a["seq"], "actividad": a.get("actividad", ""),
                              "gold": gold, "prediccion": pred, "anotador": a.get("anotador")})
        # veredicto: comparar estado de la regla cuyo acto_hasta = acto anotado
        if a.get("veredicto_correcto"):
            if f not in razon_cache: razon_cache[f] = razonar_expediente(d)
            r = razon_cache[f]
            res = next((x for x in r.get("resultados", []) if x.get("acto_hasta") == gold), None)
            estado = res.get("estado") if res else "NO_EVALUABLE"
            v_conf.setdefault(a["veredicto_correcto"], {})
            v_conf[a["veredicto_correcto"]][estado] = v_conf[a["veredicto_correcto"]].get(estado, 0) + 1
            v_tot += 1
            if estado == a["veredicto_correcto"]: v_ok += 1
    labels = sorted({l for l in list(conf.keys()) + [p for v in conf.values() for p in v]})
    per_clase, macro = prf(conf, labels)
    # kappa de Cohen si hay 2 anotadores con ítems comunes
    kappa = None
    por_anot = {}
    for a in an: por_anot.setdefault(a["anotador"], {})[(a["file"], a["seq"])] = a["acto_correcto"]
    if len(por_anot) >= 2:
        (a1, m1), (a2, m2) = list(por_anot.items())[:2]
        comunes = set(m1) & set(m2)
        if len(comunes) >= 10:
            po = sum(1 for k in comunes if m1[k] == m2[k]) / len(comunes)
            cats = {m1[k] for k in comunes} | {m2[k] for k in comunes}
            pe = sum((sum(1 for k in comunes if m1[k] == c) / len(comunes)) *
                     (sum(1 for k in comunes if m2[k] == c) / len(comunes)) for c in cats)
            kappa = round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0
            kappa = {"valor": kappa, "anotadores": [a1, a2], "n_comunes": len(comunes)}
    cfg = load_adapt_cfg()
    report = {"n_anotaciones": total, "exactitud_mapeo": round(aciertos / max(1, total), 3),
              "macro": macro, "por_clase": per_clase, "matriz_confusion": conf, "labels": labels,
              "veredicto": {"n": v_tot, "exactitud": round(v_ok / max(1, v_tot), 3) if v_tot else None,
                            "matriz": v_conf},
              "errores": errores[:60], "kappa": kappa,
              "f1_min_aceptado": cfg.get("f1_min", 0.85),
              "apto": macro["f1"] >= float(cfg.get("f1_min", 0.85)),
              "contexto_adaptacion": contexto_adaptacion("eval_razonador", {"n_gold": total})}
    jsave(EVAL_REPORT, report)
    bitacora_log("evaluador", "evaluacion_razonador",
                 f"N={total} · exactitud={report['exactitud_mapeo']} · F1_macro={macro['f1']} · "
                 f"apto={'SÍ' if report['apto'] else 'NO'} (umbral {report['f1_min_aceptado']})",
                 refs=["/api/eval/run"], tipo="adaptacion")
    return report


@router.get("/api/eval/report", summary="A1 · Último reporte de evaluación (chip de validez)", tags=["Validez IA"])
def get_eval_report():
    r = jload(EVAL_REPORT, None)
    if not r: return {"disponible": False, "chip": "sin validez medida"}
    return {"disponible": True, "chip": f"F1 {r['macro']['f1']} · N={r['n_anotaciones']}",
            "apto": r.get("apto"), **r}


# ── A3 · Rúbrica + evidencia por dimensión + AHP + sensibilidad ──────
@router.get("/api/rubrica", summary="A3 · Rúbrica 0-100 por dimensión + evidencias registradas", tags=["Validez IA"])
def get_rubrica():
    return {"rubrica": jload(RUBRICA_PATH, {}), "evidencias": jload(EVID_DIM_PATH, {})}


@router.post("/api/rubrica/evidencia", summary="A3 · Registrar evidencia documental de una dimensión", tags=["Validez IA"])
def post_evidencia_dim(payload: dict = Body(...)):
    dim = str(payload.get("dimension", "")).upper()
    if dim not in {d["key"] for d in DIMENSIONS}: return {"error": f"dimensión desconocida: {dim}"}
    e = {"url": str(payload.get("url", ""))[:400], "snapshot_ref": str(payload.get("snapshot_ref", ""))[:160],
         "extracto": str(payload.get("extracto", ""))[:400], "criterio_rubrica": str(payload.get("criterio", ""))[:200],
         "actor": str(payload.get("actor", "usuario-experto"))[:80], "fecha": utcnow_iso()}
    if not e["url"] and not e["snapshot_ref"]: return {"error": "se requiere url o snapshot_ref"}
    ev = jload(EVID_DIM_PATH, {})
    ev.setdefault(dim, []).append(e)
    jsave(EVID_DIM_PATH, ev)
    bitacora_log(e["actor"], "evidencia_dimension", f"{dim}: {e['url'] or e['snapshot_ref']}",
                 refs=["/api/rubrica/evidencia"], tipo="adaptacion")
    return {"ok": True, "dimension": dim, "n": len(ev[dim])}


@router.get("/api/ahp", summary="A3 · Pesos Ψ vigentes y juicios de expertos", tags=["Validez IA"])
def get_ahp():
    d = jload(PESOS_AHP_PATH, {})
    w_root, w_subs = psi_weights()
    return {"psi": {"root": w_root, "subs": w_subs}, "procedencia": d.get("procedencia", "default 0.40/0.60 (sin AHP)"),
            "expertos": d.get("expertos_psi", []),
            "escala_saaty": [{"v": 1, "t": "igual importancia"}, {"v": 3, "t": "moderadamente más importante"},
                             {"v": 5, "t": "fuertemente más importante"}, {"v": 7, "t": "muy fuertemente"},
                             {"v": 9, "t": "extremadamente más importante"}]}


@router.post("/api/ahp", summary="A3 · Registrar juicio AHP de un experto (raíz vs subconceptos)", tags=["Validez IA"])
def post_ahp(payload: dict = Body(...)):
    experto = str(payload.get("experto", "")).strip()[:80]
    if not experto: return {"error": "se requiere 'experto'"}
    try:
        a = float(payload.get("saaty"))
        assert 1/9 <= a <= 9
    except Exception:
        return {"error": "saaty debe estar entre 1/9 y 9 (use valores negativos de UI como recíprocos)"}
    w, lam, cr = ahp_eigen([[1, a], [1 / a, 1]])
    d = jload(PESOS_AHP_PATH, {})
    exps = [e for e in d.get("expertos_psi", []) if e.get("experto") != experto]
    exps.append({"experto": experto, "saaty": a, "root": w[0], "subs": w[1], "cr": cr, "ts": utcnow_iso()})
    d["expertos_psi"] = exps
    root_m = round(sum(e["root"] for e in exps) / len(exps), 4)
    d["psi"] = {"root": root_m, "subs": round(1 - root_m, 4)}
    d["procedencia"] = f"AHP ({len(exps)} experto(s), media aritmética; CR=0 en matriz 2×2)"
    jsave(PESOS_AHP_PATH, d)
    bitacora_log(experto, "juicio_ahp_psi", f"saaty={a} → root={w[0]} · agregado root={root_m} ({len(exps)} expertos)",
                 refs=["/api/ahp"], tipo="adaptacion")
    return {"ok": True, "experto": {"root": w[0], "subs": w[1]}, "agregado": d["psi"], "n_expertos": len(exps)}


@router.get("/api/sensibilidad", summary="A3 · Sensibilidad ±10/20% de pesos Ψ y del ranking (tornado)", tags=["Validez IA"])
def get_sensibilidad():
    base_root, _ = psi_weights()
    tornado = []
    try:
        for f in (-0.20, -0.10, 0.0, 0.10, 0.20):
            r = min(0.9, max(0.1, base_root * (1 + f)))
            PSI_OVERRIDE["w"] = (r, round(1 - r, 4))
            v = compute_validation("SDT_CJ.json")
            tornado.append({"delta_pct": int(f * 100), "root": round(r, 3),
                            "overall_dt": v.get("overall_dt"), "legaltech": (v.get("legaltech_dim") or {}).get("dt_score")})
    finally:
        PSI_OVERRIDE["w"] = None
    base_dt = next((t["overall_dt"] for t in tornado if t["delta_pct"] == 0), None)
    max_dev = max((abs((t["overall_dt"] or 0) - (base_dt or 0)) for t in tornado), default=0)
    # estabilidad del top-1 del ranking ante ±20% en cada peso
    cfg = load_adapt_cfg(); w0 = cfg["pesos_ranking"]
    sg = jload(SALUD_CACHE, None) or compute_salud_global()
    def top1(w):
        best, bj = -1, None
        for c in sg.get("causas", []):
            salud = c["salud"] if c["salud"] is not None else 50.0
            riesgo = w["salud"] * (100 - salud) + w["variabilidad"] * c["ivf"] + w["drift"] * c["idp"]
            if riesgo > best: best, bj = riesgo, c["juicio"]
        return bj
    base_top = top1(w0); estable_rk = True; pruebas = []
    for k in w0:
        for f in (-0.2, 0.2):
            w = dict(w0); w[k] = max(0.0, w[k] * (1 + f))
            tot = sum(w.values()) or 1.0
            w = {kk: vv / tot for kk, vv in w.items()}
            t = top1(w); pruebas.append({"peso": k, "delta_pct": int(f * 100), "top1": t})
            if t != base_top: estable_rk = False
    return {"psi_base_root": base_root, "tornado": tornado, "max_desviacion_overall": round(max_dev, 2),
            "radar_estable_10pct": max((abs((t["overall_dt"] or 0) - (base_dt or 0))
                                        for t in tornado if abs(t["delta_pct"]) <= 10), default=0) < 5,
            "ranking": {"top1_base": base_top, "estable_20pct": estable_rk, "pruebas": pruebas},
            "contexto_adaptacion": contexto_adaptacion("sensibilidad")}


@router.post("/api/cogep/owl/generar", summary="A4 · Generar COGEP_ontology.owl desde la KB", tags=["Validez IA"])
def post_owl_generar():
    kb = load_kb()
    if "error" in kb: return kb
    xml = kb_to_owl(kb)
    COGEP_OWL_PATH.write_text(xml, encoding="utf-8")
    h = file_hash(COGEP_OWL_PATH)
    bitacora_log("sistema", "generacion_owl_cogep", f"COGEP_ontology.owl regenerado (sha {h[:10]}) desde KB v{(kb.get('meta') or {}).get('version','1.0')}.",
                 refs=["/api/cogep/owl/generar"], tipo="adaptacion")
    return {"ok": True, "path": "/data/COGEP_ontology.owl", "hash": h,
            "individuos": {"actos": len(kb.get("actos", [])), "reglas": len(kb.get("reglas", [])),
                           "procedimientos": len(kb.get("procedimientos", [])), "sujetos": len(kb.get("sujetos", []))}}


@router.get("/api/cogep/owl/verificacion", summary="A4 · Verificación estructural de la ontología COGEP", tags=["Validez IA"])
def get_owl_verificacion():
    kb = load_kb()
    if "error" in kb: return kb
    actos = {a["id"] for a in kb.get("actos", [])}
    sujetos = {s["id"] for s in kb.get("sujetos", [])}
    procs = {p["id"] for p in kb.get("procedimientos", [])}
    checks = []
    def chk(cid, desc, fallos):
        checks.append({"id": cid, "descripcion": desc, "ok": not fallos, "detalles": fallos[:15]})
    chk("C1", "Todo acto referenciado en etapas existe en el catálogo de actos",
        [f"{p['id']}/{e['id']}: {x}" for p in kb.get("procedimientos", []) for e in p.get("etapas", []) for x in e.get("actos", []) if x not in actos])
    chk("C2", "Toda regla referencia actos existentes (acto_desde/acto_hasta)",
        [f"{r['id']}: {x}" for r in kb.get("reglas", []) for x in (r.get("acto_desde"), r.get("acto_hasta")) if x not in actos])
    chk("C3", "Toda regla aplica a procedimientos existentes",
        [f"{r['id']}: {x}" for r in kb.get("reglas", []) for x in r.get("procedimientos", []) if x not in procs])
    chk("C4", "Todo sujeto referenciado existe",
        [f"{r['id']}: {r.get('sujeto_obligado')}" for r in kb.get("reglas", []) if r.get("sujeto_obligado") and r["sujeto_obligado"] not in sujetos] +
        [f"{a['id']}: {a.get('sujeto')}" for a in kb.get("actos", []) if a.get("sujeto") and a["sujeto"] not in sujetos])
    chk("C5", "Términos con valor positivo y artículo citado",
        [r["id"] for r in kb.get("reglas", []) if not (isinstance(r.get("termino_dias"), int) and r["termino_dias"] > 0 and r.get("articulo"))])
    chk("C6", "Actos con keywords para el matching (frontera de vocabulario)",
        [a["id"] for a in kb.get("actos", []) if not a.get("keywords")])
    en_etapas = {x for p in kb.get("procedimientos", []) for e in p.get("etapas", []) for x in e.get("actos", [])}
    chk("C7", "Sin actos huérfanos (advertencia: acto fuera de todas las etapas)",
        sorted(actos - en_etapas))
    consistente = all(c["ok"] for c in checks if c["id"] != "C7")
    return {"consistente": consistente, "checks": checks,
            "owl_hash": file_hash(COGEP_OWL_PATH) if COGEP_OWL_PATH.exists() else None,
            "nota": ("Verificación estructural automatizada sobre la KB/OWL. La verificación con razonador DL "
                     "(HermiT/Pellet en Protégé) y el escaneo OOPS! se ejecutan externamente y se registran en bitácora."),
            "contexto_adaptacion": contexto_adaptacion("verificacion_ontologica")}


@router.get("/api/cogep/cq", summary="A4 · Ejecutar las competency questions sobre la ontología", tags=["Validez IA"])
def get_cq():
    kb = load_kb()
    if "error" in kb: return kb
    cqs = jload(CQ_PATH, [])
    out = []
    for c in cqs:
        try: resp = cq_resolver(kb, c.get("tipo"), c.get("params"))
        except Exception: resp = None
        out.append({**c, "respuesta": resp, "responde": resp is not None and resp != []})
    return {"n": len(out), "responden": sum(1 for c in out if c["responde"]), "cqs": out,
            "contexto_adaptacion": contexto_adaptacion("competency_questions")}


@router.post("/api/cogep/cq", summary="A4 · Añadir una competency question (tipos predefinidos)", tags=["Validez IA"])
def post_cq(payload: dict = Body(...)):
    tipos = ("actos_por_procedimiento", "reglas_por_procedimiento", "termino_de_acto",
             "sujeto_obligado", "actos_sin_termino", "actos_de_sujeto", "procedimientos_de_flujo")
    tipo = str(payload.get("tipo", ""))
    if tipo not in tipos: return {"error": f"tipo debe ser uno de {tipos}"}
    pregunta = str(payload.get("pregunta", "")).strip()[:300]
    if not pregunta: return {"error": "se requiere 'pregunta'"}
    cqs = jload(CQ_PATH, [])
    cq = {"id": f"CQ{len(cqs)+1:02d}", "pregunta": pregunta, "tipo": tipo,
          "params": payload.get("params") or {}, "sparql": str(payload.get("sparql", ""))[:600],
          "autor": str(payload.get("actor", "usuario-experto"))[:80]}
    cqs.append(cq); jsave(CQ_PATH, cqs)
    bitacora_log(cq["autor"], "nueva_competency_question", f"{cq['id']}: {pregunta}", refs=["/api/cogep/cq"], tipo="adaptacion")
    return {"ok": True, "cq": cq}


@router.get("/api/experto/verificacion-externa", summary="Registros de verificación ontológica externa", tags=["Validez IA"])
def get_verif_externa():
    return {"registros": jload(VERIF_EXT_PATH, [])}


@router.post("/api/experto/verificacion-externa", summary="Registrar resultado de HermiT/Pellet/OOPS! (externo)", tags=["Validez IA"])
def post_verif_externa(payload: dict = Body(...)):
    herr = str(payload.get("herramienta", "")).strip()[:60]
    res  = str(payload.get("resultado", "")).strip()[:40]
    if not herr or not res: return {"error": "se requieren 'herramienta' y 'resultado'"}
    reg = {"id": None, "ts": utcnow_iso(), "herramienta": herr,
           "version": str(payload.get("version", ""))[:40], "resultado": res,
           "detalle": str(payload.get("detalle", ""))[:500], "url_informe": str(payload.get("url", ""))[:300],
           "owl_hash": file_hash(COGEP_OWL_PATH) if COGEP_OWL_PATH.exists() else None,
           "actor": str(payload.get("actor", "usuario-experto"))[:80]}
    regs = jload(VERIF_EXT_PATH, [])
    reg["id"] = len(regs) + 1
    regs.append(reg); jsave(VERIF_EXT_PATH, regs)
    bitacora_log(reg["actor"], "verificacion_ontologica_externa",
                 f"{herr} {reg['version']}: {res}. {reg['detalle'][:120]} (owl {str(reg['owl_hash'])[:10]})",
                 refs=["/api/experto/verificacion-externa"], tipo="adaptacion")
    return {"ok": True, "registro": reg}


@router.get("/api/cogep/alineacion", summary="Alineación COGEP ↔ LKIF-Core / LegalRuleML (anexo)", tags=["Validez IA"])
def get_alineacion():
    return {"alineacion": LKIF_ALINEACION,
            "nota": ("Alineación declarativa con LKIF-Core (Hoekstra et al., 2007) y LegalRuleML: demuestra que los "
                     "conceptos y reglas del razonador son expresables en los estándares de ontologías legales, "
                     "sin re-implementar el motor. Las equivalencias fuertes se evitan (closeMatch) por prudencia formal.")}


@router.post("/api/experto/pesos-dimensiones", summary="Registrar importancia 1-9 de cada dimensión (Delphi)", tags=["Validez IA"])
def post_pesos_dim(payload: dict = Body(...)):
    experto = str(payload.get("experto", "")).strip()[:80]
    if not experto: return {"error": "se requiere 'experto'"}
    keys = [d["key"] for d in DIMENSIONS]
    ratings = {}
    for k in keys:
        try:
            v = float((payload.get("ratings") or {}).get(k))
            assert 1 <= v <= 9
            ratings[k] = v
        except Exception:
            return {"error": f"rating inválido para {k} (rango 1-9)"}
    d = jload(PESOS_AHP_PATH, {})
    exps = [e for e in d.get("expertos_dim", []) if e.get("experto") != experto]
    exps.append({"experto": experto, "ratings": ratings, "ts": utcnow_iso()})
    d["expertos_dim"] = exps
    medianas = {k: median([e["ratings"][k] for e in exps]) for k in keys}
    tot = sum(medianas.values()) or 1.0
    d["dimensiones"] = {k: round(v / tot, 4) for k, v in medianas.items()}
    d["procedencia_dim"] = f"Delphi/Likert ({len(exps)} experto(s), mediana normalizada)"
    jsave(PESOS_AHP_PATH, d)
    bitacora_log(experto, "ponderacion_dimensiones",
                 f"ratings={ratings} → pesos agregados de {len(exps)} experto(s) aplicados al radar.",
                 refs=["/api/experto/pesos-dimensiones"], tipo="adaptacion")
    return {"ok": True, "pesos": d["dimensiones"], "n_expertos": len(exps)}


@router.get("/api/experto/pesos-dimensiones", summary="Pesos vigentes de dimensiones y juicios", tags=["Validez IA"])
def get_pesos_dim():
    d = jload(PESOS_AHP_PATH, {})
    return {"dimensiones": d.get("dimensiones") or {}, "expertos": d.get("expertos_dim", []),
            "procedencia": d.get("procedencia_dim", "sin ponderar (promedio simple en el radar)"),
            "keys": [{"key": x["key"], "label": x["label"]} for x in DIMENSIONS]}


@router.post("/api/experto/rubrica-eval", summary="Registrar evaluación 0-100 de las dimensiones con la rúbrica", tags=["Validez IA"])
def post_rubrica_eval(payload: dict = Body(...)):
    experto = str(payload.get("experto", "")).strip()[:80]
    if not experto: return {"error": "se requiere 'experto'"}
    keys = [d["key"] for d in DIMENSIONS]
    scores = {}
    for k in keys:
        try:
            v = float((payload.get("scores") or {}).get(k))
            assert 0 <= v <= 100
            scores[k] = v
        except Exception:
            return {"error": f"score inválido para {k} (rango 0-100, use los niveles de la rúbrica)"}
    evs = jload(RUBRICA_EVAL_PATH, [])
    evs = [e for e in evs if e.get("experto") != experto]
    evs.append({"experto": experto, "scores": scores, "ts": utcnow_iso()})
    jsave(RUBRICA_EVAL_PATH, evs)
    bitacora_log(experto, "evaluacion_rubrica_dimensiones", f"scores={scores}",
                 refs=["/api/experto/rubrica-eval"], tipo="adaptacion")
    return {"ok": True, "n_evaluadores": len(evs)}


@router.get("/api/experto/rubrica-eval", summary="Evaluaciones registradas + concordancia (Spearman)", tags=["Validez IA"])
def get_rubrica_eval():
    evs = jload(RUBRICA_EVAL_PATH, [])
    keys = [d["key"] for d in DIMENSIONS]
    # referencia del sistema: onto_score por dimensión
    try:
        val = compute_validation("SDT_CJ.json")
        sistema = {r["key"]: r["onto_score"] for r in val.get("dimensions", [])}
    except Exception:
        sistema = {}
    pares = []
    for i in range(len(evs)):
        for j in range(i + 1, len(evs)):
            a = [evs[i]["scores"].get(k, 0) for k in keys]
            b = [evs[j]["scores"].get(k, 0) for k in keys]
            pares.append({"a": evs[i]["experto"], "b": evs[j]["experto"], "spearman": spearman(a, b)})
    vs_sistema = []
    if sistema:
        s = [sistema.get(k, 0) for k in keys]
        for e in evs:
            vs_sistema.append({"experto": e["experto"],
                               "spearman": spearman([e["scores"].get(k, 0) for k in keys], s)})
    return {"evaluaciones": evs, "concordancia_pares": pares, "vs_sistema": vs_sistema,
            "keys": [{"key": x["key"], "label": x["label"]} for x in DIMENSIONS],
            "sistema": sistema,
            "nota": "Spearman ≥ 0.7 se considera concordancia sustancial; reporte el valor en la tesis (Fallo 1, doble evaluador)."}


@router.get("/api/experto/estado", summary="Estado de la validación experta (datos reales vs simulados)", tags=["Validez IA"])
def get_experto_estado():
    g = jload(GOLD_PATH, {"anotaciones": []})
    sim_g  = sum(1 for a in g["anotaciones"] if str(a.get("anotador", "")).startswith(SIM_TAG))
    real_g = len(g["anotaciones"]) - sim_g
    d = jload(PESOS_AHP_PATH, {})
    exps = d.get("expertos_psi", [])
    sim_a  = sum(1 for e in exps if str(e.get("experto", "")).startswith(SIM_TAG))
    return {"gold_simuladas": sim_g, "gold_reales": real_g,
            "ahp_simulados": sim_a, "ahp_reales": len(exps) - sim_a,
            "hay_simulacion": bool(sim_g or sim_a),
            "eval_report": EVAL_REPORT.exists()}


@router.post("/api/experto/simulacion", summary="Crear/limpiar una sesión simulada completa (anotaciones + AHP + eval)", tags=["Validez IA"])
def post_simulacion(payload: dict = Body(default={})):
    accion = str(payload.get("accion", "crear"))
    if accion == "limpiar":
        g = jload(GOLD_PATH, {"anotaciones": []})
        antes = len(g["anotaciones"])
        g["anotaciones"] = [a for a in g["anotaciones"] if not str(a.get("anotador", "")).startswith(SIM_TAG)]
        jsave(GOLD_PATH, g)
        d = jload(PESOS_AHP_PATH, {})
        exps = [e for e in d.get("expertos_psi", []) if not str(e.get("experto", "")).startswith(SIM_TAG)]
        if exps:
            d["expertos_psi"] = exps
            root_m = round(sum(e["root"] for e in exps) / len(exps), 4)
            d["psi"] = {"root": root_m, "subs": round(1 - root_m, 4)}
            d["procedencia"] = f"AHP ({len(exps)} experto(s), media aritmética)"
            jsave(PESOS_AHP_PATH, d)
        elif PESOS_AHP_PATH.exists():
            PESOS_AHP_PATH.unlink()
        if EVAL_REPORT.exists(): EVAL_REPORT.unlink()
        bitacora_log("sistema", "limpieza_simulacion",
                     f"{antes - len(g['anotaciones'])} anotaciones simuladas y juicios AHP simulados eliminados; "
                     "eval_report descartado (regenerar con datos reales).",
                     refs=["/api/experto/simulacion"], tipo="adaptacion")
        return {"ok": True, "anotaciones_eliminadas": antes - len(g["anotaciones"])}

    # accion = crear — sesión reproducible (semilla fija) claramente marcada SIMULADO
    import random
    rnd = random.Random(42)
    kb = load_kb()
    if "error" in kb: return kb
    acto_ids = [a["id"] for a in kb.get("actos", [])]
    n_max = min(80, safe_int(payload.get("n", 40), 40))
    anot1, anot2 = [], []
    razon_cache = {}
    for name, label, juicio, _ in iter_causas():
        if len(anot1) >= n_max: break
        d = abrir_expediente(name)
        if "error" in d: continue
        proc = detect_procedimiento(kb, d)
        for p in d.get("pasos", [])[:6]:
            if len(anot1) >= n_max: break
            m = match_acto(kb, p.get("NombreProvidencia"), p.get("TipoProvidencia"))
            pred = m["id"] if m else "ninguno"
            r = rnd.random()   # el "abogado" coincide ~85% con el sistema (escenario realista)
            if r < 0.85: gold = pred
            elif r < 0.95: gold = "ninguno" if pred != "ninguno" else rnd.choice(acto_ids)
            else: gold = rnd.choice([x for x in acto_ids if x != pred] or acto_ids)
            ver = None
            if gold != "ninguno" and rnd.random() < 0.3:
                if name not in razon_cache: razon_cache[name] = razonar_expediente(d)
                res = next((x for x in razon_cache[name].get("resultados", [])
                            if x.get("acto_hasta") == gold and x.get("estado") != "NO_EVALUABLE"), None)
                if res:
                    ver = res["estado"] if rnd.random() < 0.8 else rnd.choice(["CUMPLE", "ALERTA", "INCUMPLE"])
            e = {"file": name, "seq": p["seq"], "actividad": str(p.get("NombreProvidencia", ""))[:160],
                 "procedimiento": proc.get("id", ""), "acto_correcto": gold, "veredicto_correcto": ver,
                 "anotador": SIM_TAG + "·abogado-1", "fecha": utcnow_iso(),
                 "notas": "anotación simulada (demo, semilla=42)"}
            anot1.append(e)
            if len(anot2) < 15:   # segundo anotador sobre un subconjunto → kappa
                e2 = dict(e); e2["anotador"] = SIM_TAG + "·abogado-2"
                if rnd.random() < 0.1: e2["acto_correcto"] = rnd.choice(acto_ids)
                anot2.append(e2)
    g = jload(GOLD_PATH, {"anotaciones": []})
    g["anotaciones"] = [a for a in g["anotaciones"] if not str(a.get("anotador", "")).startswith(SIM_TAG)] + anot1 + anot2
    jsave(GOLD_PATH, g)
    for exp, sa in ((SIM_TAG + "·experta-1", 1.0), (SIM_TAG + "·experto-2", 3.0), (SIM_TAG + "·experto-3", round(1/3, 4))):
        post_ahp({"experto": exp, "saaty": sa})
    bitacora_log("sistema", "sesion_simulada",
                 f"{len(anot1)} anotaciones + {len(anot2)} de 2º anotador + 3 juicios AHP simulados (semilla=42). "
                 "Marcados SIMULADO — NO usar en resultados de tesis.",
                 refs=["/api/experto/simulacion"], tipo="adaptacion")
    rep = post_eval_run({})
    return {"ok": True, "anotaciones": len(anot1), "segundo_anotador": len(anot2), "ahp_expertos": 3,
            "eval": {"f1": (rep.get("macro") or {}).get("f1"), "n": rep.get("n_anotaciones"),
                     "kappa": rep.get("kappa"), "apto": rep.get("apto")},
            "aviso": "Datos marcados SIMULADO — use 'Limpiar simulación' antes de la sesión real."}
