"""Private preparation and review; immutable, aggregate-only public releases.

The release policy is intentionally narrow. No arbitrary filters, judge units,
dates, identifiers, document text, or user-written metadata enter public data.
Each case may contribute to at most one published version, including withdrawn
versions, preventing consecutive overlapping-cohort differencing.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import select, update, text

from integration import sha256_hex
from ..db import open_datasets as datasets, evaluations, suppression_marks
from ..errors import PilotError
from ..integrity.registry import append_record, get_record, verify_record, proof_for
from ..integrity.anchor import get_anchor
from ..security.authz import ensure_distinct
from ..workflow.service import get_evaluation
from ..xai.integrity import check_evaluation_content, check_document_sources
from ..xai.extraction import case_documents
from ..expediente.source import CaseRepository, case_source_root, ordered_activities, sanitize_case
from ..workflow.ports import PORTS

K = 5
SCHEMA = 'cogep-aggregate-v1'
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'
TITLE = 'Estadísticas agregadas de revisión del piloto COGEP'
DESCRIPTION = ('Evaluaciones del proceso 141 confirmadas por un revisor humano. '
    'Datos de un piloto local, sin representatividad del sistema judicial. '
    'No permiten valorar jueces ni fundamentación jurídica. Cada causa contribuye a una sola versión.')
FIELDS = ['process', 'outcome', 'cases_rounded']
OUTCOMES = {'PLAZO_EXCEDIDO', 'ALERTA', 'SIN_EVIDENCIA', 'DENTRO_PLAZO'}


def now():
    return datetime.now(timezone.utc)


def outcome(ev):
    states = {r.get('estado') for r in ev.get('rule_results', [])}
    return ('PLAZO_EXCEDIDO' if 'INCUMPLE' in states else 'ALERTA' if 'ALERTA' in states
            else 'SIN_EVIDENCIA' if 'NO_EVALUABLE' in states or not states else 'DENTRO_PLAZO')


def aggregate(rows):
    counts = Counter(outcome(ev) for ev in rows)
    # Do not disclose totals/suppressed counts: they enable complementary subtraction.
    return [{'process': '141', 'outcome': label, 'cases_rounded': count // K * K}
            for label, count in sorted(counts.items()) if count >= K]


def manifest():
    return {'schema': SCHEMA, 'title': TITLE, 'description': DESCRIPTION, 'license': LICENSE,
            'language': 'es', 'scope': 'LOCAL_PILOT', 'privacy_policy': 'AGGREGATE_NONOVERLAPPING_V1',
            'minimum_cell_size': K, 'rounding_base': K, 'source': 'HUMAN_CONFIRMED_EVALUATIONS',
            'fields': [{'name': 'process', 'type': 'string', 'description': 'Proceso COGEP 141'},
                       {'name': 'outcome', 'type': 'string', 'description': 'Categoría de control de plazos'},
                       {'name': 'cases_rounded', 'type': 'integer', 'description': 'Casos, redondeados hacia abajo a múltiplos de 5'}],
            'limitations': ['Se omiten celdas con menos de cinco casos.',
                            'No se publican totales, fechas, unidades, identidades ni textos.',
                            'El umbral reduce exposición; no demuestra anonimato frente a toda información auxiliar.',
                            'Publicación local; una difusión institucional requiere decisión del responsable de datos.']}


def validate_public(data, meta):
    if meta != manifest() or not isinstance(data, list) or not data:
        return False
    labels = set()
    for row in data:
        if not isinstance(row, dict) or set(row) != set(FIELDS) or row['process'] != '141':
            return False
        n = row['cases_rounded']
        if row['outcome'] not in OUTCOMES or row['outcome'] in labels or type(n) is not int or n < K or n % K:
            return False
        labels.add(row['outcome'])
    return True


def checksum(data, meta):
    return sha256_hex({'manifest': meta, 'data': data})


def get_dataset(conn, dataset_id, *, lock=False):
    stmt = select(datasets).where(datasets.c.id == dataset_id)
    row = conn.execute(stmt.with_for_update() if lock else stmt).mappings().first()
    if row is None:
        raise PilotError(404, 'dataset_not_found', 'Dataset no encontrado')
    return row


def private_view(row):
    return {k: row[k] for k in ('id', 'version', 'status', 'created_by', 'reviewed_by', 'review_reason',
        'data', 'manifest', 'content_hash', 'prepared_record_id', 'approval_record_id', 'publication_record_id')}


def spent_cases(conn, exclude=None):
    rows = conn.execute(select(datasets.c.id, datasets.c.provenance).where(datasets.c.published_at.is_not(None))).all()
    return {p['case_ref'] for row in rows if row.id != exclude for p in row.provenance}


def source_valid(conn, ev):
    record = get_record(conn, ev['integrity_record_id'])
    if not record or record['suppressed']:
        return False
    payload = record['payload']
    if not check_evaluation_content(ev, payload.get('content', payload))['valid']:
        return False
    if not ev['reviews'] or ev['review_status'] != 'CONFIRMED' or ev['reviews'][-1]['decision'] != 'CONFIRMED':
        return False
    entry = CaseRepository().get(conn, ev['case_ref'])
    raw = CaseRepository().load_raw(entry)
    if case_source_root(raw)[0] != ev['case_source_root']:
        return False
    clean = sanitize_case(raw)
    if sha256_hex({'cabecera': clean.get('cabecera'), 'actividades': ordered_activities(clean)}) != ev['input_hash']:
        return False
    paths = case_documents(PORTS.cases_dir, entry.case_number) if PORTS.cases_dir else []
    return check_document_sources(ev['xai'].get('documents', []), paths)['unchanged']


def prepare(conn, *, subject, key):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301020)'))
    old = conn.execute(select(datasets).where(datasets.c.created_by == subject,
                                            datasets.c.idempotency_key == key)).mappings().first()
    if old:
        return private_view(old)
    used = spent_cases(conn)
    suppressed = set(conn.execute(select(suppression_marks.c.subject_ref)).scalars())
    # Select the latest evaluation of every case before filtering approval status.
    latest = conn.execute(select(evaluations).distinct(evaluations.c.case_ref)
        .order_by(evaluations.c.case_ref, evaluations.c.created_at.desc(), evaluations.c.id.desc())).mappings().all()
    accepted = []
    for row in latest:
        if row['case_ref'] in used | suppressed or row['process_code'] != '141' or row['review_status'] != 'CONFIRMED':
            continue
        ev = get_evaluation(conn, row['id'])
        if source_valid(conn, ev):
            accepted.append(ev)
    data = aggregate(accepted)
    if not data:
        raise PilotError(422, 'privacy_threshold', 'Se necesitan al menos cinco causas confirmadas en una misma categoría y aún no publicadas')
    # Persist provenance only for contributing cells; never expose it in public endpoints.
    visible = {r['outcome'] for r in data}
    provenance = [{'case_ref': ev['case_ref'], 'evaluation_id': ev['evaluation_id'],
                   'result_hash': ev['result_hash'], 'review_record_id': ev['reviews'][-1]['integrity_record_id']}
                  for ev in accepted if outcome(ev) in visible]
    meta = manifest()
    digest = checksum(data, meta)
    dataset_id = str(uuid.uuid4())
    last = conn.execute(select(datasets.c.version).order_by(datasets.c.version.desc()).limit(1)).scalar() or 0
    rec = append_record(conn, 'opendata_prepared', '',
        {'dataset_id': dataset_id, 'version': last+1, 'content_hash': digest, 'schema': SCHEMA,
         'creator_ref': sha256_hex(subject)},
        event_id='dataset-prepared:' + dataset_id, source='opendata')
    conn.execute(datasets.insert().values(id=dataset_id, version=last+1, status='DRAFT',
        created_by=subject, idempotency_key=key, provenance=provenance, data=data, manifest=meta,
        content_hash=digest, prepared_record_id=rec['record_id']))
    return private_view(get_dataset(conn, dataset_id))


def validate_snapshot(conn, row, *, require_anchor=False):
    if not validate_public(row['data'], row['manifest']) or checksum(row['data'], row['manifest']) != row['content_hash']:
        raise PilotError(409, 'dataset_modified', 'El contenido no coincide con el dataset preparado')
    used = spent_cases(conn, exclude=row['id'])
    source_rows = []
    for source in row['provenance']:
        if source['case_ref'] in used:
            raise PilotError(409, 'overlapping_release', 'Una causa ya contribuye a otra versión publicada')
        ev = get_evaluation(conn, source['evaluation_id'])
        if ev['result_hash'] != source['result_hash'] or not source_valid(conn, ev):
            raise PilotError(409, 'source_changed', 'La evidencia cambió o dejó de ser válida')
        if ev['reviews'][-1]['integrity_record_id'] != source['review_record_id']:
            raise PilotError(409, 'review_changed', 'La revisión de origen cambió')
        if require_anchor:
            for record_id in (ev['integrity_record_id'], source['review_record_id']):
                if not verify_record(conn, record_id, get_anchor()).get('valid'):
                    raise PilotError(409, 'source_not_anchored', 'La evaluación y su revisión deben estar ancladas y verificadas')
        source_rows.append(ev)
    if aggregate(source_rows) != row['data']:
        raise PilotError(409, 'provenance_mismatch', 'Las estadísticas no coinciden con su procedencia')
    record = get_record(conn, row['prepared_record_id'])
    prepared = record['payload'].get('content', {}) if record else {}
    if any(prepared.get(k) != v for k, v in {'content_hash': row['content_hash'],
            'dataset_id': row['id'], 'version': row['version'], 'creator_ref': sha256_hex(row['created_by'])}.items()):
        raise PilotError(409, 'dataset_modified', 'La huella difiere del registro de preparación')


def review(conn, *, dataset_id, subject, decision, reason):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301020)'))
    row = get_dataset(conn, dataset_id, lock=True)
    ensure_distinct(subject, row['created_by'])
    if row['status'] != 'DRAFT':
        raise PilotError(409, 'dataset_not_draft', 'El dataset ya fue revisado')
    if decision not in {'APPROVED', 'REJECTED'} or len(reason.strip()) < 5:
        raise PilotError(422, 'invalid_dataset_review', 'La revisión exige decisión y motivo')
    if decision == 'APPROVED':
        validate_snapshot(conn, row)
    rec = append_record(conn, 'opendata_reviewed', '',
        {'dataset_id': dataset_id, 'content_hash': row['content_hash'], 'decision': decision,
         'reviewer_ref': sha256_hex(subject), 'reason_hash': sha256_hex(reason)},
        event_id='dataset-review:' + dataset_id, source='opendata', references=[row['prepared_record_id']])
    conn.execute(update(datasets).where(datasets.c.id == dataset_id).values(status=decision,
        reviewed_by=subject, review_reason=reason, approval_record_id=rec['record_id']))
    return private_view(get_dataset(conn, dataset_id))


def publish(conn, *, dataset_id, subject):
    # Serialize publications and suppression so no withdrawn source can slip through.
    conn.execute(text('SELECT pg_advisory_xact_lock(7301020)'))
    row = get_dataset(conn, dataset_id, lock=True)
    ensure_distinct(subject, row['created_by'])
    if row['status'] == 'PUBLISHED':
        return private_view(row)
    if row['status'] != 'APPROVED':
        raise PilotError(409, 'approval_required', 'Se requiere aprobación independiente antes de publicar')
    approval = get_record(conn, row['approval_record_id'])
    content = approval['payload'].get('content', {}) if approval else {}
    if any(content.get(k) != v for k, v in {'dataset_id': dataset_id, 'decision': 'APPROVED',
            'content_hash': row['content_hash'], 'reviewer_ref': sha256_hex(row['reviewed_by'])}.items()):
        raise PilotError(409, 'approval_modified', 'La aprobación no coincide con su evidencia')
    validate_snapshot(conn, row, require_anchor=True)
    for record_id in (row['prepared_record_id'], row['approval_record_id']):
        if not verify_record(conn, record_id, get_anchor()).get('valid'):
            raise PilotError(409, 'publication_anchor_pending', 'La preparación y aprobación deben estar ancladas; reintente después del anclaje')
    rec = append_record(conn, 'opendata_published', '',
        {'dataset_id': dataset_id, 'version': row['version'], 'content_hash': row['content_hash']},
        event_id='dataset-published:' + dataset_id, source='opendata', references=[row['approval_record_id']])
    conn.execute(update(datasets).where(datasets.c.id == dataset_id).values(status='PUBLISHED',
        published_at=now(), publication_record_id=rec['record_id']))
    return private_view(get_dataset(conn, dataset_id))


def withdraw(conn, *, dataset_id, subject, reason):
    conn.execute(text('SELECT pg_advisory_xact_lock(7301020)'))
    row = get_dataset(conn, dataset_id, lock=True)
    if row['status'] == 'WITHDRAWN':
        return private_view(row)
    if row['status'] not in {'PUBLISHED', 'APPROVED'} or len(reason.strip()) < 5:
        raise PilotError(409, 'withdrawal_invalid', 'Solo pueden retirarse datasets aprobados o publicados con motivo')
    append_record(conn, 'opendata_withdrawn', '',
        {'dataset_id': dataset_id, 'actor_ref': sha256_hex(subject), 'reason_hash': sha256_hex(reason)},
        event_id='dataset-withdraw:' + dataset_id, source='opendata', references=[row['prepared_record_id']])
    conn.execute(update(datasets).where(datasets.c.id == dataset_id).values(status='WITHDRAWN', withdrawn_at=now()))
    return private_view(get_dataset(conn, dataset_id))


def public_dataset(conn, dataset_id):
    row = get_dataset(conn, dataset_id)
    if row['status'] == 'WITHDRAWN':
        raise PilotError(410, 'dataset_withdrawn', 'Dataset retirado')
    if row['status'] != 'PUBLISHED':
        raise PilotError(404, 'dataset_not_found', 'Dataset no publicado')
    record = get_record(conn, row['prepared_record_id'])
    if (not validate_public(row['data'], row['manifest']) or checksum(row['data'], row['manifest']) != row['content_hash']
            or not record or record['payload'].get('content', {}).get('content_hash') != row['content_hash']):
        raise PilotError(409, 'dataset_modified', 'La comprobación de integridad del dataset falló')
    # Public content must agree with the anchored preparation record, not just its mutable SQL hash.
    for field, record_type in [('prepared_record_id', 'opendata_prepared'),
                               ('approval_record_id', 'opendata_reviewed'),
                               ('publication_record_id', 'opendata_published')]:
        linked = get_record(conn, row[field]) if row[field] else None
        content = linked['payload'].get('content', {}) if linked else {}
        if not linked or linked['record_type'] != record_type or content.get('dataset_id') != row['id'] or content.get('content_hash') != row['content_hash']:
            raise PilotError(409, 'dataset_modified', 'La cadena de publicación no corresponde al dataset')
        if field == 'approval_record_id' and content.get('decision') != 'APPROVED':
            raise PilotError(409, 'approval_required', 'No existe aprobación válida')
        if not verify_record(conn, row[field], get_anchor()).get('valid'):
            raise PilotError(503, 'dataset_unverifiable', 'La evidencia de publicación aún no está anclada o no puede verificarse ahora')
    return row


CONTEXT = {'dcat': 'http://www.w3.org/ns/dcat#', 'dct': 'http://purl.org/dc/terms/',
           'spdx': 'http://spdx.org/rdf/terms#', 'xsd': 'http://www.w3.org/2001/XMLSchema#'}


def distribution_bytes(row, fmt):
    if fmt == 'json':
        return (json.dumps({'manifest': row['manifest'], 'data': row['data']}, ensure_ascii=False,
                           sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')
    if fmt == 'csv':
        buf = io.StringIO(newline='')
        writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(row['data'])
        return buf.getvalue().encode('utf-8')
    raise PilotError(422, 'unsupported_format', 'Formatos disponibles: json, csv y metadatos jsonld')


def dcat(row, base):
    url = base.rstrip('/') + '/api/public/opendata/datasets/' + row['id']
    distributions = []
    for fmt, media in [('json', 'application/json'), ('csv', 'text/csv')]:
        raw = distribution_bytes(row, fmt)
        distributions.append({'@id': url + '/' + fmt, '@type': 'dcat:Distribution',
            'dcat:downloadURL': {'@id': url + '/' + fmt}, 'dcat:mediaType': {'@id': 'https://www.iana.org/assignments/media-types/' + media},
            'dct:license': {'@id': LICENSE}, 'dcat:byteSize': len(raw),
            'spdx:checksum': {'@type': 'spdx:Checksum',
                'spdx:algorithm': {'@id': 'spdx:checksumAlgorithm_sha256'},
                'spdx:checksumValue': hashlib.sha256(raw).hexdigest()}})
    return {'@context': CONTEXT, '@id': url, '@type': 'dcat:Dataset',
            'dct:identifier': row['id'], 'dct:title': TITLE, 'dct:description': DESCRIPTION,
            'dct:license': {'@id': LICENSE}, 'dcat:version': str(row['version']),
            'dct:issued': {'@value': row['published_at'].isoformat(), '@type': 'xsd:dateTime'},
            'dcat:distribution': distributions}


def public_proof(conn, row):
    proof = proof_for(conn, row['prepared_record_id'])
    publication = get_record(conn, row['publication_record_id'])
    # This event contains only dataset/version/hash and opaque approval reference,
    # unlike the private preparation and review records. Its salt may be disclosed.
    bundle = {'format': 's7-proof-v2', 'proof': proof_for(conn, row['publication_record_id']),
              'record': publication['payload'], 'salt': publication['salt']}
    return {'dataset_id': row['id'], 'content_hash': row['content_hash'], 'schema': SCHEMA,
            'preparation': proof, 'verification': verify_record(conn, row['prepared_record_id'], get_anchor()),
            'publication_bundle': bundle,
            'publication_status': verify_record(conn, row['publication_record_id'], get_anchor()).get('status')}
