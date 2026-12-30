"""Base de datos del piloto: un solo esquema (public) con 7 tablas.

    causas            índice de las causas leídas del SATJE (solo lectura de la fuente)
    asignaciones      qué juez puede ver qué causa                      → Zero Trust
    bitacora_accesos  cada acceso permitido o denegado, encadenado      → Zero Trust
    evaluaciones      propuesta de los agentes y decisión del juez      → Workflow
    registros         huella de cada hecho importante (fuera de cadena) → Blockchain
    lotes             raíz Merkle de cada grupo de registros anclada    → Blockchain
    datasets          publicaciones de datos abiertos                   → Open Data

Las tablas se crean al iniciar la aplicación si no existen.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import (
    JSON, BigInteger, Column, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, create_engine, func
)
from sqlalchemy.engine import Connection, Engine

from legaltechgov.compartido.config import get_settings


metadata = MetaData()

causas = Table(
    "causas", metadata,
    Column("ref", String(40), primary_key=True, comment="seudónimo opaco de la causa (HMAC)"),
    Column("numero", String(32), nullable=False, unique=True),
    Column("archivo", String(200), nullable=False),
    Column("proceso", String(16), nullable=False, default=""),
    Column("materia", String(200), nullable=False, default=""),
    Column("tipo_accion", String(200), nullable=False, default=""),
    Column("actuaciones", Integer, nullable=False, default=0),
    Column("indexada_en", DateTime(timezone=True), server_default=func.now()),
)

asignaciones = Table(
    "asignaciones", metadata,
    Column("usuario", String(120), primary_key=True, comment="usuario de Keycloak"),
    Column("causa_ref", String(40), ForeignKey("causas.ref"), primary_key=True),
    Column("asignada_por", String(120), nullable=False),
    Column("asignada_en", DateTime(timezone=True), server_default=func.now()),
)

bitacora_accesos = Table(
    "bitacora_accesos", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("fecha", DateTime(timezone=True), nullable=False),
    Column("usuario", String(120), nullable=False),
    Column("rol", String(40), nullable=False, default=""),
    Column("metodo", String(10), nullable=False),
    Column("ruta", String(300), nullable=False),
    Column("causa_ref", String(40), nullable=False, default=""),
    Column("decision", String(10), nullable=False, comment="PERMITIDO | DENEGADO"),
    Column("motivo", String(80), nullable=False, default=""),
    Column("codigo_http", Integer, nullable=False),
    Column("hash_anterior", String(64), nullable=False),
    Column("hash", String(64), nullable=False, unique=True),
)

evaluaciones = Table(
    "evaluaciones", metadata,
    Column("id", String(36), primary_key=True),
    Column("causa_ref", String(40), ForeignKey("causas.ref"), nullable=False, index=True),
    Column("proceso", String(16), nullable=False),
    Column("estado", String(24), nullable=False, comment="COMPLETED | NEEDS_REVIEW | NOT_EVALUABLE"),
    Column("evaluado_por", String(120), nullable=False),
    Column("evaluado_en", DateTime(timezone=True), server_default=func.now()),
    Column("resultado", JSON, nullable=False, comment="reglas, explicación XAI, traza de agentes y huellas"),
    Column("hash_resultado", String(64), nullable=False),
    Column("registro_id", String(36), nullable=False, comment="huella anclada de la evaluación"),
    Column("revision", String(16), nullable=False, default="PENDIENTE",
           comment="PENDIENTE | CONFIRMED | CORRECTED | REJECTED"),
    Column("revisado_por", String(120)),
    Column("revisado_en", DateTime(timezone=True)),
    Column("comentario", Text, nullable=False, default=""),
    Column("registro_revision_id", String(36)),
)

registros = Table(
    "registros", metadata,
    Column("id", String(36), primary_key=True),
    Column("tipo", String(40), nullable=False, comment="evaluacion | revision | bitacora | dataset | asignacion"),
    Column("causa_ref", String(40), nullable=False, default=""),
    Column("contenido", JSON, nullable=False, comment="lo que se certifica (nunca va a la blockchain)"),
    Column("sal", String(64), nullable=False, comment="32 bytes aleatorios: impiden adivinar el contenido"),
    Column("huella", String(64), nullable=False, comment="SHA-256(sal || JSON canónico)"),
    Column("hoja", String(64), nullable=False, comment="hoja Merkle: SHA-256(0x00 || huella)"),
    Column("lote_id", String(64), ForeignKey("lotes.id"), index=True),
    Column("posicion", Integer),
    Column("creado_en", DateTime(timezone=True), server_default=func.now()),
)

lotes = Table(
    "lotes", metadata,
    Column("id", String(64), primary_key=True),
    Column("raiz", String(64), nullable=False, comment="raíz Merkle: lo único que viaja a Fabric"),
    Column("cantidad", Integer, nullable=False),
    Column("cerrado_en", DateTime(timezone=True), nullable=False),
    Column("estado", String(16), nullable=False, default="PENDIENTE", comment="PENDIENTE | ANCLADO"),
    Column("tx_id", String(80)),
    Column("bloque", BigInteger),
    Column("anclado_en", DateTime(timezone=True)),
    Column("intentos", Integer, nullable=False, default=0),
    Column("error", String(120)),
)

datasets = Table(
    "datasets", metadata,
    Column("id", String(36), primary_key=True),
    Column("titulo", String(200), nullable=False),
    Column("version", Integer, nullable=False),
    Column("publicado_por", String(120), nullable=False),
    Column("publicado_en", DateTime(timezone=True), server_default=func.now()),
    Column("filas", JSON, nullable=False, comment="solo agregados anónimos"),
    Column("causas_incluidas", Integer, nullable=False),
    Column("hash_contenido", String(64), nullable=False),
    Column("registro_id", String(36), nullable=False),
)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=5, future=True)


def init_db() -> None:
    metadata.create_all(get_engine())


@contextmanager
def transaction() -> Iterator[Connection]:
    with get_engine().begin() as conn:
        yield conn


@contextmanager
def read_only() -> Iterator[Connection]:
    with get_engine().connect() as conn:
        yield conn
