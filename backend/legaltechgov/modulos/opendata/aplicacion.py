"""Open Data: estadísticas anónimas del cumplimiento de plazos COGEP, publicadas en un catálogo abierto.

    1. Fuente: solo evaluaciones que un juez ya revisó (confirmó o corrigió).
    2. Anonimato: se publican conteos por regla y resultado, nunca causas, personas ni textos;
       un grupo con menos de N causas (por defecto 3) no se publica.
    3. Integridad: la huella del dataset se registra en la blockchain; cualquiera puede
       descargarlo, recalcular su SHA-256 y comprobar que coincide con lo anclado.
    4. Formato abierto: catálogo DCAT (JSON-LD), datos en CSV y JSON, licencia CC BY 4.0.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.engine import Connection

from legaltechgov.compartido.config import get_settings
from legaltechgov.compartido.db import datasets, evaluaciones
from legaltechgov.compartido.errores import PilotError
from legaltechgov.compartido.huellas import sha256_hex
from legaltechgov.modulos.blockchain.adaptadores.fabric import Fabric
from legaltechgov.modulos.blockchain.aplicacion.registro import registrar, verificar as verificar_registro


TITULO = "Cumplimiento de plazos COGEP en causas revisadas (piloto)"
DESCRIPCION = ("Número de causas por regla de plazo del COGEP y resultado (cumple, alerta, incumple), "
               "según evaluaciones confirmadas o corregidas por un juez. Datos de un piloto local, "
               "sin representatividad estadística del sistema judicial.")
LICENCIA = "https://creativecommons.org/licenses/by/4.0/"
CAMPOS = ["proceso", "regla", "articulo", "resultado", "causas"]
RESULTADOS = {"CUMPLE", "ALERTA", "INCUMPLE"}


def _manifiesto() -> dict[str, Any]:
    k = get_settings().opendata_min_group
    return {"titulo": TITULO, "descripcion": DESCRIPCION, "licencia": LICENCIA, "idioma": "es",
            "campos": CAMPOS, "grupo_minimo": k,
            "privacidad": f"Solo agregados; se omiten los grupos con menos de {k} causas. "
                          "No se publican números de causa, nombres, fechas ni textos."}


def construir(conn: Connection) -> dict[str, Any]:
    """Arma el dataset con la última evaluación revisada de cada causa."""
    k = get_settings().opendata_min_group
    ultima = (select(evaluaciones.c.causa_ref, func.max(evaluaciones.c.evaluado_en).label("fecha"))
              .where(evaluaciones.c.revision.in_(["CONFIRMED", "CORRECTED"])).group_by(evaluaciones.c.causa_ref).subquery())
    rows = conn.execute(select(evaluaciones.c.proceso, evaluaciones.c.resultado).join(
        ultima, (ultima.c.causa_ref == evaluaciones.c.causa_ref) & (ultima.c.fecha == evaluaciones.c.evaluado_en))).all()
    conteo: Counter = Counter()
    for proceso, resultado in rows:
        for regla in resultado.get("rule_results", []):
            if regla.get("estado") in RESULTADOS:
                conteo[(proceso, regla.get("nombre") or regla.get("regla"), regla.get("articulo") or "", regla["estado"])] += 1
    filas = [{"proceso": p, "regla": r, "articulo": a, "resultado": e, "causas": n}
             for (p, r, a, e), n in sorted(conteo.items()) if n >= k]
    return {"manifiesto": _manifiesto(), "filas": filas, "causas_revisadas": len(rows),
            "grupos_omitidos": sum(1 for n in conteo.values() if n < k)}


def hash_contenido(manifiesto: dict, filas: list) -> str:
    return sha256_hex({"manifiesto": manifiesto, "filas": filas})


def publicar(conn: Connection, usuario: str) -> dict[str, Any]:
    datos = construir(conn)
    if not datos["filas"]:
        raise PilotError(409, "sin_datos_publicables",
                         "Aún no hay suficientes causas revisadas para publicar sin riesgo de identificarlas",
                         f"Se necesitan al menos {get_settings().opendata_min_group} causas por grupo.")
    version = (conn.execute(select(func.max(datasets.c.version))).scalar() or 0) + 1
    dataset_id = str(uuid.uuid4())
    huella = hash_contenido(datos["manifiesto"], datos["filas"])
    registro_id = registrar(conn, "dataset", {"dataset_id": dataset_id, "version": version, "hash_contenido": huella,
                                              "filas": len(datos["filas"]), "publicado_por": usuario})
    conn.execute(datasets.insert().values(
        id=dataset_id, titulo=TITULO, version=version, publicado_por=usuario,
        filas={"manifiesto": datos["manifiesto"], "filas": datos["filas"]},
        causas_incluidas=datos["causas_revisadas"], hash_contenido=huella, registro_id=registro_id))
    return obtener(conn, dataset_id)


def obtener(conn: Connection, dataset_id: str) -> dict[str, Any]:
    row = conn.execute(select(datasets).where(datasets.c.id == dataset_id)).mappings().first()
    if row is None:
        raise PilotError(404, "dataset_no_encontrado", "Dataset no encontrado")
    return {"id": row["id"], "titulo": row["titulo"], "version": row["version"],
            "publicado_en": row["publicado_en"].isoformat(), "hash_contenido": row["hash_contenido"],
            "registro_id": row["registro_id"], **row["filas"]}


def archivo(conn: Connection, dataset_id: str, formato: str) -> tuple[bytes, str]:
    d = obtener(conn, dataset_id)
    if formato == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=CAMPOS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(d["filas"])
        return buffer.getvalue().encode("utf-8"), "text/csv; charset=utf-8"
    if formato == "json":
        body = {"manifiesto": d["manifiesto"], "filas": d["filas"], "hash_contenido": d["hash_contenido"]}
        return json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"), "application/json"
    raise PilotError(422, "formato_no_disponible", "Formatos disponibles: csv y json")


def verificar(conn: Connection, dataset_id: str, fabric: Fabric | None = None) -> dict[str, Any]:
    """Recalcula el SHA-256 del contenido y comprueba que es el que se ancló en la blockchain."""
    d = obtener(conn, dataset_id)
    from legaltechgov.compartido.db import registros
    anclado = conn.execute(select(registros.c.contenido).where(registros.c.id == d["registro_id"])).scalar() or {}
    recalculado = hash_contenido(d["manifiesto"], d["filas"])
    cadena = verificar_registro(conn, d["registro_id"], fabric)
    checks = {"contenido_igual_al_publicado": recalculado == d["hash_contenido"] == anclado.get("hash_contenido"),
              **cadena["checks"]}
    estado = "VERIFICADO" if all(checks.values()) and cadena["valido"] else (
        "ALTERADO" if not checks["contenido_igual_al_publicado"] else cadena["estado"])
    return {"dataset_id": dataset_id, "valido": estado == "VERIFICADO", "estado": estado,
            "hash_contenido": recalculado, "checks": checks}


def catalogo(conn: Connection) -> dict[str, Any]:
    """Catálogo DCAT en JSON-LD, el vocabulario estándar de los portales de datos abiertos."""
    base = get_settings().app_public_url + "/api/public/opendata/datasets/"
    rows = conn.execute(select(datasets).order_by(desc(datasets.c.version))).mappings().all()
    return {
        "@context": {"dcat": "http://www.w3.org/ns/dcat#", "dct": "http://purl.org/dc/terms/"},
        "@type": "dcat:Catalog", "dct:title": "Datos abiertos — LegalTechGov (piloto)",
        "dcat:dataset": [{
            "@id": base + r["id"], "@type": "dcat:Dataset", "dct:identifier": r["id"], "dct:title": r["titulo"],
            "dct:description": DESCRIPCION, "dct:license": LICENCIA, "dcat:version": str(r["version"]),
            "dct:issued": r["publicado_en"].isoformat(), "hash_contenido": r["hash_contenido"],
            "dcat:distribution": [
                {"@type": "dcat:Distribution", "dcat:mediaType": m, "dcat:downloadURL": base + r["id"] + "/" + f}
                for f, m in (("csv", "text/csv"), ("json", "application/json"))],
            "verificacion": base + r["id"] + "/verificacion"} for r in rows]}
