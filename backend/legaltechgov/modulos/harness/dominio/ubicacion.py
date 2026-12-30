"""Ubica en el flujo BPMN las actuaciones que SATJE no ubicó (sin IA).

SATJE indica a qué recuadro del flujo pertenece cada actuación (``IdGrafoFlujoEstructura``). A veces no lo
indica (campo vacío o «0») o trae el código de un recuadro que este diagrama no tiene (otra versión del flujo).
Para esas actuaciones se busca el recuadro por el nombre de la actuación, en este orden:

1. una ubicación revisada por una persona para esa actuación concreta (``REVISADAS``);
2. un recuadro con el mismo nombre, sin contar tildes, mayúsculas ni signos;
3. una equivalencia por significado (``EQUIVALENCIAS``), cuando no hay recuadro con ese nombre.

Si nada coincide, la actuación queda sin ubicar. Los datos de SATJE no se cambian: la actuación ubicada así
lleva ``ubicacion`` con cómo se ubicó, el código que traía y una nota para la pantalla.
"""
from __future__ import annotations

import re
import unicodedata

from legaltechgov.modulos.harness.dominio.etiquetas import nice_label


# Nombre de la actuación → (recuadro, por qué). Solo para nombres sin recuadro propio en el diagrama.
EQUIVALENCIAS: dict[str, tuple[str, str]] = {
    "RAZON ENVIO A CITACIONES": ("RAZON", "es una razón (constancia) del secretario"),
}

# (causa, IdProvidencia) → (recuadro, por qué). Revisadas el 2026-12-29 con la persona responsable del piloto.
REVISADAS: dict[tuple[str, str], tuple[str, str]] = {
    ("01803202400941", "222978378"): ("ARCHIVO POR NO COMPLETAR DEMANDA",
                                      "su texto cita el Art. 146 del COGEP: no se completó la demanda"),
}

CORTO = {"revision": "ubicada tras revisar su texto", "nombre": "ubicada por su nombre",
         "equivalencia": "ubicada por equivalencia de nombre"}


def clave(texto: str | None) -> str:
    """«Inadmisión de la demanda Art. 147 # 2» → «INADMISION DE LA DEMANDA ART 147 2»."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9]+", " ", t)).strip()


def _nota(por: str, recuadro: str, motivo: str | None, codigo: str | None) -> str:
    falta = ("el código de actividad que trae SATJE no está en este diagrama" if codigo
             else "SATJE no indicó a qué actividad del flujo pertenece")
    nombre = f"«{nice_label(recuadro)[:1].upper()}{nice_label(recuadro)[1:]}»"
    if por == "revision":
        return f"Ubicada en {nombre} tras revisar su texto ({motivo}), porque {falta}."
    if por == "equivalencia":
        return f"Ubicada en {nombre} porque {motivo}; {falta}."
    return f"Ubicada en {nombre} por su nombre, porque {falta}."


def ubicar(pasos: list[dict], workflow: dict | None, causa: str = "") -> list[dict]:
    """Completa ``nodeId`` de las actuaciones sin recuadro válido en ``workflow``. Modifica y devuelve ``pasos``."""
    if not workflow or not pasos:
        return pasos
    todos = workflow.get("nodes") or []
    validos = {n.get("id") for n in todos}
    actividades = [n for n in todos if n.get("kind") == "activity"]
    # Recuadros por nombre: primero los de etapa, luego la cuadrícula, cada grupo de arriba abajo y de izquierda a derecha.
    por_nombre: dict[str, list[dict]] = {}
    for n in sorted(actividades, key=lambda n: (0 if n.get("stage") else 1, n.get("y") or 0, n.get("x") or 0)):
        por_nombre.setdefault(clave(n.get("label")), []).append(n)
    usados = {p.get("nodeId") for p in pasos if p.get("nodeId") in validos}
    for p in pasos:
        codigo = p.get("nodeId")
        if codigo in validos:
            continue
        nombre = clave(p.get("NombreProvidencia"))
        id_causa = str(causa or p.get("IdJuicio") or "")
        revisada = REVISADAS.get((id_causa, str(p.get("IdProvidencia") or "")))
        if revisada:
            destino, por, motivo = revisada[0], "revision", revisada[1]
        elif nombre in por_nombre:
            destino, por, motivo = nombre, "nombre", None
        elif nombre in EQUIVALENCIAS:
            destino, por, motivo = EQUIVALENCIAS[nombre][0], "equivalencia", EQUIVALENCIAS[nombre][1]
        else:
            continue
        candidatos = por_nombre.get(clave(destino)) or []
        if not candidatos:
            continue
        # Si la causa ya pasó por uno de esos recuadros (ubicado por SATJE), se reutiliza: así se cuentan juntas.
        elegido = next((n for n in candidatos if n["id"] in usados), candidatos[0])
        p["nodeId"] = elegido["id"]
        p["ubicacion"] = {"por": por, "corto": CORTO[por], "recuadro": elegido.get("label"),
                          "codigo_satje": codigo, "nota": _nota(por, elegido.get("label") or destino, motivo, codigo)}
    return pasos
