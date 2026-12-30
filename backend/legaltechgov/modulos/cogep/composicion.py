"""Composición del Asistente COGEP: conecta sus dependencias (ChatDeps) con los adaptadores concretos.

Causas del SATJE (archivos), razonador de plazos, base COGEP, calendario judicial, Harness XAI y la
integridad de la causa frente a su última evaluación anclada en la blockchain. El asistente responde
sin modelo de lenguaje: no gasta tokens.
"""

from pathlib import Path

from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.causas.adaptadores.archivos import read_case
from legaltechgov.modulos.causas.dominio import causa_label
from legaltechgov.modulos.cogep.adaptadores.archivos import load_kb
from legaltechgov.modulos.cogep.aplicacion import asistente
from legaltechgov.modulos.cogep.aplicacion.calendario import business_days
from legaltechgov.modulos.cogep.aplicacion.plazos import razonar_expediente
from legaltechgov.modulos.cogep.dominio.reglas import match_acto
from legaltechgov.modulos.harness.aplicacion import servicio as harness
from legaltechgov.modulos.harness.composicion import harness_deps


def cargar_causa(file):
    name = Path(file).name
    cand = (EXP_DIR / name).resolve()
    if not name or cand.parent != EXP_DIR.resolve() or not cand.exists():
        return None
    data = read_case(cand)
    label, _ = causa_label(data, name)
    data["label"] = label
    return data


def verificar_integridad(file):
    """Integridad de la causa para el chat: huella actual del expediente frente a la de su
    última evaluación, y verificación de esa evaluación contra la raíz anclada en Fabric."""
    from sqlalchemy import select

    from legaltechgov.compartido.db import evaluaciones, read_only
    from legaltechgov.compartido.errores import PilotError
    from legaltechgov.modulos.blockchain.aplicacion import registro
    from legaltechgov.modulos.causas.adaptadores.repositorio import CaseRepository
    from legaltechgov.modulos.workflow.aplicacion import servicio
    repo = CaseRepository()
    with read_only() as conn:
        causa = repo.find_by_legacy_file(conn, file)
        if causa is None:
            return None
        try:
            exp = servicio.verificar_expediente(conn, causa, repo)
        except PilotError:
            return {"evaluada": False}
        registro_id = conn.execute(select(evaluaciones.c.registro_id)
                                   .where(evaluaciones.c.id == exp["evaluation_id"])).scalar()
        cadena = registro.verificar(conn, registro_id)
        anclaje = registro.prueba(conn, registro_id) or {}
    return {"evaluada": True, "expediente_integro": exp["verdict"] == "INTEGRO",
            "actuaciones": exp["current_activity_count"], "estado_blockchain": cadena["estado"],
            "bloque": anclaje.get("bloque")}


def cogep_chat_answer(file, question):
    """Asistente COGEP determinista (aplicacion/asistente.py): expediente, razonador, documentos, Harness XAI y COGEP."""
    deps = asistente.ChatDeps(
        load_case=cargar_causa, reason=razonar_expediente, kb=load_kb,
        match_act=lambda kb, nombre, tipo: match_acto(kb, nombre, tipo), business_days=business_days,
        harness=harness, harness_deps=harness_deps, verify_case=verificar_integridad)
    return asistente.answer(deps, file, question)
