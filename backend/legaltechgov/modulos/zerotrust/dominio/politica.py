"""Política de acceso: 2 roles y una tabla de reglas. Lo que no está en la tabla se deniega.

    juez           ve, evalúa y revisa SOLO las causas que tiene asignadas.
    administrador  asigna causas, audita accesos, verifica la blockchain y publica Open Data.
                   No abre expedientes: separa la administración del contenido judicial.

Cada regla dice: método HTTP, ruta (exacta, prefijo terminado en «/» o con {parámetros}),
roles permitidos y, si la ruta abre una causa, el parámetro que la identifica.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


JUEZ = "juez"
ADMIN = "administrador"
AMBOS = frozenset({JUEZ, ADMIN})
SOLO_JUEZ = frozenset({JUEZ})
SOLO_ADMIN = frozenset({ADMIN})

RUTAS_PUBLICAS = ("/api/health", "/auth/", "/api/public/")
METODOS_DE_ESCRITURA = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class Regla:
    metodo: str
    ruta: str
    roles: frozenset
    causa: str = ""          # parámetro de consulta con el archivo de la causa (se exige asignación)

    def coincide(self, metodo: str, ruta: str) -> bool:
        if metodo != self.metodo:
            return False
        if "{" in self.ruta:
            return _patron(self.ruta).fullmatch(ruta) is not None
        return ruta == self.ruta or (self.ruta.endswith("/") and ruta.startswith(self.ruta))


@lru_cache(maxsize=None)
def _patron(ruta: str) -> re.Pattern:
    return re.compile(re.sub(r"\\\{[a-z_]+\\\}", r"[^/]+", re.escape(ruta)))


def _r(metodos: str, rutas: str, roles: frozenset, causa: str = "") -> list[Regla]:
    return [Regla(m, r, roles, causa) for m in metodos.split(",") for r in rutas.split()]


# El orden importa: gana la primera regla que coincide (de lo específico a lo general).
REGLAS: tuple[Regla, ...] = tuple(
    # ── Juez: contenido de SUS causas ────────────────────────────────────
    _r("GET", "/api/expediente /api/cogep/juicio /api/eval/causa /api/adaptativo/variabilidad "
              "/api/adaptativo/drift /api/adaptativo/alertas /api/harness/causa /api/harness/documentos "
              "/api/harness/opciones /api/harness/ruta-optima /api/harness/providencia /api/harness/pdf", SOLO_JUEZ, causa="file")
    + _r("POST", "/api/harness/generar", SOLO_JUEZ, causa="file")
    + _r("POST", "/api/cogep/chat /api/cogep/analisis /api/cogep/juicio-pdf", SOLO_JUEZ)   # la causa va en el cuerpo
    + _r("GET", "/api/v1/causas /api/v1/causas/{ref}/integridad /api/v1/evaluaciones /api/v1/evaluaciones/{id}", SOLO_JUEZ)
    + _r("POST", "/api/v1/evaluaciones /api/v1/evaluaciones/{id}/revision", SOLO_JUEZ)
    # ── Ambos: identidad, estado y conocimiento público del sistema (COGEP, BPMN, ontología) ──
    + _r("GET", "/api/v1/estado /api/v1/xai/busqueda-legal /api/v1/blockchain/registros/{id} "
                "/api/expedientes /api/security/context /api/harness/estado /api/harness/skills /api/harness/cogep-pdf "
                "/api/harness/flujo-pdf "
                "/api/ontology /api/ontology-info /api/dt-arch /api/validation /api/sdt-files /api/methodology "
                "/api/maltg /api/workflow-files /api/workflow /api/cogep/kb /api/cogep/ontology "
                "/api/cogep/alineacion /api/cogep/owl/verificacion /api/cogep/cq", AMBOS)
    + _r("POST", "/api/v1/evaluaciones/{id}/verificar /api/v1/blockchain/registros/{id}/verificar", AMBOS)
    # ── Administrador: asignaciones, bitácora, blockchain, Open Data e indicadores agregados ──
    + _r("GET", "/api/v1/asignaciones /api/v1/bitacora /api/v1/bitacora/verificar /api/v1/blockchain/lotes "
                "/api/v1/opendata/vista-previa /api/harness/evaluacion /api/cogep/salud-global /api/rubrica "
                "/api/ahp /api/sensibilidad /api/sdt-cj /api/bitacora /api/adaptativo/ /api/eval/ /api/experto/ "
                "/api/evidence/", SOLO_ADMIN)
    + _r("POST", "/api/v1/asignaciones /api/v1/blockchain/anclar /api/v1/blockchain/lotes/{id}/verificar "
                 "/api/v1/opendata/publicar /api/ontology/score /api/sdt-cj/scrape /api/evidence/capture "
                 "/api/bitacora /api/adaptativo/ /api/eval/ /api/rubrica/evidencia /api/ahp /api/cogep/owl/generar "
                 "/api/cogep/cq /api/experto/", SOLO_ADMIN)
    + _r("DELETE", "/api/v1/asignaciones", SOLO_ADMIN)
)


def es_publica(ruta: str) -> bool:
    return ruta in RUTAS_PUBLICAS or ruta.startswith(tuple(r for r in RUTAS_PUBLICAS if r.endswith("/")))


def regla_para(metodo: str, ruta: str) -> Regla | None:
    return next((regla for regla in REGLAS if regla.coincide(metodo, ruta)), None)


def decidir(autenticado: bool, rol: str, regla: Regla | None, *, origen_valido: bool = True,
            metodo: str = "GET") -> tuple[bool, int, str]:
    """Decisión sin estado (sin asignaciones): (permitido, código HTTP, motivo)."""
    if not autenticado:
        return False, 401, "sin_sesion"
    if regla is None:
        return False, 403, "ruta_sin_politica"
    if metodo in METODOS_DE_ESCRITURA and not origen_valido:
        return False, 403, "origen_no_permitido"
    if rol not in regla.roles:
        return False, 403, "rol_no_autorizado"
    return True, 200, ""
