"""Configuración por entorno (12-factor). Los secretos nunca tienen valor por defecto."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


class ConfigurationError(RuntimeError):
    """Falta una variable obligatoria: el servicio no debe arrancar inseguro."""


def _env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise ConfigurationError(f"Variable de entorno obligatoria no definida: {name}")
    return value or ""


def _secret(name: str, *, min_length: int = 32) -> str:
    value = _env(name, required=True)
    if len(value) < min_length:
        raise ConfigurationError(f"{name} debe tener al menos {min_length} caracteres")
    return value


@dataclass(frozen=True)
class Settings:
    environment: str
    zero_trust_mode: str
    database_url: str
    app_public_url: str
    allowed_origins: tuple[str, ...]
    session_cookie_secure: bool
    oidc_issuer: str
    oidc_internal_base: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_audience: str
    case_pseudonym_key: str
    open_data_pseudonym_key: str
    besu_rpc_url: str
    anchor_private_key: str
    data_dir: Path
    workflow_dir: Path
    cases_dir: Path
    assignments_file: Path
    batch_max_records: int
    batch_max_age_seconds: int
    worker_interval_seconds: int
    max_upload_bytes: int

    @property
    def oidc_public_base(self) -> str:
        return self.oidc_issuer

    @property
    def enforce(self) -> bool:
        return self.zero_trust_mode == "enforce"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    mode = _env("ZERO_TRUST_MODE", "enforce").strip().lower()
    if mode not in {"audit", "enforce"}:
        raise ConfigurationError("ZERO_TRUST_MODE debe ser 'audit' o 'enforce'")
    data_dir = Path(_env("DATA_DIR", "/data"))
    public_url = _env("APP_PUBLIC_URL", "http://localhost:8082").rstrip("/")
    origins = tuple(
        origin.strip().rstrip("/")
        for origin in _env("ALLOWED_ORIGINS", f"{public_url},http://127.0.0.1:8082").split(",")
        if origin.strip()
    )
    return Settings(
        environment=_env("ENVIRONMENT", "development"),
        zero_trust_mode=mode,
        database_url=_env("DATABASE_URL", required=True),
        app_public_url=public_url,
        allowed_origins=origins,
        session_cookie_secure=_env("SESSION_COOKIE_SECURE", "0") == "1",
        oidc_issuer=_env("OIDC_ISSUER", required=True).rstrip("/"),
        oidc_internal_base=_env("OIDC_INTERNAL_BASE", required=True).rstrip("/"),
        oidc_client_id=_env("OIDC_CLIENT_ID", "legaltech-portal"),
        oidc_client_secret=_secret("OIDC_CLIENT_SECRET"),
        oidc_audience=_env("OIDC_AUDIENCE", "legaltech-api"),
        case_pseudonym_key=_secret("CASE_PSEUDONYM_KEY"),
        open_data_pseudonym_key=_secret("OPEN_DATA_PSEUDONYM_KEY"),
        besu_rpc_url=_env("BESU_RPC_URL", "http://besu:8545"),
        anchor_private_key=_env("ANCHOR_PRIVATE_KEY", ""),
        data_dir=data_dir,
        workflow_dir=Path(_env("WORKFLOW_DIR", "/workflow")),
        cases_dir=Path(_env("CASES_DIR", str(data_dir / "LegalCase"))),
        assignments_file=Path(_env("ASSIGNMENTS_FILE", "/app/seed/case_assignments.json")),
        batch_max_records=int(_env("BATCH_MAX_RECORDS", "50")),
        batch_max_age_seconds=int(_env("BATCH_MAX_AGE_SECONDS", "20")),
        worker_interval_seconds=int(_env("WORKER_INTERVAL_SECONDS", "5")),
        max_upload_bytes=int(_env("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))),
    )
