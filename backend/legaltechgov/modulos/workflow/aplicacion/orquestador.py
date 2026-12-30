"""Orquestador determinista: ejecuta la secuencia fija de agentes y registra su traza."""

from __future__ import annotations

import logging
import time
from typing import Any

from legaltechgov.compartido.huellas import sha256_hex
from legaltechgov.modulos.workflow.aplicacion.agentes import PIPELINE, EvaluationContext


log = logging.getLogger(__name__)


class OrchestrationError(Exception):
    def __init__(self, agent: str, trace: list[dict[str, Any]]):
        super().__init__(agent)
        self.agent = agent
        self.trace = trace


def run_pipeline(ctx: EvaluationContext) -> list[dict[str, Any]]:
    trace: list[dict[str, Any]] = []
    for step, agent in enumerate(PIPELINE, 1):
        started = time.perf_counter()
        try:
            output = agent.run(ctx)
            outcome = "OK"
        except Exception:  # noqa: BLE001 - el fallo de un agente detiene el flujo de forma controlada
            log.exception("el agente %s falló", agent.name)
            output, outcome = {}, "FAILED"
        trace.append(
            {
                "step": step,
                "agent": agent.name,
                "version": agent.version,
                "responsibility": agent.responsibility,
                "outcome": outcome,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "output": output,
                "output_hash": sha256_hex(output),
            }
        )
        if outcome == "FAILED":
            ctx.status = "FAILED"
            raise OrchestrationError(agent.name, trace)
    return trace
