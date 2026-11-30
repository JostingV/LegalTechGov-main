"""Idempotent additive migration; existing commitments are never recomputed."""
from sqlalchemy import text

def migrate(engine):
    columns = {
        'records': {'event_id':'varchar(160)', 'schema_version':'integer NOT NULL DEFAULT 1',
                    'record_hash':'varchar(64)', 'inclusion_path':'json', 'last_verified_at':'timestamptz',
                    'verification_status':'varchar(40)', 'suppressed_at':'timestamptz', 'suppression_order_id':'varchar(36)'},
        'batches': {'backend':"varchar(20) NOT NULL DEFAULT 'besu'", 'channel':'varchar(64)',
                    'schema_version':'integer NOT NULL DEFAULT 1','closed_at':'varchar(24)',
                    'witness_status':"varchar(24) NOT NULL DEFAULT 'PENDING'",'witness_receipt':'json',
                    'witness_attempts':'integer NOT NULL DEFAULT 0','witness_error':'varchar(120)'},
    }
    with engine.begin() as conn:
        conn.execute(text('SELECT pg_advisory_xact_lock(7301009)'))
        for table, fields in columns.items():
            for name, sql_type in fields.items():
                conn.execute(text(f'ALTER TABLE integrity.{table} ADD COLUMN IF NOT EXISTS {name} {sql_type}'))
        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS uq_integrity_event ON integrity.records(event_id)'))
        conn.execute(text('ALTER TABLE integrity.batches ALTER COLUMN tx_hash TYPE varchar(128), ALTER COLUMN contract_address TYPE varchar(128)'))
        conn.execute(text('ALTER TABLE audit.access_log ADD COLUMN IF NOT EXISTS entry_schema integer NOT NULL DEFAULT 1'))
