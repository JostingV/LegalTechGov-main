"""Contexto IA de Apoyo (XAI): recuperación normativa, evidencia documental y explicaciones.

Principios (S8, ADR-007/008 del componente complementario y RA-05/06/15/16):
* La IA extrae, recupera y explica; **nunca decide**. La decisión la toman las
  reglas deterministas y, en última instancia, la persona revisora.
* Todo hecho extraído conserva documento, página y fragmento literal, y se
  verifica contra la fuente antes de usarse.
* La generación del texto explicativo está restringida: solo combina hechos
  verificados y texto normativo recuperado, nunca inventa fuentes.
"""

XAI_VERSION = "xai-2.1.0"
