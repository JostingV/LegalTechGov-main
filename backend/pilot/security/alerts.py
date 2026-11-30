"""Persistent, pseudonymous security alerts, each committed to the integrity log."""
import hashlib,hmac,uuid
from datetime import datetime,timezone,timedelta
from sqlalchemy import select,func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from ..config import get_settings
from ..db import security_alerts,access_log

def pseudonym(value):
    return hmac.new(get_settings().case_pseudonym_key.encode(),str(value).encode(),hashlib.sha256).hexdigest()

def emit(conn,kind,subject_ref,detail,*,dedup_key,severity='HIGH'):
    from ..integrity.registry import append_record
    ident=str(uuid.uuid4())
    stmt=pg_insert(security_alerts).values(id=ident,dedup_key=dedup_key,kind=kind,severity=severity,subject_ref=subject_ref,detail=detail)
    inserted=conn.execute(stmt.on_conflict_do_nothing(index_elements=[security_alerts.c.dedup_key])).rowcount
    if inserted:
        record=append_record(conn,'security_alert','',{'alert_id':ident,'kind':kind,'severity':severity,
            'subject_ref':subject_ref,'detail':detail},event_id='security-alert:'+ident,source='security')
        conn.execute(security_alerts.update().where(security_alerts.c.id==ident).values(integrity_record_id=record['record_id']))
    return bool(inserted)

def denied_access(conn,subject):
    settings=get_settings(); now=datetime.now(timezone.utc)
    count=conn.execute(select(func.count()).select_from(access_log).where(access_log.c.subject==subject,
        access_log.c.decision=='deny',access_log.c.ts>=now-timedelta(seconds=settings.security_alert_window_seconds))).scalar()
    if count>=settings.security_alert_threshold:
        ref=pseudonym(subject); window=int(now.timestamp())//settings.security_alert_window_seconds
        emit(conn,'REPEATED_ACCESS_DENIAL',ref,{'count':count,'window_seconds':settings.security_alert_window_seconds},
             dedup_key=f'denial:{ref[:24]}:{window}')

def collect_pki_events():
    import os
    from .tls import client
    from ..db import transaction
    url=os.getenv('SECURITY_MANAGER_URL','')
    if not url: return
    with client(timeout=5) as http:
        response=http.get(url.rstrip('/')+'/events');response.raise_for_status()
        items=response.json()['items']
    with transaction() as conn:
        for item in items:
            if item['kind'] not in {'MTLS_REJECTED','CERTIFICATE_REVOKED','CERTIFICATE_EXPIRING'}: continue
            emit(conn,item['kind'],pseudonym(item['identity']),{'observed_at':item['at'],**item['detail']},
                 dedup_key='pki:'+item['id'])
