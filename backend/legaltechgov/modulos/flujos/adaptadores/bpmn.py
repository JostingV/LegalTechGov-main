"""Lector de los flujos BPMN (JSON de JointJS en /workflow): procesos, etapas, actividades y eventos."""

import json
import time
from pathlib import Path

from legaltechgov.compartido.datos import mtime
from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import WF_DIR


# ─── Procedural Workflow Parser (BPMN JointJS) ────────────────────────────────
def _is_bpmn_file(path):
    """Cheap sniff: does the file contain a JointJS BPMN diagram?"""
    try:
        with path.open("rb") as fh:
            head = fh.read(200000).decode("utf-8-sig", errors="ignore")
        return '"bpmn"' in head
    except Exception:
        return False


_WF_LIST: dict = {"t": -1e9, "v": None}


def list_workflow_files(ttl=30.0):
    """List candidate BPMN workflow JSON files available in /workflow (re-scanned at most every ttl seconds)."""
    now = time.monotonic()
    if _WF_LIST["v"] is None or now - _WF_LIST["t"] > ttl:
        _WF_LIST.update(t=now, v=_scan_workflow_files())
    return _WF_LIST["v"]


def _scan_workflow_files():
    files = []
    if WF_DIR.exists():
        for p in sorted(WF_DIR.glob("*.json")):
            if _is_bpmn_file(p):
                files.append({"file": p.name, "label": p.stem})
    default = files[0]["file"] if files else ""
    # prefer a SUMARIO file as default when present
    for f in files:
        if "SUMARIO" in f["file"].upper():
            default = f["file"]; break
    return {"files": files, "default": default}


def resolve_wf_path(file):
    """Safely resolve a requested workflow filename inside WF_DIR (no traversal)."""
    if not file:
        lst = list_workflow_files()
        file = lst["default"]
        if not file:
            return None
    name = Path(file).name           # strip any directory component
    cand = (WF_DIR / name).resolve()
    if cand.parent != WF_DIR.resolve() or not cand.exists():
        return None
    return cand


def _wf_rows(raw):
    """
    A workflow file may hold ONE or MANY tab-separated DB rows (one per line):
        codigo \\t nombre \\t <BPMN JointJS JSON> \\t ...metadata...
    Returns a list of {codigo, nombre, bpmn} for every line that carries a BPMN
    diagram in its 3rd column.
    """
    rows = []
    for ln in raw.split("\n"):
        if not ln.strip():
            continue
        cols = ln.split("\t")
        if len(cols) >= 3:
            c = cols[2].strip()
            if c.startswith("{") and '"bpmn"' in c[:120]:
                rows.append({"codigo": cols[0].strip(),
                             "nombre": cols[1].strip(),
                             "bpmn":   c})
    return rows


def _flow_label(cell):
    labs = cell.get("labels") or []
    if not labs:
        return ""
    return (labs[0].get("attrs", {}).get("text", {}).get("text", "") or "").strip()


def _stage_of(node, groups):
    """
    Etapas are 2-D regions (the dashed BPMN group boxes). A node belongs to a
    stage only when its centre falls INSIDE that group's rectangle. Nodes that
    sit outside every box (e.g. the bottom catalogue of activities) get no
    stage. Returns the group id or None.
    """
    if not groups:
        return None
    cx = node["x"] + node.get("w", 0) / 2.0
    cy = node["y"] + node.get("h", 0) / 2.0
    for g in groups:
        if g["x"] <= cx <= g["x"] + g["w"] and g["y"] <= cy <= g["y"] + g["h"]:
            return g["id"]
    return None


def parse_workflow(path=None, row=0):
    """
    A workflow file holds one or many tab-separated DB rows (one per line):
        codigo \\t nombre \\t <BPMN JointJS JSON> \\t ...metadata...
    The 3rd column holds a JointJS 'bpmn' diagram. We pick row ``row`` and
    normalise it into a procedural flow graph: nodes (activities/events),
    flows (edges), stages (Etapa swim-lanes) and annotations — discarding the
    heavy base64 templates. ``processes`` lists every flow available in the file
    so the client can offer a second selector.
    """
    if path is None:
        path = resolve_wf_path("")
    if path is None or not path.exists():
        return {"error": f"workflow file not found: {path}"}
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except Exception as e:
        return {"error": f"read error: {e}"}

    rows = _wf_rows(raw)
    if not rows:
        return {"error": "no BPMN diagram found in workflow file"}

    try:
        row = int(row)
    except (TypeError, ValueError):
        row = 0
    if row < 0 or row >= len(rows):
        row = 0
    sel = rows[row]

    try:
        diagram = json.loads(sel["bpmn"])
    except json.JSONDecodeError as e:
        return {"error": f"BPMN JSON error: {e}"}

    cells = diagram.get("cells", [])
    codigo, nombre = sel["codigo"], sel["nombre"]
    processes = [{"idx": i, "codigo": r["codigo"], "nombre": r["nombre"]} for i, r in enumerate(rows)]

    groups = []
    for c in cells:
        if c.get("type") == "bpmn.Group":
            p, s = c.get("position", {}), c.get("size", {})
            groups.append({
                "id":     c.get("id"),
                "label":  c.get("attrs", {}).get(".label", {}).get("text", "") or "",
                "numero": c.get("numeroEtapa", ""),
                "tipo":   c.get("tipoGrupo", ""),
                "x": p.get("x", 0), "y": p.get("y", 0),
                "w": s.get("width", 0), "h": s.get("height", 0),
            })
    groups.sort(key=lambda g: g["x"])

    nodes = []
    for c in cells:
        t = c.get("type")
        if t not in ("bpmn.Activity", "bpmn.Event"):
            continue
        p, s = c.get("position", {}), c.get("size", {})
        node = {
            "id":    c.get("id"),
            "kind":  "event" if t == "bpmn.Event" else "activity",
            "label": (c.get("content") or "").strip(),
            "x": p.get("x", 0), "y": p.get("y", 0),
            "w": s.get("width", 0), "h": s.get("height", 0),
            "eventType":     c.get("eventType", ""),
            "activityType":  c.get("activityType", ""),
            "actividad":     str(c.get("actividad", "")),
        }
        node["stage"] = _stage_of(node, groups)
        nodes.append(node)

    flows = []
    for c in cells:
        if c.get("type") != "bpmn.Flow":
            continue
        flows.append({
            "id":       c.get("id"),
            "source":   c.get("source", {}).get("id"),
            "target":   c.get("target", {}).get("id"),
            "label":    _flow_label(c),
            "flowType": c.get("flowType", "normal"),
            "vertices": c.get("vertices", []) or [],
        })

    annotations = []
    for c in cells:
        if c.get("type") != "bpmn.Annotation":
            continue
        p, s = c.get("position", {}), c.get("size", {})
        annotations.append({
            "id":      c.get("id"),
            "content": (c.get("content") or "").strip(),
            "x": p.get("x", 0), "y": p.get("y", 0),
            "w": s.get("width", 0), "h": s.get("height", 0),
        })

    # Bounding box for the front-end SVG viewBox
    xs, ys, xe, ye = [], [], [], []
    for coll in (nodes, groups, annotations):
        for c in coll:
            xs.append(c["x"]); ys.append(c["y"])
            xe.append(c["x"] + c["w"]); ye.append(c["y"] + c["h"])
    bbox = {
        "minX": min(xs) if xs else 0, "minY": min(ys) if ys else 0,
        "maxX": max(xe) if xe else 0, "maxY": max(ye) if ye else 0,
    }

    node_ids = {n["id"] for n in nodes}
    dangling = sum(1 for f in flows if f["source"] not in node_ids or f["target"] not in node_ids)

    return {
        "codigo": codigo,
        "nombre": nombre,
        "nodes": nodes,
        "flows": flows,
        "stages": groups,
        "annotations": annotations,
        "bbox": bbox,
        "stats": {
            "activities":  sum(1 for n in nodes if n["kind"] == "activity"),
            "events":      sum(1 for n in nodes if n["kind"] == "event"),
            "flows":       len(flows),
            "stages":      len(groups),
            "annotations": len(annotations),
            "dangling":    dangling,
        },
        "file":      path.name,
        "row":       row,
        "processes": processes,
        "hash":      file_hash(path),
    }


_HARNESS_WF: dict = {}


def flujo_por_codigo(code):
    """Grafo BPMN del procedimiento cuyo código empieza por ``code`` (p. ej. «141»), en caché por archivo."""
    path = resolve_wf_path("")
    if path is None:
        return None
    key = (code, mtime(path))
    if key not in _HARNESS_WF:
        first = parse_workflow(path, 0)
        row = next((p["idx"] for p in first.get("processes", []) if str(p["codigo"]).split()[0] == str(code)), None)
        _HARNESS_WF[key] = parse_workflow(path, row) if row is not None else None
    return _HARNESS_WF[key]
