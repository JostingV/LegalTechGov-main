"""Authorized erasure of pilot-owned data; immutable hashes/proofs remain.

Modules acknowledge in one SQL transaction in the modular pilot. Originals in
the read-only source are outside this deletion boundary and are never removed.
"""
from datetime import datetime, timezone
from sqlalchemy import select, delete, update, text
from ..db import (records, evaluations, reviews, case_index, case_assignments, suppression_orders,
                  suppression_marks, workflow_runs, review_items, open_datasets)
from ..errors import PilotError
from .registry import append_record

ALLOWED_TYPES={'workflow_evaluation','human_review','document_observation','synthetic_test',
               'workflow_run_requested','workflow_step','workflow_run_failure','workflow_run_cancelled'}

def preview(conn, record_ids):
    requested=list(dict.fromkeys(record_ids))
    rows=conn.execute(select(records).where(records.c.id.in_(requested))).mappings().all()
    if len(rows)!=len(requested):
        raise PilotError(404,'record_not_found','Uno de los registros no existe')
    if any(r['record_type'] not in ALLOWED_TYPES for r in rows):
        raise PilotError(422,'unsupported_suppression','La orden contiene registros fuera del alcance de supresión')
    subjects={r['subject_ref'] for r in rows if r['subject_ref']}
    related=conn.execute(select(records).where(records.c.subject_ref.in_(subjects),records.c.suppressed.is_(False))).mappings().all() if subjects else []
    if any(r['record_type'] not in ALLOWED_TYPES for r in related):
        raise PilotError(409,'suppression_scope_conflict','La causa tiene registros que requieren otro tratamiento')
    ids=sorted({r['id'] for r in rows+related if not r['suppressed']})
    return {'record_ids':ids,'record_count':len(ids),'subject_refs':sorted(subjects),
            'scope':'PILOT_LOCAL_COPIES','source_files_deleted':False,
            'effect':'Elimina los resultados y revisiones locales de las causas afectadas e impide reingestarlas; conserva huellas y pruebas.'}

def suppress(conn, *, order_id, record_ids, approved_record_ids):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301020)'))
    conn.execute(text('SELECT pg_advisory_xact_lock(7301010)'))
    conn.execute(text('SELECT pg_advisory_xact_lock(7301008)'))
    old=conn.execute(select(suppression_orders).where(suppression_orders.c.id==order_id)).mappings().first()
    if old:
        if sorted(old['record_ids']) != sorted(approved_record_ids):
            raise PilotError(409,'suppression_order_conflict','La orden ya corresponde a otros registros')
        return {'order_id':old['id'],'status':old['status'],'record_count':len(old['record_ids']),
                'confirmations':old['confirmations'],'audit_record_id':old['audit_record_id']}
    scope=preview(conn,record_ids)
    if scope['record_ids'] != sorted(set(approved_record_ids)):
        raise PilotError(409,'suppression_scope_changed','El alcance cambió; vuelva a obtener la vista previa')
    if not scope['record_ids']:
        raise PilotError(409,'already_suppressed','No quedan registros activos en la orden')
    subjects=scope['subject_refs']
    # Serialize with writers by each subject, preventing a concurrent re-ingestion.
    for subject in subjects:
        conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:s,0))'),{'s':subject})
    scope_after=preview(conn,record_ids)
    if scope_after['record_ids']!=scope['record_ids']:
        raise PilotError(409,'suppression_scope_changed','El alcance cambió; vuelva a obtener la vista previa')
    for subject in subjects:
        conn.execute(suppression_marks.insert().values(subject_ref=subject,order_id=order_id))
    ids=scope['record_ids']
    evaluation_ids=select(evaluations.c.id).where(evaluations.c.case_ref.in_(subjects))
    conn.execute(delete(review_items).where(review_items.c.case_ref.in_(subjects)))
    conn.execute(delete(workflow_runs).where(workflow_runs.c.case_ref.in_(subjects)))
    withdrawn = 0
    for dataset in conn.execute(select(open_datasets).with_for_update()).mappings().all():
        remaining = [p for p in dataset['provenance'] if p['case_ref'] not in subjects]
        if len(remaining) == len(dataset['provenance']):
            continue
        conn.execute(update(open_datasets).where(open_datasets.c.id == dataset['id']).values(
            status='WITHDRAWN', withdrawn_at=datetime.now(timezone.utc), provenance=remaining, data=[]))
        append_record(conn, 'opendata_withdrawn', '',
            {'dataset_id': dataset['id'], 'reason': 'SOURCE_SUPPRESSION', 'order_id': order_id},
            event_id='dataset-suppression:' + order_id + ':' + dataset['id'], source='opendata')
        withdrawn += 1
    conn.execute(delete(reviews).where(reviews.c.evaluation_id.in_(evaluation_ids)))
    conn.execute(delete(evaluations).where(evaluations.c.case_ref.in_(subjects)))
    conn.execute(delete(case_assignments).where(case_assignments.c.case_ref.in_(subjects)))
    conn.execute(delete(case_index).where(case_index.c.case_ref.in_(subjects)))
    conn.execute(update(records).where(records.c.id.in_(ids)).values(payload={},salt='',subject_ref='',
        suppressed=True,suppressed_at=datetime.now(timezone.utc),suppression_order_id=order_id))
    confirmations={'expediente':'LOCAL_INDEX_ERASED_REINGESTION_BLOCKED','workflow':'RESULTS_AND_REVIEWS_ERASED',
                   'integrity':'CONTENT_AND_SALTS_ERASED','external_source':'READ_ONLY_NOT_MODIFIED'}
    confirmations['workflow_runs'] = 'CHECKPOINTS_AND_LOT_LINKS_ERASED'
    confirmations['opendata'] = {'withdrawn_datasets': withdrawn, 'source_links_erased': True,
                               'previous_downloads_recoverable': False}
    audit=append_record(conn,'suppression','',{'order_id':order_id,'confirmations':confirmations,
        'completed_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),'record_count':len(ids)},
        event_id='suppression:'+order_id,source='integrity',references=ids)
    conn.execute(suppression_orders.insert().values(id=order_id,status='COMPLETED',record_ids=ids,
        confirmations=confirmations,audit_record_id=audit['record_id']))
    return {'order_id':order_id,'status':'COMPLETED','record_count':len(ids),'confirmations':confirmations,
            'audit_record_id':audit['record_id']}
