"""First observation of source documents, with no copies or changes to originals."""
import hashlib
from sqlalchemy import select
from ..db import records
from ..workflow.ports import PORTS
from .registry import append_record

def observe_documents(conn, entry, documents):
    references=[]
    for doc in documents:
        if not doc.get('sha256') or not doc.get('file'):
            continue
        event='document:'+hashlib.sha256((entry.case_ref+'\0'+doc['file']).encode()).hexdigest()
        # Concurrent evaluations must preserve the first observation as well.
        from sqlalchemy import text
        conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:s,0))'),{'s':entry.case_ref})
        old=conn.execute(select(records.c.id).where(records.c.event_id==event)).first()
        if old:
            references.append(old.id)
            continue
        record=append_record(conn,'document_observation',entry.case_ref,
            {'document_ref':doc['file'],'sha256':doc['sha256']},event_id=event,source='expediente')
        references.append(record['record_id'])
    return references

def verify_document(conn, record):
    from ..expediente.source import CaseRepository
    from ..xai.extraction import case_documents
    from ..errors import PilotError
    body=record['payload'].get('content',record['payload'])
    try:
        entry=CaseRepository().get(conn,record['subject_ref'])
        files=case_documents(PORTS.cases_dir or CaseRepository().cases_dir,entry.case_number)
        path=next((p for p in files if p.name==body.get('document_ref')),None)
        return path is not None and hashlib.sha256(path.read_bytes()).hexdigest()==body.get('sha256')
    except (OSError,PilotError):
        return False
