"""Pruebas del Asistente COGEP con una causa sintética (sin base de datos, harness ni red)."""

import dataclasses
import os
import unittest
from datetime import date, datetime
from unittest.mock import patch

from legaltechgov.modulos.cogep.aplicacion import asistente as C


KB = {
    "actos": [{"id": "act_citacion", "nombre": "Citación al demandado", "articulo": "Arts. 53-64"},
              {"id": "act_contestacion", "nombre": "Contestación a la demanda", "articulo": "Art. 333.3"},
              {"id": "act_sentencia", "nombre": "Sentencia escrita motivada", "articulo": "Arts. 89, 93, 95"},
              {"id": "act_apelacion", "nombre": "Recurso de apelación", "articulo": "Arts. 256-257"},
              {"id": "act_ejecutoria", "nombre": "Ejecutoria", "articulo": "Art. 99"},
              {"id": "act_mandamiento", "nombre": "Mandamiento de ejecución", "articulo": "Art. 372"}],
    "reglas": [{"id": "R_SUM_CONTEST", "nombre": "Contestación a la demanda (sumario)", "articulo": "Art. 333.3",
                "procedimientos": ["SUMARIO"], "acto_desde": "act_citacion", "acto_hasta": "act_contestacion",
                "termino_dias": 15, "texto_norma": "Para contestar la demanda se tendrá un término de quince días."},
               {"id": "R_SENTENCIA", "nombre": "Sentencia escrita motivada", "articulo": "Art. 93", "procedimientos": [],
                "acto_desde": "act_audiencia", "acto_hasta": "act_sentencia", "termino_dias": 10, "texto_norma": "Hasta diez días."},
               {"id": "R_APELAR", "nombre": "Término para apelar", "articulo": "Art. 257", "procedimientos": [],
                "acto_desde": "act_sentencia", "acto_hasta": "act_apelacion", "termino_dias": 10, "texto_norma": "Diez días."}],
    "procedimientos": [{"id": "SUMARIO", "nombre": "Procedimiento Sumario", "articulos": "Arts. 332-333",
                        "etapas": [{"nombre": "Calificación y citación"}, {"nombre": "Audiencia única"}]}],
}
ACTS = [("2022-02-09 10:00:00", "CITACION REALIZADA", "RAZON"),
        ("2022-05-12 10:00:00", "SENTENCIA Y/O RESOLUCION", "RESOLUCION"),
        ("2022-06-08 10:00:00", "RAZON DE EJECUTORIA", "RAZON")]
CASE = {"cabecera": {"Materia": "INQUILINATO", "Tipo Accion": "SUMARIO", "Delito": "TERMINACIÓN DE CONTRATO",
                     "FechaIngreso": "Ene 18 2022  4:48PM", "NombreJudicatura": "UNIDAD JUDICIAL CIVIL CUENCA"},
        "actividades": [{"Secuencia": str(i + 1), "FechaProvidencia": f, "NombreProvidencia": n, "TipoProvidencia": t}
                        for i, (f, n, t) in enumerate(ACTS)]}
WORDS = {"CITACION": "act_citacion", "SENTENCIA": "act_sentencia", "EJECUTORIA": "act_ejecutoria"}


def match(kb, nombre, tipo=""):
    aid = next((v for k, v in WORDS.items() if k in str(nombre)), None)
    return {"id": aid} if aid else None


def reason(data):
    return {"procedimiento": {"id": "SUMARIO", "nombre": "Procedimiento Sumario", "articulos": "Arts. 332-333"},
            "resumen": "Salud procesal 100/100.",
            "resultados": [{"regla": "R_SENTENCIA", "nombre": "Sentencia escrita motivada", "articulo": "Art. 93",
                            "estado": "CUMPLE", "dias": 1, "termino_dias": 10, "exceso": 0, "dictamen": "ok"},
                           {"regla": "R_SUM_CONTEST", "nombre": "Contestación a la demanda (sumario)", "articulo": "Art. 333.3",
                            "estado": "NO_EVALUABLE", "dias": None, "termino_dias": 15, "exceso": 0, "dictamen": "-"}]}


def bdays(a: datetime, b: datetime) -> int:
    return max(0, (b - a).days * 5 // 7)


DEPS = C.ChatDeps(load_case=lambda f: dict(CASE) if f == "c.json" else None, reason=reason, kb=lambda: KB,
                  match_act=match, business_days=bdays, today=lambda: date(2022, 9, 1))


def ask(q):
    return C.answer(DEPS, "c.json", q)


class ChatTest(unittest.TestCase):
    def test_whole_words_not_substrings(self):
        self.assertEqual(ask("¿Se solicitó la ejecución?")["intent"], "acto:act_mandamiento")   # «solicitó» no es «citó»
        self.assertEqual(ask("¿Todavía está activa la causa?")["intent"], "estado")             # «todavía» no es «vía»
        self.assertNotEqual(ask("¿Cuál es la parte 2 del proceso?")["intent"], "articulo")      # «parte» no es «art»
        self.assertEqual(ask("¿Quién es el demandado?")["intent"], "partes")                   # no es la calificación

    def test_greeting_does_not_hide_the_question(self):
        r = ask("Hola, ¿cuándo fue la sentencia?")
        self.assertEqual(r["intent"], "acto:act_sentencia")
        self.assertIn("12 may 2022", r["answer"])
        self.assertIn("a tiempo", r["answer"])
        self.assertEqual(ask("hola")["intent"], "ayuda")
        self.assertEqual(ask("gracias")["intent"], "gracias")

    def test_term_of_a_specific_act(self):
        r = ask("¿Cuál es el plazo para contestar la demanda?")
        self.assertEqual(r["intent"], "acto_plazo:act_contestacion")
        self.assertIn("15 días hábiles (Art. 333.3)", r["answer"])
        self.assertIn("no consta contestación a la demanda", r["answer"])

    def test_appeal_after_enforceable_judgment(self):
        r = ask("¿Hubo apelación?")
        self.assertIn("No consta recurso de apelación", r["answer"])
        self.assertIn("ejecutoriada el 8 jun 2022", r["answer"])
        e = ask("¿Está ejecutoriada la sentencia?")
        self.assertIn("ejecutoria de la sentencia", e["answer"])

    def test_dates_breaches_and_honest_fallbacks(self):
        r = ask("¿Cuándo inició la causa?")
        self.assertIn("Ingresó el 18 ene 2022", r["answer"])                  # fecha SATJE «Ene 18 2022  4:48PM»
        self.assertIn("Ninguno", ask("¿Qué plazos se incumplieron?")["answer"])
        self.assertEqual(ask("asdfgh")["intent"], "fallback")
        self.assertIn("no registra", ask("¿Quién tramitó la causa?")["answer"])
        self.assertIn("Hasta diez días", ask("¿Qué dice el Art. 93?")["answer"])   # sin índice: texto de la regla
        self.assertEqual(C.answer(DEPS, "", "hola")["intent"], "sin_causa")
        self.assertEqual(C.answer(DEPS, "otra.json", "hola")["intent"], "error")

    def test_suggestions_are_answerable(self):
        for s in ask("¿Cuándo fue la sentencia?")["sugerencias"]:
            self.assertNotEqual(ask(s)["intent"], "fallback", s)
        self.assertEqual(ask("¿Qué plazo hay para la sentencia?")["intent"], "acto_plazo:act_sentencia")
        self.assertEqual(ask("¿Qué plazo hay para apelar?")["intent"], "acto_plazo:act_apelacion")



class IntegrityTest(unittest.TestCase):
    """La respuesta de integridad usa la verificación real: expediente y evaluación anclada en Fabric."""
    Q = "¿Se verificó la integridad de la causa en la blockchain?"

    def ask_with(self, verify):
        return C.answer(dataclasses.replace(DEPS, verify_case=verify), "c.json", self.Q)

    def test_verified_case_reports_both_checks_and_block(self):
        r = self.ask_with(lambda f: {"evaluada": True, "expediente_integro": True, "actuaciones": 3,
                                     "estado_blockchain": "VERIFICADO", "bloque": 7})
        self.assertEqual(r["intent"], "integridad")
        self.assertIn("sus 3 actuaciones", r["answer"])
        self.assertIn("bloque 7", r["answer"])

    def test_tampering_and_changed_file_are_reported(self):
        r = self.ask_with(lambda f: {"evaluada": True, "expediente_integro": False, "actuaciones": 4,
                                     "estado_blockchain": "ALTERADO", "bloque": 7})
        self.assertIn("cambió desde la última evaluación", r["answer"])
        self.assertIn("NO coincide", r["answer"])

    def test_unevaluated_or_unavailable_are_honest(self):
        self.assertIn("aún no tiene una evaluación", self.ask_with(lambda f: {"evaluada": False})["answer"])
        def falla(f):
            raise RuntimeError("sin base de datos")
        self.assertIn("No pude consultar", self.ask_with(falla)["answer"])


class MainWiringTest(unittest.TestCase):
    """La raíz de composición y la del Asistente COGEP se arman con dependencias existentes (evita un NameError en producción)."""

    def test_chat_builds_from_main(self):
        defaults = {"DATABASE_URL": "sqlite://", "OIDC_ISSUER": "http://test/realm", "OIDC_INTERNAL_BASE": "http://test/realm",
                    "OIDC_CLIENT_SECRET": "test" * 10, "CASE_PSEUDONYM_KEY": "test" * 10}
        with patch.dict(os.environ, {k: v for k, v in defaults.items() if k not in os.environ}):
            import main  # noqa: F401
            from legaltechgov.modulos.cogep.composicion import cogep_chat_answer
        self.assertEqual(cogep_chat_answer("no-existe.json", "hola")["intent"], "error")


if __name__ == "__main__":
    unittest.main()
