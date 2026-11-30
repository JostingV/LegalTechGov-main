"""Read-only deployment inventory and privilege assertions; no fixture writes."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
from datetime import datetime, timezone
from sqlalchemy import select, func, text
from pilot.db import read_only, case_index, workflow_runs, open_datasets

with read_only() as conn:
    permissions = {
        'integrity_worker_cannot_read_private_workflows': not conn.execute(text(
            "SELECT bool_or(has_table_privilege('ltg_worker', name, 'SELECT')) "
            "FROM unnest(ARRAY['workflow.runs','workflow.review_batches',"
            "'workflow.review_items','workflow.schedules']) AS t(name)")).scalar(),
        'integrity_worker_cannot_read_opendata_provenance': not conn.execute(text(
            "SELECT has_table_privilege('ltg_worker','opendata.datasets','SELECT')")).scalar(),
        'api_cannot_delete_publication_history': not conn.execute(text(
            "SELECT has_table_privilege('ltg_api','opendata.datasets','DELETE')")).scalar(),
    }
    result = {'checked_at': datetime.now(timezone.utc).isoformat(), 'permissions': permissions,
        'indexed_cases': conn.execute(select(func.count()).select_from(case_index)).scalar(),
        'workflow_states': dict(conn.execute(select(workflow_runs.c.status, func.count())
            .group_by(workflow_runs.c.status)).all()),
        'public_datasets': conn.execute(select(func.count()).select_from(open_datasets)
            .where(open_datasets.c.status=='PUBLISHED')).scalar()}
    result['passed'] = all(permissions.values())
    if not result['passed']:
        result['table_privileges'] = [dict(r) for r in conn.execute(text(
            "SELECT c.relname, c.relowner::regrole::text AS owner, c.relacl::text AS acl "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='workflow' AND c.relname IN ('runs','review_items','review_batches','schedules')")).mappings()]
    print('DEPLOYMENT_REPORT=' + json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)
