"""Configuración por entorno (12-factor). Los secretos nunca tienen valor por defecto."""

from __future__ import annotations

import os
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


class ConfigurationError(RuntimeError):
    """Falta una variable obligatoria: el servicio no debe arrancar inseguro."""


def _env(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.getenv(name)
    if value is None and os.getenv('SECRETS_FILE'):
        value=json.loads(Path(os.environ['SECRETS_FILE']).read_text()).get(name)
    if value is None: value=default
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
    anchor_backend: str = "besu"
    fabric_gateway_url: str = "https://fabric-gateway:8443"
    blockchain_tls_ca: str = "/trust/ca.crt"
    blockchain_token_file: str = "/trust/token"
    witness_url: str = ""
    witness_public_key_file: str = "/trust/witness.pub"
    witness_tls_ca: str = "/trust/ca.crt"
    witness_token_file: str = "/trust/witness.token"
    witness_independent: bool = False
    integrity_verify_interval_seconds: int = 300
    integrity_verify_batch_size: int = 100
    witness_publish_interval_seconds: int = 30
    retention_days_json: str = "{}"
    assignment_max_age_seconds: int = 300
    assignment_reconcile_seconds: int = 60
    session_idle_seconds: int = 900
    session_max_seconds: int = 28800
    token_max_lifetime_seconds: int = 300
    oidc_introspection: bool = False
    service_tls_ca: str = ""
    service_tls_cert: str = ""
    service_tls_key: str = ""
    database_bootstrap: bool = True
    database_tls: bool = False
    security_alert_threshold: int = 5
    security_alert_window_seconds: int = 300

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
    assignment_age=int(_env('ASSIGNMENT_MAX_AGE_SECONDS','300'))
    reconcile=int(_env('ASSIGNMENT_RECONCILE_SECONDS','60'))
    if not 0 < reconcile < assignment_age:
        raise ConfigurationError('La conciliación debe ser positiva y menor que la antigüedad máxima de asignación')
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
        anchor_backend=_env("ANCHOR_BACKEND", "besu"),
        fabric_gateway_url=_env("FABRIC_GATEWAY_URL", "https://fabric-gateway:8443"),
        blockchain_tls_ca=_env("BLOCKCHAIN_TLS_CA", "/trust/ca.crt"),
        blockchain_token_file=_env("BLOCKCHAIN_TOKEN_FILE", "/trust/token"),
        witness_url=_env("WITNESS_URL", ""),
        witness_public_key_file=_env("WITNESS_PUBLIC_KEY_FILE", "/trust/witness.pub"),
        witness_tls_ca=_env("WITNESS_TLS_CA", "/trust/ca.crt"),
        witness_token_file=_env("WITNESS_TOKEN_FILE", "/trust/witness.token"),
        witness_independent=_env("WITNESS_INDEPENDENT", "0") == "1",
        integrity_verify_interval_seconds=max(10,int(_env("INTEGRITY_VERIFY_INTERVAL_SECONDS", "300"))),
        integrity_verify_batch_size=max(1,int(_env("INTEGRITY_VERIFY_BATCH_SIZE", "100"))),
        witness_publish_interval_seconds=max(1,int(_env("WITNESS_PUBLISH_INTERVAL_SECONDS", "30"))),
        retention_days_json=_env("RETENTION_DAYS_JSON", "{}") or "{}",
        assignment_max_age_seconds=assignment_age,
        assignment_reconcile_seconds=reconcile,
        session_idle_seconds=int(_env('SESSION_IDLE_SECONDS','900')),
        session_max_seconds=int(_env('SESSION_MAX_SECONDS','28800')),
        token_max_lifetime_seconds=int(_env('TOKEN_MAX_LIFETIME_SECONDS','300')),
        oidc_introspection=_env('OIDC_INTROSPECTION','0')=='1',
        service_tls_ca=_env('SERVICE_TLS_CA'),
        service_tls_cert=_env('SERVICE_TLS_CERT'),
        service_tls_key=_env('SERVICE_TLS_KEY'),
        database_bootstrap=_env('DATABASE_BOOTSTRAP','1')=='1',
        database_tls=_env('DATABASE_TLS','0')=='1',
        security_alert_threshold=max(2,int(_env('SECURITY_ALERT_THRESHOLD','5'))),
        security_alert_window_seconds=max(10,int(_env('SECURITY_ALERT_WINDOW_SECONDS','300'))),
    )
