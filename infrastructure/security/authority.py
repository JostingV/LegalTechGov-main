"""Local pilot CA and secret custodian. Private CA material never leaves its volume.

Workload certificates renew automatically. Administrative rotation/revocation
uses the operator CLI inside this container, not an unauthenticated HTTP API.
"""
import base64,hashlib,ipaddress,json,os,secrets,ssl,sys,threading,time,fcntl
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID

ROOT=Path('/authority'); IDENTITIES=Path('/identities')
NAMES={'app':10001,'worker':10001,'edge':0,'portal':0,'keycloak-a':1000,'keycloak-b':1000,
       'postgres':70,'migrator':10001,'gateway':1000,'manager':0,'probe':0,'witness':0}
HOURS=int(os.getenv('CERTIFICATE_LIFETIME_HOURS','24'))
LOCK=threading.RLock()

@contextmanager
def authority_lock():
    ROOT.mkdir(parents=True,exist_ok=True)
    with LOCK, (ROOT/'operation.lock').open('a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(handle,fcntl.LOCK_UN)

def write(path,data,uid=0,mode=0o644):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_bytes(data if isinstance(data,bytes) else data.encode())
    os.chown(temp,uid,uid); temp.chmod(mode); temp.replace(path)

def state():
    return json.loads((ROOT/'state.json').read_text()) if (ROOT/'state.json').exists() else {'revoked':{},'certificates':{}}

def event(kind,identity,detail):
    path=ROOT/'events.jsonl'
    value={'id':secrets.token_hex(16),'at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
           'kind':kind,'identity':identity,'detail':detail}
    with path.open('a') as out: out.write(json.dumps(value,separators=(',',':'))+'\n')

def ca():
    return (serialization.load_pem_private_key((ROOT/'ca.key').read_bytes(),None),
            x509.load_pem_x509_certificate((ROOT/'ca.crt').read_bytes()))

def trust_files(info):
    key,cert=ca(); now=datetime.now(timezone.utc)
    builder=x509.CertificateRevocationListBuilder().issuer_name(cert.subject).last_update(now-timedelta(minutes=1)).next_update(now+timedelta(days=7))
    for item in info['revoked'].values():
        builder=builder.add_revoked_certificate(x509.RevokedCertificateBuilder().serial_number(int(item['serial'])).revocation_date(datetime.fromisoformat(item['at'])).build())
    crl=builder.sign(key,hashes.SHA256()).public_bytes(serialization.Encoding.PEM)
    for name in NAMES:
        directory=IDENTITIES/name
        write(directory/'ca.crt',(ROOT/'ca.crt').read_bytes())
        write(directory/'crl.pem',crl)
        write(directory/'ca-and-crl.pem',(ROOT/'ca.crt').read_bytes()+crl)
    write('/exports/ca.crt',(ROOT/'ca.crt').read_bytes())

def issue(name,info):
    uid=NAMES[name]; directory=IDENTITIES/name
    keypath=directory/'service.key'
    # Certificate renewal retains the private key; explicit key rotation is a separate CLI operation.
    key=serialization.load_pem_private_key(keypath.read_bytes(),None) if keypath.exists() else rsa.generate_private_key(public_exponent=65537,key_size=2048)
    rootkey,rootcert=ca(); now=datetime.now(timezone.utc)
    aliases={'edge':['edge','localhost'],'portal':['portal-service','portal'],
             'gateway':['fabric-gateway','gateway'],'manager':['security-manager','manager'],'witness':['witness','localhost'],
             'keycloak-a':['keycloak-a','keycloak'],'keycloak-b':['keycloak-b','keycloak']}.get(name,[name])
    names=[x509.DNSName(n) for n in aliases]
    if name=='edge': names.append(x509.IPAddress(ipaddress.ip_address('127.0.0.1')))
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)]))
          .issuer_name(rootcert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(hours=HOURS))
          .add_extension(x509.SubjectAlternativeName(names),False)
          .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
          .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(rootkey.public_key()),False)
          .add_extension(x509.KeyUsage(True,False,True,False,False,False,False,False,False),True)
          .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH,ExtendedKeyUsageOID.SERVER_AUTH]),False)
          .sign(rootkey,hashes.SHA256()))
    write(keypath,key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),uid,0o600)
    write(directory/'service.pk8',key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),uid,0o600)
    password=(directory/'password').read_bytes() if (directory/'password').exists() else secrets.token_urlsafe(32).encode()
    write(directory/'password',password,uid,0o600)
    write(directory/'service.p12',pkcs12.serialize_key_and_certificates(b'user',key,cert,[rootcert],serialization.BestAvailableEncryption(password)),uid,0o600)
    write(directory/'service.crt',cert.public_bytes(serialization.Encoding.PEM))
    info['certificates'][name]={'serial':str(cert.serial_number),'expires_at':cert.not_valid_after_utc.isoformat()}
    event('CERTIFICATE_ISSUED',name,info['certificates'][name])

def bootstrap():
    ROOT.mkdir(parents=True,exist_ok=True)
    if not (ROOT/'ca.key').exists():
        key=rsa.generate_private_key(public_exponent=65537,key_size=3072); now=datetime.now(timezone.utc)
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'LegalTechGov Local Zero Trust CA')])
        cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
              .not_valid_after(now+timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),False)
              .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),True).sign(key,hashes.SHA256()))
        write(ROOT/'ca.key',key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),0,0o600)
        write(ROOT/'ca.crt',cert.public_bytes(serialization.Encoding.PEM))
    rootkey,rootcert=ca()
    try: rootcert.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
    except x509.ExtensionNotFound:
        builder=(x509.CertificateBuilder().subject_name(rootcert.subject).issuer_name(rootcert.issuer)
                 .public_key(rootkey.public_key()).serial_number(rootcert.serial_number)
                 .not_valid_before(rootcert.not_valid_before_utc).not_valid_after(rootcert.not_valid_after_utc))
        for ext in rootcert.extensions: builder=builder.add_extension(ext.value,ext.critical)
        cert=builder.add_extension(x509.SubjectKeyIdentifier.from_public_key(rootkey.public_key()),False).sign(rootkey,hashes.SHA256())
        write(ROOT/'ca.crt',cert.public_bytes(serialization.Encoding.PEM))
    info=state()
    for name in NAMES:
        if name not in info['certificates']: issue(name,info)
        else:
            cert=x509.load_pem_x509_certificate((IDENTITIES/name/'service.crt').read_bytes())
            try: cert.extensions.get_extension_for_class(x509.AuthorityKeyIdentifier)
            except x509.ExtensionNotFound: issue(name,info)
    trust_files(info); write(ROOT/'state.json',json.dumps(info),0,0o600)
    source=Path('/bootstrap/env')
    if source.exists():
        values={k.strip():v.strip() for line in source.read_text().splitlines() if line and not line.startswith('#') and '=' in line for k,v in [line.split('=',1)]}
        secrets_data={'OIDC_CLIENT_SECRET':values['LTG_PORTAL_CLIENT_SECRET'],'CASE_PSEUDONYM_KEY':values['CASE_PSEUDONYM_KEY'],
                      'OPEN_DATA_PSEUDONYM_KEY':values['OPEN_DATA_PSEUDONYM_KEY'],'ANCHOR_PRIVATE_KEY':values.get('ANCHOR_PRIVATE_KEY','')}
        for name in ['app','worker','migrator']: write(IDENTITIES/name/'secrets.json',json.dumps(secrets_data),NAMES[name],0o600)
    if not (ROOT/'encryption.json').exists():
        write(ROOT/'encryption.json',json.dumps({'active':'v1','keys':{'v1':base64.b64encode(secrets.token_bytes(32)).decode()}}),0,0o600)
    for name in ['app','worker','migrator']: write(IDENTITIES/name/'encryption.json',(ROOT/'encryption.json').read_bytes(),NAMES[name],0o600)
    Path('/migration').mkdir(exist_ok=True); os.chown('/migration',1000,1000)
    Path('/backend').mkdir(exist_ok=True);os.chown('/backend',10001,10001);Path('/backend').chmod(0o770)
    write('/exports/ready',b'1')

def change(command,name):
    if name not in NAMES: raise ValueError('unknown identity')
    with authority_lock():
        info=state()
        if command in {'revoke','rotate-key'}:
            old=info['certificates'][name]
            info['revoked'][old['serial']]={'identity':name,'serial':old['serial'],'at':datetime.now(timezone.utc).isoformat()}
            event('CERTIFICATE_REVOKED',name,{'serial':old['serial']})
        if command=='rotate-key':
            (IDENTITIES/name/'service.key').unlink()
            issue(name,info)
        elif command=='rotate': issue(name,info)
        elif command!='revoke': raise ValueError('unknown command')
        trust_files(info); write(ROOT/'state.json',json.dumps(info),0,0o600)

def maintain():
    cursors={}; last_crl=0
    while True:
        with authority_lock():
            info=state(); now=datetime.now(timezone.utc)
            for name,item in list(info['certificates'].items()):
                if item['serial'] in info['revoked']: continue
                seconds=(datetime.fromisoformat(item['expires_at'])-now).total_seconds()
                if seconds<max(300,HOURS*3600/3):
                    event('CERTIFICATE_EXPIRING',name,{'seconds_remaining':int(seconds)})
                    issue(name,info)
            if time.monotonic()-last_crl>3600:
                trust_files(info);last_crl=time.monotonic()
            for logfile in Path('/logs').glob('*.jsonl'):
                with logfile.open() as stream:
                    stream.seek(cursors.get(str(logfile),0))
                    for line in stream:
                        try: row=json.loads(line)
                        except ValueError: continue
                        if row.get('mtls') not in {None,'SUCCESS'} or row.get('policy')=='deny':
                            event('MTLS_REJECTED',row.get('client','unknown'),{'service':row.get('service'),'status':row.get('status')})
                        # Contain an authenticated workload violating its allowed relation.
                        if row.get('mtls')=='SUCCESS' and row.get('policy')=='deny':
                            name=str(row.get('client','')).removeprefix('CN=')
                            item=info['certificates'].get(name)
                            try: serial=str(int(row.get('serial',''),16))
                            except ValueError: serial=''
                            if item and serial==item['serial'] and serial not in info['revoked']:
                                info['revoked'][serial]={'identity':name,'serial':serial,'at':now.isoformat()}
                                event('CERTIFICATE_REVOKED',name,{'serial':serial,'reason':'relation_policy_violation'})
                                trust_files(info)
                    cursors[str(logfile)]=stream.tell()
            write(ROOT/'state.json',json.dumps(info),0,0o600)
        time.sleep(15)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_): pass
    def do_GET(self):
        peer=self.connection.getpeercert()
        name=next((value for part in peer.get('subject',()) for key,value in part if key=='commonName'),'')
        if name not in {'app','worker','probe'}:
            self.send_error(403);return
        if self.path=='/status':
            data={'mode':'LOCAL_PILOT','certificate_lifetime_hours':HOURS,'certificates':state()['certificates']}
        elif self.path=='/events':
            data={'items':[json.loads(line) for line in (ROOT/'events.jsonl').read_text().splitlines()[-1000:]]}
        else: self.send_error(404);return
        raw=json.dumps(data).encode(); self.send_response(200); self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

def main():
    if len(sys.argv)>1 and sys.argv[1] in {'rotate','revoke','rotate-key'}:
        change(sys.argv[1],sys.argv[2]); print('Identity operation completed');return
    with authority_lock(): bootstrap()
    if '--init' in sys.argv:return
    thread=threading.Thread(target=maintain,daemon=True);thread.start()
    directory=IDENTITIES/'manager'
    def reload_tls():
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.minimum_version=ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(directory/'service.crt',directory/'service.key')
        ctx.load_verify_locations(directory/'ca-and-crl.pem');ctx.verify_flags|=ssl.VERIFY_CRL_CHECK_LEAF;ctx.verify_mode=ssl.CERT_REQUIRED
        return ctx
    class Server(ThreadingHTTPServer):
        def get_request(self):
            sock,addr=self.socket.accept()
            try:
                return reload_tls().wrap_socket(sock,server_side=True),addr
            except ssl.SSLError:
                sock.close();event('MTLS_REJECTED','unknown',{'service':'security-manager'});raise
    Server(('0.0.0.0',8443),Handler).serve_forever()

if __name__=='__main__':main()
