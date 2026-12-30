"""Raíz de composición de LegalTechGov: arma la aplicación FastAPI y conecta cada puerto con su adaptador.

La lógica está en ``legaltechgov/``; aquí solo se decide qué se conecta con qué:

    middleware   portal sin caché · errores en formato problem+json · puerta Zero Trust en cada petición
    routers      un adaptador HTTP por módulo (las URL de la API no cambian)
    puertos      el orquestador de agentes (módulo 06) usa el razonador COGEP como motor de reglas
    arranque     precarga del Harness XAI, índice de causas y tarea de anclaje en la blockchain
    portal       /frontend servido como sitio estático en «/» (mismo origen que la API, sin CORS)

El Harness XAI se compone aparte (modulos/harness/composicion.py): redacción por la API de Anthropic
o simulada, según el entorno.
"""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from legaltechgov.compartido.errores import install_error_handlers
from legaltechgov.compartido.http import sin_cache
from legaltechgov.compartido.rutas import ADAPT_CFG_PATH, COGEP_PDF, EXP_DIR, FERIADOS_PATH, FRONT_DIR, KB_PATH
from legaltechgov.modulos.adaptativo.adaptadores import http as adaptativo
from legaltechgov.modulos.bitacora.adaptadores import http as bitacora
from legaltechgov.modulos.blockchain.adaptadores import http as blockchain
from legaltechgov.modulos.blockchain.aplicacion.anclaje import ciclo_de_anclaje, parar_anclaje
from legaltechgov.modulos.causas.adaptadores import http as causas
from legaltechgov.modulos.causas.aplicacion import preparar_datos
from legaltechgov.modulos.cogep.adaptadores import http as cogep
from legaltechgov.modulos.cogep.adaptadores.archivos import load_kb
from legaltechgov.modulos.cogep.aplicacion.calendario import business_days, feriados_set
from legaltechgov.modulos.cogep.aplicacion.plazos import razonar_expediente
from legaltechgov.modulos.experto.adaptadores import http as experto
from legaltechgov.modulos.flujos.adaptadores import http as flujos
from legaltechgov.modulos.gemelo_digital.adaptadores import http as gemelo_digital
from legaltechgov.modulos.harness.adaptadores import http as harness
from legaltechgov.modulos.harness.composicion import harness_warm
from legaltechgov.modulos.maltg.adaptadores import http as maltg
from legaltechgov.modulos.ontologia.adaptadores import http as ontologia
from legaltechgov.modulos.opendata.adaptadores import http as opendata
from legaltechgov.modulos.sistema.adaptadores import http as sistema
from legaltechgov.modulos.workflow import puertos as workflow_ports
from legaltechgov.modulos.workflow.adaptadores import http as workflow
from legaltechgov.modulos.xai.adaptadores import http as xai
from legaltechgov.modulos.zerotrust.adaptadores import http as zerotrust
from legaltechgov.modulos.zerotrust.adaptadores.puerta import puerta_zero_trust


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    threading.Thread(target=harness_warm, name="harness-warm", daemon=True).start()
    preparar_datos()
    threading.Thread(target=ciclo_de_anclaje, name="anclaje", daemon=True).start()
    yield
    parar_anclaje.set()


app = FastAPI(
    title="MALTG Architecture Validator API — LegalTech Edition",
    version="3.1.0",
    description=(
        "Validates conformance of a LegalTech enterprise architecture "
        "implementation (Digital Twin) against the MALTG multi-layer "
        "governance ontology (TOGAF + COBIT + NIST + LegalTech Domain)."
    ),
    lifespan=ciclo_de_vida,
)

# El último middleware que se agrega es el primero que recibe la petición: la puerta Zero Trust.
app.middleware("http")(sin_cache)
install_error_handlers(app)
app.middleware("http")(puerta_zero_trust)

for modulo in (ontologia, gemelo_digital, maltg, flujos, causas, sistema, zerotrust, cogep, bitacora,
               adaptativo, experto, harness, workflow, blockchain, opendata, xai):
    app.include_router(modulo.router)

# El orquestador de agentes (módulo 06) usa el razonador COGEP como motor de reglas.
workflow_ports.configure(
    rule_engine=razonar_expediente,
    knowledge_loader=load_kb,
    knowledge_files=[KB_PATH, FERIADOS_PATH, ADAPT_CFG_PATH],
    business_days=business_days,
    holidays=feriados_set,
    legal_source=COGEP_PDF,
    cases_dir=EXP_DIR,
)

if FRONT_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONT_DIR), html=True), name="static")
