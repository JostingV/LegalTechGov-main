"""Puertos del contexto WorkFlows y su configuración en la raíz de composición.

El motor de reglas COGEP existente (razonador simbólico de ``main.py``) se
conecta aquí como adaptador. Así el dominio nuevo no importa ``main.py`` y el
motor puede sustituirse sin tocar el orquestador.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


class RuleEnginePort(Protocol):
    def __call__(self, case_data: dict[str, Any]) -> dict[str, Any]: ...


@dataclass
class WorkflowPorts:
    rule_engine: RuleEnginePort | None = None
    knowledge_loader: Callable[[], dict[str, Any]] | None = None
    knowledge_files: list[Path] = field(default_factory=list)
    engine_version: str = "cogep-symbolic-1.1"

    def require(self) -> "WorkflowPorts":
        if self.rule_engine is None or self.knowledge_loader is None:
            raise RuntimeError("WorkflowPorts no configurado en la raíz de composición")
        return self


PORTS = WorkflowPorts()


def configure(
    *,
    rule_engine: RuleEnginePort,
    knowledge_loader: Callable[[], dict[str, Any]],
    knowledge_files: list[Path],
    engine_version: str = "cogep-symbolic-1.1",
) -> None:
    PORTS.rule_engine = rule_engine
    PORTS.knowledge_loader = knowledge_loader
    PORTS.knowledge_files = list(knowledge_files)
    PORTS.engine_version = engine_version


def knowledge_fingerprint() -> str:
    """Huella de la versión del conocimiento: reglas COGEP, feriados y umbrales."""

    digest = hashlib.sha256()
    for path in PORTS.knowledge_files:
        digest.update(path.name.encode("utf-8"))
        try:
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()
