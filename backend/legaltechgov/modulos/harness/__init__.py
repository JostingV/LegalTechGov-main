"""Harness XAI: IA explicable para continuar un proceso judicial COGEP · vía API, sin entrenamiento.

El harness toma una causa, la corta tras una actuación (Verificar) o la continúa desde su último
estado (Continuar) y ordena las actividades disponibles con criterios explícitos (flujo BPMN,
precondiciones legales, corpus, evidencia documental). Cuando el juez elige una actividad, el
modelo de lenguaje redacta el borrador de la providencia con los antecedentes anteriores al punto
de decisión, seudonimizados, y el texto oficial del COGEP; el código verifica las citas y los
elementos exigidos y calcula la confianza con una fórmula declarada.

Capas (arquitectura hexagonal; el dominio no importa nada de fuera del módulo):
  dominio/       reglas puras, sin E/S: flujo BPMN, ranking de opciones, planificador de la ruta al FIN,
                 norma COGEP, seudónimos, verificación, confianza, comparación, avance y ubicación
  aplicacion/    casos de uso: servicio.py (opciones, ruta, redacción, evaluación), contexto que se envía
                 al modelo, instrucciones y esquema de la redacción, y análisis documental de la causa
  puertos.py     lo que la aplicación pide al exterior: Redactor (redacta) y Deps (causas, flujos, COGEP…)
  adaptadores/   anthropic.py (API de Anthropic) · simulado.py (sin red ni costo) · redactores.py (elige
                 según el entorno) · cache.py (una llamada por punto del recorrido) · pdf.py (texto u OCR)
                 · http.py (/api/harness/*)
  composicion.py conecta los puertos con los adaptadores
"""

HARNESS_ID = "harness-xai"
HARNESS_VERSION = "2.0.0"
