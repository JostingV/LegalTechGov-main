"""Actuaciones que SATJE no ubicó en el flujo (harness/ubicacion.py), con el flujo sintético de test_avance.

Ejecutar dentro de la imagen:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:2.0 \
        -m unittest discover -s tests -p "test_ubicacion.py" -v
"""

import copy
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from test_avance import ABIERTA, FLUJO, nodo, pasos

from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.harness.aplicacion import servicio as H
from legaltechgov.modulos.harness.dominio import avance, ubicacion
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel


def flujo(*extra):
    f = copy.deepcopy(FLUJO)
    f["nodes"] += list(extra)
    return f


class UbicarTest(unittest.TestCase):
    def test_lo_que_ubico_satje_no_se_toca(self):
        ps = pasos([("2025-01-01", "OTRO NOMBRE", "cal")])
        ubicacion.ubicar(ps, FLUJO, "c1")
        self.assertEqual(ps[0]["nodeId"], "cal")
        self.assertNotIn("ubicacion", ps[0])

    def test_sin_codigo_y_mismo_nombre(self):
        ps = pasos([("2025-01-01", "Señalamiento de día y hora para diligencia", None)])
        ubicacion.ubicar(ps, FLUJO, "c1")
        self.assertEqual(ps[0]["nodeId"], "senal")
        u = ps[0]["ubicacion"]
        self.assertEqual((u["por"], u["codigo_satje"]), ("nombre", None))
        self.assertIn("SATJE no indicó", u["nota"])

    def test_codigo_de_otra_version_del_diagrama(self):
        f = flujo(nodo("inad2", "INADMISION DE LA DEMANDA ART. 147 # 2", "s1", 300, 700))
        ps = pasos([("2025-01-01", "INADMISIÓN DE LA DEMANDA ART. 147 #2", "no-existe-en-el-diagrama")])
        ubicacion.ubicar(ps, f, "c1")
        self.assertEqual(ps[0]["nodeId"], "inad2")
        self.assertEqual(ps[0]["ubicacion"]["codigo_satje"], "no-existe-en-el-diagrama")
        self.assertIn("no está en este diagrama", ps[0]["ubicacion"]["nota"])

    def test_equivalencia_por_significado(self):
        ps = pasos([("2025-10-07", "RAZON ENVIO A CITACIONES", None)])
        ubicacion.ubicar(ps, FLUJO, "c1")
        self.assertEqual(ps[0]["nodeId"], "razon")
        self.assertEqual(ps[0]["ubicacion"]["por"], "equivalencia")
        self.assertIn("constancia", ps[0]["ubicacion"]["nota"])

    def test_revisada_tiene_prioridad(self):
        ps = pasos([("2024-12-12", "ARCHIVO DEL PROCESO", "codigo-viejo")])
        ps[0]["IdProvidencia"] = 222978378
        ubicacion.ubicar(ps, FLUJO, "01803202400941")
        self.assertEqual(ps[0]["nodeId"], "arch")
        self.assertEqual(ps[0]["ubicacion"]["por"], "revision")
        self.assertIn("Art. 146", ps[0]["ubicacion"]["nota"])
        otra = pasos([("2024-12-12", "ARCHIVO DEL PROCESO", None)])        # otra causa: sin revisión, queda sin ubicar
        otra[0]["IdProvidencia"] = 222978378
        ubicacion.ubicar(otra, FLUJO, "otra-causa")
        self.assertIsNone(otra[0]["nodeId"])

    def test_nombre_desconocido_queda_sin_ubicar(self):
        ps = pasos([("2025-01-01", "ESCRITO SIN RECUADRO", None)])
        ubicacion.ubicar(ps, FLUJO, "c1")
        self.assertIsNone(ps[0]["nodeId"])
        self.assertNotIn("ubicacion", ps[0])

    def test_reutiliza_el_recuadro_que_la_causa_ya_uso(self):
        f = flujo(nodo("of1", "OFICIO", None, 900, 2000), nodo("of2", "OFICIO", None, 50, 2100))
        ps = pasos([("2025-01-01", "OFICIO", "of1"), ("2025-02-01", "OFICIO", "0")])
        ubicacion.ubicar(ps, f, "c1")
        self.assertEqual(ps[1]["nodeId"], "of1")
        solo = pasos([("2025-02-01", "OFICIO", None)])                     # sin uso previo: el primero de arriba abajo
        ubicacion.ubicar(solo, f, "c1")
        self.assertEqual(solo[0]["nodeId"], "of1")

    def test_sin_flujo_no_hace_nada(self):
        ps = pasos([("2025-01-01", "RAZON", None)])
        self.assertIs(ubicacion.ubicar(ps, None, "c1"), ps)
        self.assertIsNone(ps[0]["nodeId"])


class AvanceTest(unittest.TestCase):
    def test_la_tarjeta_cuenta_las_ubicadas(self):
        f = flujo(nodo("oficio", "OFICIO", None, 700, 2000))
        m = ProcessModel(f)
        antes = avance.resumen(m, m.trace(ABIERTA), date(2026, 12, 29))
        ps = ubicacion.ubicar(copy.deepcopy(ABIERTA), f, "c1")
        despues = avance.resumen(m, m.trace(ps), date(2026, 12, 29))
        sin = [x["seq"] for x in antes["grupos"]["sin_ubicar"]]
        self.assertEqual(len(sin), 5)                                  # 1 razón envío a citaciones y 4 oficios
        self.assertEqual(despues["grupos"]["sin_ubicar"], [])
        self.assertEqual(len(despues["grupos"]["apoyo"]), len(antes["grupos"]["apoyo"]) + 5)
        self.assertEqual([u["seq"] for u in despues["ubicadas"]], sin)
        self.assertEqual(sorted({u["ubicacion"]["por"] for u in despues["ubicadas"]}), ["equivalencia", "nombre"])
        # Es una razón de apoyo: no cambia la etapa ni el estado de la causa.
        self.assertEqual(despues["estado"]["titulo"], antes["estado"]["titulo"])
        self.assertEqual([e["estado"] for e in despues["etapas"]], [e["estado"] for e in antes["etapas"]])

    def test_la_tarjeta_ubica_y_el_harness_sigue_con_satje(self):
        """En GET /api/harness/causa, «avance» ve las ubicadas; la trayectoria del Harness (y su corpus), no."""
        f = flujo(nodo("oficio", "OFICIO", None, 700, 2000))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pas = [p | {"IdGrafoFlujoEstructura": f"141-{p['nodeId']}" if p["nodeId"] else "0"} for p in ABIERTA]
            (root / "c1.json").write_text(json.dumps({"juicio": "c1", "pasos": pas}), encoding="utf-8")
            deps = H.Deps(cases_dir=root, kb={}, workflow_for=lambda code: f,
                          load_case=lambda n: json.loads((root / n).read_text(encoding="utf-8")),
                          list_cases=lambda: ["c1.json"], business_days=lambda a, b: 0,
                          match_activity=match_activity, today=lambda: date(2026, 12, 29))
            ov = H.case_overview(deps, "c1.json")
        self.assertEqual(ov["avance"]["grupos"]["sin_ubicar"], [])
        self.assertEqual(len(ov["avance"]["ubicadas"]), 5)
        sin_nodo = [s["seq"] for s in ov["trayectoria"] if not s.get("nodeId")]
        self.assertEqual(sin_nodo, [u["seq"] for u in ov["avance"]["ubicadas"]])


if __name__ == "__main__":
    unittest.main()
