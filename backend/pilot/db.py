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
from .security.encryption import ProtectedJSON,ProtectedText

SCHEMAS = ("expediente", "workflow", "integrity", "audit", "opendata")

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
    Column("confirmed_at", DateTime(timezone=True)),
    Column("source_revision", String(64)),
    UniqueConstraint("subject", "case_ref", name="uq_assignment"),
    schema="expediente",
)

assignment_overrides = Table(
    'assignment_overrides',metadata,
    Column('subject',String(120),primary_key=True),Column('case_ref',String(40),primary_key=True),
    Column('active',Boolean,nullable=False),Column('version',BigInteger,nullable=False),
    Column('event_id',String(36),nullable=False,unique=True),
    Column('confirmed_at',DateTime(timezone=True),server_default=func.now()),schema='expediente')

security_alerts = Table(
    'security_alerts',metadata,
    Column('id',String(36),primary_key=True),Column('dedup_key',String(100),nullable=False,unique=True),
    Column('kind',String(60),nullable=False),Column('severity',String(16),nullable=False),
    Column('subject_ref',String(64),nullable=False),Column('detail',JSON,nullable=False),
    Column('created_at',DateTime(timezone=True),server_default=func.now()),
    Column('acknowledged_at',DateTime(timezone=True)),Column('acknowledged_by',String(64)),
    Column('integrity_record_id',String(36)),schema='audit')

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
    Column("summary", ProtectedJSON('evaluation.summary'), nullable=False),
    Column("rule_results", ProtectedJSON('evaluation.rules'), nullable=False),
    Column("mapping", ProtectedJSON('evaluation.mapping'), nullable=False),
    Column("xai", ProtectedJSON('evaluation.xai'), nullable=False),
    Column("agent_trace", ProtectedJSON('evaluation.trace'), nullable=False),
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
    Column("comment", ProtectedText('review.comment'), nullable=False, default=""),
    Column("rule_decisions", ProtectedJSON('review.rules'), nullable=False),
    Column("integrity_record_id", String(36)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    schema="workflow",
)

workflow_runs = Table(
    'runs', metadata,
    Column('id', String(36), primary_key=True),
    Column('case_ref', String(40), nullable=False, index=True),
    Column('requested_by', String(120), nullable=False),
    Column('purpose', String(40), nullable=False),
    Column('idempotency_key', String(80), nullable=False),
    Column('batch_id', String(36), index=True),
    Column('status', String(24), nullable=False, default='QUEUED'),
    Column('priority', Integer, nullable=False, default=100),
    Column('step', Integer, nullable=False, default=0),
    Column('attempts', Integer, nullable=False, default=0),
    Column('checkpoint', ProtectedJSON('workflow.checkpoint'), nullable=False, default=dict),
    Column('trace', ProtectedJSON('workflow.trace'), nullable=False, default=list),
    Column('fingerprint', String(64)),
    Column('evaluation_id', String(36)),
    Column('error_code', String(80)),
    Column('available_at', DateTime(timezone=True), server_default=func.now()),
    Column('created_at', DateTime(timezone=True), server_default=func.now()),
    Column('updated_at', DateTime(timezone=True), server_default=func.now()),
    UniqueConstraint('requested_by', 'idempotency_key', name='uq_workflow_run_request'),
    schema='workflow')

review_batches = Table(
    'review_batches', metadata,
    Column('id', String(36), primary_key=True),
    Column('requested_by', String(120), nullable=False),
    Column('idempotency_key', String(80), nullable=False),
    Column('criteria', ProtectedJSON('workflow.criteria'), nullable=False),
    Column('reason', ProtectedText('workflow.reason'), nullable=False),
    Column('rule_version', String(64), nullable=False),
    Column('integrity_record_id', String(36), nullable=False),
    Column('created_at', DateTime(timezone=True), server_default=func.now()),
    UniqueConstraint('requested_by', 'idempotency_key', name='uq_review_batch_request'), schema='workflow')

review_items = Table(
    'review_items', metadata,
    Column('id', String(36), primary_key=True),  # random, different for every case/batch
    Column('batch_id', String(36), nullable=False, index=True),
    Column('case_ref', String(40), nullable=False),
    Column('run_id', String(36), nullable=False),
    Column('random_selection', Boolean, nullable=False),
    UniqueConstraint('batch_id', 'case_ref', name='uq_review_batch_case'), schema='workflow')

workflow_schedules = Table(
    'schedules', metadata,
    Column('id', String(36), primary_key=True),
    Column('requested_by', String(120), nullable=False),
    Column('criteria', ProtectedJSON('workflow.schedule'), nullable=False),
    Column('reason', ProtectedText('workflow.schedule_reason'), nullable=False),
    Column('interval_days', Integer, nullable=False, default=14),
    Column('enabled', Boolean, nullable=False, default=True),
    Column('next_run_at', DateTime(timezone=True), nullable=False),
    Column('last_batch_id', String(36)),
    Column('last_error', String(80)), schema='workflow')

open_datasets = Table(
    'datasets', metadata,
    Column('id', String(36), primary_key=True),
    Column('version', Integer, nullable=False, unique=True),
    Column('status', String(24), nullable=False),
    Column('created_by', String(120), nullable=False),
    Column('idempotency_key', String(80), nullable=False),
    Column('reviewed_by', String(120)),
    Column('review_reason', ProtectedText('opendata.reason')),
    Column('provenance', ProtectedJSON('opendata.provenance'), nullable=False),
    Column('data', JSON, nullable=False),  # strictly allowlisted aggregate cells only
    Column('manifest', JSON, nullable=False),
    Column('content_hash', String(64), nullable=False),
    Column('prepared_record_id', String(36), nullable=False),
    Column('approval_record_id', String(36)),
    Column('publication_record_id', String(36)),
    Column('created_at', DateTime(timezone=True), server_default=func.now()),
    Column('published_at', DateTime(timezone=True)),
    Column('withdrawn_at', DateTime(timezone=True)),
    UniqueConstraint('created_by', 'idempotency_key', name='uq_dataset_request'), schema='opendata')

# ── integrity ───────────────────────────────────────────────────────────────
records = Table(
    "records",
    metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=True),
    Column("id", String(36), nullable=False, unique=True),
    Column("record_type", String(40), nullable=False),
    Column("subject_ref", String(64), nullable=False, default=""),
    Column("payload", ProtectedJSON('record.payload'), nullable=False),
    Column("salt", ProtectedText('record.salt'), nullable=False),
    Column("leaf_hash", String(64), nullable=False),
    Column("batch_id", String(36), index=True),
    Column("leaf_index", Integer),
    Column("suppressed", Boolean, nullable=False, default=False),
    Column("event_id", String(160), unique=True),
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Column("record_hash", String(64)),
    Column("inclusion_path", JSON),
    Column("last_verified_at", DateTime(timezone=True)),
    Column("verification_status", String(40)),
    Column("suppressed_at", DateTime(timezone=True)),
    Column("suppression_order_id", String(36)),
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
    Column("tx_hash", String(128)),
    Column("block_number", BigInteger),
    Column("chain_id", BigInteger),
    Column("contract_address", String(128)),
    Column("backend", String(20), nullable=False, server_default="besu"),
    Column("channel", String(64)),
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Column("closed_at", String(24)),
    Column("witness_status", String(24), nullable=False, server_default="PENDING"),
    Column("witness_receipt", JSON),
    Column("witness_attempts", Integer, nullable=False, server_default="0"),
    Column("witness_error", String(120)),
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

suppression_orders = Table(
    "suppression_orders", metadata,
    Column("id", String(36), primary_key=True),
    Column("status", String(24), nullable=False),
    Column("record_ids", JSON, nullable=False),
    Column("confirmations", JSON, nullable=False),
    Column("audit_record_id", String(36)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    schema="integrity",
)
suppression_marks = Table(
    "suppression_marks", metadata,
    Column("subject_ref", String(64), primary_key=True),
    Column("order_id", String(36), nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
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
    Column("entry_schema", Integer, nullable=False, server_default="1"),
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
    settings=get_settings()
    options={}
    if settings.database_tls:
        options={'sslmode':'verify-full','sslrootcert':settings.service_tls_ca,
                 'sslcert':__import__('os').getenv('DATABASE_TLS_CERT',settings.service_tls_cert),
                 'sslkey':__import__('os').getenv('DATABASE_TLS_KEY',settings.service_tls_key),
                 'ssl_min_protocol_version':'TLSv1.3'}
    return create_engine(settings.database_url,connect_args=options,pool_pre_ping=True,pool_recycle=60,pool_size=5,max_overflow=5)


def init_db(engine: Engine | None = None) -> None:
    engine = engine or get_engine()
    if not get_settings().database_bootstrap:
        with engine.connect() as conn: conn.execute(text('SELECT 1'))
        return
    with engine.begin() as conn:
        for schema in SCHEMAS:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    metadata.create_all(engine)
    from .integrity.migrations import migrate
    migrate(engine)
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE expediente.case_assignments ADD COLUMN IF NOT EXISTS confirmed_at timestamptz'))
        conn.execute(text('ALTER TABLE expediente.case_assignments ADD COLUMN IF NOT EXISTS source_revision varchar(64)'))
        conn.execute(text('ALTER TABLE integrity.records ALTER COLUMN salt TYPE text'))


@contextmanager
def transaction() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


@contextmanager
def read_only() -> Iterator[Connection]:
    with get_engine().connect() as conn:
        yield conn
