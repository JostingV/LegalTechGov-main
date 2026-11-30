"""Real TLS, BFF, assignment events, revocation, alerts and IdP failover.

Uses only the local stack. Ephemeral users/assignments are removed in finally.
Certificates affected by the containment test belong only to the probe identity.
"""
import http.cookiejar,html,json,secrets,socket,ssl,subprocess,time,urllib.request,urllib.error,urllib.parse,uuid
from html.parser import HTMLParser
from e2e_pilot import ROOT,BASE,IDP,ENV,PASSWORDS,TLS_CONTEXT,call,token_for
from e2e_blockchain import docker,admin_request
results=[]
def check(name,condition,detail=''):
    results.append({'check':name,'passed':bool(condition)})
    print(('PASS ' if condition else 'FAIL ')+name,flush=True)
    if not condition:raise AssertionError(name+' '+str(detail))
def scenario(*args):
    out=docker('run','--rm','--no-deps','--user','0','security-tests','python','tests/security_scenarios.py',*args)
    return json.loads(next(line[12:] for line in out.splitlines() if line.startswith('RESULT_JSON=')))
def token(data,realm='legaltechgov'):
    url=IDP.split('/realms/')[0]+'/realms/'+realm+'/protocol/openid-connect/token'
    try:
        with urllib.request.urlopen(url,data=urllib.parse.urlencode(data).encode(),timeout=15) as r:return r.status,json.loads(r.read())
    except urllib.error.HTTPError as exc:return exc.code,json.loads(exc.read())
def login_user(username,password):
    return token({'grant_type':'password','client_id':'legaltech-tests','client_secret':ENV['LTG_TESTS_CLIENT_SECRET'],
                  'username':username,'password':password,'scope':'openid'})
def admin_login():
    status,body=token({'grant_type':'password','client_id':'admin-cli','username':ENV.get('KEYCLOAK_ADMIN_USER','ltg-admin'),
                       'password':ENV['KEYCLOAK_ADMIN_PASSWORD']},realm='master')
    assert status==200
    return body['access_token']
def create_user(admin,roles):
    username='zt-test-'+str(uuid.uuid4());password=secrets.token_urlsafe(24)
    status,_=admin_request('POST','/users',admin,{'username':username,'enabled':True,'emailVerified':True,
        'firstName':'Synthetic','lastName':'ZeroTrust','email':username+'@legaltechgov.test',
        'credentials':[{'type':'password','value':password,'temporary':False}]})
    assert status==201
    _,users=admin_request('GET','/users?username='+username+'&exact=true',admin);uid=users[0]['id']
    for role in roles:
        status,body=admin_request('GET','/roles/'+role,admin);assert status==200
        status,_=admin_request('POST','/users/'+uid+'/role-mappings/realm',admin,[body]);assert status==204
    return uid,username,password
class Form(HTMLParser):
    action='';inputs={}
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='form' and attrs.get('id')=='kc-form-login':self.action=attrs['action']
        if tag=='input' and attrs.get('type')=='hidden':self.inputs[attrs.get('name')]=attrs.get('value','')
def bff():
    jar=http.cookiejar.CookieJar();opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=TLS_CONTEXT),urllib.request.HTTPCookieProcessor(jar))
    base='https://localhost:'+ENV.get('LTG_HTTPS_PORT','8443')
    with opener.open(base+'/auth/login',timeout=15) as response:page=response.read().decode();url=response.url
    query=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    check('BFF authorization uses PKCE S256',query.get('code_challenge_method')==['S256'] and bool(query.get('nonce')))
    form=Form();form.feed(page);assert form.action
    body={**form.inputs,'username':'juez.demo','password':PASSWORDS['juez.demo'],'credentialId':''}
    with opener.open(form.action,data=urllib.parse.urlencode(body).encode(),timeout=25) as response:response.read()
    session=next((c for c in jar if c.name=='ltg_session'),None)
    check('BFF session cookie Secure HttpOnly SameSite',bool(session and session.secure and 'HttpOnly' in session._rest and session._rest.get('SameSite','').lower()=='lax'))
    check('browser has no OAuth tokens in cookies',not any('token' in c.name.lower() for c in jar))
    with opener.open(base+'/api/v1/cases') as response:check('BFF authenticated request succeeds',response.status==200)
    try:opener.open(urllib.request.Request(base+'/auth/logout',data=b'',method='POST'));status=200
    except urllib.error.HTTPError as exc:status=exc.code
    check('logout without Origin is rejected',status==403)
    request=urllib.request.Request(base+'/auth/logout',data=b'',method='POST',headers={'Origin':base})
    with opener.open(request,timeout=15) as response:check('explicit same-origin logout succeeds',response.status==200)
    try:opener.open(base+'/api/v1/cases');status=200
    except urllib.error.HTTPError as exc:status=exc.code
    check('logged-out BFF cookie cannot be replayed',status==401)
def main():
    admin=admin_login();users=[];probe_touched=False;completed=False
    try:
        status,realm=admin_request('GET','',admin)
        check('short tokens rotation brute-force protection active',status==200 and realm['accessTokenLifespan']<=300 and realm['revokeRefreshToken'] and realm['refreshTokenMaxReuse']==0 and realm['bruteForceProtected'])
        for name,passed in scenario('baseline').items():check(name,passed)
        bff()
        auditor=token_for('auditor.demo');judge=token_for('juez.demo')
        _,cases=call('GET','/api/v1/cases',judge);ref=cases['items'][0]['case_ref']
        uid,username,password=create_user(admin,['judicial-user','assignment-manager','security-operator','security-auditor']);users.append((uid,username))
        status,tokens=login_user(username,password);check('ephemeral operator can authenticate',status==200)
        access=tokens['access_token']
        check('unlisted route denied even to privileged actor',call('GET','/api/v1/security/unlisted',access)[0]==403)
        check('ordinary judge cannot manage assignments',call('POST','/api/v1/security/assignments/events',judge,{
            'event_id':str(uuid.uuid4()),'subject':username,'case_ref':ref,'active':True,'version':1})[0]==403)
        event={'event_id':str(uuid.uuid4()),'subject':username,'case_ref':ref,'active':True,'version':1}
        check('versioned assignment granted',call('POST','/api/v1/security/assignments/events',access,event)[0]==200)
        check('granted case accessible',call('GET','/api/v1/cases/'+ref,access)[0]==200)
        scenario('stale',username)
        status,body=call('GET','/api/v1/cases/'+ref,access)
        check('stale assignment denied on next request',status==403 and body.get('code')=='assignment_stale')
        scenario('reconcile',username)
        check('authoritative reconciliation restores freshness',call('GET','/api/v1/cases/'+ref,access)[0]==200)
        event.update(event_id=str(uuid.uuid4()),active=False,version=2)
        check('revocation event accepted',call('POST','/api/v1/security/assignments/events',access,event)[0]==200)
        check('revocation enforced on next request',call('GET','/api/v1/cases/'+ref,access)[0]==403)
        status,body=call('POST','/api/v1/security/assignments/events',access,event)
        check('replayed event is idempotent',status==200 and body['applied'] is False)
        scenario('reconcile',username)
        check('reconciliation cannot undo revocation',call('GET','/api/v1/cases/'+ref,access)[0]==403)
        event.update(event_id=str(uuid.uuid4()),active=True,version=1)
        check('older event cannot regrant access',call('POST','/api/v1/security/assignments/events',access,event)[0]==409)
        for _ in range(6):call('GET','/api/v1/cases/'+ref,access)
        status,alerts=call('GET','/api/v1/security/alerts',auditor)
        row=next((r for r in alerts.get('items',[]) if r['kind']=='REPEATED_ACCESS_DENIAL'),None)
        check('repeated denials produce persistent alert',status==200 and row and row['integrity_record_id'])
        path='/api/v1/security/alerts/'+row['id']+'/acknowledge'
        check('auditor cannot acknowledge operational alerts',call('POST',path,auditor)[0]==403)
        check('security operator can acknowledge alert',call('POST',path,access)[0]==200)
        status,rotated=token({'grant_type':'refresh_token','client_id':'legaltech-tests','client_secret':ENV['LTG_TESTS_CLIENT_SECRET'],'refresh_token':tokens['refresh_token']})
        check('refresh rotates successfully',status==200 and rotated['refresh_token']!=tokens['refresh_token'])
        status,_=token({'grant_type':'refresh_token','client_id':'legaltech-tests','client_secret':ENV['LTG_TESTS_CLIENT_SECRET'],'refresh_token':tokens['refresh_token']})
        check('spent refresh token rejected',status==400)
        _,fresh=login_user(username,password);access=fresh['access_token']
        status,_=admin_request('POST','/users/'+uid+'/logout',admin)
        check('revoked IdP session rejected without waiting for JWT expiry',status==204 and call('GET','/api/v1/cases',access)[0]==401)
        probe_touched=True;docker('exec','-T','security-manager','python','authority.py','rotate','probe')
        check('probe identity initially valid',scenario('probe','valid')['accepted'])
        start=time.monotonic();check('unexpected workload relation rejected',scenario('probe','violate')['denied'])
        revoked=False
        while time.monotonic()-start<90:
            if scenario('probe','revoked')['rejected']:revoked=True;break
            time.sleep(2)
        check('certificate automatically withdrawn within five minutes',revoked and time.monotonic()-start<300)
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            _,alerts=call('GET','/api/v1/security/alerts',token_for('auditor.demo'))
            if {'MTLS_REJECTED','CERTIFICATE_REVOKED'}<={r['kind'] for r in alerts['items']}:break
            time.sleep(2)
        check('mTLS rejection and withdrawal persisted as alerts',{'MTLS_REJECTED','CERTIFICATE_REVOKED'}<={r['kind'] for r in alerts['items']})
        docker('exec','-T','security-manager','python','authority.py','rotate-key','probe')
        check('explicit key rotation restores authorized probe',scenario('probe','valid')['accepted'])
        for node in ['keycloak-a','keycloak-b']:
            print('Testing failover: '+node,flush=True)
            try:
                docker('stop','-t','5',node)
                status,t=login_user('juez.demo',PASSWORDS['juez.demo'])
                check('login and API survive '+node+' outage',status==200 and call('GET','/api/v1/cases',t['access_token'])[0]==200)
            finally:
                docker('start',node)
                docker('up','-d','--no-deps','--wait','--wait-timeout','90',node)
        completed=True
    finally:
        if probe_touched:docker('exec','-T','security-manager','python','authority.py','rotate','probe')
        admin=admin_login()
        for uid,username in users:
            scenario('cleanup',username);status,_=admin_request('DELETE','/users/'+uid,admin)
            check('ephemeral user removed',status==204)
        evidence={'executed_at':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'scope':'LOCAL_PILOT','completed':completed,'checks':len(results),'passed':sum(r['passed'] for r in results),'results':results}
        (ROOT/'docs/evidencias/ZERO_TRUST_E2E.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'checks':len(results),'passed':sum(r['passed'] for r in results)}))
if __name__=='__main__':main()
