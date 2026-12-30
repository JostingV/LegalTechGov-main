"""Utilidades para los adaptadores HTTP: límite de subida de archivos y caché del portal estático.

El control de acceso no está aquí: lo aplica la puerta Zero Trust (modulos/zerotrust/adaptadores/puerta.py)
en cada petición: identidad Keycloak, 2 roles, causa asignada y bitácora encadenada.
"""

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


async def read_upload(file):
    """Lee un archivo subido con límite de tamaño (evita agotamiento de memoria)."""
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        return None
    return raw


async def sin_cache(request, call_next):
    """Middleware: el portal (páginas, .js y .css) se sirve sin caché.

    El frontend se monta en vivo (./frontend:/frontend:ro en docker-compose.yml) para editar sin reconstruir
    la imagen; sin esta cabecera el navegador puede quedarse con una copia vieja de un .js o .css.
    """
    response = await call_next(request)
    path = request.url.path
    if not path.startswith("/api/") and (
        path == "/" or path.endswith((".html", ".js", ".css", ".mjs"))
    ):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response
