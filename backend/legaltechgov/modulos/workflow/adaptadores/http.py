"""Adaptador HTTP del pilar Workflow: los agentes evalúan la causa y el juez revisa la propuesta."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from legaltechgov.compartido.db import read_only, transaction
from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository
from legaltechgov.modulos.workflow.aplicacion import servicio as workflow
from legaltechgov.modulos.zerotrust.adaptadores.acceso import exigir_causa
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of
from legaltechgov.modulos.zerotrust.dominio.politica import JUEZ


router = APIRouter()


@router.get("/api/v1/causas/{ref}/integridad", tags=["Piloto v1"], summary="¿Cambió el expediente desde su última evaluación?")
def integridad_causa(ref: str, request: Request):
    repo = CaseRepository()
    with read_only() as conn:
        exigir_causa(request, conn, ref)
        return workflow.verificar_expediente(conn, repo.get(conn, ref), repo)


# ── Workflow: evaluar (agentes) y revisar (juez) ──────────────────────────
class EvaluacionReq(BaseModel):
    case_ref: str = Field(min_length=3, max_length=40, pattern=r"^c-[0-9a-f]+$")


class RevisionReq(BaseModel):
    decision: str = Field(max_length=16)
    comment: str = Field(default="", max_length=2000)


@router.post("/api/v1/evaluaciones", tags=["Piloto v1"], status_code=201, summary="Los agentes evalúan la causa y proponen un resultado")
def crear_evaluacion(body: EvaluacionReq, request: Request):
    repo = CaseRepository()
    with transaction() as conn:
        exigir_causa(request, conn, body.case_ref)
        return workflow.evaluar(conn, causa=repo.get(conn, body.case_ref), usuario=principal_of(request).usuario, repo=repo)


@router.get("/api/v1/evaluaciones", tags=["Piloto v1"], summary="Evaluaciones de una causa")
def listar_evaluaciones(request: Request, case_ref: str = Query(..., max_length=40)):
    with read_only() as conn:
        exigir_causa(request, conn, case_ref)
        return {"items": workflow.listar(conn, case_ref)}


@router.get("/api/v1/evaluaciones/{evaluation_id}", tags=["Piloto v1"], summary="Detalle de una evaluación")
def obtener_evaluacion(evaluation_id: str, request: Request):
    with read_only() as conn:
        exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.obtener(conn, evaluation_id)


@router.post("/api/v1/evaluaciones/{evaluation_id}/revision", tags=["Piloto v1"], status_code=201, summary="Decisión del juez sobre la propuesta")
def revisar(evaluation_id: str, body: RevisionReq, request: Request):
    with transaction() as conn:
        exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.revisar(conn, evaluation_id=evaluation_id, usuario=principal_of(request).usuario,
                                decision=body.decision, comentario=body.comment)


@router.post("/api/v1/evaluaciones/{evaluation_id}/verificar", tags=["Piloto v1"], summary="¿El resultado es el que se ancló en la blockchain?")
def verificar_evaluacion(evaluation_id: str, request: Request):
    with read_only() as conn:
        if principal_of(request).rol == JUEZ:
            exigir_causa(request, conn, workflow.causa_de(conn, evaluation_id))
        return workflow.verificar(conn, evaluation_id)
