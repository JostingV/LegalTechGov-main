"""Prepare a fresh or migrated realm without logging passwords or client secrets."""
import json,os,secrets
from pathlib import Path

def main():
    values={k.strip():v.strip() for line in Path('/bootstrap/env').read_text().splitlines() if line and not line.startswith('#') and '=' in line for k,v in [line.split('=',1)]}
    old=Path('/migration/legaltechgov-realm.json')
    realm=json.loads((old if old.exists() else Path('/template/realm-legaltechgov.json')).read_text())
    realm.update(sslRequired='all',accessTokenLifespan=300,revokeRefreshToken=True,refreshTokenMaxReuse=0,
        bruteForceProtected=True,failureFactor=5,waitIncrementSeconds=60,maxFailureWaitSeconds=900,
        eventsEnabled=True,eventsExpiration=604800,adminEventsEnabled=True,adminEventsDetailsEnabled=False)
    roles=realm.setdefault('roles',{}).setdefault('realm',[])
    for name in ['assignment-manager','security-operator','data-protection-officer']:
        if not any(r['name']==name for r in roles):roles.append({'name':name})
    base='https://localhost:'+values.get('LTG_HTTPS_PORT','8443')
    for client in realm['clients']:
        if client['clientId']=='legaltech-portal':
            client.update(secret=values['LTG_PORTAL_CLIENT_SECRET'],redirectUris=[base+'/auth/callback'],webOrigins=[base],directAccessGrantsEnabled=False,implicitFlowEnabled=False)
            client.setdefault('attributes',{}).update({'pkce.code.challenge.method':'S256','post.logout.redirect.uris':base+'/pages/workflow.html'})
        if client['clientId']=='legaltech-tests':client['secret']=values['LTG_TESTS_CLIENT_SECRET']
    credentials_path=Path('/exports/demo-users.json')
    credentials=json.loads(credentials_path.read_text()) if credentials_path.exists() else {}
    for user in realm.get('users',[]):
        if user['username'] in {'juez.demo','revisor.demo','investigador.demo','aprobador.opendata','auditor.demo'}:
            password=credentials.setdefault(user['username'],secrets.token_urlsafe(24))
            user['credentials']=[{'type':'password','value':password,'temporary':False}]
    credentials_path.write_text(json.dumps(credentials,indent=2));credentials_path.chmod(0o600)
    Path('/realm').mkdir(exist_ok=True)
    target=Path('/realm/legaltechgov-realm.json');target.write_text(json.dumps(realm,ensure_ascii=False));target.chmod(0o640);os.chown(target,1000,1000)
    print('Realm prepared; demo credentials stored only in the private local exports directory')

if __name__=='__main__':main()
