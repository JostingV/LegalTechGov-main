"""Testigo HTTPS del laboratorio. Solo cuatro metadatos públicos; escritura única.

El volumen y la clave son propios del testigo. En una institución, este servicio
debe ser operado fuera del dominio administrativo del registro.
"""
import base64
import json
import os
import re
import secrets
import sqlite3
import ssl
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_private_key

INDEPENDENT=os.getenv('WITNESS_INDEPENDENT','0')=='1'
OPERATOR=os.getenv('WITNESS_OPERATOR','legaltechgov-pilot-witness')

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()

class Handler(BaseHTTPRequestHandler):
    def authorized_workload(self):
        name=next((v for part in self.connection.getpeercert().get('subject',()) for k,v in part if k=='commonName'),'')
        return name in {'app','worker','witness'}
    def log_message(self, *_):
        pass

    def respond(self, status, value):
        body=canonical(value)
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.authorized_workload():return self.respond(403,{'error':'workload_forbidden'})
        if self.path == '/status':
            return self.respond(200,{'available':True,'mode':'EXTERNAL_DECLARED' if INDEPENDENT else 'LOCAL_PILOT',
                                     'operator':OPERATOR,'independent':INDEPENDENT})
        if not re.fullmatch(r'/roots/[0-9a-f]{64}',self.path):
            return self.respond(404,{'error':'not_found'})
        with sqlite3.connect('/witness/roots.sqlite') as conn:
            row=conn.execute('SELECT receipt FROM roots WHERE id=?',(self.path[7:],)).fetchone()
        self.respond(200,json.loads(row[0])) if row else self.respond(404,{'error':'not_found'})

    def do_POST(self):
        if not self.authorized_workload():return self.respond(403,{'error':'workload_forbidden'})
        if self.path != '/roots':
            return self.respond(404,{'error':'not_found'})
        if not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+TOKEN):
            return self.respond(403,{'error':'forbidden'})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0 < length <= 2048:
                return self.respond(413,{'error':'invalid_length'})
            data=json.loads(self.rfile.read(length))
            if (set(data) != {'batch_id','root','record_count','closed_at'} or
                not re.fullmatch('[0-9a-f]{64}',data['batch_id']) or not re.fullmatch('[0-9a-f]{64}',data['root']) or
                type(data['record_count']) is not int or not 1 <= data['record_count'] <= 10000):
                raise ValueError()
            datetime.strptime(data['closed_at'],'%Y-%m-%dT%H:%M:%SZ')
        except (ValueError,TypeError,KeyError):
            return self.respond(400,{'error':'invalid_schema'})
        with sqlite3.connect('/witness/roots.sqlite') as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT receipt FROM roots WHERE id=?',(data['batch_id'],)).fetchone()
            if row:
                receipt=json.loads(row[0])
                return self.respond(200,receipt) if receipt['message']==data else self.respond(409,{'error':'root_conflict'})
            receipt={'message':data,'received_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
                     'witness':OPERATOR,'independent':INDEPENDENT}
            receipt['signature']=base64.b64encode(SIGNER.sign(canonical(receipt))).decode()
            conn.execute('INSERT INTO roots(id,receipt) VALUES (?,?)',(data['batch_id'],json.dumps(receipt)))
        self.respond(201,receipt)

if __name__ == '__main__':
    TOKEN=Path('/tls/token').read_text().strip()
    SIGNER=load_pem_private_key(Path('/tls/signing.key').read_bytes(),password=None)
    with sqlite3.connect('/witness/roots.sqlite') as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS roots(id TEXT PRIMARY KEY,receipt TEXT NOT NULL)')
    class Server(ThreadingHTTPServer):
        def get_request(self):
            sock,addr=self.socket.accept()
            try:
                ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_3
                ctx.load_cert_chain('/identity/service.crt','/identity/service.key')
                ctx.load_verify_locations('/identity/ca-and-crl.pem')
                ctx.verify_mode=ssl.CERT_REQUIRED;ctx.verify_flags|=ssl.VERIFY_CRL_CHECK_LEAF
                return ctx.wrap_socket(sock,server_side=True),addr
            except ssl.SSLError:sock.close();raise
    Server(('0.0.0.0',8443),Handler).serve_forever()
