"""Private governance API and public catalog/download API with separate policies."""
from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ..db import read_only, transaction, open_datasets
from ..errors import PilotError
from ..config import get_settings
from ..security.authz import authorize, principal_of
from ..security.policy import Perm
from . import service

router = APIRouter(tags=['Open Data'])


def governance_reader(request):
    principal = principal_of(request)
    return authorize(request, Perm.OPENDATA_APPROVE if principal.has(Perm.OPENDATA_APPROVE) else Perm.OPENDATA_PREPARE)


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')


@router.post('/api/v1/opendata/datasets', status_code=201)
def prepare(body: EmptyRequest, request: Request,
            key: str = Header(alias='Idempotency-Key', min_length=1, max_length=80)):
    principal = authorize(request, Perm.OPENDATA_PREPARE)
    with transaction() as conn:
        return service.prepare(conn, subject=principal.subject, key=key)


@router.get('/api/v1/opendata/datasets')
def candidates(request: Request):
    governance_reader(request)
    with read_only() as conn:
        return {'items': [service.private_view(r) for r in conn.execute(select(open_datasets)
            .order_by(open_datasets.c.version.desc()).limit(50)).mappings()]}


@router.get('/api/v1/opendata/datasets/{dataset_id}')
def candidate(dataset_id: str, request: Request):
    governance_reader(request)
    with read_only() as conn:
        return service.private_view(service.get_dataset(conn, dataset_id))


class Review(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: str = Field(pattern='^(APPROVED|REJECTED)$')
    reason: str = Field(min_length=5, max_length=1000)


@router.post('/api/v1/opendata/datasets/{dataset_id}/reviews')
def review(dataset_id: str, body: Review, request: Request):
    principal = authorize(request, Perm.OPENDATA_APPROVE)
    with transaction() as conn:
        return service.review(conn, dataset_id=dataset_id, subject=principal.subject,
                              decision=body.decision, reason=body.reason)


@router.post('/api/v1/opendata/datasets/{dataset_id}/publish')
def publish(dataset_id: str, request: Request):
    principal = authorize(request, Perm.OPENDATA_APPROVE)
    with transaction() as conn:
        return service.publish(conn, dataset_id=dataset_id, subject=principal.subject)


class Withdrawal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str = Field(min_length=5, max_length=1000)


@router.post('/api/v1/opendata/datasets/{dataset_id}/withdraw')
def withdraw(dataset_id: str, body: Withdrawal, request: Request):
    principal = authorize(request, Perm.OPENDATA_APPROVE)
    with transaction() as conn:
        return service.withdraw(conn, dataset_id=dataset_id, subject=principal.subject, reason=body.reason)


def public_base():
    # Trusted configuration, never a client-controlled Host / forwarded header.
    return get_settings().allowed_origins[0]


def no_filters(request):
    if request.query_params:
        raise PilotError(422, 'public_filters_forbidden', 'Este catálogo no permite consultas por personas, causas ni grupos arbitrarios')


@router.get('/api/public/opendata/catalog')
def catalog(request: Request):
    no_filters(request)
    with read_only() as conn:
        rows = conn.execute(select(open_datasets).where(open_datasets.c.status == 'PUBLISHED')
                            .order_by(open_datasets.c.version.desc()).limit(100)).mappings().all()
        items = [service.dcat(r, public_base()) for r in rows]
    return JSONResponse({'@context': service.CONTEXT, '@type': 'dcat:Catalog',
        '@id': public_base() + '/api/public/opendata/catalog',
        'dct:title': 'Catálogo Open Data LegalTechGov — piloto local',
        'dct:description': service.DESCRIPTION, 'dcat:dataset': items}, media_type='application/ld+json')


@router.get('/api/public/opendata/datasets/{dataset_id}')
def dataset(dataset_id: str, request: Request):
    no_filters(request)
    with read_only() as conn:
        row = service.public_dataset(conn, dataset_id)
        return JSONResponse(service.dcat(row, public_base()), media_type='application/ld+json')


@router.get('/api/public/opendata/datasets/{dataset_id}/{format}')
def download(dataset_id: str, format: str, request: Request):
    no_filters(request)
    with read_only() as conn:
        row = service.public_dataset(conn, dataset_id)
        if format == 'proof':
            return service.public_proof(conn, row)
        if format == 'jsonld':
            return JSONResponse(service.dcat(row, public_base()), media_type='application/ld+json')
        raw = service.distribution_bytes(row, format)
        return Response(raw, media_type='text/csv; charset=utf-8' if format == 'csv' else 'application/json',
            headers={'Content-Disposition': f'attachment; filename=cogep-v{row["version"]}.{format}',
                     'ETag': '"' + __import__('hashlib').sha256(raw).hexdigest() + '"'})
