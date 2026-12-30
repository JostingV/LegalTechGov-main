"""«¿En qué va esta causa?» (harness/avance.py) con datos sintéticos.

Las tres causas reproducen la forma de tres expedientes del piloto (nombres de actividad, fechas y en
qué recuadro del diagrama cae cada actuación), sin datos de las partes:
* abierta (como 02331202401650): mucho movimiento, casi todo de apoyo; un archivo revocado en apelación;
* archivada (como 10333202404863): completar la demanda y archivo por no completarla;
* avanzada (como 07333202200086): llega a la ejecución con sentencia y ejecutoria.

Ejecutar dentro de la imagen:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:2.0 \
        -m unittest discover -s tests -p "test_avance.py" -v
"""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.harness.aplicacion import servicio as H
from legaltechgov.modulos.harness.dominio import avance
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel


def nodo(nid, label, stage=None, x=0, y=0):
    return {"id": nid, "kind": "activity", "label": label, "x": x, "y": y, "w": 10, "h": 10, "stage": stage}


ETAPAS = ["1.1. CALIFICACIÓN", "1.2. CITACIÓN Y/O NOTIFICACIÓN", "1.3. CALIFICACIÓN", "1.4. AUDIENCIA Y DECISION",
          "1.5. EJECUTORIA", "1.6. EJECUCION"]
FLUJO = {
    "codigo": "141 SUMARIO", "nombre": "SUMARIO",
    "stages": [{"id": f"s{i + 1}", "label": e, "numero": e.split(" ")[0], "x": i * 100} for i, e in enumerate(ETAPAS)],
    "nodes": [
        nodo("cal", "CALIFICACION DE SOLICITUD Y/O DEMANDA", "s1", 150, 700),
        nodo("comp", "COMPLETAR Y/O ACLARAR LA SOLICITUD Y/O DEMANDA", "s1", 150, 890),
        nodo("arch", "ARCHIVO POR NO COMPLETAR DEMANDA", "s1", 580, 890),
        nodo("citr", "CITACION REALIZADA", "s2", 1090, 700),
        nodo("exh", "CITACION POR EXHORTO", "s2", 1200, 1360),
        nodo("jur", "JURAMENTO DE DESCONOCIMIENTO DE DOMICILIO", "s2", 990, 1560),
        nodo("copias", "RECEPCIÓN DE COPIAS PARA CITACIÓN", "s2", 1200, 1260),
        nodo("calc", "CALIFICACION A LA CONTESTACION DE LA DEMANDA", "s3", 1510, 700),
        nodo("conv", "CONVOCATORIA AUDIENCIA UNICA POR FALTA DE CONTESTACION", "s3", 1510, 1180),
        nodo("acta", "ACTA DE AUDIENCIA UNICA (COGEP)", "s4", 2260, 680),
        nodo("acep", "ACEPTAR DEMANDA", "s4", 2520, 810),
        nodo("ejec", "EJECUTORIA", "s5", 2860, 700),
        nodo("inic", "INICIO DE EJECUCION", "s6", 3150, 830),
        nodo("concl", "CONCLUSION DE LA EJECUCION Y ARCHIVO DEL PROCESO", "s6", 4960, 1520),
        # Catálogo inferior (sin etapa): actividades de apoyo.
        nodo("recep", "RECEPCION DEL PROCESO", None, 0, 2000), nodo("apel", "ADMITIR RECURSO DE APELACIÓN", None, 100, 2000),
        nodo("razon", "RAZON", None, 200, 2000), nodo("notif", "NOTIFICACION", None, 300, 2000),
        nodo("actag", "ACTA GENERAL", None, 400, 2000), nodo("pet", "ATENDER PETICION", None, 500, 2000),
        nodo("senal", "SEÑALAMIENTO DE DIA Y HORA PARA DILIGENCIA", None, 600, 2000),
        {"id": "fin", "kind": "event", "eventType": "end", "label": "FIN", "x": 5200, "y": 1520, "w": 30, "h": 30},
    ],
    "flows": [{"source": a, "target": b} for a, b in (
        ("cal", "citr"), ("citr", "calc"), ("citr", "conv"), ("calc", "acta"), ("conv", "acta"), ("acta", "acep"),
        ("acep", "ejec"), ("ejec", "inic"), ("inic", "concl"), ("concl", "fin"))],
}


def pasos(filas):
    """(fecha, nombre registrado, nodo o None) → pasos del expediente, numerados en orden."""
    return [{"seq": i + 1, "FechaProvidencia": f"{f} 10:00", "NombreProvidencia": n, "TipoProvidencia": "AUTO", "nodeId": nid}
            for i, (f, n, nid) in enumerate(filas)]


ABIERTA = pasos([
    ("2024-11-29", "RECEPCION DEL PROCESO", "recep"), ("2025-01-22", "COMPLETAR Y/O ACLARAR LA SOLICITUD Y/O DEMANDA", "comp"),
    ("2025-02-10", "ARCHIVO POR NO COMPLETAR DEMANDA", "comp"), ("2025-02-26", "ADMITIR RECURSO DE APELACIÓN", "apel"),
    ("2025-03-11", "RAZON", "razon"), ("2025-04-03", "NOTIFICACION", "notif"), ("2025-04-30", "NOTIFICACION", "notif"),
    ("2025-05-09", "NOTIFICACION", "notif"), ("2025-07-14", "ADMITIR RECURSO DE APELACIÓN", "apel"), ("2025-07-21", "RAZON", "razon"),
    ("2025-09-15", "CALIFICACION DE SOLICITUD Y/O DEMANDA", "cal"), ("2025-10-07", "ACTA GENERAL", "actag"),
    ("2025-10-07", "RAZON", "razon"), ("2025-10-07", "RAZON ENVIO A CITACIONES", None), ("2025-11-10", "NOTIFICACION", "notif"),
    ("2026-03-25", "ATENDER PETICION", "pet"), ("2026-03-26", "OFICIO", None), ("2026-03-26", "RAZON", "razon"),
    ("2026-05-06", "ATENDER PETICION", "pet"), ("2026-05-11", "OFICIO", None), ("2026-05-11", "OFICIO", None),
    ("2026-05-11", "OFICIO", None), ("2026-05-11", "RAZON", "razon"), ("2026-05-29", "NOTIFICACION", "notif"),
    ("2026-06-09", "NOTIFICACION", "notif"), ("2026-07-15", "NOTIFICACION", "notif"), ("2026-08-18", "CITACION POR EXHORTO", "exh"),
    ("2026-10-06", "RAZON", "razon"), ("2026-10-07", "NOTIFICACION", "notif"),
    ("2026-10-14", "JURAMENTO DE DESCONOCIMIENTO DE DOMICILIO", "jur"),
    ("2026-10-26", "SEÑALAMIENTO DE DIA Y HORA PARA DILIGENCIA", "senal"),
])
ARCHIVADA = pasos([
    ("2025-01-10", "COMPLETAR Y/O ACLARAR LA SOLICITUD Y/O DEMANDA", "comp"),
    ("2025-01-23", "ARCHIVO POR NO COMPLETAR DEMANDA", "arch"),
])
AVANZADA = pasos([
    ("2022-01-20", "ACTA GENERAL", "actag"), ("2022-01-24", "CALIFICACION DE SOLICITUD Y/O DEMANDA", "cal"),
    ("2022-01-26", "RAZON", "razon"), ("2022-02-03", "RECEPCIÓN DE COPIAS PARA CITACIÓN", "copias"),
    ("2022-02-03", "RAZON ENVIO A CITACIONES", None), ("2022-03-14", "CITACION REALIZADA", "citr"),
    ("2022-05-04", "CALIFICACION A LA CONTESTACION DE LA DEMANDA", "calc"), ("2022-05-26", "NOTIFICACION", "notif"),
    ("2022-05-30", "Acta Resumen", "acta"), ("2022-06-20", "SENTENCIA Y/O RESOLUCION", "acep"), ("2022-06-22", "RAZON", "razon"),
    ("2022-07-28", "RAZON DE EJECUTORIA", "ejec"), ("2022-08-29", "INICIO DE EJECUCION", "inic"), ("2022-09-01", "RAZON", "razon"),
])


def resumen(filas, hoy):
    model = ProcessModel(FLUJO)
    return avance.resumen(model, model.trace(filas), hoy)


class AvanceTest(unittest.TestCase):
    def test_abierta_explica_por_que_no_avanza(self):
        r = resumen(ABIERTA, date(2026, 12, 29))
        e = r["estado"]
        self.assertEqual((e["clave"], e["titulo"]), ("abierta", "SIGUE ABIERTA"))
        self.assertEqual(e["detalle"], "etapa 2 de 6: Citación y/o notificación")
        self.assertEqual(e["nota"], "no consta ninguna actuación que la termine")
        self.assertEqual({g: len(v) for g, v in r["grupos"].items()}, {"avanzan": 5, "apoyo": 21, "sin_ubicar": 5})
        self.assertEqual([x["seq"] for x in r["grupos"]["sin_ubicar"]], [14, 17, 20, 21, 22])
        self.assertEqual(r["grupos"]["sin_ubicar"][1]["tipo"], "oficio a otra institución")
        self.assertEqual([x["estado"] for x in r["etapas"]], ["hecha", "actual", "pendiente", "pendiente", "pendiente", "pendiente"])
        self.assertEqual(r["etapas"][1]["desde"], "2026-08-18")
        # 1.1 y 1.3 se llaman igual en el BPMN: se distinguen con el nombre del catálogo.
        self.assertEqual(r["etapas"][0]["nombre"], "Calificación de la demanda")
        self.assertEqual(r["etapas"][2]["nombre"], "Calificación de la contestación")

        ex = r["explicacion"]
        self.assertEqual(ex["pregunta"], "¿Por qué no avanza?")
        revocado, actividad = ex["parrafos"]
        self.assertIn("El 10 feb 2025 se archivó porque no se completó la demanda, pero eso no cerró la causa", revocado)
        self.assertIn("hubo un recurso de apelación", revocado)
        self.assertIn("Desde que se calificó la demanda (15 sep 2025) hubo 20 actuaciones en 13 meses.", actividad)
        self.assertIn("Solo 2 hicieron avanzar el proceso: citación por exhorto (18 ago 2026) y "
                      "juramento de desconocimiento de domicilio (14 oct 2026).", actividad)
        self.assertIn("Las otras 18 fueron 5 constancias del secretario, 5 avisos a las partes, 4 oficios a otras instituciones, "
                      "2 peticiones atendidas, 1 acta y 1 señalamiento de una diligencia, que no cambian de etapa.", actividad)
        self.assertIn("La última actuación es del 26 oct 2026 (hace 2 meses).", actividad)
        req = ex["requisitos"]
        self.assertEqual((req["etapa"], req["nombre"]), (3, "Calificación de la contestación"))
        self.assertEqual([c["id"] for c in req["comunes"]], ["citacion"])   # común a todas las entradas de 1.3

    def test_archivada_explica_por_que_termino(self):
        r = resumen(ARCHIVADA, date(2026, 12, 29))
        e = r["estado"]
        self.assertEqual((e["clave"], e["titulo"]), ("terminada", "TERMINÓ EN LA ETAPA 1 DE 6"))
        self.assertEqual(e["detalle"], "se archivó porque no se completó la demanda (Art. 146 COGEP · ene 2025)")
        self.assertEqual(e["no_recorridas"], "Las etapas 2 a 6 no se recorrieron: el proceso terminó antes.")
        self.assertEqual((e["cierre"]["seq"], e["cierre"]["articulo"]), (2, "Art. 146"))
        self.assertEqual([x["estado"] for x in r["etapas"]], ["fin"] + ["no_recorrida"] * 5)
        ex = r["explicacion"]
        self.assertEqual(ex["pregunta"], "¿Por qué terminó?")
        self.assertEqual(ex["parrafos"], ["El juez pidió completar la demanda (10 ene 2025) y, como no se completó, "
                                          "la archivó el 23 ene 2025 (Art. 146 COGEP).", "Ahí terminó el proceso."])
        self.assertIsNone(ex["requisitos"])

    def test_avanzada_llega_a_la_ejecucion(self):
        r = resumen(AVANZADA, date(2022, 9, 1))
        e = r["estado"]
        self.assertEqual((e["clave"], e["titulo"], e["detalle"]), ("resuelta", "CON SENTENCIA", "etapa 6 de 6: Ejecución"))
        self.assertTrue(e["nota"].startswith("sentencia del 20 jun 2022"))
        self.assertEqual([x["estado"] for x in r["etapas"]], ["hecha"] * 5 + ["actual"])
        ex = r["explicacion"]
        self.assertEqual(ex["parrafos"][0], "Ya se dictó sentencia que acepta la demanda (20 jun 2022); "
                                            "quedó ejecutoriada (28 jul 2022) y la ejecución inició el 29 ago 2022.")
        self.assertIn("Desde que la sentencia quedó ejecutoriada (28 jul 2022) hubo 2 actuaciones en 1 mes. "
                      "Una hizo avanzar el proceso: inicio de ejecución (29 ago 2022). "
                      "La otra fue una constancia del secretario, que no cambia de etapa.", ex["parrafos"][1])
        self.assertEqual(ex["parrafos"][2], "Es la última etapa del flujo: la cierra «Conclusión de la ejecución y archivo "
                                            "del proceso», que aún no consta.")
        self.assertIsNone(ex["requisitos"])

    def test_sin_etapa_y_vacia(self):
        retiro = pasos([("2024-12-06", "ARCHIVO POR RETIRO DE LA DEMANDA", None), ("2024-12-12", "RAZON", "razon")])
        e = resumen(retiro, date(2026, 12, 29))["estado"]
        self.assertEqual((e["titulo"], e["detalle"]), ("TERMINÓ AL INICIO", "se archivó porque el actor retiró la demanda (Art. 236 COGEP · dic 2024)"))
        self.assertEqual(e["no_recorridas"], "Las etapas 1 a 6 no se recorrieron: el proceso terminó antes.")
        vacia = resumen([], date(2026, 12, 29))
        self.assertEqual(vacia["estado"]["clave"], "sin_actuaciones")
        self.assertIsNone(vacia["explicacion"])

    def test_formato(self):
        self.assertEqual(avance.fecha_corta("2025-09-15"), "15 sep 2025")
        self.assertEqual(avance.lapso("2025-09-15", "2026-10-26"), "13 meses")
        self.assertEqual(avance.lapso("2022-06-08", "2026-12-29"), "4 años y 6 meses")
        self.assertEqual(avance.lapso("2022-05-12", "2022-06-08"), "27 días")


class OverviewTest(unittest.TestCase):
    """GET /api/harness/causa devuelve el resumen en «avance»."""

    def test_case_overview_incluye_avance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pas = [p | {"IdGrafoFlujoEstructura": f"141-{p['nodeId']}"} for p in ARCHIVADA]
            (root / "10333202404863.json").write_text(json.dumps({"juicio": "10333202404863", "pasos": pas}), encoding="utf-8")
            deps = H.Deps(cases_dir=root, kb={}, workflow_for=lambda code: FLUJO,
                          load_case=lambda f: json.loads((root / f).read_text(encoding="utf-8")),
                          list_cases=lambda: ["10333202404863.json"], business_days=lambda a, b: 0,
                          match_activity=match_activity, today=lambda: date(2026, 12, 29))
            ov = H.case_overview(deps, "10333202404863.json")
        self.assertEqual(ov["avance"]["estado"]["clave"], "terminada")
        self.assertEqual(ov["avance"]["total"], 2)


if __name__ == "__main__":
    unittest.main()
