"""Señales mínimas de las actuaciones que el planificador especula.

Para buscar la ruta al evento FIN (la que muestra el Asistente COGEP), el Harness supone actuaciones
futuras y las agrega como antecedentes hipotéticos; luego vuelve a evaluar las precondiciones del
catálogo. De esos antecedentes, el código solo lee unos pocos hechos del texto:

* el sentido de la decisión: con lugar, sin lugar, acuerdo conciliatorio, abandono (indicios del catálogo);
* si la parte demandada contestó o se cumplió su término (``ranking.ANSWERED_RE`` y ``EXPIRED_RE``);
* si la resolución final impone un pago o una desocupación (precondición ``obligacion_dineraria``);
* que la actuación tenga texto (evidencia del evento FIN).

La señal es una frase corta con esos hechos, derivados de los antecedentes de la causa. No es una
providencia, no se muestra como tal y no cita normas: redactar es tarea de la API, y solo cuando el
juez lo pide.
"""

from __future__ import annotations

import re

from legaltechgov.modulos.harness.dominio.catalogo import family_of
from legaltechgov.modulos.harness.dominio.fechas import fold


# Mismos criterios con que se decidía qué ordena ejecutar la resolución final.
_DESOCUPACION = re.compile(r"desocup|lanzamiento|restitu\w+ (?:del|el) inmueble|entreg\w+ (?:el|del) (?:bien|inmueble)")
_PAGO = re.compile(r"\$\s?\d|dolares|pago de|pensiones|canones")
_ENTREGA = re.compile(r"entreg\w*\s+(?:la\s+casa|el\s+(?:bien|inmueble|local|departamento))|desocup")


def _obligacion(ctx: dict) -> str:
    texto = fold(ctx.get("texto_resolucion") or "")
    if _DESOCUPACION.search(texto):
        return "La resolución declaró con lugar la demanda y ordenó la desocupación del inmueble."
    if _PAGO.search(texto):
        return "Obligación dineraria: liquidación de capital, intereses y costas."
    if (ctx.get("final") or {}).get("familia") == "conciliacion":
        return "Se cumplirá lo acordado en el acta de conciliación."
    return "Se cumplirá lo resuelto en la resolución ejecutoriada."


def _citacion(ctx: dict) -> str:
    cit = ctx.get("citacion") or {}
    texto = "RAZÓN: consta la citación practicada a la parte demandada"
    if cit.get("vence"):
        if cit.get("contestacion_en_termino"):
            texto += ", habiendo dado contestación a la demanda dentro del término"
        elif cit.get("vencido"):
            texto += ", encontrándose cumplido el término para contestar"
    return texto + "."


def _con_lugar(ctx: dict) -> str:
    acta = ctx.get("acta") or {}
    materia = (acta.get("materia") or ctx.get("materia") or "").upper()
    accion = acta.get("accion") or ctx.get("asunto") or ""
    texto = "ADMINISTRANDO JUSTICIA, se declara con lugar la demanda"
    if "INQUILINATO" in materia and "TERMINACI" in fold(accion).upper():
        texto += " y se dispone que la parte demandada desocupe y entregue el inmueble"
    return texto + "."


def _conciliacion(ctx: dict) -> str:
    acuerdo = re.sub(r"\s+", " ", fold((ctx.get("acta") or {}).get("resolucion") or ""))
    acuerdo = re.sub(r"\.\s*la\s+sentencia\s+motivada.*$", ".", acuerdo)     # aviso de notificación, no es el acuerdo
    texto = "ADMINISTRANDO JUSTICIA, se aprueba el acuerdo conciliatorio celebrado por las partes"
    if _ENTREGA.search(acuerdo):
        texto += ", en virtud del cual la parte demandada desocupará y entregará el inmueble"
    return texto + "."


_FIJAS = {
    "fin": "Se declara concluido el proceso y se ordena su archivo.",
    "ejecutoria": "RAZÓN: la resolución final se encuentra ejecutoriada por el Ministerio de la Ley.",
    "perito_ejecucion": "Se designa perito liquidador.",
    "mandamiento": "Se expide mandamiento de ejecución.",
    "abandono_245": ("Se declara el abandono del proceso: han transcurrido más de seis meses sin actividad "
                     "procesal de las partes."),
    "sentencia_negar": "ADMINISTRANDO JUSTICIA, se declara sin lugar la demanda.",
    "acta_audiencia": "Acta resumen de la audiencia única: sus resultados se registran en la audiencia.",
    "calificacion_contestacion": "Se califica la contestación a la demanda y se convoca a audiencia única.",
    "convocatoria_sin_contestacion": "Por falta de contestación, se convoca a audiencia única.",
    "convocatoria": "Se convoca a las partes a audiencia única.",
    "citacion_fallida": "RAZÓN: la citación a la parte demandada no fue realizada.",
}
_SEGUN_CONTEXTO = {
    "inicio_ejecucion": lambda ctx: "Se inicia la ejecución. " + _obligacion(ctx),
    "sentencia_aceptar": _con_lugar,
    "sentencia": _con_lugar,
    "conciliacion": _conciliacion,
    "citacion": _citacion,
}


def senal(option: dict, ctx: dict) -> str:
    """Hechos de la actuación especulada que leen las precondiciones (texto breve, nunca vacío)."""
    fam = family_of(option["actividad"])["id"]
    if fam in _FIJAS:
        return _FIJAS[fam]
    if fam in _SEGUN_CONTEXTO:
        return _SEGUN_CONTEXTO[fam](ctx)
    actividad = re.sub(r"\s+", " ", option["actividad"]).strip().lower()
    return f"Se dispone: {actividad}."
