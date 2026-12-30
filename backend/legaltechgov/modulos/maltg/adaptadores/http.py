"""Adaptador HTTP de los módulos 01 (metodología), 02 (arquitectura) y 05 (validación)."""

import json

from fastapi import APIRouter

from legaltechgov.compartido.huellas import file_hash
from legaltechgov.compartido.rutas import MALTG_PATH
from legaltechgov.modulos.maltg.aplicacion import compute_validation
from legaltechgov.modulos.maltg.dominio import METHODOLOGY


router = APIRouter()


@router.get("/api/validation",  summary="9-dim conformance scores",  tags=["MALTG Data"])
def get_validation(file: str = ""): return compute_validation(file)


@router.get("/api/methodology", summary="5-phase validation methodology + formal model", tags=["MALTG Data"])
def get_methodology():
    """
    Returns the formal MALTG validation methodology:
    MALTG = ⟨Ω, Δ, Γ, Ψ, δ⟩
    5 phases: ORE → DTSM → HCS → LDCC → MDGA
    """
    return METHODOLOGY


@router.get("/api/maltg",       summary="1_MALTG.json (JSON-LD architecture)", tags=["MALTG Data"])
def get_maltg():
    """Serves the multidimensional LegalTech governance architecture (JSON-LD)."""
    if not MALTG_PATH.exists():
        return {"error": f"1_MALTG.json not found: {MALTG_PATH}"}
    try:
        data = json.loads(MALTG_PATH.read_text(encoding="utf-8-sig"))
        data["hash"] = file_hash(MALTG_PATH)
        return data
    except json.JSONDecodeError as e:
        return {"error": f"JSON error: {e}"}
