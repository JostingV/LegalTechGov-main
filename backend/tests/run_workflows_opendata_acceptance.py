"""One reproducible acceptance report for all five local pilot capabilities."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from run_blockchain_acceptance import ROOT, RUN


def main():
    # Child test runners also print Spanish and arrows on Windows.
    os.environ['PYTHONUTF8']='1'
    os.environ['PYTHONIOENCODING']='utf-8'
    report={'executed_at':datetime.now(timezone.utc).isoformat(),'completed':False,
            'scope':'LOCAL_COGEP_141_PILOT; not institutional certification or legal validation',
            'stages':[], 'visual_browser_check':'BLOCKED_BY_LOCAL_CA_TRUST; DOM tests performed'}
    path=ROOT/'docs/evidencias/WORKFLOWS_OPENDATA_VALIDACION.json'
    stages=[('regression',[sys.executable,'-u','backend/tests/run_zero_trust_acceptance.py']),
            ('workflows_opendata_integration',RUN+['tests/verify_workflows_opendata.py']),
            ('workflows_opendata_e2e',[sys.executable,'-u','backend/tests/e2e_workflows_opendata.py']),
            ('workflows_opendata_frontend',['node','backend/tests/check_workflows_frontend.cjs']),
            ('deployment_privileges',RUN+['tests/check_workflows_deployment.py'])]
    for name,command in stages:
        print('Running '+name,flush=True);start=time.monotonic();lines=[]
        proc=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
            text=True,encoding='utf-8',errors='replace')
        for line in proc.stdout:
            lines.append(line)
            if line.startswith(('Running ','PASS ','FAIL ','ALL PASSED:','run_failed')):print(line.rstrip(),flush=True)
        code=proc.wait();output=''.join(lines)
        result={'name':name,'passed':code==0,'seconds':round(time.monotonic()-start,2)}
        if name=='regression' and code==0:
            detail=json.loads((ROOT/'docs/evidencias/ZERO_TRUST_VALIDACION.json').read_text())
            result.update(checks=detail['total_checks'],passed=detail['completed'] and detail['all_passed'])
        elif name=='workflows_opendata_integration':
            detail=next((json.loads(l.split('=',1)[1]) for l in lines if l.startswith('WORKFLOW_OPENDATA_REPORT=')),None)
            if detail:
                result.update(checks=detail['total'],passed=code==0 and detail['completed'] and detail['total']==detail['passed'])
                (ROOT/'docs/evidencias/WORKFLOWS_OPENDATA_INTEGRACION.json').write_text(json.dumps(detail,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        elif name=='workflows_opendata_e2e' and code==0:
            detail=json.loads((ROOT/'docs/evidencias/WORKFLOWS_OPENDATA_E2E.json').read_text())
            result.update(checks=detail['total'],passed=detail['completed'] and detail['total']==detail['passed'],timings=detail['timings'])
        elif name=='workflows_opendata_frontend':
            match=re.search(r'(\d+) comprobaciones',output)
            if match:result['checks']=int(match[1])
        elif name=='deployment_privileges':
            detail=next((json.loads(l.split('=',1)[1]) for l in lines if l.startswith('DEPLOYMENT_REPORT=')),None)
            if detail:
                result.update(checks=len(detail['permissions']),passed=code==0 and detail['passed'])
                (ROOT/'docs/evidencias/WORKFLOWS_OPENDATA_DESPLIEGUE.json').write_text(json.dumps(detail,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        report['stages'].append(result);report['all_passed']=all(s['passed'] for s in report['stages'])
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if not result['passed']:
            print(output[-6000:],flush=True);return 1
    files=list((ROOT/'backend/pilot/workflow').glob('*.py'))+list((ROOT/'backend/pilot/opendata').glob('*.py'))
    files += [ROOT/f for f in ['backend/pilot/db.py','backend/pilot/api.py','backend/pilot/security/policy.py',
        'backend/pilot/security/gateway.py','backend/pilot/security/bootstrap.py','backend/pilot/integrity/suppression.py',
        'frontend/pages/workflow-operations.html','frontend/assets/js/workflow-operations.js',
        'frontend/assets/css/workflow-operations.css','frontend/assets/js/tab-pilot.js','frontend/pages/workflow.html']]
    report['source_sha256']={f.relative_to(ROOT).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
    report['completed']=True;report['total_checks']=sum(s.get('checks',0) for s in report['stages'])
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('ALL PASSED: '+str(report['total_checks'])+' checks',flush=True);return 0


if __name__=='__main__':raise SystemExit(main())
