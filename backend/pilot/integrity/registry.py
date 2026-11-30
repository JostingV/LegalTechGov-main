"""Registro inmutable off-chain con lotes Merkle anclados en blockchain.

Flujo: ``append_record`` (en la misma transacción que el hecho de negocio, como
bandeja de salida) → ``close_batch`` (árbol Merkle RFC 9162) → ``anchor_pending``
(raíz en Fabric; Besu histórico) → ``verify_record`` (recalcula hoja, prueba de inclusión y compara
con la raíz leída de la cadena, no de la base de datos).
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.engine import Connection

from ..db import batches, records, suppression_marks, transaction
from ..config import get_settings
from .anchor import AnchorPort, AnchorUnavailable, get_anchor, BesuAnchor
from .canonical import compute_leaf, record_digest
from .merkle import inclusion_proof, merkle_root, verify_inclusion

log = logging.getLogger("pilot.integrity")
ANCHOR_LOCK_ID = 7_301_002
BATCH_LOCK_ID = 7_301_003


def append_record(conn: Connection, record_type: str, subject_ref: str, payload: dict[str, Any], *,
                  event_id: str | None = None, source: str = "pilot", references: list[str] | None = None) -> dict[str, str]:
    references = list(dict.fromkeys(references or []))
    if subject_ref:
        conn.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:s,0))'),{'s':subject_ref})
    event_id = event_id or str(uuid.uuid4())
    if len(event_id) > 160:
        raise ValueError("event_id_too_long")
    # Serializes concurrent delivery of the same event before checking uniqueness.
    lock = int.from_bytes(hashlib.sha256(event_id.encode()).digest()[:8], "big", signed=True)
    conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k":lock})
    existing = conn.execute(select(records).where(records.c.event_id == event_id)).mappings().first()
    if existing:
        old = existing["payload"] or {}
        if existing["suppressed"]:
            raise ValueError("event_suppressed")
        if (old.get("content"), old.get("source"), old.get("references"), old.get("subject_ref"), old.get("record_type")) != (payload,source,references,subject_ref,record_type):
            raise ValueError("event_id_conflict")
        return {"record_id":existing["id"],"leaf_hash":existing["leaf_hash"]}
    if subject_ref and conn.execute(select(suppression_marks.c.subject_ref).where(suppression_marks.c.subject_ref == subject_ref)).first():
        raise ValueError("subject_suppressed")
    record_id = str(uuid.uuid4())
    salt = secrets.token_hex(32)
    body = {"record_id":record_id, "event_id":event_id,"record_type":record_type,"source":source,
            "occurred_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"schema_version":2,
            "references":references,"subject_ref":subject_ref,"content":payload}
    digest = record_digest(body,salt).hex()
    leaf = compute_leaf(body, salt, 2).hex()
    conn.execute(
        records.insert().values(
            id=record_id, record_type=record_type, subject_ref=subject_ref, payload=body, salt=salt, leaf_hash=leaf,
            event_id=event_id,schema_version=2,record_hash=digest
        )
    )
    return {"record_id": record_id, "leaf_hash": leaf}


def close_batch(conn: Connection, *, max_records: int = 500, min_age_seconds: int = 0, backend: str | None = None) -> str | None:
    """Agrupa los registros sin lote en un nuevo lote Merkle. Devuelve el id del lote."""

    if not 1 <= max_records <= 10000 or min_age_seconds < 0:
        raise ValueError("invalid_batch_parameters")
    conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": BATCH_LOCK_ID})
    pending = conn.execute(
        select(records.c.seq, records.c.id, records.c.leaf_hash, records.c.created_at)
        .where(records.c.batch_id.is_(None))
        .order_by(records.c.seq)
        .limit(max_records)
    ).all()
    if not pending:
        return None
    if min_age_seconds:
        oldest = pending[0].created_at
        age = (datetime.now(timezone.utc) - oldest).total_seconds()
        if age < min_age_seconds and len(pending) < max_records:
            return None
    leaves = [bytes.fromhex(row.leaf_hash) for row in pending]
    batch_id = str(uuid.uuid4())
    batch_key = "0x" + hashlib.sha256(batch_id.encode("utf-8")).hexdigest()
    conn.execute(
        batches.insert().values(
            id=batch_id,
            batch_key=batch_key,
            merkle_root=merkle_root(leaves).hex(),
            record_count=len(leaves),
            status="ANCHOR_PENDING",
            attempts=0,
            backend=backend or get_settings().anchor_backend,
            schema_version=2,
            closed_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    )
    for index, row in enumerate(pending):
        conn.execute(update(records).where(records.c.seq == row.seq).values(batch_id=batch_id, leaf_index=index,
                     inclusion_path=[p.hex() for p in inclusion_proof(index,leaves)]))
    return batch_id


def anchor_pending(anchor: AnchorPort, *, max_batches: int = 10) -> list[dict[str, Any]]:
    """Ancla los lotes pendientes. Un solo proceso a la vez (bloqueo consultivo)."""

    results: list[dict[str, Any]] = []
    with transaction() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": ANCHOR_LOCK_ID}).scalar()
        if not got:
            return results
        pending = conn.execute(
            select(batches).where(batches.c.status == "ANCHOR_PENDING").order_by(batches.c.created_at).limit(max_batches)
        ).mappings().all()
        for batch in pending:
            try:
                selected = get_anchor(batch["backend"]) if getattr(anchor,"backend",batch["backend"]) != batch["backend"] else anchor
                existing = selected.lookup(batch["batch_key"])
                if existing is not None:   # reintento idempotente: ya estaba en la cadena
                    matches = (existing.root == batch["merkle_root"] and existing.record_count == batch["record_count"])
                    if batch["backend"] == "fabric":
                        matches = matches and existing.closed_at == batch["closed_at"] and existing.schema_version == batch["schema_version"]
                    receipt_values = {
                        "status": "ANCHORED" if matches else "ANCHOR_CONFLICT",
                        "chain_id": existing.chain_id,
                        "contract_address": existing.contract_address,
                        "anchored_at": datetime.fromtimestamp(existing.anchored_at, timezone.utc),
                        "channel":existing.channel or None,
                    }
                    if existing.tx_hash:
                        receipt_values.update(tx_hash=existing.tx_hash,block_number=existing.block_number)
                else:
                    kwargs = {"closed_at":batch["closed_at"],"schema_version":batch["schema_version"]} if batch["backend"] == "fabric" else {}
                    receipt = selected.anchor(batch["batch_key"], batch["merkle_root"], batch["record_count"],**kwargs)
                    receipt_values = {
                        "status": "ANCHORED",
                        "tx_hash": receipt.tx_hash if receipt.backend == "fabric" or receipt.tx_hash.startswith("0x") else "0x" + receipt.tx_hash,
                        "block_number": receipt.block_number,
                        "chain_id": receipt.chain_id,
                        "contract_address": receipt.contract_address,
                        "anchored_at": datetime.now(timezone.utc),
                        "channel":receipt.channel or None,
                    }
                conn.execute(
                    update(batches)
                    .where(batches.c.id == batch["id"])
                    .values(attempts=batch["attempts"] + 1, last_error=None, **receipt_values)
                )
                results.append({"batch_id": batch["id"], **{k: str(v) for k, v in receipt_values.items()}})
            except AnchorUnavailable as exc:
                conn.execute(
                    update(batches)
                    .where(batches.c.id == batch["id"])
                    .values(attempts=batch["attempts"] + 1, last_error=str(exc))
                )
                results.append({"batch_id": batch["id"], "status": "ANCHOR_PENDING", "error": str(exc)})
                break
            except Exception:  # noqa: BLE001
                log.exception("fallo al anclar el lote %s", batch["id"])
                conn.execute(
                    update(batches)
                    .where(batches.c.id == batch["id"])
                    .values(attempts=batch["attempts"] + 1, last_error="unexpected_error")
                )
                results.append({"batch_id": batch["id"], "status": "ANCHOR_PENDING", "error": "unexpected_error"})
                break
    return results


def _batch_leaves(conn: Connection, batch_id: str) -> list[bytes]:
    rows = conn.execute(
        select(records.c.leaf_hash).where(records.c.batch_id == batch_id).order_by(records.c.leaf_index)
    ).all()
    return [bytes.fromhex(row.leaf_hash) for row in rows]


def get_record(conn: Connection, record_id: str):
    return conn.execute(select(records).where(records.c.id == record_id)).mappings().first()


def proof_for(conn: Connection, record_id: str) -> dict[str, Any] | None:
    record = get_record(conn, record_id)
    if record is None:
        return None
    out: dict[str, Any] = {
        "record_id": record_id,
        "record_type": record["record_type"],
        "leaf_hash": record["leaf_hash"],
        "batch_id": record["batch_id"],
        "status": "UNBATCHED",
    }
    if record["batch_id"] is None:
        return out
    batch = conn.execute(select(batches).where(batches.c.id == record["batch_id"])).mappings().first()
    leaves = _batch_leaves(conn, record["batch_id"])
    out.update(
        {
            "status": batch["status"],
            "leaf_index": record["leaf_index"],
            "tree_size": len(leaves),
            "inclusion_path": record["inclusion_path"] if record["inclusion_path"] is not None else [p.hex() for p in inclusion_proof(record["leaf_index"], leaves)],
            "merkle_root": batch["merkle_root"],
            "batch_key": batch["batch_key"],
            "tx_hash": batch["tx_hash"],
            "block_number": batch["block_number"],
            "chain_id": batch["chain_id"],
            "contract_address": batch["contract_address"],
            "anchored_at": batch["anchored_at"].isoformat() if batch["anchored_at"] else None,
            "backend":batch["backend"],"channel":batch["channel"],"closed_at":batch["closed_at"],
            "schema_version":batch["schema_version"],"record_schema_version":record["schema_version"],
            "record_hash":record["record_hash"],"suppressed":record["suppressed"],
            "record_count":batch["record_count"],"witness_status":batch["witness_status"],
            "witness_receipt":batch["witness_receipt"],
        }
    )
    return out


def verify_record(conn: Connection, record_id: str, anchor: AnchorPort) -> dict[str, Any]:
    try:
        return _verify_record(conn,record_id,anchor)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):
        return {"valid":False,"status":"TAMPERED","reason":"malformed_integrity_data"}


def _verify_record(conn: Connection, record_id: str, anchor: AnchorPort) -> dict[str, Any]:
    """Verificación completa e independiente de la base de datos para la raíz."""

    record = get_record(conn, record_id)
    if record is None:
        return {"valid": False, "reason": "record_not_found"}
    suppressed = record["suppressed"]
    version=record["schema_version"]
    recomputed = record["leaf_hash"] if suppressed else compute_leaf(record["payload"], record["salt"],version).hex()
    checks: dict[str, Any] = {}
    if not suppressed:
        checks["payload_matches_leaf"] = recomputed == record["leaf_hash"]
        if version == 2:
            checks["record_hash_matches"] = record_digest(record["payload"],record["salt"]).hex() == record["record_hash"]
            checks["record_identity_matches"] = all(record["payload"].get(k) == v for k,v in
                {"record_id":record["id"],"record_type":record["record_type"],"event_id":record["event_id"],"subject_ref":record["subject_ref"],"schema_version":2}.items())
        if record["record_type"] == "document_observation":
            from .documents import verify_document
            checks["document_matches_first_observation"] = verify_document(conn,record)
        if record["record_type"] == "audit_checkpoint":
            from ..security.audit import verify_checkpoint
            content=record["payload"].get("content",record["payload"])
            checks["access_log_matches_checkpoint"] = verify_checkpoint(conn,content["last_entry_id"],content["last_entry_hash"])
        if record["record_type"] == "workflow_evaluation":
            from ..db import evaluations
            from ..workflow.service import _serialize
            from ..xai.integrity import check_evaluation_content
            content=record["payload"].get("content",record["payload"])
            evaluation=conn.execute(select(evaluations).where(evaluations.c.id==content.get("evaluation_id"))).mappings().first()
            if content.get("integrity_schema")=="xai-result-v3":
                checks["evaluation_content_matches"] = bool(evaluation and check_evaluation_content(_serialize(evaluation),content)["valid"])
        if record["record_type"] == "human_review":
            from ..db import reviews
            from integration import sha256_hex
            content=record["payload"].get("content",record["payload"])
            review=conn.execute(select(reviews).where(reviews.c.id==content.get("review_id"))).mappings().first()
            checks["review_content_matches"] = bool(review and review["decision"]==content.get("decision") and
                review["rule_decisions"]==content.get("rule_decisions") and sha256_hex(review["comment"])==content.get("comment_hash") and
                sha256_hex(review["reviewer"])[:24]==content.get("reviewer_ref"))
    else:
        checks["content_and_salt_erased"] = not record["payload"] and not record["salt"]
        from ..db import suppression_orders
        order=conn.execute(select(suppression_orders).where(suppression_orders.c.id==record["suppression_order_id"])).mappings().first()
        checks["suppression_order_recorded"] = bool(order and order["status"]=="COMPLETED" and record_id in order["record_ids"])
        audit=get_record(conn,order['audit_record_id']) if order else None
        body=audit['payload'] if audit else {}
        content=body.get('content',{})
        checks['suppression_order_bound_to_audit'] = bool(audit and audit['record_type']=='suppression' and
            content.get('order_id')==order['id'] and content.get('record_count')==len(order['record_ids']) and
            content.get('confirmations')==order['confirmations'] and set(body.get('references',[]))==set(order['record_ids']) and
            compute_leaf(body,audit['salt'],audit['schema_version']).hex()==audit['leaf_hash'])
    proof = proof_for(conn, record_id) or {}
    if record["batch_id"] is None:
        return {"valid": False, "status": "UNBATCHED", "checks": checks, "reason": "pending_batch"}

    path = [bytes.fromhex(p) for p in proof["inclusion_path"]]
    checks["inclusion_proof_vs_db_root"] = verify_inclusion(
        bytes.fromhex(recomputed), proof["leaf_index"], proof["tree_size"], path, bytes.fromhex(proof["merkle_root"])
    )
    checks["batch_record_count_matches"] = proof["tree_size"] == proof["record_count"]
    if version == 2:
        checks["proof_persisted"] = record["inclusion_path"] is not None
    try:
        selected = get_anchor(proof["backend"]) if getattr(anchor,"backend",proof["backend"]) != proof["backend"] else anchor
        on_chain = selected.lookup(proof["batch_key"],contract_address=proof["contract_address"]) if isinstance(selected,BesuAnchor) else selected.lookup(proof["batch_key"])
    except AnchorUnavailable as exc:
        return {"valid": False, "status": "CHAIN_UNAVAILABLE", "checks": checks, "reason": str(exc), "proof": proof}
    if on_chain is None:
        return {"valid": False, "status": "TAMPERED" if proof["status"]=="ANCHORED" else proof["status"],
                "checks": checks, "reason": "root_not_on_chain", "proof": proof}
    checks["inclusion_proof_vs_chain_root"] = verify_inclusion(
        bytes.fromhex(recomputed), proof["leaf_index"], proof["tree_size"], path, bytes.fromhex(on_chain.root)
    )
    checks["chain_record_count_matches"] = on_chain.record_count == proof["tree_size"]
    checks["chain_root_matches"] = on_chain.root == proof["merkle_root"]
    if proof["witness_status"] == "PUBLISHED":
        from .witness import check_receipt
        expected={"batch_id":proof["batch_key"].removeprefix("0x"),"root":proof["merkle_root"],
                  "record_count":proof["record_count"],"closed_at":proof["closed_at"]}
        # Legacy batches use the timestamp in their signed receipt.
        if not expected["closed_at"] and proof["witness_receipt"]:
            expected["closed_at"] = proof["witness_receipt"].get("message",{}).get("closed_at")
        checks["witness_receipt_matches"] = check_receipt(proof["witness_receipt"] or {},expected,get_settings().witness_public_key_file)
    elif proof["witness_status"] == "CONFLICT":
        checks["witness_receipt_matches"] = False
    if proof["backend"] == "fabric":
        checks["chain_metadata_matches"] = (on_chain.closed_at == proof["closed_at"] and on_chain.schema_version == proof["schema_version"]
            and on_chain.channel == proof["channel"] and on_chain.contract_address == proof["contract_address"])
    valid = all(checks.values())
    return {
        "valid": valid and not suppressed,
        "membership_valid":valid,
        "status": ("SUPPRESSED" if suppressed else "VERIFIED") if valid else "TAMPERED",
        "checks": checks,
        "on_chain": {
            "root": on_chain.root,
            "record_count": on_chain.record_count,
            "anchored_at": on_chain.anchored_at,
            "contract_address": on_chain.contract_address,
            "chain_id": on_chain.chain_id,
            "backend":on_chain.backend,"channel":on_chain.channel,
        },
        "proof": proof,
    }


def stats(conn: Connection) -> dict[str, Any]:
    by_status = dict(conn.execute(select(batches.c.status, func.count()).group_by(batches.c.status)).all())
    unbatched = conn.execute(select(func.count()).select_from(records).where(records.c.batch_id.is_(None))).scalar()
    total = conn.execute(select(func.count()).select_from(records)).scalar()
    witness=dict(conn.execute(select(batches.c.witness_status,func.count()).group_by(batches.c.witness_status)).all())
    verification=dict(conn.execute(select(records.c.verification_status,func.count()).group_by(records.c.verification_status)).all())
    return {"records": total, "unbatched_records": unbatched, "batches": by_status,
            "witness":witness,"verification":{k or "NOT_CHECKED":v for k,v in verification.items()}}


def backfill_legacy_proofs(anchor, *, limit=100):
    """Persist derived paths for batches closed by the earlier worker, after chain comparison.

    Does not alter any record, hash, salt, batch or on-chain commitment.
    """
    restored=0
    with transaction() as conn:
        if not conn.execute(text('SELECT pg_try_advisory_xact_lock(7301010)')).scalar():
            return 0
        due=conn.execute(select(records.c.id,records.c.batch_id).join(batches,records.c.batch_id==batches.c.id)
            .where(records.c.inclusion_path.is_(None),batches.c.schema_version==1,batches.c.status=='ANCHORED')
            .order_by(records.c.seq).limit(limit)).all()
        for row in due:
            proof=proof_for(conn,row.id)
            selected=get_anchor(proof['backend']) if getattr(anchor,'backend',proof['backend'])!=proof['backend'] else anchor
            try:
                chain=selected.lookup(proof['batch_key'],contract_address=proof['contract_address']) if isinstance(selected,BesuAnchor) else selected.lookup(proof['batch_key'])
            except AnchorUnavailable:
                break
            if chain and chain.root==proof['merkle_root'] and chain.record_count==proof['tree_size'] and verify_inclusion(
                bytes.fromhex(proof['leaf_hash']),proof['leaf_index'],proof['tree_size'],[bytes.fromhex(x) for x in proof['inclusion_path']],bytes.fromhex(chain.root)):
                conn.execute(update(records).where(records.c.id==row.id).values(inclusion_path=proof['inclusion_path'],last_verified_at=None))
                restored+=1
    return restored
