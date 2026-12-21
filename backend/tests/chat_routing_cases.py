"""Preguntas etiquetadas para evaluar el enrutamiento del Asistente COGEP (skill esperada por pregunta).

«-» significa que ninguna skill debe responder: el asistente lo dice y busca en el expediente y el COGEP.

Procedencia (para informar las cifras con honestidad):

* AJUSTE — 56 preguntas escritas al diseñar el enrutador y usadas para afinarlo. Medición inicial:
  cadena de «if» anterior 66 %, enrutador de skills 88 %; tras el ajuste, 100 %. No mide generalización.
* PARAFRASIS — 30 paráfrasis nuevas, medidas a ciegas antes de tocar el enrutador: cadena anterior 50 %,
  enrutador de skills 73 %. Después se amplió el vocabulario con ellas (100 %), así que ya tampoco son
  ciegas. Para medir generalización hace falta un conjunto nuevo que no se use para ajustar.

Las mediciones se hicieron el 2026-12-20/21 sobre la causa 01333202200577 (ver eval_chat_routing.py).
"""

AJUSTE: list[tuple[str, str]] = [
    ("¿Cuál es el camino más óptimo para llegar al Evento FINAL?", "ruta_optima"),
    ("¿Cómo puedo terminar este proceso lo antes posible?", "ruta_optima"),
    ("¿Qué pasos faltan para cerrar la causa?", "ruta_optima"),
    ("¿Cuánto falta para que concluya?", "ruta_optima"),
    ("¿Cuál es la ruta más rápida hasta el final?", "ruta_optima"),
    ("Dame una estrategia para finalizar el juicio", "ruta_optima"),
    ("¿Qué camino debo seguir para archivar el proceso?", "ruta_optima"),
    ("¿Cuál sería la secuencia de actuaciones hasta concluir?", "ruta_optima"),
    ("¿Cuántos días faltan para que termine el juicio?", "ruta_optima"),
    ("¿Qué actuación sigue?", "siguiente"),
    ("¿Qué debo hacer ahora con esta causa?", "siguiente"),
    ("¿Qué me recomiendas?", "siguiente"),
    ("¿Cuál es el próximo paso?", "siguiente"),
    ("¿Qué procede ahora?", "siguiente"),
    ("¿Cómo suelen terminar causas como esta?", "finales"),
    ("¿Cuánto duran normalmente estos juicios?", "finales"),
    ("¿Qué pasó en causas similares?", "finales"),
    ("¿Cuál es el final más probable?", "finales"),
    ("¿En otros casos parecidos qué decidió el juez?", "finales"),
    ("¿En qué estado está la causa?", "estado"),
    ("¿Todavía está activa la causa?", "estado"),
    ("¿En qué etapa va el proceso?", "estado"),
    ("¿Ya terminó el juicio?", "estado"),
    ("¿La causa ya está concluida?", "estado"),
    ("¿Qué plazos se incumplieron?", "incumplimientos"),
    ("¿Hay retrasos en la causa?", "incumplimientos"),
    ("¿El juez se demoró en algo?", "incumplimientos"),
    ("¿Cuándo fue la sentencia?", "acto"),
    ("¿Hubo apelación?", "acto"),
    ("¿Qué plazo hay para contestar la demanda?", "acto"),
    ("¿Se citó al demandado?", "acto"),
    ("¿Está ejecutoriada la sentencia?", "acto"),
    ("¿Qué es el mandamiento de ejecución?", "acto"),
    ("¿Quiénes son las partes?", "partes"),
    ("¿Quién demanda a quién?", "partes"),
    ("¿Qué juzgado lleva la causa?", "juez"),
    ("¿Quién tramitó la causa?", "juez"),
    ("¿Qué dice el Art. 93?", "articulo"),
    ("Explícame el artículo 245 del COGEP", "articulo"),
    ("¿Cuál fue la última actuación?", "historial"),
    ("Muéstrame el historial", "historial"),
    ("¿Cuándo inició la causa?", "fechas"),
    ("¿Cuánto tiempo lleva el proceso?", "fechas"),
    ("¿Cuánto dinero se reclama?", "cuantia"),
    ("¿De qué trata el juicio?", "materia"),
    ("¿Qué pide el actor en la demanda?", "materia"),
    ("¿Cuántos PDF tiene el expediente?", "documentos"),
    ("¿Fue alterado el expediente?", "integridad"),
    ("¿Está anclada la evaluación en blockchain?", "integridad"),
    ("¿Es un procedimiento sumario?", "procedimiento"),
    ("¿Cómo va el juicio en general?", "salud"),
    ("¿Qué puedes hacer?", "ayuda"),
    ("¿Qué términos tiene esta causa?", "plazos"),
    ("asdfgh", "-"),
    ("¿Cuál es la capital de Francia?", "-"),
    ("¿En qué estado está? ¿Qué sigue?", "estado"),          # compuesta: la primera skill manda
]

PARAFRASIS: list[tuple[str, str]] = [
    ("¿Qué tengo que hacer para cerrar definitivamente este expediente?", "ruta_optima"),
    ("¿Cuál es la forma más eficiente de concluir la causa?", "ruta_optima"),
    ("Quiero saber el recorrido que falta hasta el archivo definitivo", "ruta_optima"),
    ("¿En cuánto tiempo podría terminar este juicio?", "ruta_optima"),
    ("¿Cómo llego al final del proceso?", "ruta_optima"),
    ("¿Qué viene ahora?", "siguiente"),
    ("¿Cuál debería ser mi próxima providencia?", "siguiente"),
    ("¿Qué decisión me sugieres tomar?", "siguiente"),
    ("¿Las demás causas del mismo tipo cómo acabaron?", "finales"),
    ("¿Qué tan común es que estos procesos se archiven?", "finales"),
    ("¿Cuánto tardan en promedio los juicios sumarios?", "finales"),
    ("¿Sigue abierta la causa?", "estado"),
    ("¿En qué fase se encuentra?", "estado"),
    ("¿Se cumplieron los términos?", "incumplimientos"),
    ("¿Hay algún plazo vencido?", "incumplimientos"),
    ("¿Cuándo se dictó el fallo?", "acto"),
    ("¿Se presentó contestación?", "acto"),
    ("¿Cuántos días hay para apelar?", "acto"),
    ("¿Contra quién es la demanda?", "partes"),
    ("¿Qué unidad judicial conoce la causa?", "juez"),
    ("Lista de providencias", "historial"),
    ("¿Desde cuándo está en trámite?", "fechas"),
    ("¿Cuál es el monto de la deuda?", "cuantia"),
    ("¿Cuál es el asunto?", "materia"),
    ("¿Qué escritos se adjuntaron?", "documentos"),
    ("¿El expediente es íntegro o fue manipulado?", "integridad"),
    ("¿Qué vía procesal corresponde?", "procedimiento"),
    ("¿Qué regula el artículo 333?", "articulo"),
    ("¿Me explicas qué sabes hacer?", "ayuda"),
    ("¿Quién ganó el mundial?", "-"),
]

# Respuestas que no salen de una skill y cómo se cuentan.
SIN_SKILL = {"acto_plazo": "acto", "acto_concepto": "acto", "normativa": "-", "fallback": "-", "busqueda": "-"}


def skill_of(respuesta: dict) -> str:
    """Skill que produjo la respuesta del chat (o la equivalente de su intención si no la declara)."""
    s = (respuesta.get("skill") or {}).get("skill")
    if s:
        return s
    intent = str(respuesta.get("intent") or "").split(":")[0]
    return SIN_SKILL.get(intent, intent)
