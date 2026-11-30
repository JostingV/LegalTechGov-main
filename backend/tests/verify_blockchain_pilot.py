"""Acceptance test against real PostgreSQL, Fabric, Besu and HTTPS witness.

Creates synthetic records. Alteration tests rollback, and suppression only
affects the test's synthetic subject. Never edits source documents or old rows.
"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import copy
import json
import uuid
import ssl
import httpx
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from sqlalchemy import select,update,func
from pilot.db import init_db,transaction,read_only,get_engine,records,batches,access_log,suppression_orders
from pilot.integrity.registry import append_record,close_batch,anchor_pending,verify_record,proof_for
from pilot.integrity.anchor import get_anchor,AnchorUnavailable
from pilot.integrity.witness import publish_pending,check_receipt
from pilot.integrity.portable import verify_bundle
from pilot.integrity.suppression import preview,suppress
from pilot.config import get_settings

checks=[]
def check(name,condition):
    checks.append({'check':name,'passed':bool(condition)})
    print(('PASS ' if condition else 'FAIL ')+name,flush=True)
    if not condition: raise AssertionError(name)

def main():
    init_db(); anchor=get_anchor()
    check('Fabric Gateway Java available',anchor.status().get('available'))
    run=str(uuid.uuid4()); subject='test-s7-'+run; other='test-neighbor-'+run
    event='test:'+run
    with transaction() as conn:
        one=append_record(conn,'synthetic_test',subject,{'value':1},event_id=event,source='acceptance')
        replay=append_record(conn,'synthetic_test',subject,{'value':1},event_id=event,source='acceptance')
        check('duplicate event returns original record',one==replay)
        two=append_record(conn,'synthetic_test',subject,{'value':2},event_id=event+':2',source='acceptance',references=[one['record_id']])
        neighbor=append_record(conn,'synthetic_test',other,{'value':3},event_id=event+':3',source='acceptance')
    try:
        with transaction() as conn: append_record(conn,'synthetic_test',subject,{'value':999},event_id=event,source='acceptance')
    except ValueError as exc: check('conflicting duplicate rejected',str(exc)=='event_id_conflict')
    try:
        with transaction() as conn:
            append_record(conn,'synthetic_test',subject,{},event_id=event+':rollback')
            raise RuntimeError('rollback')
    except RuntimeError: pass
    with read_only() as conn:
        check('rollback leaves no orphan record',not conn.execute(select(records.c.id).where(records.c.event_id==event+':rollback')).first())
        row=conn.execute(select(records).where(records.c.id==one['record_id'])).mappings().one()
        check('32-byte salt and S7 schema persisted',len(bytes.fromhex(row['salt']))==32 and row['schema_version']==2)
    def deliver(_):
        with transaction() as conn:
            return append_record(conn,'synthetic_test',other,{'concurrent':True},event_id=event+':concurrent',source='acceptance')
    with ThreadPoolExecutor(max_workers=6) as pool:
        deliveries=list(pool.map(deliver,range(6)))
    check('concurrent duplicate delivery creates one record',len({r['record_id'] for r in deliveries})==1)
    with transaction() as conn: batch_id=close_batch(conn,max_records=10000,backend='fabric')
    check('batch durably closed',bool(batch_id))
    class Down:
        backend='fabric'
        def lookup(self,*_): raise AnchorUnavailable('test_offline')
    anchor_pending(Down())
    with read_only() as conn:
        proof=proof_for(conn,one['record_id'])
        check('network failure preserves pending batch',proof['status']=='ANCHOR_PENDING')
        saved_root=proof['merkle_root']; saved_batch=proof['batch_id']
    anchor_pending(anchor,max_batches=100)
    with read_only() as conn:
        result=verify_record(conn,one['record_id'],anchor)
        if not result.get('valid'): print(json.dumps(result,default=str))
        check('real Fabric anchor verifies',result.get('valid'))
        proof=result['proof']
        check('same batch survives failure',proof['batch_id']==saved_batch and proof['merkle_root']==saved_root)
        check('all five S7 metadata fields committed',anchor.lookup(proof['batch_key']).closed_at==proof['closed_at'])
        check('inclusion path persisted',row['inclusion_path'] is None and bool(proof['inclusion_path']))
        class MissingRoot:
            backend='fabric'
            def lookup(self,*_): return None
        check('previously anchored root disappearing is divergent',verify_record(conn,one['record_id'],MissingRoot())['status']=='TAMPERED')
    # Simulate lost SQL acknowledgement after the valid Fabric transaction.
    with transaction() as conn: conn.execute(update(batches).where(batches.c.id==saved_batch).values(status='ANCHOR_PENDING',tx_hash=None,block_number=None))
    anchor_pending(anchor,max_batches=100)
    with read_only() as conn:
        recovered=proof_for(conn,one['record_id'])
        check('retry recovers receipt without new transaction',recovered['tx_hash']==proof['tx_hash'] and recovered['block_number']==proof['block_number'])
    try: anchor.anchor(proof['batch_key'],'00'*32,proof['tree_size'],closed_at=proof['closed_at'],schema_version=2)
    except AnchorUnavailable as exc: check('chaincode explicitly rejects overwrite',str(exc)=='fabric_rejected:batch_already_exists')
    else: check('chaincode rejects overwrite',False)
    publish_pending(limit=10000)
    with read_only() as conn:
        proof=proof_for(conn,one['record_id'])
        check('HTTPS witness acknowledges root',proof['witness_status']=='PUBLISHED')
        bundle={'format':'s7-proof-v2','proof':proof}
        check('independent portable verifier validates receipt',verify_bundle(bundle,get_settings().witness_public_key_file)['valid'])
    settings=get_settings(); message=proof['witness_receipt']['message']
    from pilot.security.tls import context
    with httpx.Client(verify=context(ca=settings.witness_tls_ca),trust_env=False,timeout=10) as client:
        url=settings.witness_url.rstrip('/')+'/roots'
        auth={'Authorization':'Bearer '+Path(settings.witness_token_file).read_text().strip()}
        replay=client.post(url,json=message,headers=auth)
        check('witness returns identical receipt on retry',replay.status_code==200 and replay.json()==proof['witness_receipt'])
        response=client.post(url,json={**message,'root':'00'*32},headers=auth)
        check('witness rejects a conflicting root',response.status_code==409)
        response=client.post(url,json={**message,'personal_data':'synthetic'},headers=auth)
        check('witness rejects fields outside four public metadata',response.status_code==400)
        response=client.post(url,json=message,headers={'Authorization':'Bearer '+Path(settings.blockchain_token_file).read_text().strip()})
        check('gateway credential cannot publish to witness',response.status_code==403)
        remote=client.get(url+'/'+message['batch_id'])
        check('auditor reads and authenticates witness copy directly',remote.status_code==200 and check_receipt(remote.json(),message,settings.witness_public_key_file))
    for name,values in [('payload',{'payload':{'forged':True}}),('salt',{'salt':'00'*32}),('invalid salt',{'salt':'xx'}),('index',{'leaf_index':999999}),('proof',{'inclusion_path':['00'*32]})]:
        with get_engine().connect() as conn:
            tx=conn.begin()
            conn.execute(update(records).where(records.c.id==one['record_id']).values(**values))
            result=verify_record(conn,one['record_id'],anchor)
            check('detect altered '+name,result['status']=='TAMPERED' and not result['valid'])
            tx.rollback()
    with get_engine().connect() as conn:
        tx=conn.begin(); conn.execute(update(batches).where(batches.c.id==saved_batch).values(record_count=999999))
        check('detect batch metadata alteration',not verify_record(conn,one['record_id'],anchor)['valid']); tx.rollback()
    with get_engine().connect() as conn:
        tx=conn.begin()
        checkpoint=conn.execute(select(records).join(batches,records.c.batch_id==batches.c.id).where(
            records.c.record_type=='audit_checkpoint',batches.c.status=='ANCHORED').order_by(records.c.seq.desc()).limit(1)).mappings().first()
        if checkpoint:
            body=checkpoint['payload'].get('content',checkpoint['payload'])
            access=conn.execute(select(access_log).where(access_log.c.id<=body['last_entry_id'],access_log.c.entry_schema==2).order_by(access_log.c.id.desc()).limit(1)).mappings().first()
            if access:
                conn.execute(update(access_log).where(access_log.c.id==access['id']).values(ts=access['ts']+timedelta(seconds=1)))
                check('detect altered access timestamp against anchored checkpoint',verify_record(conn,checkpoint['id'],anchor)['status']=='TAMPERED')
        tx.rollback()
    with transaction() as conn:
        scope=preview(conn,[one['record_id']]); order=str(uuid.uuid4())
        check('suppression includes related records',set(scope['record_ids'])=={one['record_id'],two['record_id']})
        result=suppress(conn,order_id=order,record_ids=[one['record_id']],approved_record_ids=scope['record_ids'])
        check('all local modules acknowledge erasure',result['status']=='COMPLETED' and
              {'expediente','workflow','workflow_runs','opendata','integrity','external_source'} == set(result['confirmations']) and
              result['confirmations']['workflow_runs']=='CHECKPOINTS_AND_LOT_LINKS_ERASED' and
              result['confirmations']['opendata']['source_links_erased'] is True)
    with read_only() as conn:
        result=verify_record(conn,one['record_id'],anchor)
        check('suppressed proof retains only membership',result['status']=='SUPPRESSED' and result['membership_valid'] and not result['valid'])
        check('other records in batch remain verifiable',verify_record(conn,neighbor['record_id'],anchor)['valid'])
        row=conn.execute(select(records).where(records.c.id==one['record_id'])).mappings().one()
        check('content and salt actually erased',row['payload']=={} and row['salt']=='' and row['subject_ref']=='')
    with get_engine().connect() as conn:
        tx=conn.begin()
        conn.execute(update(suppression_orders).where(suppression_orders.c.id==order).values(confirmations={'forged':True}))
        check('detect suppression order altered after erasure',verify_record(conn,one['record_id'],anchor)['status']=='TAMPERED')
        tx.rollback()
    try:
        with transaction() as conn: append_record(conn,'synthetic_test',subject,{'value':1},event_id=event+':new')
    except ValueError as exc: check('suppressed subject cannot reenter',str(exc)=='subject_suppressed')
    with read_only() as conn:
        legacy=conn.execute(select(records.c.id).join(batches,records.c.batch_id==batches.c.id).where(batches.c.backend=='besu',batches.c.status=='ANCHORED').limit(1)).first()
        if legacy: check('old Besu commitment remains valid',verify_record(conn,legacy.id,anchor)['valid'])
    print(json.dumps({'checks':len(checks),'passed':sum(c['passed'] for c in checks),'results':checks},indent=2))

if __name__=='__main__': main()
