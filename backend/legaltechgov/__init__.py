"""LegalTechGov — piloto del módulo 06 WorkFlows (Proceso 141 Sumario COGEP) y módulos 01–12 del validador MALTG.

Arquitectura hexagonal por módulo (docs/ARQUITECTURA_PILOTO.md, sección 8):

* ``compartido/`` — núcleo común: configuración, rutas de datos, PostgreSQL, errores, huellas y HTTP.
* ``modulos/<módulo>/`` — ``dominio`` (reglas puras), ``aplicacion`` (casos de uso), ``puertos.py``,
  ``adaptadores/`` (HTTP de entrada; archivos, PostgreSQL, Keycloak, Fabric, Anthropic… de salida)
  y, si hace falta, ``composicion.py``.

Los cuatro pilares del Plan TIC son ``zerotrust``, ``blockchain``, ``workflow`` y ``opendata``; el Harness XAI
(``harness``) redacta con la API de Anthropic detrás del puerto ``Redactor``. La raíz de composición es
``backend/main.py``.
"""

__version__ = "2.0.0"
