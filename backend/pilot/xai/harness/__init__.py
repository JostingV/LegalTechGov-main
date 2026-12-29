"""Harness XAI: IA explicable para continuar un proceso judicial COGEP · vía API, sin entrenamiento.

El harness toma una causa, la corta tras una actuación (Verificar) o la continúa desde su último
estado (Continuar) y ordena las actividades disponibles con criterios explícitos (flujo BPMN,
precondiciones legales, corpus, evidencia documental). Cuando el juez elige una actividad, el
modelo de lenguaje redacta el borrador de la providencia con los antecedentes anteriores al punto
de decisión, seudonimizados, y el texto oficial del COGEP; el código verifica las citas y los
elementos exigidos y calcula la confianza con una fórmula declarada.

Módulos por responsabilidad:
  contexto.py      hechos de la causa antes de la decisión y carga para el modelo
  norma.py         artículos del COGEP: texto oficial, reformas y elementos por clase
  seudonimos.py    datos personales → seudónimos antes de enviar; restauración en pantalla
  redaccion.py     cliente de la API de Anthropic (o simulado), instrucciones y esquema
  verificacion.py  citas, reformas, elementos exigidos y datos faltantes
  confianza.py     fórmula de confianza
  cache.py         generaciones guardadas: una llamada por punto del recorrido
  avance.py        «¿En qué va esta causa?»: etapa, cierre y por qué no avanza (sin modelo)
  ubicacion.py     ubica por su nombre las actuaciones que SATJE no ubicó en el flujo (sin modelo; solo diagrama y tarjeta)
  service.py       orquestación y API del servicio
"""

HARNESS_ID = "harness-xai"
HARNESS_VERSION = "2.0.0"
