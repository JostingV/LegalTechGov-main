"""Adaptador HTTP de la blockchain: pruebas de anclaje, lotes Merkle y verificación contra Fabric."""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from legaltechgov.compartido.db import read_only, registros
from legaltechgov.compartido.errores import PilotError
from legaltechgov.modulos.blockchain.adaptadores.fabric import Fabric
from legaltechgov.modulos.blockchain.aplicacion import registro as blockchain
from legaltechgov.modulos.zerotrust.adaptadores.acceso import exigir_causa
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of
from legaltechgov.modulos.zerotrust.dominio.politica import JUEZ


router = APIRouter()


# ── Blockchain ────────────────────────────────────────────────────────────
def _registro_permitido(request: Request, conn, registro_id: str) -> None:
    causa_ref = conn.execute(select(registros.c.causa_ref).where(registros.c.id == registro_id)).scalar()
    if causa_ref is None:
        raise PilotError(404, "registro_no_encontrado", "Registro no encontrado")
    if principal_of(request).rol == JUEZ and causa_ref:
        exigir_causa(request, conn, causa_ref)


@router.get("/api/v1/blockchain/registros/{registro_id}", tags=["Piloto v1"], summary="Prueba de anclaje de un registro (sin su contenido)")
def prueba_registro(registro_id: str, request: Request):
    with read_only() as conn:
        _registro_permitido(request, conn, registro_id)
        return blockchain.prueba(conn, registro_id)


@router.post("/api/v1/blockchain/registros/{registro_id}/verificar", tags=["Piloto v1"], summary="Verifica un registro contra Fabric")
def verificar_registro(registro_id: str, request: Request):
    with read_only() as conn:
        _registro_permitido(request, conn, registro_id)
        return blockchain.verificar(conn, registro_id)


@router.get("/api/v1/blockchain/lotes", tags=["Piloto v1"], summary="Lotes Merkle y su anclaje")
def lotes():
    with read_only() as conn:
        return {"resumen": blockchain.resumen(conn), "fabric": Fabric().estado(), "items": blockchain.listar_lotes(conn)}


@router.post("/api/v1/blockchain/lotes/{lote_id}/verificar", tags=["Piloto v1"], summary="Recalcula la raíz del lote y la compara con Fabric")
def verificar_lote(lote_id: str):
    with read_only() as conn:
        return blockchain.verificar_lote(conn, lote_id)


@router.post("/api/v1/blockchain/anclar", tags=["Piloto v1"], summary="Cierra el lote pendiente y lo ancla ahora")
def anclar_ahora():
    return blockchain.ciclo()
