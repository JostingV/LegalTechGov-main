"""Privileged, one-shot schema migration and grants, never run by runtime users."""
from sqlalchemy import text,select
from ..db import init_db,transaction,anchor_config
from .encryption import migrate_content

def main():
    init_db()
    with transaction() as conn:
        if not conn.execute(select(anchor_config.c.key).where(anchor_config.c.key=='security:encrypted-v1')).first():
            migrate_content(conn)
            conn.execute(anchor_config.insert().values(key='security:encrypted-v1',value='complete'))
        for schema in ['expediente','workflow','integrity','audit','opendata']:
            conn.execute(text(f'GRANT USAGE ON SCHEMA {schema} TO ltg_api,ltg_worker'))
            conn.execute(text(f'GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO ltg_api,ltg_worker'))
            conn.execute(text(f'GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO ltg_api,ltg_worker'))
        for schema in ['expediente','workflow','integrity','opendata']:
            conn.execute(text(f'GRANT INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {schema} TO ltg_api'))
        # Erasure leaves integrity tombstones; no runtime path needs DELETE here.
        conn.execute(text('REVOKE DELETE ON ALL TABLES IN SCHEMA integrity FROM ltg_api'))
        conn.execute(text('REVOKE DELETE ON ALL TABLES IN SCHEMA opendata FROM ltg_api'))
        conn.execute(text('REVOKE ALL ON ALL TABLES IN SCHEMA opendata FROM ltg_worker'))
        conn.execute(text('REVOKE USAGE ON SCHEMA opendata FROM ltg_worker'))
        conn.execute(text('REVOKE ALL ON workflow.runs,workflow.review_batches,workflow.review_items,workflow.schedules FROM ltg_worker'))
        conn.execute(text('GRANT INSERT ON audit.access_log TO ltg_api'))
        conn.execute(text('GRANT INSERT,UPDATE ON audit.security_alerts TO ltg_api,ltg_worker'))
        conn.execute(text('GRANT INSERT ON audit.checkpoints TO ltg_worker'))
        conn.execute(text('GRANT INSERT,UPDATE ON ALL TABLES IN SCHEMA integrity TO ltg_worker'))
        conn.execute(text('GRANT INSERT,UPDATE,DELETE ON expediente.case_assignments TO ltg_worker'))
    print('Security migration, encrypted content and runtime grants ready')

if __name__=='__main__':main()
