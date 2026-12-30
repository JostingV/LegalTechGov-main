"""Bitácora de accesos: cada decisión (permitida o denegada) queda registrada y encadenada.

Cada entrada guarda el hash de la anterior: borrar o cambiar una entrada rompe la cadena.
Periódicamente el hash de la última entrada se registra en la blockchain; así ni siquiera
reescribir la bitácora completa pasa inadvertido.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func, select, text

from legaltechgov.compartido.db import bitacora_accesos, read_only, registros, transaction
from legaltechgov.compartido.errores import PilotError
from legaltechgov.compartido.huellas import sha256_hex


log = logging.getLogger(__name__)
GENESIS = "0" * 64
BLOQUEO = 7_301_001          # serializa la escritura de la cadena entre hilos y procesos
CAMPOS = ("fecha", "usuario", "rol", "metodo", "ruta", "causa_ref", "decision", "motivo", "codigo_http", "hash_anterior")


def _hash(entrada: dict[str, Any]) -> str:
    cuerpo = {k: entrada[k] for k in CAMPOS}
    cuerpo["fecha"] = cuerpo["fecha"].astimezone(timezone.utc).isoformat(timespec="microseconds")
    return sha256_hex(cuerpo)


def registrar_acceso(usuario: str, rol: str, metodo: str, ruta: str, decision: str, codigo_http: int,
                     motivo: str = "", causa_ref: str = "") -> None:
    try:
        with transaction() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": BLOQUEO})
            anterior = conn.execute(select(bitacora_accesos.c.hash).order_by(desc(bitacora_accesos.c.id)).limit(1)).scalar()
            entrada = {"fecha": datetime.now(timezone.utc), "usuario": usuario[:120], "rol": rol[:40],
                       "metodo": metodo[:10], "ruta": ruta[:300], "causa_ref": causa_ref[:40], "decision": decision,
                       "motivo": motivo[:80], "codigo_http": int(codigo_http), "hash_anterior": anterior or GENESIS}
            entrada["hash"] = _hash(entrada)
            conn.execute(bitacora_accesos.insert().values(**entrada))
    except Exception:
        log.exception("no se pudo registrar el acceso")
        # Sin bitácora no hay acceso: un sistema Zero Trust no opera sin dejar rastro.
        raise PilotError(503, "bitacora_no_disponible", "La operación requiere la bitácora disponible") from None


def listar(limite: int = 100, usuario: str = "", decision: str = "") -> list[dict[str, Any]]:
    query = select(bitacora_accesos).order_by(desc(bitacora_accesos.c.id)).limit(max(1, min(limite, 500)))
    if usuario:
        query = query.where(bitacora_accesos.c.usuario == usuario)
    if decision:
        query = query.where(bitacora_accesos.c.decision == decision)
    with read_only() as conn:
        rows = conn.execute(query).mappings().all()
    return [{**{k: r[k] for k in ("id", "usuario", "rol", "metodo", "ruta", "causa_ref", "decision", "motivo",
                                   "codigo_http", "hash")}, "fecha": r["fecha"].isoformat()} for r in rows]


def anclar_ultimo_hash(conn) -> str | None:
    """Registra en la blockchain el hash de la última entrada (si hubo accesos nuevos)."""
    from legaltechgov.modulos.blockchain.aplicacion.registro import registrar
    ultima = conn.execute(select(bitacora_accesos.c.id, bitacora_accesos.c.hash)
                          .order_by(desc(bitacora_accesos.c.id)).limit(1)).first()
    if ultima is None:
        return None
    previo = conn.execute(select(registros.c.contenido).where(registros.c.tipo == "bitacora")
                          .order_by(desc(registros.c.creado_en)).limit(1)).scalar()
    if previo and previo.get("hasta_id") == ultima.id:
        return None
    return registrar(conn, "bitacora", {"hasta_id": ultima.id, "hash": ultima.hash})


def verificar() -> dict[str, Any]:
    """Recorre la cadena completa y comprueba el último punto anclado en la blockchain."""
    from legaltechgov.modulos.blockchain.aplicacion.registro import verificar as verificar_registro
    with read_only() as conn:
        rows = conn.execute(select(bitacora_accesos).order_by(bitacora_accesos.c.id)).mappings().all()
        punto = conn.execute(select(registros.c.id, registros.c.contenido).where(registros.c.tipo == "bitacora")
                             .order_by(desc(registros.c.creado_en)).limit(1)).first()
        anclaje = verificar_registro(conn, punto.id) if punto else None
    anterior, rotas, hashes = GENESIS, [], {}
    for r in rows:
        if r["hash_anterior"] != anterior or _hash(dict(r)) != r["hash"]:
            rotas.append(r["id"])
        anterior = r["hash"]
        hashes[r["id"]] = r["hash"]
    punto_coincide = bool(punto) and hashes.get(punto.contenido.get("hasta_id")) == punto.contenido.get("hash")
    return {"valida": not rotas and (not punto or (punto_coincide and bool(anclaje and anclaje["valido"]))),
            "cadena_integra": not rotas, "entradas": len(rows), "entradas_alteradas": rotas[:20],
            "ultimo_hash": anterior,
            "punto_anclado": {"hasta_id": punto.contenido.get("hasta_id"), "coincide_con_la_bitacora": punto_coincide,
                              "blockchain": anclaje} if punto else None}


def resumen() -> dict[str, Any]:
    with read_only() as conn:
        por_decision = dict(conn.execute(select(bitacora_accesos.c.decision, func.count())
                                         .group_by(bitacora_accesos.c.decision)).all())
    return {"permitidos": por_decision.get("PERMITIDO", 0), "denegados": por_decision.get("DENEGADO", 0)}
