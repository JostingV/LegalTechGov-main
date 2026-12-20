"""Harness XAI: continuación verificable del proceso judicial COGEP, sin modelos de lenguaje.

El harness toma una causa, la corta en una etapa del flujo BPMN (modo validación) o la
continúa desde su último estado (modo continuación), ordena las opciones procesales
disponibles con criterios explícitos (flujo, norma, precondiciones, corpus, evidencia
documental), redacta la providencia con plantillas deterministas y la compara con el
documento real cuando existe. Todo cálculo es reproducible y declara su procedencia.
"""

HARNESS_ID = "harness-xai"
HARNESS_VERSION = "1.0.0"
