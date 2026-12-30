"""Adaptador HTTP de los flujos BPMN: archivos disponibles y grafo de un procedimiento."""

from fastapi import APIRouter

from legaltechgov.modulos.flujos.adaptadores.bpmn import list_workflow_files, parse_workflow, resolve_wf_path


router = APIRouter()


@router.get("/api/workflow-files", summary="List BPMN workflow JSON files in /data", tags=["MALTG Data"])
def get_workflow_files():
    """Returns the selectable BPMN workflow JSON files found in /data."""
    return list_workflow_files()


@router.get("/api/workflow",    summary="BPMN workflow JSON → procedural flow graph", tags=["MALTG Data"])
def get_workflow(file: str = "", row: int = 0):
    """
    Parses a COGEP BPMN diagram from /workflow (default = first/SUMARIO file,
    or ?file=NAME) and returns a normalised procedural flow graph. Files may hold
    several processes; ?row=N selects which one, and ``processes`` lists them all.
    """
    path = resolve_wf_path(file)
    if path is None:
        return {"error": f"invalid or unknown workflow file: {file}"}
    return parse_workflow(path, row)
