"""Autorización fina dentro de los servicios v1 (rol + causa asignada + separación de funciones)."""

from __future__ import annotations

from fastapi import Request

from ..db import read_only
from ..errors import PilotError
from ..expediente.assignments import is_assigned
from .audit import record_access
from .policy import CASE_SCOPED, Principal


def principal_of(request: Request) -> Principal:
    return getattr(request.state, "principal", None) or Principal()


def authorize(request: Request, permission: str, case_ref: str = "") -> Principal:
    """Verifica el permiso (y la asignación de la causa si aplica). Registra la decisión."""

    principal = principal_of(request)
    reason = ""
    if not principal.authenticated:
        status, reason = 401, "authentication_required"
    elif not principal.has(permission):
        status, reason = 403, "missing_permission"
    elif case_ref and permission in CASE_SCOPED:
        with read_only() as conn:
            if not is_assigned(conn, principal.subject, case_ref):
                status, reason = 403, "case_not_assigned"
            else:
                status = 200
    else:
        status = 200

    record_access(
        {
            "correlation_id": getattr(request.state, "correlation_id", ""),
            "subject": principal.subject,
            "roles": list(principal.roles),
            "method": request.method,
            "path": request.url.path,
            "permission": permission,
            "case_ref": case_ref,
            "decision": "allow" if status == 200 else "deny",
            "reason": reason,
            "status_code": status,
        }
    )
    if status == 401:
        raise PilotError(401, "authentication_required", "Autenticación requerida")
    if status == 403:
        raise PilotError(403, reason, "Acceso denegado")
    return principal


def ensure_distinct(actor: str, other: str, code: str = "separation_of_duties") -> None:
    if actor == other:
        raise PilotError(403, code, "Separación de funciones: la misma persona no puede realizar ambas acciones")
