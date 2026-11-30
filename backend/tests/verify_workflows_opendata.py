"""Real PostgreSQL/Fabric acceptance using isolated synthetic cases in /tmp.

Does not review, publish, edit, or suppress actual judicial cases. Synthetic
releases are withdrawn and fixture case data erased in finally. Queue dates are
in the future so the live app executor cannot consume these temporary sources.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import copy
import json
import tempfile
import time
import uuid
from contextlib import ExitStack
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select, update, delete, text
import main as application  # configure the real COGEP ports
from integration import sha256_hex
from pilot.db import (transaction, read_only, get_engine, case_index, case_assignments, workflow_runs,
                      review_items, review_batches, workflow_schedules, evaluations, records, open_datasets,
                      batches as anchor_batches)
from pilot.workflow import runtime, batches
from pilot.workflow.service import get_evaluation, review_evaluation
from pilot.workflow.ports import PORTS
from pilot.expediente.source import CaseRepository
from pilot.opendata import service as od
from pilot.integrity.registry import close_batch, anchor_pending, verify_record
from pilot.integrity.anchor import get_anchor
from pilot.integrity.witness import publish_pending
from pilot.opendata.verify import verify_download
from pilot.config import get_settings
from pilot.integrity.suppression import preview, suppress
from pilot.errors import PilotError

checks=[]
def check(name, value):
    checks.append({'check':name,'passed':bool(value)})
    print(('PASS ' if value else 'FAIL ')+name,flush=True)
    if not value: raise AssertionError(name)

def rejects(name, code, action):
    try: action()
    except PilotError as exc: check(name,exc.code==code)
    else: check(name,False)

def anchored():
    with transaction() as conn: close_batch(conn,max_records=10000,backend='fabric')
    for _ in range(20):
        anchor_pending(get_anchor(),max_batches=100)
        with read_only() as conn:
            if not conn.execute(select(anchor_batches.c.id).where(anchor_batches.c.status=='ANCHOR_PENDING')).first():
                publish_pending(force=True)
                return
        time.sleep(1)
    raise AssertionError('Fabric anchoring did not settle')


def main():
    suffix=uuid.uuid4().hex
    subject='test-workflow-'+suffix[:12]
    clock=[datetime.now(timezone.utc)+timedelta(days=1)]
    refs=[]; run_ids=[]; batch_ids=[]; dataset_ids=[]; schedule_ids=[]
    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        root=Path(directory); repo=CaseRepository(root)
        stack.enter_context(patch.object(runtime,'CaseRepository',return_value=repo))
        stack.enter_context(patch.object(batches,'CaseRepository',return_value=repo))
        stack.enter_context(patch.object(od,'CaseRepository',return_value=repo))
        stack.enter_context(patch.object(PORTS,'cases_dir',root))
        stack.enter_context(patch.object(runtime,'now',side_effect=lambda:clock[0]))
        # Force the selection to this synthetic cohort only. No real approval is changed.
        valid_source=od.source_valid
        stack.enter_context(patch.object(od,'source_valid',side_effect=lambda conn,ev: ev['case_ref'] in refs and valid_source(conn,ev)))
        try:
            with transaction() as conn:
                for i in range(7):
                    ref='c-'+sha256_hex([suffix,i])[:24]; refs.append(ref)
                    number='SYNTHETIC-'+suffix[:8]+'-'+str(i)
                    raw={'juicio':number,'cabecera':{'Materia':'SYNTHETIC TEST','IdJudicatura':'TEST-UNIT'},
                        'actividades':[{'Secuencia':1,'FechaProvidencia':'2022-01-01T09:00:00',
                            'NombreProvidencia':'Actuación sintética sin datos personales','IdGrafoFlujoEstructura':'141-1'}]}
                    file=number+'.json'; (root/file).write_text(json.dumps(raw),encoding='utf-8')
                    conn.execute(case_index.insert().values(case_ref=ref,case_number=number,source_file=file,
                        process_code='141',matter='SYNTHETIC',action_type='TEST',activity_count=1))
                    conn.execute(case_assignments.insert().values(subject=subject,case_ref=ref,
                        source='acceptance-synthetic',confirmed_at=datetime.now(timezone.utc)))
            def enqueue(ref,key):
                with transaction() as conn:
                    result=runtime.enqueue(conn,case_ref=ref,requested_by=subject,purpose='AUDIT',key=key)
                    conn.execute(update(workflow_runs).where(workflow_runs.c.id==result['id']).values(available_at=clock[0]))
                    return result
            first=enqueue(refs[0],'fixture-first-'+suffix); run_ids.append(first['id'])
            with get_engine().connect() as owner:
                owner.execute(text('SELECT pg_advisory_lock(hashtextextended(:id,12))'),{'id':first['id']});owner.commit()
                try: check('second executor cannot claim an owned run',runtime.execute(first['id']) is False)
                finally:
                    owner.execute(text('SELECT pg_advisory_unlock(hashtextextended(:id,12))'),{'id':first['id']});owner.commit()
            replay=enqueue(refs[0],'fixture-first-'+suffix)
            check('durable request idempotency',first['id']==replay['id'])
            rejects('conflicting request rejected','idempotency_conflict',lambda:enqueue(refs[1],'fixture-first-'+suffix))
            # Concurrent retries of the submission have exactly one run.
            with ThreadPoolExecutor(max_workers=3) as pool:
                concurrent=list(pool.map(lambda _:enqueue(refs[0],'fixture-first-'+suffix)['id'],range(3)))
            check('concurrent duplicate requests create one run',len(set(concurrent))==1)
            runtime.execute(first['id'],step_budget=2)
            with read_only() as conn:
                saved=runtime.get_run(conn,first['id']); hashes=[e['output_hash'] for e in saved['trace']]
                check('two steps committed before simulated process loss',saved['step']==2 and saved['status']=='RUNNING')
                cipher=conn.execute(text('SELECT checkpoint::text FROM workflow.runs WHERE id=:id'),{'id':first['id']}).scalar()
                check('durable checkpoint encrypted at rest','ciphertext' in cipher and 'SYNTHETIC' not in cipher)
            runtime.execute(first['id'])
            with read_only() as conn:
                saved=runtime.get_run(conn,first['id'])
                check('resumed from checkpoint and reached human review',saved['step']==7 and saved['status']=='AWAITING_REVIEW')
                check('previous agent outputs preserved after resume',[e['output_hash'] for e in saved['trace'][:2]]==hashes)
                check('exactly one evaluation persisted',conn.execute(select(evaluations.c.id).where(evaluations.c.idempotency_key=='run:'+first['id'])).scalars().all()==[saved['evaluation_id']])
                check('all six steps have auditable events',len([e for e in saved['trace'] if e.get('integrity_record_id')])==6)
                ev_id=saved['evaluation_id']
            def review_self():
                with transaction() as conn: review_evaluation(conn,evaluation_id=ev_id,reviewer=subject,decision='CONFIRMED',comment='',rule_decisions={})
            rejects('human review separation of duties','separation_of_duties',review_self)
            with get_engine().connect() as conn:
                tx=conn.begin()
                conn.execute(update(evaluations).where(evaluations.c.id==ev_id).values(review_status='NOT_REQUIRED'))
                voluntary=review_evaluation(conn,evaluation_id=ev_id,reviewer='synthetic-independent-reviewer',
                    decision='CONFIRMED',comment='Synthetic optional review branch',rule_decisions={})
                check('results without mandatory review can be confirmed for publication',voluntary['review_status']=='CONFIRMED')
                rejects('voluntary review cannot be recorded twice','already_reviewed',lambda:review_evaluation(conn,
                    evaluation_id=ev_id,reviewer='synthetic-independent-reviewer',decision='CONFIRMED',comment='',rule_decisions={}))
                tx.rollback()
            with transaction() as conn:
                review_evaluation(conn,evaluation_id=ev_id,reviewer='synthetic-independent-reviewer',decision='CONFIRMED',comment='SYNTHETIC ACCEPTANCE ONLY',rule_decisions={})
                check('human decision completes durable run',runtime.get_run(conn,first['id'])['status']=='COMPLETED')
            # Transient failure commits no partial output and retries the failed agent.
            transient=enqueue(refs[1],'transient-'+suffix);run_ids.append(transient['id'])
            with patch.object(runtime.PIPELINE[2],'run',side_effect=RuntimeError('synthetic_failure')):
                runtime.execute(transient['id'])
            with read_only() as conn:
                saved=runtime.get_run(conn,transient['id'])
                check('failed agent leaves last good checkpoint and retry state',saved['step']==2 and saved['status']=='RETRY_WAIT')
            clock[0]+=timedelta(seconds=30)
            runtime.execute(transient['id'])
            with read_only() as conn:
                saved=runtime.get_run(conn,transient['id'])
                check('transient failure recovers without repeating completed steps',saved['step']==7 and saved['attempts']==2 and len(saved['trace'])==7)
            # Prepare enough independent synthetic cases for the k=5 threshold.
            for ref in refs[2:5]:
                run=enqueue(ref,'cohort-'+ref+suffix[:8]);run_ids.append(run['id']);runtime.execute(run['id'])
            with transaction() as conn:
                for run_id in run_ids[1:]:
                    row=runtime.get_run(conn,run_id)
                    review_evaluation(conn,evaluation_id=row['evaluation_id'],reviewer='synthetic-independent-reviewer',
                        decision='CONFIRMED',comment='SYNTHETIC ACCEPTANCE ONLY',rule_decisions={})
            # Cancellation and revoked assignment must survive delayed execution.
            cancelled=enqueue(refs[5],'cancel-'+suffix);run_ids.append(cancelled['id'])
            with transaction() as conn: runtime.cancel(conn,cancelled['id'])
            runtime.execute(cancelled['id'])
            with read_only() as conn: check('cancelled job never produces evaluation',runtime.get_run(conn,cancelled['id'])['evaluation_id'] is None)
            revoked=enqueue(refs[6],'revoked-'+suffix);run_ids.append(revoked['id'])
            with transaction() as conn: conn.execute(delete(case_assignments).where(case_assignments.c.case_ref==refs[6]))
            runtime.execute(revoked['id'])
            with read_only() as conn: check('assignment rechecked when queued work starts',runtime.get_run(conn,revoked['id'])['error_code']=='assignment_expired')
            # New source version after enqueue must not be mixed into old work.
            changed=enqueue(refs[5],'changed-'+suffix);run_ids.append(changed['id'])
            path=root/('SYNTHETIC-'+suffix[:8]+'-5.json')
            original=path.read_text();path.write_text(original+' ')
            raw=json.loads(original);raw['actividades'][0]['NombreProvidencia']='Changed synthetic';path.write_text(json.dumps(raw))
            runtime.execute(changed['id']);path.write_text(original)
            with read_only() as conn: check('changed inputs fail closed',runtime.get_run(conn,changed['id'])['error_code']=='inputs_changed')
            # Neutral batch guardian and random IDs.
            before=None
            with read_only() as conn: before=conn.execute(select(records.c.id).where(records.c.record_type=='review_batch_rejected')).scalars().all()
            rejects('judge-directed lot rejected','neutral_criteria_required',lambda:batches.guarded_request({'criteria':{'judge':'synthetic'},'reason':'test request'},subject))
            with read_only() as conn: check('rejected lot leaves durable audit evidence',len(conn.execute(select(records.c.id).where(records.c.record_type=='review_batch_rejected')).all())==len(before)+1)
            body=batches.BatchRequest(reason='Synthetic sampling validation',criteria=batches.Criteria(size=3,random_percent=50))
            with read_only() as conn:
                check('unit criterion selects matching source unit',len(batches.eligible(conn,subject,batches.Criteria(kind='UNIT',unit='TEST-UNIT')))==6)
                check('period criterion excludes outside dates',not batches.eligible(conn,subject,batches.Criteria(kind='PERIOD',start='2026-01-01',end='2026-12-31')))
            with transaction() as conn:
                lot=batches.create_batch(conn,subject=subject,body=body,key='batch-'+suffix);batch_ids.append(lot['batch_id'])
                conn.execute(update(workflow_runs).where(workflow_runs.c.batch_id==lot['batch_id']).values(available_at=clock[0]))
                duplicate=batches.create_batch(conn,subject=subject,body=body,key='batch-'+suffix)
                check('lot request idempotent',duplicate['batch_id']==lot['batch_id'])
                check('mandatory random fraction selected',sum(i['random_selection'] for i in lot['items'])>=2)
                serialized=json.dumps(lot)
                check('lot list has no judge or case link',all(ref not in serialized for ref in refs) and 'case_ref' not in serialized)
                check('random case identifiers unique',len({i['item_id'] for i in lot['items']})==3)
            # Scheduler persists next run and is idempotent on repeated ticks.
            schedule_id=str(uuid.uuid4());schedule_ids.append(schedule_id)
            with transaction() as conn:
                conn.execute(workflow_schedules.insert().values(id=schedule_id,requested_by=subject,criteria=body.criteria.model_dump(mode='json'),
                    reason=body.reason,interval_days=14,next_run_at=clock[0]))
            with patch.object(batches,'now',side_effect=lambda:clock[0]):
                batches.schedule_due();batches.schedule_due()
            with transaction() as conn:
                sch=conn.execute(select(workflow_schedules).where(workflow_schedules.c.id==schedule_id)).mappings().one()
                batch_ids.append(sch['last_batch_id'])
                conn.execute(update(workflow_runs).where(workflow_runs.c.batch_id==sch['last_batch_id']).values(available_at=clock[0]))
                check('scheduled lot created once and next interval saved',bool(sch['last_batch_id']) and sch['next_run_at']==clock[0]+timedelta(days=14))
            # Open Data end to end: preparation -> independent review -> anchoring -> publication.
            with transaction() as conn:
                data=od.prepare(conn,subject=subject,key='dataset-'+suffix);dataset_ids.append(data['id'])
                check('only aggregate allowlisted fields released',od.validate_public(data['data'],data['manifest']))
                check('five confirmed synthetic cases meet privacy threshold',sum(r['cases_rounded'] for r in data['data'])==5)
                check('preparation idempotent',od.prepare(conn,subject=subject,key='dataset-'+suffix)['id']==data['id'])
            def public_read():
                with read_only() as conn: od.public_dataset(conn,data['id'])
            rejects('draft cannot be downloaded publicly','dataset_not_found',public_read)
            def self_approve():
                with transaction() as conn: od.review(conn,dataset_id=data['id'],subject=subject,decision='APPROVED',reason='synthetic review')
            rejects('dataset self-approval blocked','separation_of_duties',self_approve)
            def publish_draft():
                with transaction() as conn: od.publish(conn,dataset_id=data['id'],subject='synthetic-approver')
            rejects('approval required before publication','approval_required',publish_draft)
            with transaction() as conn:
                od.review(conn,dataset_id=data['id'],subject='synthetic-approver',decision='APPROVED',reason='Synthetic disclosure review only')
                competing=od.prepare(conn,subject=subject,key='competing-'+suffix);dataset_ids.append(competing['id'])
                od.review(conn,dataset_id=competing['id'],subject='synthetic-approver',decision='APPROVED',reason='Synthetic concurrent candidate')
                rejected=od.prepare(conn,subject=subject,key='rejected-'+suffix);dataset_ids.append(rejected['id'])
                od.review(conn,dataset_id=rejected['id'],subject='synthetic-approver',decision='REJECTED',reason='Synthetic rejection path')
            def publish_rejected():
                with transaction() as conn: od.publish(conn,dataset_id=rejected['id'],subject='synthetic-approver')
            rejects('rejected candidate cannot publish','approval_required',publish_rejected)
            with get_engine().connect() as conn:
                tx=conn.begin()
                conn.execute(update(open_datasets).where(open_datasets.c.id==rejected['id']).values(status='APPROVED'))
                rejects('forged SQL approval rejected by recorded decision','approval_modified',
                        lambda:od.publish(conn,dataset_id=rejected['id'],subject='synthetic-approver'))
                tx.rollback()
            anchored()
            # The activity Merkle root alone does not cover the source header.
            source_path=root/('SYNTHETIC-'+suffix[:8]+'-0.json')
            original_source=source_path.read_text(encoding='utf-8')
            changed_source=json.loads(original_source)
            changed_source['cabecera']['Materia']='CHANGED SYNTHETIC HEADER'
            try:
                source_path.write_text(json.dumps(changed_source),encoding='utf-8')
                def publish_changed_source():
                    with transaction() as conn: od.publish(conn,dataset_id=data['id'],subject='synthetic-approver')
                rejects('header-only source change blocks publication','source_changed',publish_changed_source)
            finally:
                source_path.write_text(original_source,encoding='utf-8')
            with transaction() as conn: od.publish(conn,dataset_id=data['id'],subject='synthetic-approver')
            anchored()
            with read_only() as conn:
                row=od.public_dataset(conn,data['id'])
                proof=od.public_proof(conn,row)
                check('published data verified against real Fabric',proof['verification']['valid'])
                check('public JSON and CSV have no case IDs or reviewers',all(s not in od.distribution_bytes(row,'json').decode() for s in refs+[subject,'synthetic-approver']))
                check('publication event itself anchored',proof['publication_status']=='VERIFIED')
                download=json.loads(od.distribution_bytes(row,'json'))
                offline=verify_download(download,proof,get_settings().witness_public_key_file)
                check('download content verifiable offline with trusted witness key',offline['valid'])
                download['data'][0]['cases_rounded']+=5
                check('altered download rejected offline',not verify_download(download,proof,get_settings().witness_public_key_file)['valid'])
            def duplicate_cohort():
                with transaction() as conn: od.prepare(conn,subject=subject,key='second-'+suffix)
            rejects('overlapping repeated release prohibited','privacy_threshold',duplicate_cohort)
            def publish_competing():
                with transaction() as conn: od.publish(conn,dataset_id=competing['id'],subject='synthetic-approver')
            rejects('competing approved candidates cannot reuse a cohort','overlapping_release',publish_competing)
            # Tampering is attempted inside rollback-only transactions.
            with get_engine().connect() as conn:
                tx=conn.begin()
                conn.execute(update(open_datasets).where(open_datasets.c.id==data['id']).values(data=[{'judge':'private'}]))
                rejects('unexpected personal field blocks public download','dataset_modified',lambda:od.public_dataset(conn,data['id']))
                tx.rollback()
            with get_engine().connect() as conn:
                tx=conn.begin(); row=od.get_dataset(conn,data['id']); forged=copy.deepcopy(row['data']);forged[0]['cases_rounded']+=5
                conn.execute(update(open_datasets).where(open_datasets.c.id==data['id']).values(
                    data=forged,content_hash=od.checksum(forged,row['manifest'])))
                rejects('forged data and SQL hash still fail anchored commitment','dataset_modified',lambda:od.public_dataset(conn,data['id']))
                tx.rollback()
            # Source suppression also withdraws public statistics and clears durable checkpoints.
            with transaction() as conn:
                record_ids=conn.execute(select(records.c.id).where(records.c.subject_ref==refs[0],records.c.suppressed.is_(False))).scalars().all()
                scope=preview(conn,record_ids)
                result=suppress(conn,order_id=str(uuid.uuid4()),record_ids=record_ids,approved_record_ids=scope['record_ids'])
                check('erasure withdraws dependent releases',result['confirmations']['opendata']['withdrawn_datasets']>=1)
                check('erasure removes checkpoints and lot links',not conn.execute(select(workflow_runs.c.id).where(workflow_runs.c.case_ref==refs[0])).first() and not conn.execute(select(review_items.c.id).where(review_items.c.case_ref==refs[0])).first())
            rejects('withdrawn download returns gone','dataset_withdrawn',public_read)
        finally:
            # Suppress only this invocation's synthetic cases. Keep immutable proofs.
            with transaction() as conn:
                for ref in refs:
                    ids=conn.execute(select(records.c.id).where(records.c.subject_ref==ref,records.c.suppressed.is_(False))).scalars().all()
                    if ids:
                        scope=preview(conn,ids)
                        suppress(conn,order_id=str(uuid.uuid4()),record_ids=ids,approved_record_ids=scope['record_ids'])
                    else:
                        conn.execute(delete(case_assignments).where(case_assignments.c.case_ref==ref))
                        conn.execute(delete(case_index).where(case_index.c.case_ref==ref))
                conn.execute(delete(workflow_schedules).where(workflow_schedules.c.id.in_(schedule_ids)))
            check('synthetic publications not left public',cleanup_verified(dataset_ids))


def cleanup_verified(ids):
    with read_only() as conn:
        return all(od.get_dataset(conn,id)['status']=='WITHDRAWN' for id in ids)


if __name__=='__main__':
    completed=False
    try:
        main();completed=True
    finally:
        print('WORKFLOW_OPENDATA_REPORT='+json.dumps({'completed':completed,'checks':checks,
            'total':len(checks),'passed':sum(c['passed'] for c in checks),'scope':'SYNTHETIC_LOCAL_POSTGRES_FABRIC'},ensure_ascii=False))
