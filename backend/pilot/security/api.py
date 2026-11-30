"""Security operations use dedicated roles; responses contain no credentials."""
from datetime import datetime,timezone
from uuid import UUID
from fastapi import APIRouter,Request
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select,update,func
from ..config import get_settings
from ..db import read_only,transaction,security_alerts,case_assignments
from ..errors import PilotError
from ..expediente.assignments import assignment_event,fresh_assignment
from .authz import authorize
from .policy import Perm
from .alerts import pseudonym

router=APIRouter(prefix='/api/v1/security',tags=['Zero Trust'])

class AssignmentEvent(BaseModel):
    model_config=ConfigDict(extra='forbid')
    event_id:UUID
    subject:str=Field(min_length=1,max_length=120,pattern=r'^[A-Za-z0-9._@-]+$')
    case_ref:str=Field(pattern=r'^c-[0-9a-f]{24}$')
    active:bool
    version:int=Field(ge=1,le=9007199254740991)

@router.post('/assignments/events')
def assignments(body:AssignmentEvent,request:Request):
    authorize(request,Perm.ASSIGNMENTS_MANAGE)
    with transaction() as conn:
        return assignment_event(conn,**body.model_dump(exclude={'event_id'}),event_id=str(body.event_id))

@router.get('/alerts')
def alerts(request:Request):
    authorize(request,Perm.AUDIT_READ)
    with read_only() as conn:
        return {'items':[dict(r) for r in conn.execute(select(security_alerts).order_by(security_alerts.c.created_at.desc()).limit(100)).mappings()]}

@router.post('/alerts/{alert_id}/acknowledge')
def acknowledge(alert_id:UUID,request:Request):
    actor=authorize(request,Perm.SECURITY_MANAGE)
    with transaction() as conn:
        changed=conn.execute(update(security_alerts).where(security_alerts.c.id==str(alert_id)).values(
            acknowledged_at=datetime.now(timezone.utc),acknowledged_by=pseudonym(actor.subject)))
        if not changed.rowcount: raise PilotError(404,'alert_not_found','Alerta no encontrada')
    return {'acknowledged':True}

@router.get('/status')
def status(request:Request):
    authorize(request,Perm.AUDIT_READ)
    settings=get_settings()
    with read_only() as conn:
        stale=conn.execute(select(func.count()).select_from(case_assignments).where(~fresh_assignment())).scalar()
        opened=conn.execute(select(func.count()).select_from(security_alerts).where(security_alerts.c.acknowledged_at.is_(None))).scalar()
    return {'mode':settings.zero_trust_mode,'assignment_source':'LOCAL_SNAPSHOT_AND_EVENTS',
        'institutional_directory_validated':False,'assignment_max_age_seconds':settings.assignment_max_age_seconds,
        'assignment_reconcile_seconds':settings.assignment_reconcile_seconds,'stale_assignments':stale,
        'open_alerts':opened,'online_token_introspection':settings.oidc_introspection,
        'secure_cookies':settings.session_cookie_secure,'database_tls':settings.database_tls,
        'workload_identity_configured':bool(settings.service_tls_cert)}
