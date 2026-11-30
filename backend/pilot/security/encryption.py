"""AES-256-GCM protection of off-chain content; no keys in the database.

The logical value is hashed before encryption and decrypted before verification,
so previously anchored commitments remain unchanged. This is field encryption,
not a claim of filesystem or full-database TDE.
"""
import base64,json,os,secrets
from pathlib import Path
from sqlalchemy import JSON,Text
from sqlalchemy.types import TypeDecorator
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def keys():
    path=os.getenv('DATA_KEY_FILE','')
    return json.loads(Path(path).read_text()) if path else None

def protect(value,domain):
    ring=keys()
    if ring is None or value in ({},[],None,''): return value
    kid=ring['active'];nonce=secrets.token_bytes(12)
    plaintext=json.dumps(value,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    cipher=AESGCM(base64.b64decode(ring['keys'][kid])).encrypt(nonce,plaintext,domain.encode())
    return {'$sealed':'AES-256-GCM:v1','kid':kid,'nonce':base64.b64encode(nonce).decode(),'ciphertext':base64.b64encode(cipher).decode()}

def unprotect(value,domain):
    if not isinstance(value,dict) or value.get('$sealed')!='AES-256-GCM:v1': return value
    ring=keys()
    if not ring: raise ValueError('data_encryption_key_unavailable')
    plaintext=AESGCM(base64.b64decode(ring['keys'][value['kid']])).decrypt(
        base64.b64decode(value['nonce']),base64.b64decode(value['ciphertext']),domain.encode())
    return json.loads(plaintext)

class ProtectedJSON(TypeDecorator):
    impl=JSON;cache_ok=True
    def __init__(self,domain): self.domain=domain;super().__init__()
    def process_bind_param(self,value,dialect): return protect(value,self.domain)
    def process_result_value(self,value,dialect): return unprotect(value,self.domain)

class ProtectedText(TypeDecorator):
    impl=Text;cache_ok=True
    def __init__(self,domain): self.domain=domain;super().__init__()
    def process_bind_param(self,value,dialect):
        sealed=protect(value,self.domain)
        return '$sealed:'+json.dumps(sealed,separators=(',',':')) if isinstance(sealed,dict) else sealed
    def process_result_value(self,value,dialect):
        return unprotect(json.loads(value[8:]),self.domain) if isinstance(value,str) and value.startswith('$sealed:') else value

def migrate_content(conn):
    from ..db import evaluations,reviews,records
    from sqlalchemy import select,update
    for table,fields in [(evaluations,['summary','rule_results','mapping','xai','agent_trace']),
                         (reviews,['comment','rule_decisions']),(records,['payload','salt'])]:
        for row in conn.execute(select(table)).mappings():
            conn.execute(update(table).where(table.c.id==row['id']).values(**{field:row[field] for field in fields}))
