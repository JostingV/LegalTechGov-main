"""Local infrastructure probes. Only synthetic assignment fixtures are changed."""
import json,os,ssl,socket,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx,psycopg
from sqlalchemy import text,select,delete,update
from pilot.db import transaction,case_assignments,assignment_overrides
from pilot.expediente.assignments import apply_seed
from pilot.config import get_settings

def http(path,identity=None,tls12=False):
    ctx=ssl.create_default_context(cafile='/identity/ca-and-crl.pem')
    ctx.verify_flags|=ssl.VERIFY_CRL_CHECK_LEAF
    if identity:ctx.load_cert_chain(identity+'/service.crt',identity+'/service.key')
    if tls12:ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_2
    with httpx.Client(verify=ctx,trust_env=False,timeout=5) as client:return client.get(path)

def baseline():
    results={}
    response=http('https://portal-service:8443/api/health')
    results['missing_client_certificate_rejected']=response.status_code in {400,403}
    try: http('https://edge:8443/api/health',tls12=True);results['tls12_rejected']=False
    except httpx.HTTPError:results['tls12_rejected']=True
    with transaction() as conn:
        before=conn.execute(select(case_assignments.c.confirmed_at).order_by(case_assignments.c.id).limit(1)).scalar()
        try:apply_seed(conn,Path('/tmp/nonexistent-assignment-source.json'))
        except OSError:pass
        after=conn.execute(select(case_assignments.c.confirmed_at).order_by(case_assignments.c.id).limit(1)).scalar()
        results['unavailable_source_does_not_renew_assignments']=before==after
        results['fields_encrypted']=conn.execute(text("SELECT count(*)>0 AND bool_and(payload::jsonb ? '$sealed') FROM integrity.records WHERE NOT suppressed AND payload::text <> '{}'" )).scalar()
        results['api_cannot_delete_audit']=not conn.execute(text("SELECT has_table_privilege('ltg_api','audit.access_log','DELETE')")).scalar()
        results['api_cannot_delete_integrity_records']=not conn.execute(text("SELECT has_table_privilege('ltg_api','integrity.records','DELETE')")).scalar()
        results['worker_cannot_update_audit']=not conn.execute(text("SELECT has_table_privilege('ltg_worker','audit.access_log','UPDATE')")).scalar()
        results['worker_cannot_write_workflow']=not conn.execute(text("SELECT has_table_privilege('ltg_worker','workflow.evaluations','INSERT')")).scalar()
        results['database_tls13']=conn.execute(text('SELECT version FROM pg_stat_ssl WHERE pid=pg_backend_pid()')).scalar()=='TLSv1.3'
    cfg={'host':'postgres','dbname':'legaltechgov','user':'ltg_api','sslmode':'verify-full','sslrootcert':'/identity/ca.crt',
         'sslcert':'/identity/service.crt','sslkey':'/identity/service.key','connect_timeout':4}
    for name,sql in [('api_cannot_modify_audit','UPDATE audit.access_log SET reason=reason WHERE false'),
                     ('api_cannot_create_tables','CREATE TABLE workflow.zt_forbidden_test(id int)')]:
        try:
            with psycopg.connect(**cfg) as conn:
                conn.execute(sql);conn.rollback()
            results[name]=False
        except psycopg.errors.InsufficientPrivilege:results[name]=True
    for name,overrides in [('plaintext_database_rejected',{'sslmode':'disable'}),
        ('database_without_client_certificate_rejected',{'sslcert':'/tmp/nonexistent.crt','sslkey':'/tmp/nonexistent.key'}),
        ('cross_identity_database_rejected',{'dbname':'keycloak'})]:
        try:
            with psycopg.connect(**{**cfg,**overrides}):pass
            results[name]=False
        except psycopg.OperationalError:results[name]=True
    return results

def assignment(command,subject):
    assert subject.startswith('zt-test-')
    with transaction() as conn:
        if command=='stale':
            conn.execute(update(case_assignments).where(case_assignments.c.subject==subject).values(confirmed_at=text("now()-interval '10 minutes'")))
        if command=='reconcile':apply_seed(conn,get_settings().assignments_file)
        if command=='cleanup':
            conn.execute(delete(case_assignments).where(case_assignments.c.subject==subject))
            conn.execute(delete(assignment_overrides).where(assignment_overrides.c.subject==subject))
    return {'done':True}

def probe(command):
    target='https://security-manager:8443/status'
    if command=='valid':return {'accepted':http(target,'/probe').status_code==200}
    if command=='violate':return {'denied':http('https://portal-service:8443/api/health','/probe').status_code==403}
    if command=='revoked':
        try:http(target,'/probe');return {'rejected':False}
        except httpx.HTTPError:return {'rejected':True}

if __name__=='__main__':
    command=sys.argv[1]
    result=baseline() if command=='baseline' else probe(sys.argv[2]) if command=='probe' else assignment(command,sys.argv[2])
    print('RESULT_JSON='+json.dumps(result))
