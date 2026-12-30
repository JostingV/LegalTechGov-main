"""Construcción del gemelo digital estructural (SDT_CJ, JSON-LD) a partir del scraping."""

import hashlib
import json
import re

from legaltechgov.compartido.datos import utcnow_iso
from legaltechgov.modulos.gemelo_digital.adaptadores.web import CJ_TARGETS, SCRAPER_UA
from legaltechgov.modulos.gemelo_digital.aplicacion.evidencia import load_seeds, resolve_run
from legaltechgov.modulos.gemelo_digital.dominio import (
    SUBDOM_INTEGRACION, TECH_SIGNATURES, base_por_capa, cj_model, dominio_registrable, level_for, ya_modelado
)
from legaltechgov.modulos.ontologia.adaptadores.archivos import onto_node_ids
from legaltechgov.modulos.ontologia.aplicacion import anotar_dominio_maltg


def descubrir_componentes(services, layers, run_dir, base_url=""):
    """Promueve a componente lo observado en los snapshots y no previsto por el
    modelo experto: subdominios institucionales, entidades del Estado enlazadas
    y firmas de plataforma. Devuelve (nuevos, informe)."""
    informe = {"run": run_dir.name if run_dir else None, "snapshots": 0,
               "subdominios": [], "entidades": [], "tecnologias": [], "sin_sitio": []}
    if not run_dir or not run_dir.is_dir():
        return [], informe

    host_base = ""
    try:
        from urllib.parse import urlparse
        host_base = (urlparse(base_url).hostname or "").lower()
    except Exception:
        pass
    raiz = dominio_registrable(host_base or "www.funcionjudicial.gob.ec")

    hosts, blob = {}, []
    for f in sorted(run_dir.glob("*.html")):
        try:
            html = f.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        informe["snapshots"] += 1
        blob.append((f.stem, html))
        for h in re.findall(r"https?://([A-Za-z0-9.\-]+)", html):
            hosts.setdefault(h.lower(), f.stem)

    # Hosts que el modelo ya cubre aunque su nombre no aparezca en las etiquetas:
    # los destinos de CJ_TARGETS y las URL de las fuentes semilla. Sin esto,
    # procesosjudiciales (= SATJE v4) o fsweb (= Portal Estadistica) se colarian
    # como "descubiertos" cuando en realidad ya estan modelados.
    hosts_modelados = set()
    try:
        from urllib.parse import urlparse as _up
        urls = list(CJ_TARGETS.values()) + [s.get("url", "") for s in load_seeds()]
        hosts_modelados = {(_up(u).hostname or "").lower() for u in urls if u}
    except Exception:
        pass

    candidatos = []          # (tipo, token, label, subtitle, colorType, capa, evidencia)
    for host, slug in sorted(hosts.items()):
        if host in hosts_modelados:
            continue
        if not host.endswith(".gob.ec"):
            continue                                   # solo dominio estatal ecuatoriano
        etiqueta = host.split(".")[0]
        if etiqueta == "www":
            etiqueta = host.split(".")[1] if len(host.split(".")) > 1 else host
        if host.endswith(raiz) and host != raiz and not host.startswith("www."):
            capa = "l_leg" if etiqueta in SUBDOM_INTEGRACION else "l_svc"
            candidatos.append(("subdominio", etiqueta, etiqueta[:16], "Subdominio observado",
                               "service", capa, f"{slug}: {host}"))
        elif not host.endswith(raiz):
            candidatos.append(("entidad", etiqueta, etiqueta[:16], "Entidad del Estado",
                               "external", "l_ext", f"{slug}: {host}"))

    texto = "\n".join(h for _, h in blob)
    for label, sub, rx, capa in TECH_SIGNATURES:
        if re.search(rx, texto, re.I):
            slug = next((s for s, h in blob if re.search(rx, h, re.I)), "")
            candidatos.append(("tecnologia", label, label, sub, "legacy", capa, f"{slug}: {label}"))

    PASO = 90
    base = base_por_capa(layers, services)
    usados = {k: 0 for k in base}
    nuevos, vistos = [], set()
    for tipo, token, label, sub, ct, capa, ev in candidatos:
        clave = (tipo, token.lower())
        if clave in vistos or ya_modelado(token, services) or ya_modelado(token, nuevos):
            continue
        vistos.add(clave)
        col_x, y0 = base.get(capa, base[layers[0]["id"]])
        x, y = col_x, y0 + PASO * usados.get(capa, 0)
        usados[capa] = usados.get(capa, 0) + 1
        nuevos.append({
            "id": f"obs_{re.sub(r'[^a-z0-9]+', '_', token.lower())}",
            "label": label, "subtitle": sub, "colorType": ct,
            "x": x, "y": y, "width": 140, "height": 46,
            "status": "observado", "maltg_ref": [], "dominioMALTG": 0,
            "origen": "scraping", "tipo_hallazgo": tipo,
            "description": f"Observado en los snapshots de la corrida; el modelo experto MALTG no lo contempla ({ev}).",
            "evidence": ev, "dimension": "",
        })
        informe[{"subdominio": "subdominios", "entidad": "entidades",
                 "tecnologia": "tecnologias"}[tipo]].append(token)

    # El lienzo crece para que quepa todo lo observado: ningún hallazgo se
    # descarta por falta de sitio (eso falsearía la cobertura declarada).
    fondo = max((n["y"] + n["height"] for n in nuevos), default=0)
    for lay in layers:
        if fondo + 10 > lay["y"] + lay["height"]:
            lay["height"] = fondo + 10 - lay["y"]
    alto_canvas = max(l["y"] + l["height"] for l in layers) + 8
    informe["canvas_height"] = alto_canvas
    return nuevos, informe, alto_canvas


def build_sdt_cj(scrape_report=None, evidence_run=None):
    """Construye el SDT_CJ JSON-LD; integra señales del scraping si están disponibles.
    `evidence_run` = id de la corrida de snapshots en /digitalShadow/scraping (trazabilidad)."""
    colorTypes, layers, services, connections, scale, dimensions, sources = cj_model()
    n_modelo = len(services)

    # Componentes observados en los snapshots que el modelo experto no preveía.
    # Se leen de la corrida indicada, o de la última disponible.
    run_dir = resolve_run(evidence_run or "")
    base_url = (scrape_report or {}).get("base") or CJ_TARGETS["portal"]
    descubiertos, informe_desc, alto_canvas = descubrir_componentes(services, layers, run_dir, base_url)
    services = services + descubiertos

    # Pertenencia al dominio de la ontología: cada componente queda marcado con
    # dominioMALTG 1/0 según ancle o no en un concepto de MALTG_ontology.
    onto_ids = onto_node_ids()
    anotar_dominio_maltg(services, onto_ids)
    n_fuera = sum(1 for s in services if not s.get("dominioMALTG"))

    # Verificación en vivo: las señales del scraping confirman/ajustan la evidencia.
    verification = {}
    if scrape_report:
        sig = scrape_report.get("signals", {})
        verification = {
            "scanned_at": scrape_report.get("scanned_at"),
            "online": scrape_report.get("online", False),
            "wordpress_elementor_confirmado": bool(sig.get("wordpress_elementor")),
            "enlaces_legacy_jsf": sig.get("jsf_legacy_links", 0),
            "enlaces_legacy_php": sig.get("php_legacy_links", 0),
            "satje_spa_confirmado": bool(sig.get("satje_spa_modern")),
            "referencia_datos_abiertos": bool(sig.get("open_data_ref")),
            "referencia_iso37001": bool(sig.get("iso37001_ref")),
            "web_semantica_jsonld_detectada": bool(sig.get("json_ld_semantic")),
            "api_publica_detectada": bool(sig.get("public_api_spec")),
            "targets": scrape_report.get("targets", {}),
        }

    for d in dimensions:
        d["level"] = level_for(d["score"], scale)
    overall = round(sum(d["score"] * d["weight"] for d in dimensions))

    now = utcnow_iso()
    doc = {
        "@context": {
            "maltg":"http://maltg.arch/onto#","sdt":"http://maltg.arch/sdt#",
            "schema":"http://schema.org/","dcterms":"http://purl.org/dc/terms/",
            "skos":"http://www.w3.org/2004/02/skos/core#",
            "label":"skos:prefLabel","title":"dcterms:title","description":"dcterms:description",
            "score":"maltg:maturityScore","level":"maltg:maturityLevel",
            "evidence":"sdt:evidence","findings":"sdt:findings","gaps":"sdt:gaps",
            "maltg_ref":{"@id":"maltg:mapsTo","@type":"@id"},
            "maltg_refs":{"@id":"maltg:mapsTo","@type":"@id"},
            "dominioMALTG":"maltg:inDomain",
            "services":"sdt:hasComponent","connections":"sdt:hasFlow","dimensions":"sdt:hasDimension",
            "from":{"@id":"sdt:source","@type":"@id"},"to":{"@id":"sdt:target","@type":"@id"},
        },
        "@id":"sdt:SDT_CJ_Ecuador","@type":"sdt:StructuralDigitalTwin",
        "meta":{
            "title":"SDT_CJ — Modelo Digital Estructural (SDT) del Ecosistema Tecnologico del Consejo de la Judicatura del Ecuador",
            "version":"1.0.0",
            "description":"Gemelo digital estructural (SDT) del ecosistema digital del CJ, evaluado contra la ontologia MALTG para determinar su Nivel de Madurez LegalTech.",
            "subject":"Consejo de la Judicatura del Ecuador (funcionjudicial.gob.ec)",
            "auditor":"Auditor Principal de Arquitectura de Software / Consultor Senior LegalTech Governance",
            "method":"Web scraping + analisis multidimensional contra MALTG_ontology.owl",
            "generated":now,"maltg_compliance":"MALTG v4.1 · TOGAF · COBIT · NIST CSF · ISO 37001 · GDPR/eIDAS",
            "ontology_source":"/data/MALTG_ontology.owl","primary_source":"https://www.funcionjudicial.gob.ec/",
            "protocol":{
                "instrumento":"Analisis documental sistematico de fuentes oficiales (web scraping con snapshots verificables)",
                "documento":"/digitalShadow/PROTOCOLO.md",
                "semillas":"/digitalShadow/scraping/sources_semilla.json",
                "user_agent":SCRAPER_UA,
                "evidence_run":evidence_run,
                "fases":["identificacion","captura (snapshot + SHA-256)","verificacion de integridad","codificacion contra rubrica"],
            },
        },
        "maturity":{
            "overall_score":overall,"overall_level":level_for(overall, scale),"scale":scale,
            "dimensions_summary":[{"id":d["id"],"label":d["label"],"score":d["score"],"level":d["level"]} for d in dimensions],
        },
        # Cobertura ontologica: cuantos componentes anclan en MALTG_ontology.
        # `descubiertos` son los que aporta el scraping y el modelo no preveia:
        # nacen sin maltg_ref, luego siempre caen fuera del dominio.
        "dominio":{
            "ontologia":"MALTG_ontology",
            "criterio":"un componente pertenece al dominio si algun maltg_ref existe como concepto en la ontologia",
            "componentes_total":len(services),
            "componentes_modelo":n_modelo,
            "componentes_descubiertos":len(descubiertos),
            "en_dominio":len(services)-n_fuera,
            "fuera_de_dominio":n_fuera,
            "fuera_de_dominio_ids":[s["id"] for s in services if not s.get("dominioMALTG")],
            "descubrimiento":informe_desc,
        },
        "scrape_report": verification,
        "canvas":{"width":1136,"height":max(706, alto_canvas)},
        "colorTypes":colorTypes,"layers":layers,"services":services,"connections":connections,
        "dimensions":dimensions,"sources":sources,
    }
    raw = json.dumps(doc, ensure_ascii=False, indent=2)
    doc["meta"]["self_hash"] = "sha256:" + hashlib.sha256(raw.encode()).hexdigest()[:16]
    return doc
