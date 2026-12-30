"""Adaptador HTTP de la bitácora del proyecto (módulo 08)."""

from fastapi import APIRouter, Body

from legaltechgov.modulos.bitacora.aplicacion import bitacora_log, bitacora_read, bitacora_verify


router = APIRouter()


# ── Endpoints de bitácora ────────────────────────────────────────────
@router.get("/api/bitacora", summary="Bitácora del proyecto (append-only, hash-encadenada)", tags=["Evidencia & Bitácora"])
def get_bitacora():
    entries = bitacora_read()
    ok, broken = bitacora_verify(entries)
    return {"entries": entries, "count": len(entries),
            "cadena_integra": ok, "primer_registro_roto": broken}


@router.post("/api/bitacora", summary="Añadir entrada manual a la bitácora", tags=["Evidencia & Bitácora"])
def post_bitacora(payload: dict = Body(...)):
    actor   = str(payload.get("actor", "")).strip() or "investigador"
    accion  = str(payload.get("accion", "")).strip()
    detalle = str(payload.get("detalle", "")).strip()
    if not accion and not detalle:
        return {"error": "se requiere 'accion' o 'detalle'"}
    e = bitacora_log(actor[:80], (accion or "nota")[:120], detalle[:2000],
                     refs=payload.get("refs") or [], tipo="manual")
    return {"ok": True, "entry": e}
