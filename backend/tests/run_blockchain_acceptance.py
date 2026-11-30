"""Run the local S7 acceptance suite and save a report without case data or secrets.

Requires the running demo stack, Docker, Python and Node on the host. The outage
test stops Fabric/witness briefly and always restarts them. Uses synthetic data
for erasure. Existing ledgers and source files are preserved.
"""
import json,re,subprocess,sys,time
from datetime import datetime,timezone,timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
DOCKER=['docker','compose']
RUN=DOCKER+['run','--rm','--no-deps','security-tests','python']
STAGES=[
    ('unit',RUN+['-m','unittest','discover','-s','tests','-q']),
    ('fabric_contract',DOCKER+['run','--rm','--no-deps','--entrypoint','bash','fabric-setup','/config/test-contract.sh']),
    ('blockchain_integration',RUN+['tests/verify_blockchain_pilot.py']),
    ('workflow_e2e',[sys.executable,'-u','backend/tests/e2e_pilot.py']),
    ('blockchain_e2e',[sys.executable,'-u','backend/tests/e2e_blockchain.py']),
    ('frontend',['node','backend/tests/check_xai_frontend.cjs']),
    ('benchmark',RUN+['tests/blockchain_scenarios.py','benchmark']),
    ('maintenance',RUN+['tests/blockchain_scenarios.py','maintenance']),
]

def main():
    report={'executed_at':datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec='seconds'),
            'scope':'Local S7 pilot; witness operated on the same host; no institutional independence claim',
            'stages':[]}
    target=ROOT/'docs/evidencias/BLOCKCHAIN_VALIDACION.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    for name,command in STAGES:
        print('Running '+name,flush=True); start=time.perf_counter()
        run=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
        output=run.stdout+'\n'+run.stderr
        result={'name':name,'passed':run.returncode==0,'seconds':round(time.perf_counter()-start,3)}
        if name in {'blockchain_integration','blockchain_e2e'} and run.returncode==0:
            details=json.loads(run.stdout[run.stdout.index('{\n  "checks"'):])
            details['passed_checks']=details.pop('passed')
            result.update(details)
        elif name in {'benchmark','maintenance'} and run.returncode==0:
            result['result']=json.loads(next(line[12:] for line in run.stdout.splitlines() if line.startswith('RESULT_JSON=')))
        else:
            pattern={'unit':r'Ran (\d+) tests','workflow_e2e':r'(\d+)/(\d+) verificaciones correctas',
                     'frontend':r'(\d+) comprobaciones'}.get(name)
            matched=re.search(pattern,output) if pattern else None
            if matched: result['checks']=int(matched[1])
            if name=='fabric_contract': result['checks']=sum(line.startswith('PASS:') for line in output.splitlines())
        report['stages'].append(result)
        report['all_passed']=all(bool(stage['passed']) for stage in report['stages'])
        target.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
        print(('PASS ' if run.returncode==0 else 'FAIL ')+name,flush=True)
        if run.returncode:
            print(output[-5000:]); return 1
    print(str(target)); return 0

if __name__=='__main__': raise SystemExit(main())
