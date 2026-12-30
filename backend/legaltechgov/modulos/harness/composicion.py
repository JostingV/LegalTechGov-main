"""Composición del Harness XAI: conecta sus puertos (Deps) con los adaptadores concretos.

    causas         archivos del SATJE (sin enriquecimientos: el corpus no depende del razonador)
    flujos BPMN    /workflow, por código de procedimiento
    conocimiento   base COGEP, días hábiles e índice del texto oficial del COGEP
    redactor       API de Anthropic o simulado, según el entorno (adaptadores/redactores.py)
    bitácora       bitácora del proyecto (cada llamada al modelo, sin texto de la causa)

La usan el adaptador HTTP del Harness y la composición del Asistente COGEP.
"""

import logging

from legaltechgov.compartido.rutas import COGEP_PDF, EXP_DIR
from legaltechgov.modulos.bitacora.aplicacion import bitacora_log
from legaltechgov.modulos.causas.adaptadores.archivos import load_case_light
from legaltechgov.modulos.cogep.adaptadores.archivos import load_kb
from legaltechgov.modulos.cogep.aplicacion.calendario import business_days
from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.flujos.adaptadores.bpmn import flujo_por_codigo
from legaltechgov.modulos.harness.adaptadores.redactores import cliente_por_defecto
from legaltechgov.modulos.harness.aplicacion import servicio
from legaltechgov.modulos.harness.puertos import Deps
from legaltechgov.modulos.xai.aplicacion.indice_legal import get_index
from legaltechgov.modulos.xai.dominio.explicacion_actuacion import legal_basis


log = logging.getLogger(__name__)


def harness_deps() -> Deps:
    kb = load_kb()
    if "error" in kb:
        raise servicio.HarnessError(kb["error"])
    return Deps(
        cases_dir=EXP_DIR, kb=kb, workflow_for=flujo_por_codigo, load_case=load_case_light,
        load_case_light=load_case_light,
        list_cases=lambda: [p.name for p in EXP_DIR.glob("*.json")], business_days=business_days,
        match_activity=match_activity, legal_index=get_index(COGEP_PDF) if COGEP_PDF else None,
        legal_basis=legal_basis, cache_dir=EXP_DIR / ".harness_cache" / "ocr", log=bitacora_log,
        elegir_redactor=cliente_por_defecto)


def harness_warm():
    """Precarga en segundo plano el modelo y el corpus de cada flujo: la primera consulta deja de pagar ese costo."""
    try:
        log.info("Harness XAI precargado: %s", servicio.warm(harness_deps()))
    except Exception:
        log.warning("no se pudo precargar el Harness XAI", exc_info=True)
