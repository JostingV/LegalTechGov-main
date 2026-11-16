"""Producto piloto LegalTechGov — módulo 06 WorkFlows, Proceso 141 Sumario COGEP.

Monolito modular hexagonal. Cada subpaquete es un contexto acotado con su propio
esquema de base de datos y se comunica con los demás solo mediante sus servicios
de aplicación:

* ``expediente``  — capa anticorrupción: lectura de causas, saneamiento y asignaciones.
* ``workflow``    — orquestador determinista de agentes, evaluación y revisión humana.
* ``integrity``   — registro off-chain, árboles Merkle (RFC 6962) y anclaje blockchain.
* ``security``    — identidad OIDC (Keycloak), política de rol y causa, auditoría.
"""

__version__ = "0.9.0"
