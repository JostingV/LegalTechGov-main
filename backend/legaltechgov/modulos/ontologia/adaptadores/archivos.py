"""Lectura de la ontología MALTG (OWL y JSON) y de sus nodos."""

import json
import xml.etree.ElementTree as ET

from legaltechgov.compartido.datos import safe_int
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import ONTO_JSON, OWL_PATH


OWL_NS   = "http://www.w3.org/2002/07/owl#"


RDF_NS   = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


RDFS_NS  = "http://www.w3.org/2000/01/rdf-schema#"


MALTG_NS = "http://maltg.arch/onto#"


# ─── Helpers ──────────────────────────────────────────────────────────────────
def local_name(uri):
    if not uri: return ""
    return uri.split("#")[-1] if "#" in uri else uri.split("/")[-1]


# ─── OWL Parser ───────────────────────────────────────────────────────────────
def parse_owl():
    if not OWL_PATH.exists():
        return {"error": f"OWL not found: {OWL_PATH}", "nodes": [], "links": [], "hash": ""}
    try:
        root = ET.parse(OWL_PATH).getroot()
    except ET.ParseError as e:
        return {"error": f"XML error: {e}", "nodes": [], "links": [], "hash": ""}

    nodes, links, seen = [], [], set()

    for cls in root.findall(f"{{{OWL_NS}}}Class"):
        uri = cls.get(f"{{{RDF_NS}}}about") or cls.get(f"{{{RDF_NS}}}ID")
        if not uri: continue
        nid = local_name(uri)
        if nid in seen: continue
        seen.add(nid)

        def g(tag):
            el = cls.find(tag)
            return (el.text or "").strip() if el is not None else ""

        reg = g(f"{{{MALTG_NS}}}regulation")
        nodes.append({
            "id":          nid,
            "label":       g(f"{{{RDFS_NS}}}label") or nid.replace("_"," "),
            "type":        g(f"{{{MALTG_NS}}}layer") or "default",
            "r":           safe_int(g(f"{{{MALTG_NS}}}radius"), 10),
            "description": g(f"{{{MALTG_NS}}}description"),
            "score":       g(f"{{{MALTG_NS}}}score"),
            "regulation":  reg,
            "uri":         uri,
        })
        for sc in cls.findall(f"{{{RDFS_NS}}}subClassOf"):
            p = sc.get(f"{{{RDF_NS}}}resource")
            if p:
                links.append({"s": local_name(p), "t": nid, "type": "subClassOf", "w": 1.2, "dash": False})

    for prop in root.findall(f"{{{OWL_NS}}}ObjectProperty"):
        uri = prop.get(f"{{{RDF_NS}}}about")
        if not uri: continue
        d_el = prop.find(f"{{{RDFS_NS}}}domain")
        r_el = prop.find(f"{{{RDFS_NS}}}range")
        w_el = prop.find(f"{{{MALTG_NS}}}weight")
        if d_el is None or r_el is None: continue
        src = local_name(d_el.get(f"{{{RDF_NS}}}resource",""))
        tgt = local_name(r_el.get(f"{{{RDF_NS}}}resource",""))
        w   = float(w_el.text) if w_el is not None and w_el.text else 1.5
        if src and tgt:
            links.append({"s": src, "t": tgt, "type": local_name(uri), "w": w, "dash": True})

    return {"nodes": nodes, "links": links, "hash": file_hash(OWL_PATH),
            "node_count": len(nodes), "link_count": len(links)}


def parse_ontology():
    """
    Fuente del grafo de ontología (tab 03) y de los onto_scores de la validación.
    Prefiere MALTG_ontology.json (con descripción conceptual por nodo); si no
    existe o es inválido, recae en MALTG_ontology.owl. Devuelve el mismo esquema
    {nodes, links, node_count, link_count, hash, meta?}.
    """
    if ONTO_JSON.exists():
        try:
            data = json.loads(ONTO_JSON.read_text(encoding="utf-8-sig"))
            nodes = data.get("nodes", [])
            links = data.get("links", [])
            data["node_count"] = len(nodes)
            data["link_count"] = len(links)
            data["hash"] = file_hash(ONTO_JSON)
            return data
        except json.JSONDecodeError as e:
            return {"error": f"JSON error en MALTG_ontology.json: {e}",
                    "nodes": [], "links": []}
    return parse_owl()


# ─── Pertenencia al dominio de la ontología MALTG ─────────────────────────────
def onto_node_ids() -> set:
    """Identificadores de los conceptos declarados en MALTG_ontology.
    Es el universo contra el que se decide si un componente pertenece al dominio."""
    try:
        onto = parse_ontology()
        return {n.get("id") for n in (onto.get("nodes") or []) if n.get("id")}
    except Exception:
        return set()
