"""Registro inmutable: el ciclo completo de la blockchain del piloto.

    1. registrar()        guarda el contenido y su huella en PostgreSQL (fuera de cadena)
    2. cerrar_lote()      agrupa los registros pendientes en un árbol Merkle
    3. anclar_pendientes() envía SOLO la raíz Merkle a Hyperledger Fabric
    4. verificar()        recalcula la huella, la prueba Merkle y compara con la raíz leída de Fabric

Si alguien modifica un registro en la base de datos, su huella deja de coincidir con
la raíz guardada en Fabric, que nadie puede reescribir: la alteración se detecta.
"""

from __future__ import annotations

import logging
import secrets
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.engine import Connection

from legaltechgov.compartido.db import lotes, read_only, registros, transaction
from legaltechgov.modulos.blockchain.adaptadores.fabric import Fabric, FabricNoDisponible
from legaltechgov.modulos.blockchain.dominio.huella import hoja, huella, nueva_sal
from legaltechgov.modulos.blockchain.dominio.merkle import inclusion_proof, merkle_root, verify_inclusion


log = logging.getLogger(__name__)
_ciclo = threading.Lock()          # un solo cierre/anclaje a la vez dentro del proceso
MAX_REGISTROS_POR_LOTE = 200


def _ahora() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


# ── 1. Registrar ─────────────────────────────────────────────────────────
def registrar(conn: Connection, tipo: str, contenido: dict[str, Any], causa_ref: str = "") -> str:
    """Guarda un hecho y su huella. Se llama dentro de la misma transacción que el hecho."""
    sal = nueva_sal()
    registro_id = str(uuid.uuid4())
    conn.execute(registros.insert().values(
        id=registro_id, tipo=tipo, causa_ref=causa_ref, contenido=contenido, sal=sal,
        huella=huella(contenido, sal).hex(), hoja=hoja(contenido, sal).hex()))
    return registro_id


# ── 2. Cerrar lote ───────────────────────────────────────────────────────
def cerrar_lote(conn: Connection) -> str | None:
    pendientes = conn.execute(
        select(registros.c.id, registros.c.hoja).where(registros.c.lote_id.is_(None))
        .order_by(registros.c.creado_en, registros.c.id).limit(MAX_REGISTROS_POR_LOTE).with_for_update(skip_locked=True)
    ).all()
    if not pendientes:
        return None
    raiz = merkle_root([bytes.fromhex(r.hoja) for r in pendientes]).hex()
    lote_id = secrets.token_hex(32)
    conn.execute(lotes.insert().values(id=lote_id, raiz=raiz, cantidad=len(pendientes), cerrado_en=_ahora()))
    for posicion, r in enumerate(pendientes):
        conn.execute(update(registros).where(registros.c.id == r.id).values(lote_id=lote_id, posicion=posicion))
    return lote_id


# ── 3. Anclar en Fabric ──────────────────────────────────────────────────
def anclar_pendientes(fabric: Fabric) -> list[dict[str, Any]]:
    with read_only() as conn:
        pendientes = conn.execute(select(lotes).where(lotes.c.estado == "PENDIENTE").order_by(lotes.c.cerrado_en)).mappings().all()
    resultados = []
    for lote in pendientes:
        cierre = lote["cerrado_en"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            try:
                recibo = fabric.registrar_raiz(lote["id"], lote["raiz"], lote["cantidad"], cierre)
            except FabricNoDisponible as exc:
                # Si la escritura llegó a Fabric pero no su respuesta, la raíz ya está: se recupera.
                ya = fabric.consultar_raiz(lote["id"]) if "batch_already_exists" in str(exc) else None
                if not ya or ya["raiz"] != lote["raiz"]:
                    raise
                recibo = ya
            with transaction() as conn:
                conn.execute(update(lotes).where(lotes.c.id == lote["id"]).values(
                    estado="ANCLADO", tx_id=recibo["tx_id"], bloque=recibo["bloque"], anclado_en=_ahora(), error=None))
            resultados.append({"lote_id": lote["id"], "estado": "ANCLADO", "bloque": recibo["bloque"]})
        except FabricNoDisponible as exc:
            with transaction() as conn:
                conn.execute(update(lotes).where(lotes.c.id == lote["id"]).values(
                    intentos=lotes.c.intentos + 1, error=str(exc)[:120]))
            resultados.append({"lote_id": lote["id"], "estado": "PENDIENTE", "error": str(exc)})
            break               # la red no responde: se reintenta en el próximo ciclo
    return resultados


def ciclo(fabric: Fabric | None = None) -> dict[str, Any]:
    """Cierra un lote con lo pendiente y ancla todo lo que falte. Lo ejecuta un hilo cada pocos segundos."""
    with _ciclo:
        with transaction() as conn:
            lote = cerrar_lote(conn)
        return {"lote_cerrado": lote, "anclaje": anclar_pendientes(fabric or Fabric())}


# ── 4. Verificar ─────────────────────────────────────────────────────────
def _hojas(conn: Connection, lote_id: str) -> list[bytes]:
    rows = conn.execute(select(registros.c.hoja).where(registros.c.lote_id == lote_id).order_by(registros.c.posicion)).all()
    return [bytes.fromhex(r.hoja) for r in rows]


def prueba(conn: Connection, registro_id: str) -> dict[str, Any] | None:
    """Datos públicos del anclaje de un registro (sin su contenido ni su sal)."""
    r = conn.execute(select(registros).where(registros.c.id == registro_id)).mappings().first()
    if r is None:
        return None
    out = {"registro_id": r["id"], "tipo": r["tipo"], "huella": r["huella"], "hoja": r["hoja"],
           "creado_en": r["creado_en"].isoformat() if r["creado_en"] else None, "estado": "PENDIENTE_DE_LOTE"}
    if r["lote_id"]:
        lote = conn.execute(select(lotes).where(lotes.c.id == r["lote_id"])).mappings().first()
        hojas = _hojas(conn, r["lote_id"])
        out.update(estado="ANCLADO" if lote["estado"] == "ANCLADO" else "PENDIENTE_DE_ANCLAJE",
                   lote_id=lote["id"], raiz=lote["raiz"], posicion=r["posicion"], tamano_lote=lote["cantidad"],
                   camino_merkle=[h.hex() for h in inclusion_proof(r["posicion"], hojas)],
                   tx_id=lote["tx_id"], bloque=lote["bloque"],
                   anclado_en=lote["anclado_en"].isoformat() if lote["anclado_en"] else None,
                   red="Hyperledger Fabric · canal legaltech · contrato auditanchor")
    return out


def verificar(conn: Connection, registro_id: str, fabric: Fabric | None = None) -> dict[str, Any]:
    """Tres comprobaciones en orden; la primera que falla determina el estado.

    1. contenido_intacto     la huella recalculada del contenido coincide con la guardada
    2. incluido_en_lote      la prueba Merkle lleva de esa huella a la raíz del lote
    3. raiz_igual_a_fabric   esa raíz es la misma que está escrita en el ledger de Fabric
    """
    r = conn.execute(select(registros).where(registros.c.id == registro_id)).mappings().first()
    if r is None:
        return {"registro_id": registro_id, "valido": False, "estado": "NO_EXISTE", "checks": {}}
    calculada = hoja(r["contenido"], r["sal"])
    checks: dict[str, bool] = {"contenido_intacto": calculada.hex() == r["hoja"]}

    def fin(estado: str) -> dict[str, Any]:
        return {"registro_id": registro_id, "tipo": r["tipo"], "valido": estado == "VERIFICADO",
                "estado": estado, "checks": checks}

    if not checks["contenido_intacto"]:
        return fin("ALTERADO")
    if not r["lote_id"]:
        return fin("PENDIENTE_DE_LOTE")
    lote = conn.execute(select(lotes).where(lotes.c.id == r["lote_id"])).mappings().first()
    hojas = _hojas(conn, lote["id"])
    camino = inclusion_proof(r["posicion"], hojas)
    checks["incluido_en_lote"] = len(hojas) == lote["cantidad"] and verify_inclusion(
        calculada, r["posicion"], len(hojas), camino, bytes.fromhex(lote["raiz"]))
    if not checks["incluido_en_lote"]:
        return fin("ALTERADO")
    if lote["estado"] != "ANCLADO":
        return fin("PENDIENTE_DE_ANCLAJE")
    try:
        en_cadena = (fabric or Fabric()).consultar_raiz(lote["id"])
    except FabricNoDisponible:
        return fin("FABRIC_NO_DISPONIBLE")
    checks["raiz_igual_a_fabric"] = bool(en_cadena) and en_cadena["raiz"] == lote["raiz"] \
        and en_cadena["cantidad"] == lote["cantidad"]
    return fin("VERIFICADO" if checks["raiz_igual_a_fabric"] else "ALTERADO")


def verificar_lote(conn: Connection, lote_id: str, fabric: Fabric | None = None) -> dict[str, Any]:
    """Recalcula la raíz con las huellas actuales de la base y la compara con la de Fabric."""
    lote = conn.execute(select(lotes).where(lotes.c.id == lote_id)).mappings().first()
    if lote is None:
        return {"lote_id": lote_id, "valido": False, "estado": "NO_EXISTE"}
    filas = conn.execute(select(registros).where(registros.c.lote_id == lote_id).order_by(registros.c.posicion)).mappings().all()
    alterados = [f["id"] for f in filas if hoja(f["contenido"], f["sal"]).hex() != f["hoja"]]
    raiz_actual = merkle_root([hoja(f["contenido"], f["sal"]) for f in filas]).hex()
    try:
        en_cadena = (fabric or Fabric()).consultar_raiz(lote_id) if lote["estado"] == "ANCLADO" else None
    except FabricNoDisponible:
        return {"lote_id": lote_id, "valido": False, "estado": "FABRIC_NO_DISPONIBLE"}
    if lote["estado"] != "ANCLADO":
        estado = "PENDIENTE_DE_ANCLAJE"
    else:
        estado = "VERIFICADO" if en_cadena and en_cadena["raiz"] == raiz_actual and not alterados else "ALTERADO"
    return {"lote_id": lote_id, "valido": estado == "VERIFICADO", "estado": estado, "registros": len(filas),
            "registros_alterados": alterados, "raiz_recalculada": raiz_actual,
            "raiz_en_fabric": en_cadena["raiz"] if en_cadena else None, "bloque": lote["bloque"]}


def listar_lotes(conn: Connection, limite: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(select(lotes).order_by(lotes.c.cerrado_en.desc()).limit(limite)).mappings()
    return [{"lote_id": r["id"], "raiz": r["raiz"], "registros": r["cantidad"], "estado": r["estado"],
             "bloque": r["bloque"], "tx_id": r["tx_id"], "intentos": r["intentos"], "error": r["error"],
             "cerrado_en": r["cerrado_en"].isoformat(), "anclado_en": r["anclado_en"].isoformat() if r["anclado_en"] else None}
            for r in rows]


def resumen(conn: Connection) -> dict[str, Any]:
    por_tipo = dict(conn.execute(select(registros.c.tipo, func.count()).group_by(registros.c.tipo)).all())
    return {"registros": sum(por_tipo.values()), "por_tipo": por_tipo,
            "sin_lote": conn.execute(select(func.count()).select_from(registros).where(registros.c.lote_id.is_(None))).scalar(),
            "lotes_anclados": conn.execute(select(func.count()).select_from(lotes).where(lotes.c.estado == "ANCLADO")).scalar(),
            "lotes_pendientes": conn.execute(select(func.count()).select_from(lotes).where(lotes.c.estado != "ANCLADO")).scalar()}
