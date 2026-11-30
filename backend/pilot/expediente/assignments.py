"""Fresh assignments from a local authoritative snapshot and versioned events.

This JSON adapter is a laboratory source, not a live SATJE connection.
Revocations survive reconciliation; unavailable sources never refresh grants.
"""
import hashlib,json
from datetime import datetime,timezone,timedelta
from pathlib import Path
from sqlalchemy import select,delete,text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from ..config import get_settings
from ..db import case_assignments,case_index,assignment_overrides,anchor_config
from ..errors import PilotError

def fresh_assignment():
    return case_assignments.c.confirmed_at >= datetime.now(timezone.utc)-timedelta(seconds=get_settings().assignment_max_age_seconds)

def apply_seed(conn,seed_file:Path,*,force=True):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301010)'))
    now=datetime.now(timezone.utc)
    last=conn.execute(select(anchor_config.c.value).where(anchor_config.c.key=='assignments:last_sync')).scalar()
    if not force and last and (now-datetime.fromisoformat(last)).total_seconds()<get_settings().assignment_reconcile_seconds:
        return 0
    raw=seed_file.read_bytes()
    rules=json.loads(raw)['rules']; revision=hashlib.sha256(raw).hexdigest()
    desired=set()
    for rule in rules:
        query=select(case_index.c.case_ref).order_by(case_index.c.case_number)
        if rule.get('process'): query=query.where(case_index.c.process_code==str(rule['process']))
        if not rule.get('all'): query=query.offset(int(rule.get('offset',0))).limit(int(rule.get('limit',10)))
        desired.update((rule['subject'],row[0]) for row in conn.execute(query))
    for override in conn.execute(select(assignment_overrides)).mappings():
        pair=(override['subject'],override['case_ref'])
        if override['active']: desired.add(pair)
        else: desired.discard(pair)
    existing={(r.subject,r.case_ref) for r in conn.execute(select(case_assignments.c.subject,case_assignments.c.case_ref))}
    for subject,case_ref in existing-desired:
        conn.execute(delete(case_assignments).where(case_assignments.c.subject==subject,case_assignments.c.case_ref==case_ref))
    for subject,case_ref in sorted(desired):
        if not conn.execute(select(case_index.c.case_ref).where(case_index.c.case_ref==case_ref)).first(): continue
        stmt=pg_insert(case_assignments).values(subject=subject,case_ref=case_ref,source='local-snapshot',confirmed_at=now,source_revision=revision)
        conn.execute(stmt.on_conflict_do_update(constraint='uq_assignment',set_={'confirmed_at':now,'source_revision':revision}))
    stmt=pg_insert(anchor_config).values(key='assignments:last_sync',value=now.isoformat())
    conn.execute(stmt.on_conflict_do_update(index_elements=[anchor_config.c.key],set_={'value':now.isoformat()}))
    return len(desired)

def assignment_decision(conn,subject,case_ref):
    row=conn.execute(select(case_assignments.c.confirmed_at).where(case_assignments.c.subject==subject,case_assignments.c.case_ref==case_ref)).first()
    if row is None: return False,'case_not_assigned'
    cutoff=datetime.now(timezone.utc)-timedelta(seconds=get_settings().assignment_max_age_seconds)
    if row.confirmed_at is None or row.confirmed_at<cutoff: return False,'assignment_stale'
    return True,''

def is_assigned(conn,subject,case_ref):
    return assignment_decision(conn,subject,case_ref)[0]

def assignment_event(conn,*,subject,case_ref,active,version,event_id):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301010)'))
    if not conn.execute(select(case_index.c.case_ref).where(case_index.c.case_ref==case_ref)).first():
        raise PilotError(404,'case_not_found','Causa no encontrada')
    same=conn.execute(select(assignment_overrides).where(assignment_overrides.c.event_id==event_id)).mappings().first()
    if same:
        if (same['subject'],same['case_ref'],same['active'],same['version'])!=(subject,case_ref,active,version):
            raise PilotError(409,'assignment_event_conflict','El evento ya corresponde a otro cambio')
        return {'applied':False,'version':version,'active':active}
    old=conn.execute(select(assignment_overrides).where(assignment_overrides.c.subject==subject,assignment_overrides.c.case_ref==case_ref)).mappings().first()
    if old and old['version']>=version: raise PilotError(409,'stale_assignment_event','La versión del evento no es posterior')
    now=datetime.now(timezone.utc)
    stmt=pg_insert(assignment_overrides).values(subject=subject,case_ref=case_ref,active=active,version=version,event_id=event_id,confirmed_at=now)
    conn.execute(stmt.on_conflict_do_update(index_elements=[assignment_overrides.c.subject,assignment_overrides.c.case_ref],
        set_={'active':active,'version':version,'event_id':event_id,'confirmed_at':now}))
    conn.execute(delete(case_assignments).where(case_assignments.c.subject==subject,case_assignments.c.case_ref==case_ref))
    if active: conn.execute(case_assignments.insert().values(subject=subject,case_ref=case_ref,source='local-event',confirmed_at=now,source_revision=event_id))
    from ..integrity.registry import append_record
    from ..security.alerts import pseudonym
    append_record(conn,'assignment_event','',{'case_ref':case_ref,'actor_ref':pseudonym(subject),
        'active':active,'version':version},event_id='assignment:'+event_id,source='assignments')
    return {'applied':True,'version':version,'active':active}
