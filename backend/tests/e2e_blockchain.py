"""API authorization, real outage/recovery and an ephemeral privacy officer."""
import json,os,secrets,subprocess,time,urllib.request,urllib.error,urllib.parse,uuid
from e2e_pilot import ROOT,BASE,ENV,call,token_for

def docker(*args):
    result=subprocess.run(['docker','compose',*args],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
    if result.returncode:
        raise RuntimeError(result.stdout[-3000:]+'\n'+result.stderr[-1500:])
    return result.stdout

def scenario(name,*args):
    out=docker('run','--rm','--no-deps','security-tests','python','tests/blockchain_scenarios.py',name,*args)
    return json.loads(next(line[12:] for line in out.splitlines() if line.startswith('RESULT_JSON=')))

results=[]
def check(name,condition):
    print(('PASS ' if condition else 'FAIL ')+name,flush=True)
    results.append({'check':name,'passed':bool(condition)})
    if not condition: raise AssertionError(name)

def admin_request(method,path,token,data=None):
    body=json.dumps(data).encode() if data is not None else None
    req=urllib.request.Request(f"https://127.0.0.1:{ENV.get('KEYCLOAK_HTTPS_PORT','8444')}/admin/realms/legaltechgov"+path,
        data=body,method=method,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=15) as response:
            raw=response.read(); return response.status,json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        return exc.code,None

def privacy_officer():
    idp=f"https://127.0.0.1:{ENV.get('KEYCLOAK_HTTPS_PORT','8444')}"
    data=urllib.parse.urlencode({'grant_type':'password','client_id':'admin-cli','username':ENV.get('KEYCLOAK_ADMIN_USER','ltg-admin'),
                                'password':ENV['KEYCLOAK_ADMIN_PASSWORD']}).encode()
    with urllib.request.urlopen(idp+'/realms/master/protocol/openid-connect/token',data=data,timeout=15) as response:
        admin=json.loads(response.read())['access_token']
    name='data-protection-officer'
    status,role=admin_request('GET','/roles/'+name,admin)
    if status==404:
        status,_=admin_request('POST','/roles',admin,{'name':name,'description':'Authorized local pilot data suppression'})
        assert status==201
        status,role=admin_request('GET','/roles/'+name,admin)
    assert status==200
    username='s7-test-'+str(uuid.uuid4()); password=secrets.token_urlsafe(24)
    status,_=admin_request('POST','/users',admin,{'username':username,'enabled':True,'emailVerified':True,
        'firstName':'S7','lastName':'Test','email':username+'@legaltechgov.test',
        'credentials':[{'type':'password','value':password,'temporary':False}]})
    assert status==201
    _,users=admin_request('GET','/users?username='+username+'&exact=true',admin)
    uid=users[0]['id']
    status,_=admin_request('POST','/users/'+uid+'/role-mappings/realm',admin,[role]); assert status==204
    data=urllib.parse.urlencode({'grant_type':'password','client_id':'legaltech-tests','client_secret':ENV['LTG_TESTS_CLIENT_SECRET'],
                                'username':username,'password':password,'scope':'openid'}).encode()
    with urllib.request.urlopen(idp+'/realms/legaltechgov/protocol/openid-connect/token',data=data,timeout=15) as response:
        token=json.loads(response.read())['access_token']
    return admin,uid,token

def main():
    auditor=token_for('auditor.demo'); juez=token_for('juez.demo'); researcher=token_for('investigador.demo')
    _,own=call('GET','/api/v1/cases',juez); own_ids={c['case_ref'] for c in own['items']}
    _,all_cases=call('GET','/api/v1/cases',researcher)
    foreign=next(c for c in all_cases['items'] if c['case_ref'] not in own_ids)
    status,ev=call('POST','/api/v1/workflow-evaluations',researcher,{'case_ref':foreign['case_ref']})
    check('evaluation created for assigned researcher',status==201)
    for operation,method in [('proof','GET'),('trace','GET'),('export','GET'),('verify','POST')]:
        status,_=call(method,'/api/v1/integrity/records/'+ev['integrity_record_id']+'/'+operation,juez)
        check('foreign case '+operation+' denied',status==403)
    record=scenario('prepare')['record_id']
    for who in [juez,auditor]:
        status,_=call('POST','/api/v1/integrity/suppressions/preview',who,{'record_ids':[record]})
        check('suppression requires dedicated role',status==403)
    admin=uid=None
    try:
        admin,uid,dpo=privacy_officer()
        status,scope=call('POST','/api/v1/integrity/suppressions/preview',dpo,{'record_ids':[record]})
        check('privacy officer sees exact deletion scope',status==200 and scope['record_count']==1)
        status,policy=call('GET','/api/v1/integrity/retention',dpo)
        check('retention never silently erases records',status==200 and not policy['automatic_erasure'])
        status,_=call('POST','/api/v1/integrity/suppressions',dpo,{'record_ids':[record],
            'approved_record_ids':[str(uuid.uuid4())],'order_id':str(uuid.uuid4())})
        check('unapproved scope cannot be suppressed',status==409)
        order={'record_ids':[record],'approved_record_ids':scope['record_ids'],'order_id':str(uuid.uuid4())}
        status,result=call('POST','/api/v1/integrity/suppressions',dpo,order)
        check('authorized synthetic suppression completes',status==201 and result['status']=='COMPLETED')
        status,result=call('POST','/api/v1/integrity/suppressions',dpo,order)
        check('repeated suppression order is idempotent',status==201 and result['status']=='COMPLETED')
        status,result=call('POST','/api/v1/integrity/records/'+record+'/verify',dpo)
        check('API distinguishes suppressed content from valid membership',status==200 and result['status']=='SUPPRESSED' and result['membership_valid'] and not result['valid'])
    finally:
        if admin and uid:
            status,_=admin_request('DELETE','/users/'+uid,admin)
            check('ephemeral privileged test user removed',status==204)
    try:
        docker('stop','-t','3','fabric-gateway','fabric-orderer','witness')
        down=scenario('down')
        check('real outage retains closed batch and witness queue',bool(down['batch_id']))
        status,evaluation=call('POST','/api/v1/workflow-evaluations',juez,{'case_ref':own['items'][0]['case_ref']})
        check('workflow stays available while ledger is down',status==201)
    finally:
        docker('start','fabric-orderer','fabric-gateway','witness')
    recovered=scenario('recover',down['record_id'],down['batch_id'],down['root'])
    check('restart recovers identical batch and signed witness receipt',all(recovered.values()))
    print(json.dumps({'checks':len(results),'passed':sum(r['passed'] for r in results),'results':results},indent=2))

if __name__=='__main__': main()
