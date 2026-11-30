"""Review lots for COGEP: neutral criteria, random sampling, explained priority.

No judge field, grouping dimension, or identity is kept in this context. The
random item ID is generated afresh per case and lot, not a hash of a judge.
"""
from __future__ import annotations

import math
import secrets
import uuid
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator, ValidationError
from sqlalchemy import select, text, update

from integration import sha256_hex
from ..db import review_batches, review_items, workflow_runs, workflow_schedules, transaction
from ..errors import PilotError
from ..expediente.source import CaseRepository, ordered_activities
from ..integrity.registry import append_record
from .ports import knowledge_fingerprint
from .runtime import enqueue, get_run, now
from .service import latest_evaluation


class Criteria(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['SAMPLE', 'UNIT', 'PERIOD'] = 'SAMPLE'
    unit: str | None = Field(default=None, min_length=1, max_length=40)
    start: date | None = None
    end: date | None = None
    size: int = Field(default=10, ge=1, le=200)
    random_percent: int = Field(default=20, ge=10, le=100)

    @model_validator(mode='after')
    def neutral_scope(self):
        if self.kind == 'UNIT' and not self.unit:
            raise ValueError('unit_required')
        if self.kind != 'UNIT' and self.unit:
            raise ValueError('unexpected_unit')
        if self.kind == 'PERIOD' and (not self.start or not self.end or self.end < self.start):
            raise ValueError('period_required')
        if self.kind != 'PERIOD' and (self.start or self.end):
            raise ValueError('unexpected_period')
        return self


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    criteria: Criteria = Field(default_factory=Criteria)
    reason: str = Field(min_length=5, max_length=500)

    @model_validator(mode='after')
    def meaningful_reason(self):
        if len(self.reason.strip()) < 5:
            raise ValueError('reason_required')
        return self


def guarded_request(body, subject):
    """Audit rejected criteria too; do not store an attempted judge identity."""
    try:
        return BatchRequest.model_validate(body)
    except ValidationError as exc:
        with transaction() as conn:
            append_record(conn, 'review_batch_rejected', '',
                {'request_hash': sha256_hex(body), 'requested_by': subject,
                 'code': 'neutral_criteria_required', 'reason_hash': sha256_hex(body.get('reason', ''))},
                event_id='lot-rejected:' + str(uuid.uuid4()), source='workflow')
        raise PilotError(422, 'neutral_criteria_required',
            'Solo se admiten unidad, período de actuaciones o muestreo; nunca filtros por juez') from exc


def priority(evaluation):
    if not evaluation:
        return {'rank': 1, 'reason': 'Sin evaluación previa: requiere comprobar cobertura', 'rules': []}
    rules = evaluation.get('rule_results') or []
    for rank, state, message in [(0, 'INCUMPLE', 'Plazo excedido'), (1, 'ALERTA', 'Alerta de plazo'),
                                  (2, 'NO_EVALUABLE', 'Evidencia insuficiente'), (3, 'CUMPLE', 'Control de cobertura')]:
        selected = [{'rule_id': r.get('regla'), 'status': state} for r in rules if r.get('estado') == state]
        if selected:
            return {'rank': rank, 'reason': message + ': verificar las reglas indicadas', 'rules': selected}
    return {'rank': 2, 'reason': 'Sin reglas aplicables: requiere revisión de cobertura', 'rules': []}


def eligible(conn, subject, criteria):
    repo = CaseRepository()
    result = []
    for entry in repo.list_assigned(conn, subject):
        if entry.process_code != '141':
            continue  # do not apply COGEP Sumario to other procedures
        raw = repo.load_raw(entry)
        if criteria.kind == 'UNIT' and str((raw.get('cabecera') or {}).get('IdJudicatura', '')) != criteria.unit:
            continue
        if criteria.kind == 'PERIOD':
            dates = [str(a.get('FechaProvidencia', ''))[:10] for a in ordered_activities(raw)]
            if not any(criteria.start.isoformat() <= d <= criteria.end.isoformat() for d in dates):
                continue
        ev = latest_evaluation(conn, entry.case_ref)
        result.append((entry, priority(dict(ev) if ev else None)))
    return result


def create_batch(conn, *, subject, body, key):
    criteria = body.criteria
    spec = criteria.model_dump(mode='json')
    conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:k,13))'), {'k': subject + ':' + key})
    old = conn.execute(select(review_batches).where(review_batches.c.requested_by == subject,
                      review_batches.c.idempotency_key == key)).mappings().first()
    if old:
        if old['criteria'] != spec or old['reason'] != body.reason:
            raise PilotError(409, 'idempotency_conflict', 'La clave pertenece a otro lote')
        return batch_detail(conn, old['id'])
    candidates = eligible(conn, subject, criteria)
    if not candidates:
        raise PilotError(422, 'empty_batch', 'No hay causas 141 asignadas y vigentes para ese criterio')
    size = min(criteria.size, len(candidates))
    rng = secrets.SystemRandom()
    random_count = max(1, math.ceil(size * criteria.random_percent / 100))
    random_items = rng.sample(candidates, random_count)
    random_refs = {e.case_ref for e, _ in random_items}
    remaining = [(e, p) for e, p in candidates if e.case_ref not in random_refs]
    rng.shuffle(remaining)  # avoid deterministic identity or source ordering on ties
    selected = random_items + sorted(remaining, key=lambda item: item[1]['rank'])[:size-random_count]
    batch_id = str(uuid.uuid4())
    version = knowledge_fingerprint()
    rec = append_record(conn, 'review_batch_requested', '',
        {'batch_id': batch_id, 'requested_by': subject, 'criteria': spec,
         'reason_hash': sha256_hex(body.reason), 'rule_version': version,
         'selected_count': size, 'random_count': random_count},
        event_id='review-batch:' + batch_id, source='workflow')
    conn.execute(review_batches.insert().values(id=batch_id, requested_by=subject, idempotency_key=key,
        criteria=spec, reason=body.reason, rule_version=version, integrity_record_id=rec['record_id']))
    for entry, _ in selected:
        item_id = str(uuid.uuid4())
        run = enqueue(conn, case_ref=entry.case_ref, requested_by=subject, purpose='AUDIT',
                      key='lot:' + item_id, batch_id=batch_id)
        conn.execute(review_items.insert().values(id=item_id, batch_id=batch_id, case_ref=entry.case_ref,
            run_id=run['id'], random_selection=entry.case_ref in random_refs))
    return batch_detail(conn, batch_id)


def batch_detail(conn, batch_id):
    batch = conn.execute(select(review_batches).where(review_batches.c.id == batch_id)).mappings().first()
    if batch is None:
        raise PilotError(404, 'batch_not_found', 'Lote de revisión no encontrado')
    items = []
    from .service import get_evaluation
    for item in conn.execute(select(review_items).where(review_items.c.batch_id == batch_id)).mappings():
        run = get_run(conn, item['run_id'])
        ev = get_evaluation(conn, run['evaluation_id']) if run['evaluation_id'] else None
        items.append({'item_id': item['id'], 'status': run['status'], 'step': run['step'],
            'random_selection': item['random_selection'], 'priority': priority(ev)})
    return {'batch_id': batch_id, 'requested_by': batch['requested_by'], 'criteria': batch['criteria'],
        'reason': batch['reason'], 'rule_version': batch['rule_version'],
        'priority_policy': 'COGEP-PRIORITY-v1', 'integrity_record_id': batch['integrity_record_id'],
        'items': sorted(items, key=lambda i: (i['priority']['rank'], i['item_id'])),
        'completed': sum(i['status'] in {'AWAITING_REVIEW','COMPLETED','FAILED','CANCELLED'} for i in items),
        'total': len(items), 'created_at': batch['created_at'].isoformat()}


def schedule_due():
    with transaction() as conn:
        due = conn.execute(select(workflow_schedules).where(workflow_schedules.c.enabled.is_(True),
            workflow_schedules.c.next_run_at <= now()).with_for_update(skip_locked=True)).mappings().all()
        for schedule in due:
            body = BatchRequest(criteria=Criteria(**schedule['criteria']), reason=schedule['reason'])
            try:
                with conn.begin_nested():
                    batch = create_batch(conn, subject=schedule['requested_by'], body=body,
                        key='schedule:' + sha256_hex([schedule['id'], schedule['next_run_at'].isoformat()])[:40])
                values = {'last_batch_id': batch['batch_id'], 'last_error': None}
            except PilotError as exc:
                values = {'last_error': exc.code}
                append_record(conn, 'review_schedule_skipped', '',
                    {'schedule_id': schedule['id'], 'code': exc.code, 'requested_by': schedule['requested_by']},
                    event_id='schedule-skip:' + str(uuid.uuid4()), source='workflow')
            conn.execute(update(workflow_schedules).where(workflow_schedules.c.id == schedule['id']).values(
                **values, next_run_at=now() + timedelta(days=schedule['interval_days'])))
