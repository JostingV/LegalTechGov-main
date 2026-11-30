"""Reproduce the local security acceptance and existing XAI/Fabric regressions."""
import hashlib,json,re,subprocess,sys,time
from datetime import datetime,timezone,timedelta
from pathlib import Path
from run_blockchain_acceptance import ROOT,STAGES

def main():
    report={'executed_at':datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec='seconds'),
            'scope':'LOCAL_PILOT; not institutional S9/S11 certification','stages':[],'completed':False}
    path=ROOT/'docs/evidencias/ZERO_TRUST_VALIDACION.json'
    stages=STAGES+[('zero_trust_e2e',[sys.executable,'-u','backend/tests/e2e_zero_trust.py'])]
    for name,command in stages:
        print('Running '+name,flush=True);start=time.monotonic()
        run=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
        output=run.stdout+'\n'+run.stderr
        result={'name':name,'passed':run.returncode==0,'seconds':round(time.monotonic()-start,2)}
        if name in {'blockchain_integration','blockchain_e2e'} and run.returncode==0:
            detail=json.loads(run.stdout[run.stdout.index('{\n  "checks"'):]);result['checks']=detail['checks']
        elif name=='zero_trust_e2e' and run.returncode==0:
            detail=json.loads((ROOT/'docs/evidencias/ZERO_TRUST_E2E.json').read_text());result['checks']=detail['checks']
            result['passed']=detail['completed'] and detail['passed']==detail['checks']
        elif name in {'benchmark','maintenance'} and run.returncode==0:
            result['result']=json.loads(next(line[12:] for line in run.stdout.splitlines() if line.startswith('RESULT_JSON=')))
        else:
            pattern={'unit':r'Ran (\d+) tests','workflow_e2e':r'(\d+)/(\d+) verificaciones correctas','frontend':r'(\d+) comprobaciones'}.get(name)
            match=re.search(pattern,output) if pattern else None
            if match:result['checks']=int(match[1])
            if name=='fabric_contract':result['checks']=sum(line.startswith('PASS:') for line in output.splitlines())
        report['stages'].append(result);report['all_passed']=all(s['passed'] for s in report['stages'])
        path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(('PASS ' if result['passed'] else 'FAIL ')+name,flush=True)
        if not result['passed']:print(output[-6000:]);return 1
    report['completed']=True
    report['total_checks']=sum(s.get('checks',0) for s in report['stages'])
    files=['docker-compose.yml','compose.security.yml','compose.blockchain.yml','backend/Dockerfile','backend/requirements.txt','backend/requirements.lock','backend/pilot/security/bootstrap.py','backend/pilot/security/gateway.py',
           'backend/pilot/security/oidc.py','backend/pilot/security/encryption.py','infrastructure/security/authority.py']
    report['source_sha256']={f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files}
    path.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('ALL PASSED: '+str(report['total_checks'])+' checks');return 0
if __name__=='__main__':raise SystemExit(main())
