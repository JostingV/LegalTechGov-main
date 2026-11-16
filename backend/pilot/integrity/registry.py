"""Registro inmutable off-chain con lotes Merkle anclados en blockchain.

Flujo: ``append_record`` (en la misma transacción que el hecho de negocio, como
bandeja de salida) → ``close_batch`` (árbol Merkle RFC 6962) → ``anchor_pending``
(raíz en Besu) → ``verify_record`` (recalcula hoja, prueba de inclusión y compara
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

from integration import canonical_json

from ..db import batches, records, transaction
from .anchor import AnchorPort, AnchorUnavailable
from .merkle import inclusion_proof, leaf_hash, merkle_root, verify_inclusion

log = logging.getLogger("pilot.integrity")
ANCHOR_LOCK_ID = 7_301_002
BATCH_LOCK_ID = 7_301_003


def compute_leaf(payload: dict[str, Any], salt_hex: str) -> bytes:
    """Hoja = SHA-256(0x00 || sal || JSON canónico). La sal permite la supresión (S7)."""
    return leaf_hash(bytes.fromhex(salt_hex) + canonical_json(payload).encode("utf-8"))


def append_record(conn: Connection, record_type: str, subject_ref: str, payload: dict[str, Any]) -> dict[str, str]:
    record_id = str(uuid.uuid4())
    salt = secrets.token_hex(16)
    body = {"record_id": record_id, "record_type": record_type, **payload}
    leaf = compute_leaf(body, salt).hex()
    conn.execute(
        records.insert().values(
            id=record_id, record_type=record_type, subject_ref=subject_ref, payload=body, salt=salt, leaf_hash=leaf
        )
    )
    return {"record_id": record_id, "leaf_hash": leaf}


def close_batch(conn: Connection, *, max_records: int = 500, min_age_seconds: int = 0) -> str | None:
    """Agrupa los registros sin lote en un nuevo lote Merkle. Devuelve el id del lote."""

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
        )
    )
    for index, row in enumerate(pending):
        conn.execute(update(records).where(records.c.seq == row.seq).values(batch_id=batch_id, leaf_index=index))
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
                existing = anchor.lookup(batch["batch_key"])
                if existing is not None:   # reintento idempotente: ya estaba en la cadena
                    receipt_values = {
                        "status": "ANCHORED" if existing.root == batch["merkle_root"] else "ANCHOR_CONFLICT",
                        "chain_id": existing.chain_id,
                        "contract_address": existing.contract_address,
                        "anchored_at": datetime.fromtimestamp(existing.anchored_at, timezone.utc),
                    }
                else:
                    receipt = anchor.anchor(batch["batch_key"], batch["merkle_root"], batch["record_count"])
                    receipt_values = {
                        "status": "ANCHORED",
                        "tx_hash": receipt.tx_hash if receipt.tx_hash.startswith("0x") else "0x" + receipt.tx_hash,
                        "block_number": receipt.block_number,
                        "chain_id": receipt.chain_id,
                        "contract_address": receipt.contract_address,
                        "anchored_at": datetime.now(timezone.utc),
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
            "inclusion_path": [p.hex() for p in inclusion_proof(record["leaf_index"], leaves)],
            "merkle_root": batch["merkle_root"],
            "batch_key": batch["batch_key"],
            "tx_hash": batch["tx_hash"],
            "block_number": batch["block_number"],
            "chain_id": batch["chain_id"],
            "contract_address": batch["contract_address"],
            "anchored_at": batch["anchored_at"].isoformat() if batch["anchored_at"] else None,
        }
    )
    return out


def verify_record(conn: Connection, record_id: str, anchor: AnchorPort) -> dict[str, Any]:
    """Verificación completa e independiente de la base de datos para la raíz."""

    record = get_record(conn, record_id)
    if record is None:
        return {"valid": False, "reason": "record_not_found"}
    recomputed = compute_leaf(record["payload"], record["salt"]).hex()
    checks: dict[str, Any] = {"payload_matches_leaf": recomputed == record["leaf_hash"]}
    proof = proof_for(conn, record_id) or {}
    if record["batch_id"] is None:
        return {"valid": False, "status": "UNBATCHED", "checks": checks, "reason": "pending_batch"}

    path = [bytes.fromhex(p) for p in proof["inclusion_path"]]
    checks["inclusion_proof_vs_db_root"] = verify_inclusion(
        bytes.fromhex(recomputed), proof["leaf_index"], proof["tree_size"], path, bytes.fromhex(proof["merkle_root"])
    )
    try:
        on_chain = anchor.lookup(proof["batch_key"])
    except AnchorUnavailable as exc:
        return {"valid": False, "status": "CHAIN_UNAVAILABLE", "checks": checks, "reason": str(exc), "proof": proof}
    if on_chain is None:
        return {"valid": False, "status": proof["status"], "checks": checks, "reason": "root_not_on_chain", "proof": proof}
    checks["inclusion_proof_vs_chain_root"] = verify_inclusion(
        bytes.fromhex(recomputed), proof["leaf_index"], proof["tree_size"], path, bytes.fromhex(on_chain.root)
    )
    checks["chain_record_count_matches"] = on_chain.record_count == proof["tree_size"]
    valid = all(checks.values())
    return {
        "valid": valid,
        "status": "VERIFIED" if valid else "TAMPERED",
        "checks": checks,
        "on_chain": {
            "root": on_chain.root,
            "record_count": on_chain.record_count,
            "anchored_at": on_chain.anchored_at,
            "contract_address": on_chain.contract_address,
            "chain_id": on_chain.chain_id,
        },
        "proof": proof,
    }


def stats(conn: Connection) -> dict[str, Any]:
    by_status = dict(conn.execute(select(batches.c.status, func.count()).group_by(batches.c.status)).all())
    unbatched = conn.execute(select(func.count()).select_from(records).where(records.c.batch_id.is_(None))).scalar()
    total = conn.execute(select(func.count()).select_from(records)).scalar()
    return {"records": total, "unbatched_records": unbatched, "batches": by_status}
