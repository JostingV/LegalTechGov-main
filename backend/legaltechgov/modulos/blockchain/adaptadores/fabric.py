"""Cliente del gateway de Hyperledger Fabric (HTTPS + token de la aplicación).

El gateway Java usa el SDK oficial de Fabric para invocar el contrato «auditanchor»:
  registrarRaiz(lote, raíz, cantidad, cierre, versión)  → escribe una sola vez
  consultarRaiz(lote)                                    → lee la raíz guardada en el ledger
"""

from __future__ import annotations

import ssl
from pathlib import Path

import httpx

from legaltechgov.compartido.config import get_settings


ESQUEMA = "2"          # versión del registro que valida el contrato


class FabricNoDisponible(Exception):
    """La red no respondió o rechazó la operación; el lote queda pendiente y se reintenta."""


class Fabric:
    def __init__(self, settings=None):
        self.settings = settings or get_settings()

    def _request(self, method: str, path: str, body: dict | None = None):
        try:
            context = ssl.create_default_context(cafile=self.settings.tls_ca_file)
            token = Path(self.settings.fabric_token_file).read_text().strip()
            with httpx.Client(verify=context, timeout=60, trust_env=False) as client:
                response = client.request(method, self.settings.fabric_gateway_url + path, json=body,
                                          headers={"Authorization": "Bearer " + token})
        except (httpx.HTTPError, OSError) as exc:
            raise FabricNoDisponible("gateway_no_disponible") from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            try:
                code = response.json().get("error", "error")
            except ValueError:
                code = "error"
            raise FabricNoDisponible(f"rechazado:{code}")
        return response.json()

    def registrar_raiz(self, lote_id: str, raiz: str, cantidad: int, cerrado_en: str) -> dict:
        data = self._request("POST", "/roots", {"batch_id": lote_id, "root": raiz, "record_count": cantidad,
                                                 "closed_at": cerrado_en, "schema_version": ESQUEMA})
        if not data or data.get("root") != raiz or data.get("record_count") != cantidad:
            raise FabricNoDisponible("recibo_invalido")
        return {"tx_id": data["tx_id"], "bloque": int(data["block_number"]), "canal": data.get("channel")}

    def consultar_raiz(self, lote_id: str) -> dict | None:
        data = self._request("GET", "/roots/" + lote_id)
        if data is None:
            return None
        return {"raiz": data["root"], "cantidad": int(data["record_count"]), "tx_id": data["tx_id"],
                "bloque": int(data["block_number"]), "canal": data.get("channel")}

    def estado(self) -> dict:
        try:
            data = self._request("GET", "/status") or {}
            return {"disponible": True, "canal": data.get("channel"), "contrato": data.get("contract"),
                    "consenso": data.get("consensus"), "peers": data.get("peers_configured")}
        except FabricNoDisponible as exc:
            return {"disponible": False, "motivo": str(exc)}
