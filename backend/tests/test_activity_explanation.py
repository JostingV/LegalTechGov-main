"""Pruebas de la explicación automática de actuaciones (sin base de datos ni red).

Ejecutar dentro de la imagen, donde están instaladas las dependencias:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:week9 \
        -m unittest discover -s tests -p "test_activity_explanation.py" -v
"""

import unittest
from datetime import datetime, timedelta

from legaltechgov.modulos.xai.dominio.explicacion_actuacion import clean_article_text, explain_steps, legal_basis


KB = {
    "sujetos": [{"id": "sj_juez", "nombre": "Juzgador/a", "rol": "Dirige el proceso y dicta resoluciones"},
                {"id": "sj_secretario", "nombre": "Secretario/a", "rol": "Razones, citaciones, notificaciones"}],
    "actos": [
        {"id": "act_recepcion", "nombre": "Recepción / sorteo del proceso", "articulo": "Art. 145 COFJ",
         "sujeto": "sj_secretario", "keywords": ["RECEPCION DEL PROCESO"], "requisitos": []},
        {"id": "act_calificacion", "nombre": "Calificación de la demanda", "articulo": "Art. 146",
         "sujeto": "sj_juez", "keywords": ["CALIFICACION DE LA DEMANDA"],
         "requisitos": [{"descripcion": "Examen de requisitos", "articulo": "Art. 146", "severidad": "ERROR"}]},
        {"id": "act_citacion", "nombre": "Citación al demandado", "articulo": "Arts. 53-55",
         "sujeto": "sj_secretario", "keywords": ["CITACION REALIZADA"], "requisitos": []},
        {"id": "act_contestacion", "nombre": "Contestación a la demanda", "articulo": "Art. 151",
         "sujeto": "sj_juez", "keywords": ["CONTESTACION A LA DEMANDA"], "requisitos": []},
    ],
    "reglas": [
        {"id": "R_CIT", "nombre": "Citación oportuna", "procedimientos": ["SUMARIO"],
         "acto_desde": "act_calificacion", "acto_hasta": "act_citacion", "termino_dias": 30,
         "articulo": "Arts. 53-64", "indicador": True, "texto_norma": "Umbral de gestión."},
        {"id": "R_SUM_CONTEST", "nombre": "Contestación", "procedimientos": ["SUMARIO"],
         "acto_desde": "act_citacion", "acto_hasta": "act_contestacion", "termino_dias": 15,
         "articulo": "Art. 333.3", "texto_norma": "Quince días para contestar."},
    ],
}
PROCEDURE = {"id": "SUMARIO", "nombre": "Procedimiento Sumario", "articulos": "Arts. 332-333",
             "etapas": [{"nombre": "Calificación y citación", "actos": ["act_calificacion", "act_citacion"]},
                        {"nombre": "Contestación", "actos": ["act_contestacion"]}]}


class FakeArticle:
    def __init__(self, number, title, text):
        self.number, self.title, self.text = number, title, text

    @property
    def label(self):
        return f"Art. {self.number}"

    def excerpt(self, numeral="", limit=700):
        return self.text[:limit]

    def excerpt_page(self, numeral=""):
        return 27


class FakeIndex:
    source = "COGEP.pdf"
    ARTICLES = {
        53: FakeArticle(53, "Citación", "Reformado por el Art. 72 de la Ley s/n, R.O. 245-3S, 7-II-2023).- "
                                        "La citación es el acto por el cual se le hace conocer a la o al "
                                        "demandado el contenido de la demanda."),
        54: FakeArticle(54, "Citación personal", "Texto 54."),
        55: FakeArticle(55, "Citación por boletas", "Texto 55."),
        146: FakeArticle(146, "Calificación de la demanda", "Presentada la demanda, la o el juzgador examinará."),
    }

    def resolve(self, reference):
        if "53-55" in reference:
            return [(self.ARTICLES[n], "") for n in (53, 54, 55)]
        if "146" in reference:
            return [(self.ARTICLES[146], "")]
        return []


def weekdays(a, b):
    days, cur = 0, a.date()
    while cur < b.date():
        cur += timedelta(days=1)
        days += cur.weekday() < 5
    return days


def parse(value):
    return datetime.strptime(value, "%Y-%m-%d") if value else None


def steps(*rows):
    return [{"seq": i, "NombreProvidencia": name, "TipoProvidencia": kind, "FechaProvidencia": date,
             "Estado": "Firmado"} for i, (name, kind, date) in enumerate(rows, 1)]


def explain(pasos, procedure=PROCEDURE, index=None):
    return explain_steps(pasos, kb=KB, procedure=procedure, business_days=weekdays, parse_date=parse,
                         legal_index=index)


class ActivityExplanationTests(unittest.TestCase):
    def test_classifies_act_subject_stage_and_neighbours(self):
        out = explain(steps(("CALIFICACION DE LA DEMANDA", "AUTO", "2026-01-05"),
                            ("CITACION REALIZADA", "RAZON", "2026-01-12")))
        cit = out[1]
        self.assertEqual(cit["acto"]["id"], "act_citacion")
        self.assertEqual(cit["acto"]["evidencia"], "CITACION REALIZADA")
        self.assertEqual(cit["acto"]["sujeto"], "Secretario/a")
        self.assertEqual(cit["etapas"], ["Calificación y citación"])
        self.assertEqual(cit["registro"], {"nombre": "CITACION REALIZADA", "tipo": "RAZON",
                                           "estado": "Firmado", "fecha": "2026-01-12"})
        self.assertEqual(cit["cronologia"]["anterior"]["dias_habiles"], 5)
        self.assertEqual(cit["cronologia"]["anterior"]["acto"], "Calificación de la demanda")
        self.assertIsNone(cit["cronologia"]["siguiente"])
        self.assertEqual(out[0]["requisitos"], [{"descripcion": "Examen de requisitos", "articulo": "Art. 146"}])

    def test_origin_explains_why_the_act_happened(self):
        out = explain(steps(("CALIFICACION DE LA DEMANDA", "AUTO", "2026-01-05"),
                            ("CITACION REALIZADA", "RAZON", "2026-01-12")))
        origin = out[1]["porque"]["origen"]
        self.assertEqual(origin["acto"], "Calificación de la demanda")
        self.assertEqual(origin["paso"], 1)
        self.assertEqual(origin["termino_dias"], 30)
        self.assertIn("Sigue a «Calificación de la demanda» (paso 1)", out[1]["resumen"])
        # Sin el acto anterior no se inventa un origen.
        self.assertIsNone(explain(steps(("CITACION REALIZADA", "RAZON", "2026-01-12")))[0]["porque"]["origen"])

    def test_legal_basis_quotes_official_text_without_reform_note(self):
        out = explain(steps(("CITACION REALIZADA", "RAZON", "2026-01-12")), index=FakeIndex())
        basis = out[0]["porque"]["fundamento"]
        self.assertEqual(basis["articulo"], "Art. 53")
        self.assertEqual(basis["titulo"], "Citación")
        self.assertTrue(basis["cita"].startswith("La citación es el acto"))
        self.assertNotIn("Reformado", basis["cita"])
        self.assertEqual(basis["relacionados"], ["Art. 54", "Art. 55"])
        self.assertEqual(basis["pagina"], 27)

    def test_other_laws_and_missing_index_are_declared_not_invented(self):
        cofj = legal_basis("Art. 145 COFJ", FakeIndex())
        self.assertIsNone(cofj["articulo"])
        self.assertEqual(cofj["cita"], "")
        self.assertIn("otro cuerpo legal", cofj["nota"])
        missing = legal_basis("Art. 146", None)
        self.assertEqual(missing["cita"], "")
        self.assertIn("no está disponible", missing["nota"])

    def test_closing_and_opening_terms_follow_first_occurrence(self):
        out = explain(steps(("CALIFICACION DE LA DEMANDA", "AUTO", "2026-01-05"),
                            ("CITACION REALIZADA", "RAZON", "2026-01-12"),
                            ("CITACION REALIZADA", "RAZON", "2026-01-14"),
                            ("CONTESTACION A LA DEMANDA", "ESCRITO", "2026-01-26")))
        first, repeat = out[1]["terminos"], out[2]["terminos"]
        closing = next(t for t in first if t["rol"] == "cierra")
        opening = next(t for t in first if t["rol"] == "abre")
        self.assertTrue(closing["evaluable"])
        self.assertEqual(closing["nombre"], "Citación oportuna")
        self.assertEqual(opening["paso_acto"], 4)
        self.assertEqual(opening["dias_habiles_hasta_acto"], 10)
        # La repetición no abre términos y remite a la primera ocurrencia, como el razonador.
        self.assertEqual([t["rol"] for t in repeat], ["cierra"])
        self.assertEqual(repeat[0]["evaluado_en_paso"], 2)
        self.assertFalse(repeat[0]["evaluable"])

    def test_missing_origin_is_not_evaluable(self):
        out = explain(steps(("CITACION REALIZADA", "RAZON", "2026-01-12")))
        closing = next(t for t in out[0]["terminos"] if t["rol"] == "cierra")
        opening = next(t for t in out[0]["terminos"] if t["rol"] == "abre")
        self.assertFalse(closing["evaluable"])
        self.assertNotIn("evaluado_en_paso", closing)
        self.assertNotIn("dias_habiles_hasta_acto", opening)

    def test_unknown_activity_is_informative_without_terms(self):
        out = explain(steps(("DESGLOSE DE DOCUMENTOS", "DECRETO", "2026-01-05")))
        self.assertIsNone(out[0]["acto"])
        self.assertEqual(out[0]["terminos"], [])
        self.assertIsNone(out[0]["porque"]["fundamento"])
        self.assertIn("trámite o informativa", out[0]["resumen"])

    def test_rules_of_other_procedures_are_ignored(self):
        out = explain(steps(("CALIFICACION DE LA DEMANDA", "AUTO", "2026-01-05"),
                            ("CITACION REALIZADA", "RAZON", "2026-01-12")),
                      procedure={"id": "VOLUNTARIO", "nombre": "Procedimiento Voluntario", "etapas": []})
        self.assertEqual(out[1]["terminos"], [])
        self.assertIsNone(out[1]["porque"]["origen"])

    def test_reform_note_is_removed_only_when_it_is_a_reform_note(self):
        self.assertEqual(clean_article_text("(Sustituido por el Art. 19, 26-VI-2019).- Texto vigente."),
                         "Texto vigente.")
        self.assertEqual(clean_article_text("Las audiencias (orales) se celebrarán.- Siempre."),
                         "Las audiencias (orales) se celebrarán.- Siempre.")

    def test_no_personal_fields_are_echoed(self):
        pasos = steps(("CITACION REALIZADA", "RAZON", "2026-01-12"))
        pasos[0]["Login"] = "funcionario.real"
        self.assertNotIn("funcionario.real", repr(explain(pasos)))


if __name__ == "__main__":
    unittest.main()
