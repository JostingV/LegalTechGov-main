"""Pruebas del Harness XAI con datos sintéticos (sin base de datos, red ni expedientes reales).

Ejecutar dentro de la imagen:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:week9 \
        -m unittest discover -s tests -p "test_harness.py" -v
"""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.harness.adaptadores.simulado import ClienteSimulado
from legaltechgov.modulos.harness.aplicacion import redaccion, servicio as H
from legaltechgov.modulos.harness.dominio.catalogo import family_of
from legaltechgov.modulos.harness.dominio.comparacion import compare, rouge_l, tokens
from legaltechgov.modulos.harness.dominio.documentos import (
    acta_citacion, acta_citacion_fallida, acta_resumen, contestacion, demanda, document_kind, expel_entries, header,
    initial_claim, link_paso
)
from legaltechgov.modulos.harness.dominio.etiquetas import juicio_fmt
from legaltechgov.modulos.harness.dominio.fechas import date_in_filename, find_dates, words_to_int
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel
from legaltechgov.modulos.harness.dominio.ranking import CaseState, Corpus, evaluate_check, options_for, rank
from legaltechgov.modulos.zerotrust.dominio.politica import ADMIN, JUEZ, regla_para


def bdays(a: datetime, b: datetime) -> int:
    n, cur = 0, a.date()
    while cur < b.date():
        cur += timedelta(days=1)
        n += cur.weekday() < 5
    return n


def node(nid, label, stage=None, x=0, y=0):
    return {"id": nid, "kind": "activity", "label": label, "x": x, "y": y, "w": 10, "h": 10, "stage": stage}


WORKFLOW = {
    "codigo": "141 SUMARIO", "nombre": "SUMARIO",
    "stages": [{"id": "g4", "label": "1.4. AUDIENCIA Y DECISION", "numero": "1.4.", "x": 400},
               {"id": "g3", "label": "1.3. CALIFICACIÓN", "numero": "1.3.", "x": 300},
               {"id": "g5", "label": "1.5. EJECUTORIA", "numero": "1.5.", "x": 500},
               {"id": "g6", "label": "1.6. EJECUCION", "numero": "1.6.", "x": 600}],
    "nodes": [node("conv", "CONVOCATORIA AUDIENCIA UNICA", "g3"), node("acta", "ACTA DE AUDIENCIA UNICA (COGEP)", "g4"),
              node("acep", "ACEPTAR DEMANDA", "g4", 10), node("conc", "CONCILIACION TOTAL", "g4", 20),
              node("ejec", "EJECUTORIA", "g5"), node("inic", "INICIO DE EJECUCION", "g6"),
              node("razon", "RAZON", None, 0, 900), node("aban", "ABANDONO POR FALTA DE IMPULSO PROCESAL ART. 245", None, 10, 900),
              node("conc2", "CONCILIACION TOTAL", None, 20, 900)],
    "flows": [{"source": "conv", "target": "acta"}, {"source": "acta", "target": "acep"},
              {"source": "acep", "target": "ejec"}, {"source": "ejec", "target": "inic"}, {"source": "conc", "target": "inic"}],
}


# Variante con la ejecución completa y el evento FIN del BPMN.
WF_FIN = {**WORKFLOW,
          "nodes": WORKFLOW["nodes"] + [node("mand", "MANDAMIENTO DE EJECUCION", "g6", 5),
                                        node("res", "RESOLUCION DE AUDIENCIA DE EJECUCION", "g6", 10),
                                        {"id": "end1", "kind": "event", "eventType": "end", "label": "NO APLICA.- EVENTO FIN",
                                         "x": 700, "y": 0, "w": 10, "h": 10}],
          "flows": WORKFLOW["flows"] + [{"source": "inic", "target": "mand"}, {"source": "mand", "target": "res"},
                                        {"source": "res", "target": "end1"}]}


def paso(seq, fecha, nombre, node_id, tipo="AUTO DE SUSTANCIACION"):
    return {"seq": seq, "FechaProvidencia": f"{fecha} 10:00:00", "NombreProvidencia": nombre, "TipoProvidencia": tipo,
            "nodeId": node_id, "IdGrafoFlujoEstructura": f"141-{node_id}"}


CASE = [paso(1, "2022-03-01", "CONVOCATORIA AUDIENCIA UNICA", "conv"),
        paso(2, "2022-04-01", "Acta Resumen", "acta", "ACTA"),
        paso(3, "2022-04-05", "SENTENCIA Y/O RESOLUCION", "acep", "RESOLUCION"),
        paso(4, "2022-04-20", "RAZON", "razon", "RAZON"),
        paso(5, "2022-04-25", "RAZON DE EJECUTORIA", "ejec", "RAZON")]


class DatesTest(unittest.TestCase):
    def test_spanish_number_words(self):
        self.assertEqual(words_to_int("dos mil veinte y dos"), 2022)
        self.assertEqual(words_to_int("veinte y cuatro"), 24)
        self.assertEqual(words_to_int("dieciséis"), 16)
        self.assertIsNone(words_to_int("miércoles"))

    def test_formats(self):
        hits = find_dates("Cuenca, miércoles 8 de junio del 2022, a las 08h07. En Machala, lunes veinte y cuatro de enero "
                          "del dos mil veinte y dos, a partir de las dieciséis horas y ocho minutos. 08/06/2022 08:11. "
                          "Ene 18 2022  4:48PM. R.O. 517-S, 26-VI-2019")
        got = [(h["fecha"], h["hora"], h["formato"]) for h in hits]
        self.assertIn(("2022-06-08", "08:07", "larga"), got)
        self.assertIn(("2022-01-24", "16:08", "letras"), got)
        self.assertIn(("2022-06-08", "08:11", "numerica"), got)
        self.assertIn(("2022-01-18", "16:48", "abreviada"), got)
        roman = next(h for h in hits if h["formato"] == "romana")
        self.assertEqual(roman["rol"], "referencia_normativa")

    def test_citation_and_stamp_formats(self):
        hits = find_dates("En la ciudad de DAULE, a los 19 días del mes de septiembre de 2023, a las 10 horas con 28 minutos. "
                          "Fecha y hora: 14.07.2023 15:21:30")
        got = [(h["fecha"], h["hora"]) for h in hits]
        self.assertIn(("2023-09-19", "10:28"), got)
        self.assertIn(("2023-07-14", "15:21"), got)

    def test_role_needs_word_boundaries(self):
        # «procesal» contiene «ro»: no es una referencia al Registro Oficial
        hit = find_dates("Siendo el momento procesal oportuno, se fija el DÍA 09 DE MAYO DEL 2022, A LAS 15H00")[0]
        self.assertEqual((hit["fecha"], hit["rol"]), ("2022-05-09", "mencion"))
        ref = find_dates("reformado por la Ley publicada en el Registro Oficial de 8 de junio del 2022")[0]
        self.assertEqual(ref["rol"], "referencia_normativa")

    def test_filename_dates_and_invalid(self):
        self.assertEqual(date_in_filename("RAZON (RAZON) 09032022")["fecha"], "2022-03-09")
        self.assertEqual(date_in_filename("RAZON (RAZON) 300522")["fecha"], "2022-05-30")
        self.assertIsNone(date_in_filename("FE PRESENTACION_51431270"))
        self.assertEqual(find_dates("31 de febrero del 2022"), [])


class DocumentsTest(unittest.TestCase):
    def test_kind_and_header(self):
        text = ("Juicio No. 01333-2022-00577\nUNIDAD JUDICIAL CIVIL CUENCA. Cuenca, miércoles 8 de junio del 2022, a las 08h07.\n"
                "Razón: siento como tal que la sentencia se encuentra ejecutoriada.- \nPEREZ\nSECRETARIO")
        self.assertEqual(document_kind("RAZON DE EJECUTORIA (RAZON).pdf", text), ("razon", "secretario"))
        h = header(text)
        self.assertEqual((h["judicatura"], h["ciudad"], h["fecha"]["fecha"]), ("UNIDAD JUDICIAL CIVIL CUENCA", "Cuenca", "2022-06-08"))
        self.assertEqual(document_kind("expel_1.pdf", "")[0], "expediente_electronico")
        self.assertEqual(document_kind("ESCRITO.pdf", "SEÑOR JUEZ DE LA UNIDAD")[0], "escrito_parte")

    def test_link_by_name_and_date(self):
        pasos = [{"seq": 1, "NombreProvidencia": "RAZON", "FechaProvidencia": "2022-06-08"},
                 {"seq": 2, "NombreProvidencia": "RAZON DE EJECUTORIA", "FechaProvidencia": "2022-06-08"}]
        link = link_paso("RAZON DE EJECUTORIA (RAZON).pdf", "razon", "2022-06-08", pasos)
        self.assertEqual((link["seq"], link["relacion"]), (2, "documento_de"))
        notif = link_paso("RAZON DE EJECUTORIA (RAZON DE NOTIFICACION).pdf", "razon_notificacion", "2022-06-08", pasos)
        self.assertEqual(notif["relacion"], "notificacion_de")

    def test_expel_and_acta_and_demanda(self):
        expel = "Actor(es)/Ofendido(s): Ana Pérez\n08/06/2022 08:07 RAZON DE EJECUTORIA (RAZON) \nRazón: ejecutoriada.\n12/05/2022 12:22 SENTENCIA Y/O RESOLUCION (RESOLUCION) \nTexto."
        entries = expel_entries(expel)
        self.assertEqual([(e["fecha"], e["nombre"], e["tipo"]) for e in entries],
                         [("2022-06-08", "RAZON DE EJECUTORIA", "RAZON"), ("2022-05-12", "SENTENCIA Y/O RESOLUCION", "RESOLUCION")])
        acta = acta_resumen("DAULE , 16-05-2024\n4.3 Determinación del objeto de controversia\nINCUMPLIMIENTO\nConciliación parcial NO\n"
                            "Conciliación total SI\nCaducidad. SI NO NO\n5. Segunda fase\nLAS PARTES ARRIBAN A UN ACUERDO DE ENTREGA DEL BIEN.\n"
                            "LAS PARTES ARRIBAN A UN ACUERDO DE ENTREGA DEL BIEN.\nRAZÓN. - SIENTO POR TAL QUE SE REALIZÓ LA AUDIENCIA\n")
        self.assertEqual((acta["fecha"], acta["objeto"], acta["conciliacion_total"]), ("2024-05-16", "INCUMPLIMIENTO", True))
        self.assertEqual(acta["excepciones"], ["Caducidad"])
        self.assertEqual(acta["resolucion"], "LAS PARTES ARRIBAN A UN ACUERDO DE ENTREGA DEL BIEN.")
        dem = demanda("SEÑOR JUEZ\n5.- NARRACIÓN DE LOS HECHOS\nEs el caso que celebré un contrato de arrendamiento y el demandado no paga.\n"
                      "6.- FUNDAMENTOS DE DERECHO\nArt. 1.\n7.- PRETENSIÓN\nQue se declare terminado el contrato y se desocupe.\n8.- CUANTÍA\n")
        self.assertTrue(dem["hechos"].startswith("Es el caso"))
        self.assertTrue(dem["pretension"].startswith("Que se declare"))

    def test_party_documents_by_content(self):
        # SATJE nombra mal los escaneos: decide el contenido, no el nombre del archivo
        claim = ("SEÑOR JUEZ DE LA UNIDAD JUDICIAL\nFecha y hora: 14.07.2023 15:21:30\nJUAN PÉREZ, ante usted comparezco y deduzco "
                 "la presente demanda:\n1.- FUNDAMENTOS DE HECHO.-\nEn líneas inferiores me permito detallar los hechos. "
                 "1) Es el caso señor Juez que arrendé mi casa y el inquilino no paga los cánones desde enero.\n"
                 "V.- PRETENSIÓN.- Demando la terminación del contrato y la desocupación del inmueble.\n")
        self.assertEqual(document_kind("CHEQUES.pdf", claim, scanned=True)[0], "escrito_parte")
        info = initial_claim("CHEQUES.pdf", claim)
        self.assertTrue(info["hechos"].startswith("Es el caso"))          # sin la fórmula introductoria
        self.assertTrue(info["pretension"].startswith("Demando la terminación"))
        self.assertEqual((info["fecha_recepcion"], info["complemento"]), ("2023-07-14", False))
        answer = ("JUICIO N. 07333-2022-00086 PEDRO LOPEZ, dentro del juicio de inquilinato propuesto en mí contra, comparezco "
                  "y digo: 5.- LA NARRACIÓN DE LOS HECHOS Y PRONUNCIAMIENTO EXPRESO A LAS PRETENSIONES.- La demanda no se "
                  "apega a la realidad. Interpongo la excepción previa del artículo 153 numeral 4 del COGEP.")
        self.assertIsNone(initial_claim("ESCRITO.pdf", answer))          # una contestación no es la demanda
        ans = contestacion(answer)
        self.assertTrue(ans["defensa"].startswith("La demanda no se apega"))
        self.assertEqual(ans["art153_numerales"], [4])
        self.assertEqual(document_kind("NOTIFICACION POR CORREO.pdf", "Juicio No. 1 texto escaneado", scanned=True)[0], "anexo")

    def test_citation_records(self):
        done = acta_citacion("REPÚBLICA DEL ECUADOR ACTA DE CITACIÓN CAUSA No.: 09U02-2023-00439 En la ciudad de DAULE, a los 19 "
                             "días del mes de septiembre de 2023, a las 10 horas con 28 minutos, diligencia practicada mediante "
                             "BOLETA FIJADA en la cual CITÉ al Sr./Sra.: CABRERA BENAVIDES LINN JHONY, en el lugar señalado. "
                             "Boleta No. 1 el día jueves 14 de septiembre de 2023 a las 08:10. Boleta No. 3 el día lunes 18 de "
                             "septiembre de 2023 a las 14:38.")
        self.assertEqual((done["citado"], done["modalidad"]), ("CABRERA BENAVIDES LINN JHONY", "boleta fijada"))
        self.assertEqual((done["fecha"], done["fecha_registro"]), ("2023-09-18", "2023-09-19"))   # Art. 55: última boleta
        failed = acta_citacion_fallida("REPÚBLICA DEL ECUADOR CITACIÓN NO REALIZADA En la ciudad de MACHALA; a los 07 días "
                                       "del mes de abril de 2022, registro la diligencia. NO PROCEDO A CITAR AL DEMANDADO "
                                       "POR CUANTO LOS VECINOS NO LO CONOCEN.")
        self.assertEqual(failed["fecha"], "2022-04-07")
        self.assertTrue(failed["motivo"].startswith("NO PROCEDO A CITAR"))


class FlowAndRankingTest(unittest.TestCase):
    def setUp(self):
        self.model = ProcessModel(WORKFLOW)
        self.steps = self.model.trace(CASE)

    def test_stage_order_equivalence_and_cut(self):
        self.assertEqual([self.model.stage_num(i) for i in range(4)], ["1.3", "1.4", "1.5", "1.6"])
        self.assertEqual(self.model.node_stage("conc2"), (1, "equivalencia"))
        cut = self.model.cut_at_stage(self.steps, self.model.find_stage("1.4"))
        self.assertEqual(cut, 4)                       # la RAZON intermedia es trámite: queda en antecedentes
        self.assertEqual(self.model.next_decisive(self.steps, cut).nombre, "RAZON DE EJECUTORIA")

    def state(self, upto, ref):
        return CaseState(steps=self.steps[:upto], docs=[], texts={}, reference=ref, business_days=bdays, materia="INQUILINATO")

    def test_checks_with_evidence(self):
        st = self.state(4, date(2022, 4, 25))
        self.assertTrue(evaluate_check("resolucion_final", st)["cumple"])
        late = evaluate_check("plazo_apelacion_vencido", st)
        self.assertTrue(late["cumple"])
        self.assertIn("días hábiles", late["evidencia"])
        early = evaluate_check("plazo_apelacion_vencido", self.state(4, date(2022, 4, 8)))
        self.assertFalse(early["cumple"])
        self.assertFalse(evaluate_check("inactividad_seis_meses", st)["cumple"])

    def test_earlier_appeal_and_archive_as_final(self):
        wf = {**WORKFLOW, "nodes": WORKFLOW["nodes"] + [node("ape", "ADMITIR RECURSO DE APELACION", None, 30, 900),
                                                         node("arc", "ARCHIVO POR NO COMPLETAR DEMANDA", "g3", 30)]}
        model = ProcessModel(wf)
        steps = model.trace([paso(1, "2025-01-07", "ADMITIR RECURSO DE APELACION", "ape"),
                             paso(2, "2025-09-01", "ARCHIVO POR NO COMPLETAR DEMANDA", "arc", "AUTO INTERLOCUTORIO")])
        st = CaseState(steps=steps, docs=[], texts={}, reference=date(2025, 9, 19), business_days=bdays, materia="")
        self.assertTrue(evaluate_check("resolucion_final", st)["cumple"])        # el archivo pone fin a la instancia
        self.assertTrue(evaluate_check("sin_apelacion", st)["cumple"])           # la apelación anterior ya se resolvió

    def test_answer_preconditions(self):
        cit = {"archivo": "Acta de citación.pdf", "citacion": {"fecha": "2022-02-17"}}
        silent = CaseState(steps=self.steps[:1], docs=[cit], texts={}, reference=date(2022, 3, 22),
                           business_days=bdays, materia="INQUILINATO")
        self.assertTrue(evaluate_check("sin_contestacion", silent)["cumple"])        # 15 días hábiles vencidos
        self.assertFalse(evaluate_check("contestacion_presentada", silent)["cumple"])
        early = CaseState(steps=self.steps[:1], docs=[cit], texts={}, reference=date(2022, 2, 25),
                          business_days=bdays, materia="INQUILINATO")
        self.assertIsNone(evaluate_check("sin_contestacion", early)["cumple"])       # término aún corriendo
        answered = CaseState(steps=self.steps[:1], docs=[cit, {"archivo": "ESCRITO.pdf", "contestacion": {"fecha_recepcion": "2022-03-01"}}],
                             texts={}, reference=date(2022, 3, 22), business_days=bdays, materia="INQUILINATO")
        self.assertTrue(evaluate_check("contestacion_presentada", answered)["cumple"])
        failed = CaseState(steps=self.steps[:1], docs=[{"archivo": "CITACIÓN - No realizada.pdf",
                                                         "citacion_fallida": {"fecha": "2022-04-07"}}],
                           texts={}, reference=date(2022, 4, 8), business_days=bdays, materia="INQUILINATO")
        self.assertTrue(evaluate_check("acta_citacion_fallida", failed)["cumple"])
        self.assertFalse(evaluate_check("acta_citacion_realizada", failed)["cumple"])

    def test_ranking_prefers_flow_and_law_and_blocks(self):
        st = self.state(4, date(2022, 4, 25))
        corpus = Corpus([("otra.json", 1, "ejecutoria", "ejecutoria")])
        ranked = rank(self.model, st, corpus=corpus, case_name="esta.json", cut_stage=1, unlocked=2, evidence_texts=[])
        self.assertEqual(ranked[0]["actividad"], "EJECUTORIA")
        self.assertEqual(ranked[0]["componentes"]["flujo"], 1.0)
        aban = next(o for o in ranked if o["familia"] == "abandono_245")
        self.assertFalse(aban["procede"])
        self.assertIn("inactividad_seis_meses", aban["bloqueos"])
        # dejar-uno-fuera: la propia causa no aporta al corpus
        self.assertEqual(corpus.support(1, "EJECUTORIA", "ejecutoria", "otra.json")["causas"], 0)

    def test_options_follow_inside_the_same_stage(self):
        """Tras COMPLETAR Y/O ACLARAR (1.1) el proceso sigue en 1.1 (archivo o nueva calificación) o pasa a 1.2."""
        wf = {"codigo": "141 SUMARIO", "nombre": "SUMARIO",
              "stages": [{"id": "g1", "label": "1.1. CALIFICACIÓN", "numero": "1.1.", "x": 100},
                         {"id": "g2", "label": "1.2. CITACIÓN Y/O NOTIFICACIÓN", "numero": "1.2.", "x": 200}],
              "nodes": [node("calif", "CALIFICACION DE SOLICITUD Y/O DEMANDA", "g1"),
                        node("comp", "COMPLETAR Y/O ACLARAR LA SOLICITUD Y/O DEMANDA", "g1", 10),
                        node("arch", "ARCHIVO POR NO COMPLETAR DEMANDA", "g1", 20),
                        node("cit", "CITACION REALIZADA", "g2")],
              "flows": [{"source": "calif", "target": "cit"}, {"source": "comp", "target": "arch"},
                        {"source": "comp", "target": "calif"}]}
        model = ProcessModel(wf)
        steps = model.trace([paso(1, "2024-05-02", "CALIFICACION DE SOLICITUD Y/O DEMANDA", "calif"),
                             paso(2, "2024-05-10", "COMPLETAR Y/O ACLARAR LA SOLICITUD Y/O DEMANDA", "comp")])
        unlocked = H._unlocked(model, model.reached(steps))
        self.assertEqual(model.stage_num(unlocked), "1.2")
        ids = {n["id"] for n in options_for(model, steps, unlocked)}
        self.assertTrue({"arch", "calif", "cit"} <= ids)    # archivo y nueva calificación (arcos de COMPLETAR) y 1.2
        self.assertNotIn("comp", ids)                        # ya cumplida y el diagrama no vuelve a ella
        st = CaseState(steps=steps, docs=[], texts={}, reference=date(2024, 5, 20), business_days=bdays, materia="")
        ranked = rank(model, st, corpus=None, case_name="x.json", cut_stage=0, unlocked=unlocked, evidence_texts=[])
        arch = next(o for o in ranked if o["nodeId"] == "arch")
        self.assertEqual((arch["etapa"], arch["componentes"]["flujo"]), ("1.1. CALIFICACIÓN", 1.0))
        self.assertEqual(H._unlocked(model, None), 0)        # sin actuaciones de etapa: se abre la primera

    def test_family_catalog(self):
        self.assertEqual(family_of("RAZON DE EJECUTORIA")["id"], "ejecutoria")
        self.assertEqual(family_of("RECEPCION DEL PROCESO CON EJECUTORIA DEL SUPERIOR")["id"], "ejecutoria_superior")
        self.assertEqual(family_of("RAZON ENVIO A CITACIONES")["id"], "tramite")
        self.assertFalse(family_of("NOTIFICACION")["decisiva"])
        self.assertEqual(family_of("ALGO NUEVO")["id"], "actuacion")


class CompareTest(unittest.TestCase):
    CTX = {"juicio": "01333202200577", "judicatura": "UNIDAD JUDICIAL CIVIL CUENCA", "ciudad": "Cuenca",
           "fecha": date(2022, 6, 8), "final": {"fecha": "2022-05-12", "familia": "sentencia_aceptar", "nombre": "SENTENCIA"}}

    def test_case_number_format(self):
        self.assertEqual(juicio_fmt("09U02202300439"), "09U02-2023-00439")
        self.assertEqual(juicio_fmt("01333202200577"), "01333-2022-00577")

    def test_compare_identical_and_different(self):
        real = ("Juicio No. 01333-2022-00577\nUNIDAD JUDICIAL CIVIL CUENCA. Cuenca, miércoles 8 de junio del 2022.\n"
                "Razón: siento como tal que la sentencia dictada en la presente causa se encuentra ejecutoriada.- Lo certifico.")
        same = compare(real, real, family="ejecutoria", real_family="ejecutoria", real_date=None, draft_date=None, ctx=self.CTX)
        self.assertAlmostEqual(same["efectividad"], 1.0, places=3)
        other = compare("VISTOS: se declara el abandono del proceso y su archivo.- Notifíquese.", real,
                        family="abandono_245", real_family="ejecutoria", real_date=None, draft_date=None, ctx=self.CTX)
        self.assertLess(other["efectividad"], 0.4)
        self.assertIn("normativa", other["componentes_excluidos"])     # el real no cita artículos
        self.assertEqual(rouge_l(tokens("uno dos tres"), tokens("uno dos tres")), 1.0)


class ServiceTest(unittest.TestCase):
    """Escenario completo con un expediente sintético en disco."""

    def setUp(self):
        self._setup(WORKFLOW)

    def _setup(self, workflow):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "01333202200577").mkdir()
        (root / "01333202200577" / "RAZON DE EJECUTORIA (RAZON).txt").write_text(
            "Juicio No. 01333-2022-00577\nUNIDAD JUDICIAL CIVIL CUENCA. Cuenca, lunes 25 de abril del 2022, a las 08h07.\n"
            "Razón: siento como tal que la sentencia dictada en la presente causa se encuentra ejecutoriada por el "
            "Ministerio de la ley.- El secretario\nSECRETARIO", encoding="utf-8")
        data = {"juicio": "01333202200577", "pasos": CASE}
        (root / "01333202200577.json").write_text(json.dumps(data), encoding="utf-8")
        kb = {"actos": [{"id": "act_ejecutoria", "nombre": "Ejecutoría", "keywords": ["EJECUTORIA"]}]}
        self.sim = ClienteSimulado()
        self.deps = H.Deps(cases_dir=root, kb=kb, workflow_for=lambda code: workflow,
                           load_case=lambda f: json.loads((root / f).read_text(encoding="utf-8")),
                           list_cases=lambda: ["01333202200577.json"], business_days=bdays,
                           match_activity=match_activity, today=lambda: date(2022, 9, 1),
                           redactor=self.sim, ia=redaccion.configuracion({}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_mode_validation_end_to_end(self):
        overview = H.case_overview(self.deps, "01333202200577.json")
        self.assertEqual(overview["etapa_alcanzada"], "1.5. EJECUTORIA")
        opts = H.options(self.deps, "01333202200577.json", "validacion", "1.4")
        self.assertEqual(opts["recomendada"]["actividad"], "EJECUTORIA")
        self.assertEqual(opts["ocultas"], 1)
        res = H.generate(self.deps, "01333202200577.json", "validacion", "ejec", "1.4")
        self.assertEqual(res["real"]["relacion"], "misma_opcion")
        self.assertFalse(res["real"]["difiere"])
        self.assertIn("ejecutoriada", res["real"]["texto"])                    # la hoja muestra la real al lado
        self.assertIsNotNone(res["comparacion"])
        self.assertTrue(res["confianza"]["componentes"]["parecido"]["disponible"])
        self.assertTrue(res["simulado"])
        self.assertEqual(res["actividad"]["clase"], "razon")
        self.assertEqual(res["firma"], "secretaría")
        self.assertEqual(self.sim.llamadas, 1)

    def test_mode_continuation_and_errors(self):
        opts = H.options(self.deps, "01333202200577.json", "continuacion")
        self.assertEqual(opts["etapa_desbloqueada"], "1.6. EJECUCION")
        self.assertEqual(opts["recomendada"]["actividad"], "INICIO DE EJECUCION")
        res = H.generate(self.deps, "01333202200577.json", "continuacion", "inic")
        self.assertIsNone(res["real"])                                          # en Continuar no hay real
        self.assertFalse(res["confianza"]["componentes"]["parecido"]["disponible"])
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, "01333202200577.json", "validacion", "1.6")
        with self.assertRaises(H.HarnessError):
            H.generate(self.deps, "01333202200577.json", "validacion", "nada", "1.4")


class RouteToEndTest(unittest.TestCase):
    """Continuación especulativa: el juez elige actuaciones hasta el evento FIN."""

    setUp = lambda self: ServiceTest._setup(self, WF_FIN)
    tearDown = ServiceTest.tearDown
    F = "01333202200577.json"

    def test_end_reachability(self):
        model = ProcessModel(WF_FIN)
        self.assertEqual(model.ends_from("res"), ["end1"])
        self.assertEqual(model.ends_from("inic"), [])

    def test_route_until_end_and_closing_order(self):
        first = H.options(self.deps, self.F, "continuacion")
        self.assertFalse(first["fin_disponible"])
        self.assertEqual(first["ruta"], [])
        one = H.options(self.deps, self.F, "continuacion", ruta="inic")
        self.assertEqual([r["nodeId"] for r in one["ruta"]], ["inic"])
        self.assertTrue(one["antecedentes"][-1]["hipotetica"])               # la actuación especulada queda marcada
        self.assertIn("días hábiles", one["supuesto_ruta"])
        self.assertFalse(one["fin_disponible"])
        two = H.options(self.deps, self.F, "continuacion", ruta="inic,mand,res")
        self.assertTrue(two["fin_disponible"])
        end = next(o for o in two["opciones"] + two["resto"] if o["grupo"] == "fin")
        self.assertEqual(end["nodeId"], "end1")
        res = H.generate(self.deps, self.F, "continuacion", "end1", ruta="inic,mand,res")
        self.assertEqual(res["actividad"]["grupo"], "fin")
        self.assertTrue(res["documento"])
        self.assertEqual(len(res["ruta"]), 3)
        self.assertEqual(res["paso"], 4)
        self.assertIsNone(res["real"])                                        # no existe cierre real con qué comparar
        self.assertGreater(res["confianza"]["valor"], 0)
        self.assertLessEqual(res["confianza"]["valor"], 1)
        again = H.generate(self.deps, self.F, "continuacion", "end1", ruta="inic,mand,res")   # desde la caché
        self.assertTrue(again["desde_cache"])
        self.assertEqual((again["id"], again["documento"]), (res["id"], res["documento"]))
        self.assertEqual(self.sim.llamadas, 1)

    def test_route_does_not_draft(self):
        # La ruta especulada (y la del Asistente COGEP) usa señales mínimas: ni redacción ni llamadas al modelo.
        self.deps.elegir_redactor = mock.Mock(side_effect=AssertionError("la ruta no debe redactar"))
        opts = H.options(self.deps, self.F, "continuacion", ruta="inic,mand,res")
        plan = H.optimal_route(self.deps, self.F)
        self.assertTrue(opts["fin_disponible"])
        self.assertTrue(all(r["senal"] and "texto" not in r for r in opts["ruta"]))
        self.assertIn("recomendada", plan["rutas"])
        self.assertEqual(self.sim.llamadas, 0)

    def test_route_errors(self):
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, self.F, "validacion", "1.4", ruta="ejec")          # solo en continuación
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, self.F, "continuacion", ruta="nada")             # actuación no disponible
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, self.F, "continuacion", ruta="inic,mand,res,end1,inic")   # nada después del FIN
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, self.F, "continuacion", ruta=",".join(["inic"] * (H.MAX_ROUTE + 1)))

    def test_route_rejects_blocked_step(self):
        opts = H.options(self.deps, self.F, "continuacion", limit=400)
        blocked = next((o for o in opts["opciones"] if o["procede"] is False), None)
        self.assertIsNotNone(blocked)
        with self.assertRaises(H.HarnessError) as err:
            H.options(self.deps, self.F, "continuacion", ruta=blocked["nodeId"])
        self.assertIn("bloqueado", str(err.exception))


class CorpusPathsTest(unittest.TestCase):
    def test_trajectory_transitions_and_endings(self):
        model = ProcessModel(WF_FIN)
        mine = model.trace([paso(1, "2022-04-25", "RAZON DE EJECUTORIA", "ejec", "RAZON")])
        other = model.trace([paso(1, "2022-04-25", "RAZON DE EJECUTORIA", "ejec", "RAZON"),
                             paso(2, "2022-05-02", "INICIO DE EJECUCION", "inic"),
                             paso(3, "2022-06-01", "RESOLUCION DE AUDIENCIA DE EJECUCION", "res", "RESOLUCION")])
        corpus = Corpus.build([("mia.json", mine), ("otra.json", other)], model)
        fam_res = other[2].family["id"]
        self.assertEqual(corpus.ending_support(fam_res, "mia")["causas"], 1)     # misma causa con o sin «.json»
        self.assertEqual(corpus.ending_support(fam_res, "otra")["causas"], 0)
        sup = corpus.support(2, "RESOLUCION DE AUDIENCIA DE EJECUCION", fam_res, "mia.json", previous=other[1].family["id"])
        self.assertEqual((sup["causas_tras"], sup["siguieron_igual"]), (1, 1))

    def test_cross_case_compare_skips_facts(self):
        text = "VISTOS: se declara concluido el proceso y se dispone su archivo definitivo.- Notifíquese."
        res = compare(text, text, family="fin", real_family="fin", real_date=None, draft_date=None,
                      ctx=CompareTest.CTX, cross_case=True)
        self.assertIsNone(res["componentes"].get("hechos"))
        self.assertAlmostEqual(res["efectividad"], 1.0, places=3)


class GatewayTest(unittest.TestCase):
    def test_harness_routes_are_case_scoped(self):
        for method, path in (("GET", "/api/harness/causa"), ("GET", "/api/harness/documentos"),
                             ("GET", "/api/harness/opciones"), ("POST", "/api/harness/generar"),
                             ("GET", "/api/harness/ruta-optima"), ("GET", "/api/harness/providencia"),
                             ("GET", "/api/harness/pdf")):
            rule = regla_para(method, path)
            self.assertEqual((set(rule.roles), rule.causa), ({JUEZ}, "file"))   # solo el juez asignado a la causa
        self.assertEqual(set(regla_para("GET", "/api/harness/evaluacion").roles), {ADMIN})
        self.assertIsNone(regla_para("POST", "/api/harness/ejecutar"))           # retirada: se deniega
        self.assertIsNone(regla_para("GET", "/api/harness/generar"))             # generar solo por POST
        for path in ("/api/harness/skills", "/api/harness/cogep-pdf", "/api/harness/flujo-pdf"):
            rule = regla_para("GET", path)                    # conocimiento público del sistema, sin datos de causas
            self.assertEqual((set(rule.roles), rule.causa), ({JUEZ, ADMIN}, ""))


if __name__ == "__main__":
    unittest.main()
