"""Durable fixed-state multiagent execution. PostgreSQL is the local pilot queue.

Only one executor owns a run (session advisory lock). Every successful step
commits its encrypted checkpoint and integrity event atomically. Restart resumes
from that checkpoint; evaluation persistence is another atomic final step.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
import uuid
from dataclasses import fields
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, update, text

from integration import sha256_hex
from ..db import workflow_runs as runs, get_engine, transaction, read_only, suppression_marks
from ..errors import PilotError
from ..expediente.assignments import is_assigned
from ..expediente.source import CaseRepository
from ..integrity.registry import append_record
from ..xai.extraction import case_documents
from ..xai.legal_index import get_index
from .agents import EvaluationContext, PIPELINE
from .ports import PORTS, knowledge_fingerprint, implementation_fingerprint
from .service import PURPOSES, persist_evaluation
from .contracts import validate_output, output_schema

log = logging.getLogger('pilot.workflow.runtime')
ACTIVE = {'QUEUED', 'RUNNING', 'RETRY_WAIT'}
MAX_ATTEMPTS = 3
_stop = threading.Event()
_thread = None


def now():
    return datetime.now(timezone.utc)


def definition():
    return {'version': 'durable-cogep-1', 'authority': 'HUMAN_ONLY', 'max_attempts': MAX_ATTEMPTS,
            'agents': [{'step': i, 'name': a.name, 'version': a.version,
                        'responsibility': a.responsibility,
                        'requires': [PIPELINE[i-2].name] if i > 1 else [],
                        'input_schema': 'EvaluationContext/v1', 'output_schema_id': a.name + '/v1',
                        'output_schema': output_schema(a.name)}
                       for i, a in enumerate(PIPELINE, 1)],
            'final_step': 'integrity-registration', 'queue': 'PostgreSQL transactional',
            'states': ['QUEUED', 'RUNNING', 'RETRY_WAIT', 'AWAITING_REVIEW', 'COMPLETED', 'FAILED', 'CANCELLED']}


def get_run(conn, run_id):
    row = conn.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
    if row is None:
        raise PilotError(404, 'run_not_found', 'Ejecución no encontrada')
    return row


def public_run(row):
    out = {k: row[k] for k in ('id', 'case_ref', 'requested_by', 'purpose', 'batch_id', 'status',
           'step', 'attempts', 'evaluation_id', 'error_code', 'trace')}
    out['created_at'] = row['created_at'].isoformat()
    out['updated_at'] = row['updated_at'].isoformat()
    out['total_steps'] = len(PIPELINE) + 1
    return out


def enqueue(conn, *, case_ref, requested_by, purpose, key, batch_id=None):
    if purpose not in PURPOSES:
        raise PilotError(422, 'invalid_purpose', 'Propósito no permitido')
    conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:k, 11))'),
                 {'k': requested_by + ':' + key})
    old = conn.execute(select(runs).where(runs.c.requested_by == requested_by,
                                        runs.c.idempotency_key == key)).mappings().first()
    if old:
        if old['case_ref'] != case_ref or old['purpose'] != purpose or old['batch_id'] != batch_id:
            raise PilotError(409, 'idempotency_conflict', 'La clave pertenece a otra solicitud')
        return public_run(old)
    entry = CaseRepository().get(conn, case_ref)
    if not is_assigned(conn, requested_by, case_ref):
        raise PilotError(403, 'case_not_assigned', 'La asignación no está vigente')
    run_id = str(uuid.uuid4())
    conn.execute(runs.insert().values(id=run_id, case_ref=case_ref, requested_by=requested_by,
        purpose=purpose, idempotency_key=key, batch_id=batch_id, priority=10 if batch_id else 100,
        fingerprint=fingerprint(entry, CaseRepository().load_raw(entry)), available_at=now()))
    append_record(conn, 'workflow_run_requested', case_ref,
        {'run_id': run_id, 'purpose': purpose, 'batch_id': batch_id},
        event_id='run-request:' + run_id, source='workflow')
    return public_run(get_run(conn, run_id))


def fingerprint(entry, raw):
    documents = case_documents(PORTS.cases_dir, entry.case_number) if PORTS.cases_dir else []
    return sha256_hex({'raw': sha256_hex(raw), 'knowledge': knowledge_fingerprint(),
        'implementation': implementation_fingerprint(), 'engine': PORTS.engine_version,
        'documents': [(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in documents]})


def snapshot(ctx):
    return {f.name: getattr(ctx, f.name) for f in fields(ctx) if f.name not in {'raw_case', 'legal_index'}}


def validate_run(conn, row):
    if row['status'] == 'CANCELLED':
        raise PilotError(409, 'run_cancelled', 'Ejecución cancelada')
    conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:s,0))'), {'s': row['case_ref']})
    if conn.execute(select(suppression_marks.c.subject_ref).where(
            suppression_marks.c.subject_ref == row['case_ref'])).first():
        raise PilotError(410, 'case_suppressed', 'Causa suprimida')
    if not is_assigned(conn, row['requested_by'], row['case_ref']):
        raise PilotError(403, 'assignment_expired', 'La asignación debe seguir vigente durante la ejecución')


def execute(run_id, *, step_budget=None):
    """step_budget is for crash/restart tests; production always executes to completion."""
    with get_engine().connect() as lock:
        owned = lock.execute(text('SELECT pg_try_advisory_lock(hashtextextended(:id,12))'), {'id': run_id}).scalar()
        lock.commit()
        if not owned:
            return False
        try:
            return _execute(run_id, step_budget=step_budget)
        finally:
            lock.execute(text('SELECT pg_advisory_unlock(hashtextextended(:id,12))'), {'id': run_id})
            lock.commit()


def _execute(run_id, *, step_budget=None):
    try:
        with transaction() as conn:
            row = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().first()
            if row is None or row['status'] not in ACTIVE or row['available_at'] > now():
                return False
            validate_run(conn, row)
            if row['attempts'] >= MAX_ATTEMPTS:
                raise PilotError(409, 'attempts_exhausted', 'Reintentos agotados')
            conn.execute(update(runs).where(runs.c.id == run_id).values(
                status='RUNNING', attempts=row['attempts'] + 1, updated_at=now(), error_code=None))
            entry = CaseRepository().get(conn, row['case_ref'])
        raw = CaseRepository().load_raw(entry)
        stamp = fingerprint(entry, raw)
        if row['fingerprint'] and stamp != row['fingerprint']:
            raise PilotError(409, 'inputs_changed', 'Cambió la fuente, el conocimiento o el código; cree otra ejecución')
        ctx = EvaluationContext(**row['checkpoint'], raw_case=raw) if row['checkpoint'] else EvaluationContext(
            case_ref=entry.case_ref, process_code=entry.process_code, raw_case=raw)
        if row['step'] >= 4 and PORTS.legal_source:
            ctx.legal_index = get_index(PORTS.legal_source)
        trace = list(row['trace'])
        processed = 0
        for step in range(row['step'], len(PIPELINE)):
            agent = PIPELINE[step]
            with read_only() as conn:
                validate_run(conn, get_run(conn, run_id))
            # Refuse to combine artifacts from different source/knowledge versions.
            if fingerprint(entry, CaseRepository().load_raw(entry)) != stamp:
                raise PilotError(409, 'inputs_changed', 'La entrada cambió durante el flujo')
            started = time.perf_counter()
            output = agent.run(ctx)
            validate_output(agent.name, output)
            event = {'step': step + 1, 'agent': agent.name, 'version': agent.version,
                'responsibility': agent.responsibility, 'outcome': 'OK',
                'duration_ms': round((time.perf_counter() - started) * 1000, 2),
                'input_hash': trace[-1]['output_hash'] if trace else stamp,
                'output': output, 'output_hash': sha256_hex(output)}
            trace.append(event)
            with transaction() as conn:
                current = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().first()
                if current is None:
                    return False  # erasure removed the run while an agent was working
                validate_run(conn, current)
                record = append_record(conn, 'workflow_step', entry.case_ref,
                    {'run_id': run_id, 'step': step + 1, 'agent': agent.name, 'version': agent.version,
                     'input_hash': event['input_hash'], 'output_hash': event['output_hash']},
                    event_id=f'run:{run_id}:step:{step+1}', source='workflow')
                event['integrity_record_id'] = record['record_id']
                conn.execute(update(runs).where(runs.c.id == run_id).values(
                    step=step + 1, checkpoint=snapshot(ctx), trace=trace, fingerprint=stamp, updated_at=now()))
            processed += 1
            if step_budget is not None and processed >= step_budget:
                return True
        with transaction() as conn:
            current = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().first()
            if current is None:
                return False
            validate_run(conn, current)
            if fingerprint(entry, CaseRepository().load_raw(entry)) != stamp:
                raise PilotError(409, 'inputs_changed', 'La entrada cambió antes de guardar')
            ev = persist_evaluation(conn, ctx=ctx, trace=trace, entry=entry,
                requested_by=row['requested_by'], purpose=row['purpose'], idempotency_key='run:' + run_id)
            conn.execute(update(runs).where(runs.c.id == run_id).values(
                status='AWAITING_REVIEW' if ev['review_status'] == 'PENDING' else 'COMPLETED',
                evaluation_id=ev['evaluation_id'], step=len(PIPELINE) + 1, trace=trace,
                checkpoint={}, updated_at=now(), error_code=None))
        return True
    except Exception as exc:
        terminal = isinstance(exc, PilotError)
        code = exc.code if terminal else 'agent_execution_failed'
        log.warning('run_failed run=%s code=%s exception=%s', run_id, code, type(exc).__name__)
        with transaction() as conn:
            current = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().first()
            if current is None or current['status'] == 'CANCELLED':
                return False
            status = 'FAILED' if terminal or current['attempts'] >= MAX_ATTEMPTS else 'RETRY_WAIT'
            conn.execute(update(runs).where(runs.c.id == run_id).values(status=status,
                error_code=code, updated_at=now(), available_at=now() + timedelta(seconds=5 * max(1,current['attempts']))))
            # No exception text or document content in failure telemetry.
            append_record(conn, 'workflow_run_failure', current['case_ref'],
                {'run_id': run_id, 'step': current['step'], 'attempt': current['attempts'], 'code': code, 'status': status},
                event_id=f'run:{run_id}:failure:{current["attempts"]}', source='workflow')
        return False


def cancel(conn, run_id):
    row = conn.execute(select(runs).where(runs.c.id == run_id).with_for_update()).mappings().first()
    if row is None:
        raise PilotError(404, 'run_not_found', 'Ejecución no encontrada')
    if row['status'] not in ACTIVE:
        raise PilotError(409, 'run_terminal', 'Esta ejecución ya terminó')
    conn.execute(update(runs).where(runs.c.id == run_id).values(status='CANCELLED', checkpoint={}, updated_at=now()))
    append_record(conn, 'workflow_run_cancelled', row['case_ref'], {'run_id': run_id},
                  event_id='run-cancel:' + run_id, source='workflow')
    return public_run(get_run(conn, run_id))


def tick():
    from .batches import schedule_due
    schedule_due()
    with read_only() as conn:
        due = conn.execute(select(runs.c.id).where(runs.c.status.in_(ACTIVE), runs.c.available_at <= now())
            .order_by(runs.c.priority.desc(), runs.c.created_at).limit(10)).scalars().all()
    for run_id in due:
        if execute(run_id):
            break  # interactive runs are selected again before the next batch item


def start():
    global _thread
    if os.getenv('WORKFLOW_EXECUTOR_ENABLED', '1') != '1' or _thread and _thread.is_alive():
        return
    _stop.clear()
    def loop():
        while not _stop.wait(2):
            try:
                tick()
            except Exception as exc:
                log.warning('workflow_tick_failed exception=%s', type(exc).__name__)
    _thread = threading.Thread(target=loop, name='durable-workflows', daemon=True)
    _thread.start()


def stop():
    _stop.set()
