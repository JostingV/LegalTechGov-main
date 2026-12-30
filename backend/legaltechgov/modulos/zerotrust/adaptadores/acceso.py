"""Control fino de causa para los manejadores que la reciben en el cuerpo o por referencia.

La puerta (puerta.py) ya verificó identidad y rol; aquí se exige además que la causa
esté asignada al juez (mínimo privilegio) y se deja el motivo para la bitácora.
"""

from fastapi import Request
from fastapi.responses import JSONResponse

from legaltechgov.compartido.errores import PilotError
from legaltechgov.modulos.causas.adaptadores.repositorio import is_assigned
from legaltechgov.modulos.zerotrust.adaptadores.puerta import causa_de_archivo, denegar_causa, principal_of
from legaltechgov.modulos.zerotrust.dominio.politica import JUEZ


def ensure_case_access(request, file_name):
    """Autorización por causa para endpoints heredados que reciben la causa en el cuerpo."""
    allowed, ref = causa_de_archivo(principal_of(request), file_name or "")
    if not allowed or not file_name:
        denegar_causa(request, ref)
        return JSONResponse(status_code=403, content={"error": "causa_no_asignada"})
    return None


def exigir_causa(request: Request, conn, causa_ref: str) -> None:
    """Mínimo privilegio: el juez solo opera sobre causas asignadas a él."""
    p = principal_of(request)
    if p.rol != JUEZ or not is_assigned(conn, p.usuario, causa_ref):
        denegar_causa(request, causa_ref)
        raise PilotError(403, "causa_no_asignada", "La causa no está asignada a este usuario")
