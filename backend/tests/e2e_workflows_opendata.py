"""HTTPS/OIDC acceptance for the live local pilot; no real data is published."""
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from e2e_pilot import call, token_for, ROOT

checks=[]
timings={}
def check(name, condition):
    checks.append({'check':name,'passed':bool(condition)})
    print(('PASS ' if condition else 'FAIL ')+name,flush=True)
    if not condition: raise AssertionError(name)


def main():
    status,catalog=call('GET','/api/public/opendata/catalog')
    check('public catalog accessible without credentials',status==200 and catalog.get('@type')=='dcat:Catalog')
    check('catalog has only released metadata', 'provenance' not in json.dumps(catalog) and 'case_ref' not in json.dumps(catalog))
    status,_=call('POST','/api/public/opendata/catalog',body={})
    check('public prefix does not allow writes',status==401)
    status,_=call('GET','/api/public/opendata/catalog?judge=target')
    check('public arbitrary filters rejected',status==422)
    status,_=call('GET','/api/v1/opendata/datasets')
    check('private preparation list requires authentication',status==401)
    judge=token_for('juez.demo');researcher=token_for('investigador.demo');reviewer=token_for('revisor.demo')
    approver=token_for('aprobador.opendata');auditor=token_for('auditor.demo')
    status,_=call('POST','/api/v1/opendata/datasets',judge,{},headers={'Idempotency-Key':str(uuid.uuid4())})
    check('judicial role cannot prepare public data',status==403)
    status,_=call('GET','/api/v1/opendata/datasets',approver)
    check('Open Data approver can inspect candidates',status==200)
    missing=str(uuid.uuid4())
    status,_=call('POST','/api/v1/opendata/datasets/'+missing+'/publish',researcher)
    check('preparer cannot publish',status==403)
    status,definition=call('GET','/api/v1/workflow-definition',judge)
    check('versioned agent contracts available',status==200 and len(definition.get('agents',[]))==6 and definition.get('authority')=='HUMAN_ONLY')
    status,own=call('GET','/api/v1/cases',judge)
    status,all_cases=call('GET','/api/v1/cases',researcher)
    owned={c['case_ref'] for c in own['items']}
    target=min(own['items'],key=lambda c:c['activity_count'])
    foreign=next(c for c in all_cases['items'] if c['case_ref'] not in owned)
    status,_=call('POST','/api/v1/workflow-runs',judge,{'case_ref':foreign['case_ref']},headers={'Idempotency-Key':str(uuid.uuid4())})
    check('durable queue enforces assigned case',status==403)
    key=str(uuid.uuid4());started=time.perf_counter()
    status,run=call('POST','/api/v1/workflow-runs',judge,{'case_ref':target['case_ref']},headers={'Idempotency-Key':key})
    timings['enqueue_ms']=round((time.perf_counter()-started)*1000,2)
    check('durable request accepted with 202',status==202 and run.get('status')=='QUEUED')
    run_id=run['id']
    status,replay=call('POST','/api/v1/workflow-runs',judge,{'case_ref':target['case_ref']},headers={'Idempotency-Key':key})
    check('API submission idempotent',status==202 and replay['id']==run_id)
    for _ in range(80):
        status,run=call('GET','/api/v1/workflow-runs/'+run_id,judge)
        if run.get('evaluation_id') or run.get('status') in {'FAILED','CANCELLED'}:break
        time.sleep(1)
    timings['workflow_end_to_end_ms']=round((time.perf_counter()-started)*1000,2)
    check('live executor reaches persisted evaluation',status==200 and run.get('evaluation_id') and run.get('step')==7)
    check('human authority retained after durable execution',run['status'] in {'AWAITING_REVIEW','COMPLETED'})
    status,ev=call('GET','/api/v1/workflow-evaluations/'+run['evaluation_id'],judge)
    check('durable evaluation exposes XAI and seven-agent trace',status==200 and ev.get('xai') and len(ev.get('agent_trace',[]))==7)
    status,listed=call('GET','/api/v1/workflow-runs?case_ref='+target['case_ref'],judge)
    check('page reload can recover previous run',status==200 and any(r['id']==run_id for r in listed['items']))
    status,_=call('POST','/api/v1/review-batches',judge,{'reason':'Security test','criteria':{'kind':'SAMPLE'}},headers={'Idempotency-Key':str(uuid.uuid4())})
    check('judicial role cannot request review lots',status==403)
    for criteria in ({'kind':'SAMPLE','judge':'synthetic-target'},{'kind':'SAMPLE','group_by':'juez'}):
        status,_=call('POST','/api/v1/review-batches',reviewer,{'reason':'Security validation','criteria':criteria},headers={'Idempotency-Key':str(uuid.uuid4())})
        check('judge filter rejected '+next(k for k in criteria if k!='kind'),status==422)
    status,_=call('GET','/api/v1/review-batches?judge=target',reviewer)
    check('no judge aggregates available',status==422)
    status,lot=call('POST','/api/v1/review-batches',researcher,{'reason':'Prueba técnica local de interoperabilidad, sin revisión jurídica',
        'criteria':{'kind':'SAMPLE','size':2,'random_percent':50}},headers={'Idempotency-Key':str(uuid.uuid4())})
    check('authorized neutral lot accepted',status==202 and lot.get('total')==2)
    check('lot list does not expose stable case references',all('case_ref' not in i for i in lot['items'])
          and all(c['case_ref'] not in json.dumps(lot['items']) for c in all_cases['items']))
    item=lot['items'][0]
    status,opened=call('GET',f'/api/v1/review-batches/{lot["batch_id"]}/items/{item["item_id"]}',researcher)
    check('case opening reauthorizes and resolves opaque item',status==200 and opened.get('case_ref'))
    status,log=call('GET','/api/v1/audit/access-log?limit=200',auditor)
    check('accepted and rejected lot requests audited',status==200 and any(r['path']=='/api/v1/review-batches' and r['decision']=='deny' for r in log['items'])
          and any('/items/' in r['path'] and r['decision']=='allow' for r in log['items']))
    status,_=call('GET','/api/public/opendata/datasets/'+missing)
    check('unknown public dataset does not disclose private data',status==404)


if __name__=='__main__':
    completed=False
    try:main();completed=True
    finally:
        report={'completed':completed,'checked_at':datetime.now(timezone.utc).isoformat(),'checks':checks,
                'total':len(checks),'passed':sum(c['passed'] for c in checks),'timings':timings,
                'scope':'LOCAL_HTTPS_KEYCLOAK_POSTGRES_FABRIC','real_cases_published':False}
        (ROOT/'docs/evidencias/WORKFLOWS_OPENDATA_E2E.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({'completed':completed,'passed':report['passed'],'total':report['total'],'timings':timings}))
