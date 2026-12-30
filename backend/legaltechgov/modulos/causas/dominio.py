"""Causa del SATJE: seudónimo opaco, saneamiento de datos personales y orden de las actuaciones."""

from __future__ import annotations

import copy
import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from legaltechgov.compartido.huellas import canonical_json
from legaltechgov.modulos.blockchain.dominio.merkle import leaf_hash, merkle_root


# Campos con datos personales de funcionarios que nunca salen de este módulo.
PERSONAL_FIELDS = {"Login", "login", "Usuario", "usuario", "LoginJuez", "Cedula", "cedula"}


@dataclass(frozen=True)
class Causa:
    ref: str
    numero: str
    archivo: str
    proceso: str
    materia: str
    tipo_accion: str
    actuaciones: int

    def public_dict(self) -> dict[str, Any]:
        return {
            "case_ref": self.ref, "case_number": self.numero, "process_code": self.proceso,
            "matter": self.materia, "action_type": self.tipo_accion, "activity_count": self.actuaciones,
            "label": " - ".join(p for p in (self.proceso, self.numero, self.materia) if p),
            "legacy_file": self.archivo,
        }


# ── Lectura y saneamiento ─────────────────────────────────────────────────
def seudonimo(numero: str, clave: str) -> str:
    """Referencia opaca y estable de la causa (HMAC-SHA256 con la clave CASE_PSEUDONYM_KEY)."""
    return "c-" + hmac.new(clave.encode("utf-8"), numero.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def process_code_of(data: dict[str, Any]) -> str:
    for activity in data.get("actividades") or []:
        graph = str(activity.get("IdGrafoFlujoEstructura") or "")
        if "-" in graph and graph.upper() not in {"NULL", "0"}:
            return graph.split("-", 1)[0]
    return ""


def sanitize_case(data: dict[str, Any]) -> dict[str, Any]:
    """Copia de la causa sin datos personales de funcionarios."""
    clean = copy.deepcopy(data)
    for part in [*(clean.get("actividades") or []), clean.get("cabecera") or {}, *(clean.get("instancias") or [])]:
        if isinstance(part, dict):
            for name in PERSONAL_FIELDS:
                part.pop(name, None)
    return clean


def ordered_activities(data: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(data.get("actividades") or [],
                  key=lambda a: (str(a.get("FechaProvidencia") or ""), str(a.get("Secuencia") or "")))


def case_source_root(raw: dict[str, Any]) -> tuple[str, int]:
    """Raíz Merkle de las actuaciones tal como están en la fuente: detecta cualquier alteración posterior."""
    leaves = [leaf_hash(canonical_json(activity).encode("utf-8")) for activity in ordered_activities(raw)]
    return merkle_root(leaves).hex(), len(leaves)


# ── Identificador de grafo del SATJE («<flujo>-<nodo>») y etiqueta de la causa ──
def grafo_node(g):
    """From IdGrafoFlujoEstructura '<flujo>-<nodeUUID>' return the node UUID, or None."""
    if not g or str(g).upper() in ("NULL", "0", ""):
        return None
    g = str(g)
    return g.split("-", 1)[1] if "-" in g else g


def _grafo_flujo(g):
    """From IdGrafoFlujoEstructura return the flow number prefix (e.g. '141')."""
    if not g or str(g).upper() in ("NULL", "0", ""):
        return ""
    g = str(g)
    return g.split("-", 1)[0] if "-" in g else ""


def causa_flujo(d):
    for a in (d.get("actividades") or []):
        fl = _grafo_flujo(a.get("IdGrafoFlujoEstructura"))
        if fl:
            return fl
    return ""


def causa_label(d, fallback):
    """Build 'Nroflujo - nroCausa - Tipo'  e.g.  141 - 07333202200763 - INQUILINATO."""
    cab = d.get("cabecera", {}) if isinstance(d, dict) else {}
    juicio = (d.get("juicio") if isinstance(d, dict) else "") or fallback
    flujo = causa_flujo(d)
    tipo = cab.get("Materia") or cab.get("Tipo Accion") or cab.get("Delito") or ""
    parts = [p for p in (flujo, juicio, tipo) if p]
    return " - ".join(parts), juicio
