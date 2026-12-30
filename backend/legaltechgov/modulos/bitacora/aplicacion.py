"""Bitácora del proyecto: entradas append-only encadenadas por hash (storage/data/bitacora.json)."""

import hashlib
import json

from legaltechgov.compartido.datos import utcnow_iso
from legaltechgov.compartido.rutas import BITACORA_PATH


# ── Bitácora append-only (cadena de hashes, mismo principio que el ledger) ──
def bitacora_read():
    if BITACORA_PATH.exists():
        try:
            return json.loads(BITACORA_PATH.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def bitacora_log(actor, accion, detalle="", refs=None, tipo="sistema"):
    entries = bitacora_read()
    prev = entries[-1]["hash"] if entries else "GENESIS"
    e = {"id": len(entries) + 1, "ts": utcnow_iso(), "tipo": tipo,
         "actor": actor, "accion": accion, "detalle": detalle,
         "refs": refs or [], "prev_hash": prev}
    e["hash"] = hashlib.sha256(json.dumps(e, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    entries.append(e)
    BITACORA_PATH.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return e


def bitacora_verify(entries):
    """Verifica la cadena de hashes de la bitácora. Devuelve (ok, primer_id_roto|None)."""
    prev = "GENESIS"
    for e in entries:
        body = {k: e[k] for k in ("id","ts","tipo","actor","accion","detalle","refs","prev_hash") if k in e}
        if e.get("prev_hash") != prev:
            return False, e.get("id")
        if hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16] != e.get("hash"):
            return False, e.get("id")
        prev = e["hash"]
    return True, None
