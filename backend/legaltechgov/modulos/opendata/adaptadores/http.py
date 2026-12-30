"""Adaptador HTTP de Open Data: vista previa y publicación (administrador) y catálogo DCAT público."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response

from legaltechgov.compartido.db import read_only, transaction
from legaltechgov.modulos.opendata import aplicacion as opendata
from legaltechgov.modulos.zerotrust.adaptadores.puerta import principal_of


router = APIRouter()


# ── Open Data ─────────────────────────────────────────────────────────────
@router.get("/api/v1/opendata/vista-previa", tags=["Piloto v1"], summary="Lo que se publicaría ahora")
def vista_previa():
    with read_only() as conn:
        return opendata.construir(conn)


@router.post("/api/v1/opendata/publicar", tags=["Piloto v1"], status_code=201, summary="Publica una nueva versión del dataset")
def publicar(request: Request):
    with transaction() as conn:
        return opendata.publicar(conn, principal_of(request).usuario)


@router.get("/api/public/opendata/catalogo", tags=["Open Data · público"], summary="Catálogo DCAT (JSON-LD)")
def catalogo():
    with read_only() as conn:
        return opendata.catalogo(conn)


@router.get("/api/public/opendata/datasets/{dataset_id}/verificacion", tags=["Open Data · público"], summary="Recalcula la huella y la compara con la blockchain")
def verificar_dataset(dataset_id: str):
    with read_only() as conn:
        return opendata.verificar(conn, dataset_id)


@router.get("/api/public/opendata/datasets/{dataset_id}/{formato}", tags=["Open Data · público"], summary="Descarga en CSV o JSON")
def descargar(dataset_id: str, formato: str):
    with read_only() as conn:
        data, media = opendata.archivo(conn, dataset_id, formato)
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="legaltechgov-{dataset_id[:8]}.{formato}"'})
