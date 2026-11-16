"""Errores con códigos estables en formato RFC 9457 (Problem Details).

Nunca se devuelven trazas ni mensajes internos al cliente: el detalle técnico se
registra en el log junto con el ``correlation_id`` que sí recibe el cliente.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("pilot.errors")


class PilotError(Exception):
    """Error de dominio con código estable."""

    def __init__(self, status: int, code: str, title: str, detail: str = ""):
        super().__init__(code)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail


def problem(request: Request, status: int, code: str, title: str, detail: str = "", **extra) -> JSONResponse:
    body = {
        "type": f"https://legaltechgov.local/problems/{code}",
        "title": title,
        "status": status,
        "code": code,
        "correlation_id": getattr(request.state, "correlation_id", ""),
    }
    if detail:
        body["detail"] = detail
    body.update(extra)
    return JSONResponse(status_code=status, content=body, media_type="application/problem+json")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(PilotError)
    async def _pilot_error(request: Request, exc: PilotError):
        return problem(request, exc.status, exc.code, exc.title, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields = [".".join(str(p) for p in err.get("loc", ())) for err in exc.errors()]
        return problem(request, 422, "validation_error", "Solicitud inválida", fields=fields)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/v1") or request.url.path.startswith("/auth"):
            return problem(request, exc.status_code, f"http_{exc.status_code}", str(exc.detail))
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("error no controlado correlation_id=%s", getattr(request.state, "correlation_id", ""))
        return problem(request, 500, "internal_error", "Error interno del servidor")
