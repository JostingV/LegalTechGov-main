"""Audit installed Python versions in an ephemeral container; no project data sent.

Only public package names/versions are queried from the PyPI advisory service.
The running application image and host environment are never modified.
"""
import json,os,subprocess,sys
from datetime import datetime,timezone
from importlib.metadata import distributions
from pathlib import Path

snapshot=subprocess.run([sys.executable,'-m','pip','freeze'],capture_output=True,text=True,check=True).stdout
Path('/tmp/runtime-requirements.txt').write_text(snapshot)
subprocess.run([sys.executable,'-m','pip','install','--quiet','--target','/tmp/auditor','pip-audit'],check=True)
env={**os.environ,'PYTHONPATH':'/tmp/auditor','XDG_CACHE_HOME':'/tmp/audit-cache'}
run=subprocess.run([sys.executable,'-m','pip_audit','-r','/tmp/runtime-requirements.txt','--no-deps','--disable-pip','--format','json'],env=env,capture_output=True,text=True)
if run.returncode not in (0,1) or not run.stdout.strip():raise RuntimeError(run.stderr[-2000:])
report=json.loads(run.stdout)
result={'executed_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),'completed':True,
    'scope':'Installed Python packages only; not OS, JVM, npm or external platforms',
    'scanner_version':next(d.version for d in distributions(path=['/tmp/auditor']) if d.metadata['Name'].lower().replace('-','_')=='pip_audit'),
    'packages':[{'name':d['name'],'version':d['version']} for d in report.get('dependencies',[])],
    'vulnerabilities':[{'name':d['name'],'version':d['version'],'vulns':list({v['id']:
    {k:v[k] for k in ('id','fix_versions','aliases') if k in v} for v in d.get('vulns',[])}.values())}
    for d in report.get('dependencies',[]) if d.get('vulns')],'packages_checked':len(report.get('dependencies',[]))}
if '--output' in sys.argv:
    Path(sys.argv[sys.argv.index('--output')+1]).write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'packages_checked':result['packages_checked'],'affected':[
    {'name':d['name'],'version':d['version'],'advisories':len(d['vulns']),
     'fix_versions':sorted({v for item in d['vulns'] for v in item.get('fix_versions',[])})} for d in result['vulnerabilities']]},indent=2))
raise SystemExit(1 if result['vulnerabilities'] else 0)
