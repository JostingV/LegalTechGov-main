"""Synthetic fixtures, outage recovery and small reproducible pilot benchmark."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import json,time,uuid,math
from sqlalchemy import select,update
from pilot.db import init_db,transaction,read_only,records,batches,get_engine
from pilot.integrity.registry import append_record,close_batch,anchor_pending,verify_record,proof_for,backfill_legacy_proofs
from pilot.integrity.anchor import get_anchor
from pilot.integrity.witness import publish_pending
from pilot.worker import verify_due

def new_record():
    with transaction() as conn:
        return append_record(conn,'synthetic_test','scenario-'+str(uuid.uuid4()),{'synthetic':True},source='acceptance')

def settle():
    with transaction() as conn: close_batch(conn,max_records=10000,backend='fabric')
    anchor_pending(get_anchor(),max_batches=100)
    publish_pending(limit=10000)

def main():
    init_db(); mode=sys.argv[1]
    if mode=='prepare':
        rec=new_record(); settle()
        return rec
    if mode=='down':
        rec=new_record(); settle()
        with read_only() as conn:
            proof=proof_for(conn,rec['record_id'])
        assert proof['status']=='ANCHOR_PENDING',proof
        assert proof['witness_status']=='PENDING',proof
        return {'record_id':rec['record_id'],'batch_id':proof['batch_id'],'root':proof['merkle_root']}
    if mode=='recover':
        rid,bid,root=sys.argv[2:5]
        for _ in range(15):
            settle()
            with read_only() as conn: result=verify_record(conn,rid,get_anchor())
            if result.get('valid') and result['proof']['witness_status']=='PUBLISHED': break
            time.sleep(2)
        assert result.get('valid'),result
        assert result['proof']['batch_id']==bid and result['proof']['merkle_root']==root
        assert result['proof']['witness_status']=='PUBLISHED'
        return {'recovered':True,'same_batch':True,'same_root':True,'witness_published':True}
    if mode=='maintenance':
        restored=backfill_legacy_proofs(get_anchor(),limit=10000)
        return {'restored_proofs':restored,'verified':len(verify_due())}
    if mode=='benchmark':
        samples=[]; verified=0
        for _ in range(5):
            start=time.perf_counter()
            group=[new_record() for _ in range(10)]
            settle()
            with read_only() as conn:
                for rec in group:
                    result=verify_record(conn,rec['record_id'],get_anchor())
                    assert result.get('valid'),result
                    verified+=1
            samples.append(round(time.perf_counter()-start,3))
        return {'batches':5,'records':verified,'seconds_per_10_records_including_anchor_witness_and_verification':samples,
                'p95_seconds':sorted(samples)[math.ceil(.95*len(samples))-1],
                'scope':'Small local pilot sample, not a capacity or availability certification'}
    raise ValueError('unknown scenario')

if __name__=='__main__': print('RESULT_JSON='+json.dumps(main(),default=str))
