"""Durable HTTPS publication queue and signed receipts from the witness."""
import base64
import json
import re
import ssl
from pathlib import Path
from datetime import datetime,timezone
import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from sqlalchemy import select, text, update
from ..config import get_settings
from ..db import batches, anchor_config, transaction
from sqlalchemy.dialects.postgresql import insert as pg_insert
from ..security.tls import context

def message_for(batch):
    closed_at=batch['closed_at'] or batch['created_at'].strftime('%Y-%m-%dT%H:%M:%SZ')
    return {'batch_id':batch['batch_key'].removeprefix('0x'),'root':batch['merkle_root'],
            'record_count':batch['record_count'],'closed_at':closed_at}

def check_receipt(receipt, message, public_key_file):
    try:
        if receipt.get('message') != message:
            return False
        signed={k:v for k,v in receipt.items() if k != 'signature'}
        data=json.dumps(signed,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        signature=base64.b64decode(receipt['signature'],validate=True)
        # Trust is provided separately by the operator, never by the exported proof.
        # A PEM bundle preserves old receipts when the witness key is rotated.
        for pem in re.findall(b'-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----',Path(public_key_file).read_bytes(),re.S):
            key=load_pem_public_key(pem)
            try:
                key.verify(signature,data)
                return True
            except InvalidSignature:
                continue
        return False
    except (ValueError,TypeError,KeyError,OSError,InvalidSignature):
        return False

def publish_pending(*, limit=20, force=True):
    settings=get_settings()
    if not settings.witness_url:
        return []
    if not settings.witness_url.startswith('https://'):
        raise ValueError('witness_https_required')
    results=[]
    with transaction() as conn:
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(7301004)')).scalar():
            return []
        now=datetime.now(timezone.utc)
        last=conn.execute(select(anchor_config.c.value).where(anchor_config.c.key=='witness:last_attempt')).scalar()
        if not force and last and (now-datetime.fromisoformat(last)).total_seconds()<settings.witness_publish_interval_seconds:
            return []
        stmt=pg_insert(anchor_config).values(key='witness:last_attempt',value=now.isoformat())
        conn.execute(stmt.on_conflict_do_update(index_elements=[anchor_config.c.key],set_={'value':now.isoformat()}))
        pending=conn.execute(select(batches).where(batches.c.witness_status=='PENDING').order_by(batches.c.created_at).limit(limit)).mappings().all()
        for batch in pending:
            status='PENDING'; receipt=None; error=None
            try:
                with httpx.Client(verify=context(ca=settings.witness_tls_ca),timeout=10,trust_env=False) as client:
                    response=client.post(settings.witness_url.rstrip('/')+'/roots',json=message_for(batch),
                        headers={'Authorization':'Bearer '+Path(settings.witness_token_file).read_text().strip()})
                if response.status_code == 409:
                    status='CONFLICT'; error='witness_root_conflict'
                else:
                    response.raise_for_status()
                    receipt=response.json()
                    if not check_receipt(receipt,message_for(batch),settings.witness_public_key_file):
                        status='CONFLICT'; error='witness_receipt_invalid'; receipt=None
                    else:
                        status='PUBLISHED'
            except (httpx.HTTPError,OSError,ValueError):
                error='witness_unavailable'
            conn.execute(update(batches).where(batches.c.id==batch['id']).values(witness_status=status,
                witness_receipt=receipt,witness_error=error,witness_attempts=batch['witness_attempts']+1))
            results.append({'batch_id':batch['id'],'status':status})
            if status=='PENDING':
                break
    return results
