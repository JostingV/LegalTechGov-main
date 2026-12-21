"""Configuración del piloto, leída de variables de entorno. Los secretos no tienen valor por defecto."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote


class ConfigurationError(RuntimeError):
    """Falta una variable obligatoria: el servicio no arranca con una configuración insegura."""


def _env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise ConfigurationError(f"Variable de entorno obligatoria no definida: {name}")
    return value or ""


@dataclass(frozen=True)
class Settings:
    database_url: str
    app_public_url: str
    oidc_issuer: str              # URL pública de Keycloak (la que ve el navegador)
    oidc_internal_base: str       # URL de Keycloak dentro de la red de contenedores
    oidc_client_id: str
    oidc_client_secret: str
    oidc_audience: str
    case_pseudonym_key: str
    tls_ca_file: str
    fabric_gateway_url: str
    fabric_token_file: str
    data_dir: Path
    workflow_dir: Path
    cases_dir: Path
    assignments_file: Path
    anchor_interval_seconds: int = 15        # cada cuánto se cierra y ancla un lote
    audit_checkpoint_seconds: int = 300      # cada cuánto se ancla el último hash de la bitácora
    session_idle_seconds: int = 900
    session_max_seconds: int = 28800
    opendata_min_group: int = 3              # grupos más pequeños no se publican (anonimato)

    @property
    def secure_cookies(self) -> bool:
        return self.app_public_url.startswith("https://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir = Path(_env("DATA_DIR", "/data"))
    url = _env("DATABASE_URL")
    if not url:
        url = "postgresql+psycopg://{u}:{p}@{h}:5432/{d}".format(
            u=quote(_env("DB_USER", "legaltech")), p=quote(_env("DB_PASSWORD", required=True), safe=""),
            h=_env("DB_HOST", "postgres"), d=_env("DB_NAME", "legaltechgov"))
    secret = _env("OIDC_CLIENT_SECRET", required=True)
    pseudonym = _env("CASE_PSEUDONYM_KEY", required=True)
    if len(secret) < 16 or len(pseudonym) < 16:
        raise ConfigurationError("OIDC_CLIENT_SECRET y CASE_PSEUDONYM_KEY deben tener al menos 16 caracteres")
    return Settings(
        database_url=url,
        app_public_url=_env("APP_PUBLIC_URL", "https://localhost:8443").rstrip("/"),
        oidc_issuer=_env("OIDC_ISSUER", required=True).rstrip("/"),
        oidc_internal_base=_env("OIDC_INTERNAL_BASE", required=True).rstrip("/"),
        oidc_client_id=_env("OIDC_CLIENT_ID", "legaltech-portal"),
        oidc_client_secret=secret,
        oidc_audience=_env("OIDC_AUDIENCE", "legaltech-api"),
        case_pseudonym_key=pseudonym,
        tls_ca_file=_env("TLS_CA_FILE", "/certs/ca.crt"),
        fabric_gateway_url=_env("FABRIC_GATEWAY_URL", "https://fabric-gateway:8443").rstrip("/"),
        fabric_token_file=_env("FABRIC_TOKEN_FILE", "/certs/fabric.token"),
        data_dir=data_dir,
        workflow_dir=Path(_env("WORKFLOW_DIR", "/workflow")),
        cases_dir=Path(_env("CASES_DIR", str(data_dir / "LegalCase"))),
        assignments_file=Path(_env("ASSIGNMENTS_FILE", "/app/seed/case_assignments.json")),
        anchor_interval_seconds=max(5, int(_env("ANCHOR_INTERVAL_SECONDS", "15"))),
        audit_checkpoint_seconds=max(30, int(_env("AUDIT_CHECKPOINT_SECONDS", "300"))),
        session_idle_seconds=int(_env("SESSION_IDLE_SECONDS", "900")),
        session_max_seconds=int(_env("SESSION_MAX_SECONDS", "28800")),
        opendata_min_group=max(2, int(_env("OPENDATA_MIN_GROUP", "3"))),
    )
