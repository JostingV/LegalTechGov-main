"""Cálculos de la validación experta: F1 y kappa, AHP, ontología OWL, competency questions y concordancia."""

from legaltechgov.modulos.ontologia.adaptadores.archivos import OWL_NS, RDF_NS, RDFS_NS


def prf(conf, labels):
    """precision/recall/F1 macro desde una matriz de confusión dict[gold][pred]."""
    per = {}
    for c in labels:
        tp = conf.get(c, {}).get(c, 0)
        fp = sum(conf.get(g, {}).get(c, 0) for g in labels if g != c)
        fn = sum(conf.get(c, {}).get(p, 0) for p in labels if p != c)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec  = tp / (tp + fn) if (tp + fn) else 0.0
        f1   = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per[c] = {"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3), "n": tp + fn}
    usados = [c for c in labels if per[c]["n"] > 0]
    macro = {k: round(sum(per[c][k] for c in usados) / max(1, len(usados)), 3) for k in ("precision", "recall", "f1")}
    return per, macro


def ahp_eigen(M):
    n = len(M)
    w = [1.0 / n] * n
    for _ in range(100):
        nw = [sum(M[i][j] * w[j] for j in range(n)) for i in range(n)]
        s = sum(nw) or 1.0
        w = [x / s for x in nw]
    lam = sum(sum(M[i][j] * w[j] for j in range(n)) / w[i] for i in range(n)) / n
    RI = {1: 0, 2: 0, 3: .58, 4: .9, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45}.get(n, 1.49)
    CI = (lam - n) / (n - 1) if n > 1 else 0.0
    return [round(x, 4) for x in w], round(lam, 3), (round(CI / RI, 4) if RI else 0.0)


# ── A4 · COGEP → OWL + verificación estructural + competency questions ─
def kb_to_owl(kb):
    NS = "http://maltg.arch/onto/cogep#"
    def esc(s): return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    L = ['<?xml version="1.0"?>',
         f'<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:rdfs="{RDFS_NS}" xmlns:owl="{OWL_NS}" xmlns="{NS}" xml:base="{NS[:-1]}">',
         f'  <owl:Ontology rdf:about="{NS[:-1]}"><rdfs:comment>Ontología COGEP generada desde cogep_kb.json v{esc((kb.get("meta") or {}).get("version","1.0"))}</rdfs:comment></owl:Ontology>']
    for c in ("Procedimiento", "Etapa", "ActoProcesal", "TerminoProcesal", "SujetoProcesal"):
        L.append(f'  <owl:Class rdf:about="{NS}{c}"/>')
    for p, dom, rng in (("tieneEtapa", "Procedimiento", "Etapa"), ("contieneActo", "Etapa", "ActoProcesal"),
                        ("actoDesde", "TerminoProcesal", "ActoProcesal"), ("actoHasta", "TerminoProcesal", "ActoProcesal"),
                        ("sujetoObligado", "TerminoProcesal", "SujetoProcesal"), ("aplicaA", "TerminoProcesal", "Procedimiento"),
                        ("ejecutadoPor", "ActoProcesal", "SujetoProcesal")):
        L.append(f'  <owl:ObjectProperty rdf:about="{NS}{p}"><rdfs:domain rdf:resource="{NS}{dom}"/><rdfs:range rdf:resource="{NS}{rng}"/></owl:ObjectProperty>')
    for s in kb.get("sujetos", []):
        L.append(f'  <owl:NamedIndividual rdf:about="{NS}{esc(s["id"])}"><rdf:type rdf:resource="{NS}SujetoProcesal"/><rdfs:label>{esc(s.get("nombre"))}</rdfs:label></owl:NamedIndividual>')
    for a in kb.get("actos", []):
        suj = f'<ejecutadoPor rdf:resource="{NS}{esc(a["sujeto"])}"/>' if a.get("sujeto") else ""
        L.append(f'  <owl:NamedIndividual rdf:about="{NS}{esc(a["id"])}"><rdf:type rdf:resource="{NS}ActoProcesal"/><rdfs:label>{esc(a.get("nombre"))}</rdfs:label><rdfs:comment>{esc(a.get("articulo"))}</rdfs:comment>{suj}</owl:NamedIndividual>')
    for p in kb.get("procedimientos", []):
        ets = "".join(f'<tieneEtapa rdf:resource="{NS}{esc(e["id"])}"/>' for e in p.get("etapas", []))
        L.append(f'  <owl:NamedIndividual rdf:about="{NS}{esc(p["id"])}"><rdf:type rdf:resource="{NS}Procedimiento"/><rdfs:label>{esc(p.get("nombre"))}</rdfs:label><rdfs:comment>{esc(p.get("articulos"))}</rdfs:comment>{ets}</owl:NamedIndividual>')
        for e in p.get("etapas", []):
            acts = "".join(f'<contieneActo rdf:resource="{NS}{esc(x)}"/>' for x in e.get("actos", []))
            L.append(f'  <owl:NamedIndividual rdf:about="{NS}{esc(e["id"])}"><rdf:type rdf:resource="{NS}Etapa"/><rdfs:label>{esc(e.get("nombre"))}</rdfs:label>{acts}</owl:NamedIndividual>')
    for r in kb.get("reglas", []):
        procs = "".join(f'<aplicaA rdf:resource="{NS}{esc(x)}"/>' for x in r.get("procedimientos", []))
        suj = f'<sujetoObligado rdf:resource="{NS}{esc(r["sujeto_obligado"])}"/>' if r.get("sujeto_obligado") else ""
        L.append(f'  <owl:NamedIndividual rdf:about="{NS}{esc(r["id"])}"><rdf:type rdf:resource="{NS}TerminoProcesal"/>'
                 f'<rdfs:label>{esc(r.get("nombre"))}</rdfs:label><rdfs:comment>{esc(r.get("articulo"))} · {r.get("termino_dias")} días hábiles</rdfs:comment>'
                 f'<actoDesde rdf:resource="{NS}{esc(r["acto_desde"])}"/><actoHasta rdf:resource="{NS}{esc(r["acto_hasta"])}"/>{suj}{procs}</owl:NamedIndividual>')
    L.append('</rdf:RDF>')
    return "\n".join(L)


def cq_resolver(kb, tipo, params):
    p = params or {}
    if tipo == "actos_por_procedimiento":
        proc = next((x for x in kb["procedimientos"] if x["id"] == p.get("proc")), None)
        if not proc: return None
        return [{"etapa": e["nombre"], "actos": e.get("actos", [])} for e in proc.get("etapas", [])]
    if tipo == "reglas_por_procedimiento":
        return [{"regla": r["id"], "nombre": r["nombre"], "articulo": r["articulo"], "termino_dias": r["termino_dias"]}
                for r in kb["reglas"] if p.get("proc") in r.get("procedimientos", [])]
    if tipo == "termino_de_acto":
        return [{"regla": r["id"], "articulo": r["articulo"], "termino_dias": r["termino_dias"],
                 "procedimientos": r.get("procedimientos", [])} for r in kb["reglas"] if r.get("acto_hasta") == p.get("acto")]
    if tipo == "sujeto_obligado":
        r = next((x for x in kb["reglas"] if x["id"] == p.get("regla")), None)
        if not r: return None
        s = next((x for x in kb["sujetos"] if x["id"] == r.get("sujeto_obligado")), None)
        return {"regla": r["id"], "sujeto": (s or {}).get("nombre", r.get("sujeto_obligado")), "articulo": r["articulo"]}
    if tipo == "actos_sin_termino":
        con = {r.get("acto_hasta") for r in kb["reglas"]}
        return sorted(a["id"] for a in kb["actos"] if a["id"] not in con)
    if tipo == "actos_de_sujeto":
        return sorted(a["id"] for a in kb["actos"] if a.get("sujeto") == p.get("sujeto"))
    if tipo == "procedimientos_de_flujo":
        return [x["id"] for x in kb["procedimientos"] if p.get("flujo") in (x.get("flujos") or [x.get("flujo")])]
    return None


# ── Alineación con LKIF-Core (ontología legal de referencia) ─────────
LKIF_ALINEACION = [
    {"cogep": "ActoProcesal",    "lkif": "lkif:Legal_Speech_Act / lkif:Act",     "relacion": "subClassOf",
     "nota": "Todo acto procesal es un acto jurídico de habla (providencia con efectos)."},
    {"cogep": "TerminoProcesal", "lkif": "lkif:Obligation + lkif:Time_Interval",  "relacion": "closeMatch",
     "nota": "El término es una obligación temporal: sujeto obligado + intervalo de días hábiles."},
    {"cogep": "SujetoProcesal",  "lkif": "lkif:Legal_Role / lkif:Agent",          "relacion": "subClassOf",
     "nota": "Juez, secretario y partes son agentes con rol jurídico."},
    {"cogep": "Procedimiento",   "lkif": "lkif:Legal_Procedure (Process)",        "relacion": "closeMatch",
     "nota": "Secuencia normada de etapas y actos (COGEP Libro IV)."},
    {"cogep": "Etapa",           "lkif": "lkif:Process_Stage",                    "relacion": "closeMatch",
     "nota": "Subdivisión ordenada del procedimiento."},
    {"cogep": "regla de término (instancia)", "lkif": "LegalRuleML: Obligation rule", "relacion": "expresable",
     "nota": "Cada regla es expresable como <lrml:Obligation> con <lrml:hasBearer> (sujeto) y condición temporal — ver anexo de la tesis."},
]


# ── Ponderación de dimensiones por panel de expertos (Delphi/Likert) ─
def median(xs):
    xs = sorted(xs); n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def spearman(a, b):
    """Correlación de Spearman entre dos listas pareadas."""
    n = len(a)
    if n < 3: return None
    def ranks(xs):
        order = sorted(range(n), key=lambda i: xs[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and xs[order[j + 1]] == xs[order[i]]: j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1): r[order[k]] = avg
            i = j + 1
        return r
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    num = sum((ra[i] - ma) * (rb[i] - mb) for i in range(n))
    den = (sum((x - ma) ** 2 for x in ra) * sum((x - mb) ** 2 for x in rb)) ** 0.5
    return round(num / den, 3) if den else None


# ── Sesión simulada (demo del flujo de validación experta) ──────────
SIM_TAG = "SIMULADO"
