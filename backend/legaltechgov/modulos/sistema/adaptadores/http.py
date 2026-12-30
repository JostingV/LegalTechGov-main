"""Adaptador HTTP del sistema: salud del servicio y estado de los cuatro pilares del piloto."""

from fastapi import APIRouter

from legaltechgov import __version__
from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import read_only
from legaltechgov.modulos.blockchain.adaptadores.fabric import Fabric
from legaltechgov.modulos.blockchain.aplicacion import registro as blockchain
from legaltechgov.modulos.zerotrust.aplicacion import bitacora


router = APIRouter()


@router.get("/api/health",      summary="Health check",              tags=["System"])
def health():
    return {"status": "ok", "version": "3.2.0", "integration": "module06-plan-tic-pilot"}


# ── Identidad y estado ────────────────────────────────────────────────────
@router.get("/api/v1/estado", tags=["Piloto v1"], summary="Estado de los cuatro pilares del piloto")
def estado():
    fabric = Fabric().estado()
    with read_only() as conn:
        resumen = blockchain.resumen(conn)
    return {
        "producto": "LegalTechGov — Módulo 06 · Proceso 141 Sumario COGEP", "version": __version__,
        "zero_trust": {"identidad": "Keycloak (OIDC, tokens RS256 de 5 minutos)", "roles": ["juez", "administrador"],
                       "principios": ["verificar siempre la identidad", "mínimo privilegio (rol + causa asignada)",
                                      "registrar cada acceso en una bitácora encadenada"],
                       "accesos": bitacora.resumen()},
        "blockchain": {"red": "Hyperledger Fabric (1 canal, 2 peers, 1 orderer Raft)", **fabric, **resumen},
        "workflow": {"agentes": 6, "decision": "siempre humana (el juez confirma, corrige o rechaza)"},
        "open_data": {"catalogo": "/api/public/opendata/catalogo", "grupo_minimo": get_settings().opendata_min_group},
    }
