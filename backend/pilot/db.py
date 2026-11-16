"""Persistencia del piloto: un esquema PostgreSQL por contexto acotado.

Regla de propiedad de datos: ninguna tabla tiene claves foráneas hacia el
esquema de otro módulo; las referencias entre contextos son identificadores
opacos. Así cada módulo puede extraerse como servicio sin rediseñar el modelo.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    func,
    text,
)
from sqlalchemy.engine import Connection, Engine

from .config import get_settings

SCHEMAS = ("expediente", "workflow", "integrity", "audit")

metadata = MetaData()

# ── expediente ──────────────────────────────────────────────────────────────
case_index = Table(
    "case_index",
    metadata,
    Column("case_ref", String(40), primary_key=True),          # pseudónimo opaco (HMAC)
    Column("case_number", String(32), nullable=False, unique=True),
    Column("source_file", String(200), nullable=False),
    Column("process_code", String(16), nullable=False, default=""),
    Column("matter", String(200), nullable=False, default=""),
    Column("action_type", String(200), nullable=False, default=""),
    Column("activity_count", Integer, nullable=False, default=0),
    Column("indexed_at", DateTime(timezone=True), server_default=func.now()),
    schema="expediente",
)

case_assignments = Table(
    "case_assignments",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("subject", String(120), nullable=False),            # preferred_username de Keycloak
    Column("case_ref", String(40), nullable=False),
    Column("source", String(40), nullable=False, default="seed"),
    Column("assigned_at", DateTime(timezone=True), server_default=func.now()),
    UniqueConstraint("subject", "case_ref", name="uq_assignment"),
    schema="expediente",
)

# ── workflow ────────────────────────────────────────────────────────────────
evaluations = Table(
    "evaluations",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("case_ref", String(40), nullable=False, index=True),
    Column("process_code", String(16), nullable=False),
    Column("status", String(24), nullable=False),
    Column("review_status", String(24), nullable=False, default="PENDING"),
    Column("purpose", String(40), nullable=False),
    Column("requested_by", String(120), nullable=False),
    Column("idempotency_key", String(80)),
    Column("engine_version", String(60), nullable=False),
    Column("kb_hash", String(64), nullable=False),
    Column("input_hash", String(64), nullable=False),
    Column("result_hash", String(64), nullable=False),
    Column("case_source_root", String(64), nullable=False),
    Column("summary", JSON, nullable=False),
    Column("rule_results", JSON, nullable=False),
    Column("mapping", JSON, nullable=False),
    Column("xai", JSON, nullable=False),
    Column("agent_trace", JSON, nullable=False),
    Column("integrity_record_id", String(36)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    UniqueConstraint("requested_by", "idempotency_key", name="uq_evaluation_idempotency"),
    schema="workflow",
)

reviews = Table(
    "reviews",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("evaluation_id", String(36), nullable=False, index=True),
    Column("reviewer", String(120), nullable=False),
    Column("decision", String(16), nullable=False),            # CONFIRMED | CORRECTED | REJECTED
    Column("comment", Text, nullable=False, default=""),
    Column("rule_decisions", JSON, nullable=False),
    Column("integrity_record_id", String(36)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    schema="workflow",
)

# ── integrity ───────────────────────────────────────────────────────────────
records = Table(
    "records",
    metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=True),
    Column("id", String(36), nullable=False, unique=True),
    Column("record_type", String(40), nullable=False),
    Column("subject_ref", String(64), nullable=False, default=""),
    Column("payload", JSON, nullable=False),                    # registro off-chain, sin PII
    Column("salt", String(64), nullable=False),
    Column("leaf_hash", String(64), nullable=False),
    Column("batch_id", String(36), index=True),
    Column("leaf_index", Integer),
    Column("suppressed", Boolean, nullable=False, default=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    schema="integrity",
)

batches = Table(
    "batches",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("batch_key", String(66), nullable=False, unique=True),   # bytes32 en cadena
    Column("merkle_root", String(64), nullable=False),
    Column("record_count", Integer, nullable=False),
    Column("status", String(20), nullable=False),                   # ANCHOR_PENDING | ANCHORED
    Column("attempts", Integer, nullable=False, default=0),
    Column("last_error", Text),
    Column("tx_hash", String(66)),
    Column("block_number", BigInteger),
    Column("chain_id", BigInteger),
    Column("contract_address", String(42)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Column("anchored_at", DateTime(timezone=True)),
    schema="integrity",
)

anchor_config = Table(
    "anchor_config",
    metadata,
    Column("key", String(60), primary_key=True),
    Column("value", Text, nullable=False),
    schema="integrity",
)

# ── audit ───────────────────────────────────────────────────────────────────
access_log = Table(
    "access_log",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), server_default=func.now()),
    Column("correlation_id", String(64), nullable=False),
    Column("subject", String(120), nullable=False),
    Column("roles", JSON, nullable=False),
    Column("method", String(10), nullable=False),
    Column("path", String(300), nullable=False),
    Column("permission", String(40), nullable=False, default=""),
    Column("case_ref", String(64), nullable=False, default=""),
    Column("decision", String(20), nullable=False),
    Column("reason", String(80), nullable=False, default=""),
    Column("status_code", Integer, nullable=False),
    Column("prev_hash", String(64), nullable=False),
    Column("entry_hash", String(64), nullable=False),
    schema="audit",
)

audit_checkpoints = Table(
    "checkpoints",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("last_entry_id", BigInteger, nullable=False),
    Column("last_entry_hash", String(64), nullable=False),
    Column("integrity_record_id", String(36), nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    schema="audit",
)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def init_db(engine: Engine | None = None) -> None:
    engine = engine or get_engine()
    with engine.begin() as conn:
        for schema in SCHEMAS:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    metadata.create_all(engine)


@contextmanager
def transaction() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


@contextmanager
def read_only() -> Iterator[Connection]:
    with get_engine().connect() as conn:
        yield conn
