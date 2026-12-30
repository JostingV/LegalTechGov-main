"""Adaptador HTTP de las causas: las asignadas al juez, un expediente con su recorrido BPMN y la gestión de asignaciones (administrador)."""

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from legaltechgov.compartido.db import read_only, transaction
from legaltechgov.compartido.errores import PilotError
from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.blockchain.aplicacion import registro as blockchain
from legaltechgov.modulos.causas.adaptadores.archivos import read_case
from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository, assign, list_assignments, unassign
from legaltechgov.modulos.causas.aplicacion import abrir_expediente
from legaltechgov.modulos.causas.dominio import causa_label
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of


router = APIRouter()


@router.get("/api/expedientes", summary="Causas asignadas al usuario (archivos heredados)", tags=["MALTG Data"])
def get_expedientes(request: Request):
    """Lista solo las causas asignadas al usuario autenticado (autorización por causa)."""
    files = []
    with read_only() as conn:
        allowed = {c.archivo for c in CaseRepository().list_assigned(conn, principal_of(request).usuario)}
    if EXP_DIR.exists():
        for p in sorted(EXP_DIR.glob("*.json")):
            if p.name not in allowed:
                continue
            try:
                d = read_case(p)
                label, juicio = causa_label(d, p.stem)
            except Exception:
                label, juicio = p.stem, p.stem
            files.append({"file": p.name, "label": label, "juicio": juicio})
    return {"files": files}


@router.get("/api/expediente", summary="A case (causa) with the flow nodes it traversed", tags=["MALTG Data"])
def get_expediente(file: str = ""):
    """
    Returns a decided case (causa/juicio) enriched for the interactive analysis:
      • ``pasos``    – activities ordered chronologically by FechaProvidencia, each
                       with a 1-based ``seq`` and the resolved ``nodeId``.
      • ``nodeRefs`` – unique BPMN node ids traversed (for highlighting).
    """
    return abrir_expediente(file)


# ── Causas ────────────────────────────────────────────────────────────────
@router.get("/api/v1/causas", tags=["Piloto v1"], summary="Causas asignadas al juez")
def causas(request: Request):
    with read_only() as conn:
        items = CaseRepository().list_assigned(conn, principal_of(request).usuario)
    return {"items": [c.public_dict() for c in items], "total": len(items)}


# ── Asignaciones (las gestiona el administrador) ──────────────────────────
class AsignacionReq(BaseModel):
    usuario: str = Field(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9._@-]+$")
    numero: str = Field(min_length=5, max_length=32, pattern=r"^[0-9A-Za-z]+$")


def _cambiar_asignacion(body: AsignacionReq, request: Request, activa: bool):
    admin = principal_of(request).usuario
    with transaction() as conn:
        causa = CaseRepository().find_by_number(conn, body.numero)
        if causa is None:
            raise PilotError(404, "causa_no_encontrada", "No existe una causa con ese número")
        cambio = assign(conn, body.usuario, causa.ref, admin) if activa else unassign(conn, body.usuario, causa.ref)
        if cambio:
            blockchain.registrar(conn, "asignacion", {"usuario": body.usuario, "causa_ref": causa.ref,
                                                      "activa": activa, "por": admin}, causa.ref)
    return {"cambio": cambio, "usuario": body.usuario, "numero": body.numero, "activa": activa}


@router.get("/api/v1/asignaciones", tags=["Piloto v1"])
def ver_asignaciones():
    with read_only() as conn:
        return {"items": list_assignments(conn)}


@router.post("/api/v1/asignaciones", tags=["Piloto v1"], summary="Asigna una causa a un juez")
def asignar(body: AsignacionReq, request: Request):
    return _cambiar_asignacion(body, request, True)


@router.delete("/api/v1/asignaciones", tags=["Piloto v1"], summary="Retira una causa a un juez")
def retirar(body: AsignacionReq, request: Request):
    return _cambiar_asignacion(body, request, False)
