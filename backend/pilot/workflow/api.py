"""Versioned contracts for durable workflows, neutral lots and schedules."""
import uuid
from datetime import timedelta

from fastapi import APIRouter, Body, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from ..db import transaction, read_only, workflow_runs, review_batches, review_items, workflow_schedules
from ..errors import PilotError
from ..security.authz import authorize
from ..security.policy import Perm
from ..integrity.registry import append_record
from . import runtime, batches

router = APIRouter(prefix='/api/v1', tags=['Workflows y lotes de revisión'])


class RunRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_ref: str = Field(pattern=r'^c-[0-9a-f]+$', max_length=40)
    purpose: str = Field(default='JUDICIAL_SUPPORT', max_length=40)


@router.get('/workflow-definition')
def workflow_definition(request: Request):
    authorize(request, Perm.WORKFLOW_READ)
    return runtime.definition()


@router.post('/workflow-runs', status_code=202)
def create_run(body: RunRequest, request: Request,
               key: str = Header(alias='Idempotency-Key', min_length=1, max_length=80)):
    principal = authorize(request, Perm.WORKFLOW_EVALUATE, body.case_ref)
    with transaction() as conn:
        return runtime.enqueue(conn, case_ref=body.case_ref, requested_by=principal.subject,
                               purpose=body.purpose, key=key)


@router.get('/workflow-runs')
def list_runs(request: Request, case_ref: str = Query(pattern=r'^c-[0-9a-f]+$')):
    authorize(request, Perm.CASE_READ, case_ref)
    with read_only() as conn:
        return {'items': [runtime.public_run(r) for r in conn.execute(select(workflow_runs)
            .where(workflow_runs.c.case_ref == case_ref).order_by(workflow_runs.c.created_at.desc()).limit(50)).mappings()]}


@router.get('/workflow-runs/{run_id}')
def get_run(run_id: str, request: Request):
    with read_only() as conn:
        row = runtime.get_run(conn, run_id)
        authorize(request, Perm.CASE_READ, row['case_ref'])
        return runtime.public_run(row)


@router.post('/workflow-runs/{run_id}/cancel')
def cancel_run(run_id: str, request: Request):
    with transaction() as conn:
        row = runtime.get_run(conn, run_id)
        principal = authorize(request, Perm.CASE_READ, row['case_ref'])
        if principal.subject != row['requested_by']:
            raise PilotError(403, 'not_run_owner', 'Solo el solicitante puede cancelar su ejecución')
        return runtime.cancel(conn, run_id)


@router.post('/review-batches', status_code=202)
def create_batch(request: Request, body: dict = Body(),
                 key: str = Header(alias='Idempotency-Key', min_length=1, max_length=80)):
    principal = authorize(request, Perm.WORKFLOW_BATCH)
    checked = batches.guarded_request(body, principal.subject)
    with transaction() as conn:
        return batches.create_batch(conn, subject=principal.subject, body=checked, key=key)


@router.get('/review-batches')
def list_batches(request: Request):
    authorize(request, Perm.WORKFLOW_BATCH)
    if request.query_params:
        raise PilotError(422, 'batch_filters_forbidden', 'El listado no admite filtros ni agregaciones por juez')
    with read_only() as conn:
        return {'items': [{'batch_id': r['id'], 'created_at': r['created_at'].isoformat(),
                'criteria': r['criteria'], 'requested_by': r['requested_by']} for r in conn.execute(
            select(review_batches).order_by(review_batches.c.created_at.desc()).limit(50)).mappings()]}


@router.get('/review-batches/{batch_id}')
def get_batch(batch_id: str, request: Request):
    authorize(request, Perm.WORKFLOW_BATCH)
    if request.query_params:
        raise PilotError(422, 'batch_filters_forbidden', 'No se admiten agregaciones adicionales')
    with read_only() as conn:
        return batches.batch_detail(conn, batch_id)


@router.get('/review-batches/{batch_id}/items/{item_id}')
def open_item(batch_id: str, item_id: str, request: Request):
    authorize(request, Perm.WORKFLOW_BATCH)
    with read_only() as conn:
        item = conn.execute(select(review_items).where(review_items.c.id == item_id,
                            review_items.c.batch_id == batch_id)).mappings().first()
        if item is None:
            raise PilotError(404, 'item_not_found', 'Caso del lote no encontrado')
        # Opening an item reveals the link to its case only after fresh assignment authorization.
        authorize(request, Perm.CASE_READ, item['case_ref'])
        run = runtime.get_run(conn, item['run_id'])
        return {'item_id': item_id, 'case_ref': item['case_ref'], 'run_id': run['id'],
                'evaluation_id': run['evaluation_id'], 'status': run['status']}


class ScheduleRequest(batches.BatchRequest):
    interval_days: int = Field(default=14, ge=1, le=365)


@router.post('/workflow-schedules', status_code=201)
def create_schedule(request: Request, body: ScheduleRequest):
    principal = authorize(request, Perm.WORKFLOW_BATCH)
    schedule_id = str(uuid.uuid4())
    with transaction() as conn:
        if not batches.eligible(conn, principal.subject, body.criteria):
            raise PilotError(422, 'empty_batch', 'No hay causas asignadas vigentes para programar')
        conn.execute(workflow_schedules.insert().values(id=schedule_id, requested_by=principal.subject,
            criteria=body.criteria.model_dump(mode='json'), reason=body.reason, interval_days=body.interval_days,
            next_run_at=runtime.now()+timedelta(days=body.interval_days)))
        append_record(conn, 'review_schedule_created', '',
            {'schedule_id': schedule_id, 'requested_by': principal.subject, 'interval_days': body.interval_days,
             'criteria': body.criteria.model_dump(mode='json')},
            event_id='schedule:' + schedule_id, source='workflow')
    return {'schedule_id': schedule_id, 'enabled': True, 'interval_days': body.interval_days}


@router.get('/workflow-schedules')
def list_schedules(request: Request):
    principal = authorize(request, Perm.WORKFLOW_BATCH)
    with read_only() as conn:
        return {'items': [dict(r) for r in conn.execute(select(workflow_schedules).where(
            workflow_schedules.c.requested_by == principal.subject)).mappings()]}


class ScheduleState(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool


@router.post('/workflow-schedules/{schedule_id}/state')
def schedule_state(schedule_id: str, body: ScheduleState, request: Request):
    principal = authorize(request, Perm.WORKFLOW_BATCH)
    with transaction() as conn:
        row = conn.execute(select(workflow_schedules).where(workflow_schedules.c.id == schedule_id)
                           .with_for_update()).mappings().first()
        if row is None or row['requested_by'] != principal.subject:
            raise PilotError(404, 'schedule_not_found', 'Programación no encontrada')
        conn.execute(update(workflow_schedules).where(workflow_schedules.c.id == schedule_id).values(
            enabled=body.enabled, next_run_at=runtime.now()+timedelta(days=row['interval_days'])))
        append_record(conn, 'review_schedule_state', '',
            {'schedule_id': schedule_id, 'enabled': body.enabled, 'actor': principal.subject},
            event_id='schedule-state:' + str(uuid.uuid4()), source='workflow')
    return {'schedule_id': schedule_id, 'enabled': body.enabled}
