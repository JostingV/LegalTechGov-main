"""Puertos del contexto WorkFlows y su configuración en la raíz de composición.

El motor de reglas COGEP (razonador simbólico de modulos/cogep/aplicacion/plazos.py) y su
calendario judicial se conectan aquí desde la raíz de composición (main.py). Así el orquestador
no importa el módulo COGEP y cada pieza puede sustituirse sin tocarlo.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol


class RuleEnginePort(Protocol):
    def __call__(self, case_data: dict[str, Any]) -> dict[str, Any]: ...


def _weekday_business_days(d1: datetime, d2: datetime) -> int:
    """Calendario mínimo (lunes a viernes) usado si no se configura el judicial."""
    from datetime import timedelta

    days, cursor = 0, d1.date()
    while cursor < d2.date():
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            days += 1
    return days


@dataclass
class WorkflowPorts:
    rule_engine: RuleEnginePort | None = None
    knowledge_loader: Callable[[], dict[str, Any]] | None = None
    knowledge_files: list[Path] = field(default_factory=list)
    engine_version: str = "cogep-symbolic-1.2"
    business_days: Callable[[datetime, datetime], int] = _weekday_business_days
    holidays: Callable[[], set] = set
    legal_source: Path | None = None
    cases_dir: Path | None = None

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
    engine_version: str = "cogep-symbolic-1.2",
    business_days: Callable[[datetime, datetime], int] | None = None,
    holidays: Callable[[], set] | None = None,
    legal_source: Path | None = None,
    cases_dir: Path | None = None,
) -> None:
    PORTS.rule_engine = rule_engine
    PORTS.knowledge_loader = knowledge_loader
    PORTS.knowledge_files = list(knowledge_files)
    PORTS.engine_version = engine_version
    PORTS.business_days = business_days or _weekday_business_days
    PORTS.holidays = holidays or set
    PORTS.legal_source = legal_source
    PORTS.cases_dir = cases_dir


def knowledge_fingerprint() -> str:
    """Huella de la versión del conocimiento: reglas COGEP, feriados, umbrales y texto legal."""

    digest = hashlib.sha256()
    files = list(PORTS.knowledge_files) + ([PORTS.legal_source] if PORTS.legal_source else [])
    for path in files:
        digest.update(path.name.encode("utf-8"))
        try:
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()


def implementation_fingerprint() -> str:
    """Incluye código de reglas/XAI y dependencias, sin secretos ni datos de causas."""
    root = Path(__file__).resolve().parents[3]
    modulos = root / "legaltechgov" / "modulos"
    paths = [root / "main.py", root / "requirements.txt", root / "legaltechgov" / "compartido" / "huellas.py"]
    for modulo in ("cogep", "workflow", "xai"):
        paths += sorted((modulos / modulo).rglob("*.py"))
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()
