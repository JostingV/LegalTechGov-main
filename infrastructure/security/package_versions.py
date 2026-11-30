"""Read public release metadata for the audited dependencies."""
import json,urllib.request
for package in ['fastapi','starlette','PyJWT','pypdf','python-multipart','cryptography']:
    with urllib.request.urlopen('https://pypi.org/pypi/'+package+'/json',timeout=15) as response:info=json.load(response)['info']
    print(json.dumps({'package':package,'version':info['version'],
        'starlette_requirement':[v for v in (info.get('requires_dist') or []) if v.startswith('starlette')]}))
