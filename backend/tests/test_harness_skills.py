"""Skills y Hubs del Harness XAI: enrutador del asistente, planificador de rutas al FIN y su uso en el chat."""

import dataclasses
import unittest

from legaltechgov.modulos.cogep.aplicacion import asistente as C
from legaltechgov.modulos.harness.dominio import hubs, planificador as planner
from legaltechgov.modulos.harness.dominio.planificador import FIN, Arco
from tests.test_cogep_chat import DEPS


def route(text: str) -> str | None:
    q = C.Question(text)
    e = C.REGISTRO.elegir(q.text, {"articulo": q.article(), "acto": q.act()})
    return e[0].skill.id if e else None


class RouterTest(unittest.TestCase):
    def test_every_skill_example_routes_to_its_skill(self):
        for s in C.SKILLS:
            for ex in s.ejemplos:
                self.assertEqual(route(ex), s.id, ex)

    def test_open_questions(self):
        casos = {
            "¿Cual es el camino mas optimo para llegar al Evento FINAL?": "ruta_optima",
            "¿Cómo termino este proceso lo antes posible?": "ruta_optima",
            "¿Cómo suelen terminar causas como esta?": "finales",
            "¿Qué actuación sigue después de la sentencia?": "siguiente",
            "¿Sigue abierta la causa?": "estado",              # «sigue» = «todavía»
            "¿Ya terminó el juicio?": "estado",                # «terminó» (verbo) no es «término» (plazo)
            "¿Qué término tiene la contestación?": "acto",
            "¿Se citó al demandado?": "acto",                  # la citación, no las partes
            "¿Quién es el demandado?": "partes",
            "¿El juez se demoró en algo?": "incumplimientos",
        }
        for q, want in casos.items():
            self.assertEqual(route(q), want, q)

    def test_gibberish_is_not_guessed(self):
        self.assertIsNone(route("asdfgh qwerty"))

    def test_concepts_and_roots(self):
        self.assertEqual(hubs.raiz("camino"), hubs.raiz("ruta"))
        self.assertEqual(hubs.raiz("sentencias"), hubs.raiz("sentencia"))
        self.assertIn("@fin", hubs.terminos("¿ya terminó?"))
        self.assertIn("@plazo", hubs.terminos("el término para contestar"))

    def test_catalog_is_public_and_complete(self):
        cat = C.skills_catalog()
        ids = [s["id"] for h in cat["hubs"] for s in h["skills"]]
        self.assertEqual(sorted(ids), sorted(s.id for s in C.SKILLS))
        self.assertIn("ruta_optima", ids)
        self.assertTrue(all("run" not in s for h in cat["hubs"] for s in h["skills"]))
        with self.assertRaises(ValueError):
            hubs.Registro([], [hubs.Skill("x", "sin_hub", "X", "", ("x",))])


def opt(fam, puntaje, node=None, grupo="etapa", procede=True, decisiva=True):
    return {"familia": fam, "puntaje": puntaje, "nodeId": node or fam, "actividad": fam.upper(), "grupo": grupo,
            "procede": procede, "decisiva": decisiva}


# Estados del proceso (prefijo de nodos especulados → opciones del Harness en ese punto).
ESTADOS = {
    (): [opt("inicio_ejecucion", 0.84), opt("pago", 0.56), opt("actuacion", 0.9), opt("remate", 0.95, procede=False)],
    ("inicio_ejecucion",): [opt("mandamiento", 0.74), opt("pago", 0.56)],
    ("inicio_ejecucion", "mandamiento"): [opt("conclusion_ejecucion", 0.7), opt("pago", 0.5)],
    ("inicio_ejecucion", "mandamiento", "conclusion_ejecucion"): [opt("fin", 0.8, node="end1", grupo="fin")],
    ("pago",): [opt("fin", 0.8, node="end2", grupo="fin"), opt("archivo_general", 0.6)],
    ("inicio_ejecucion", "pago"): [opt("fin", 0.8, node="end2", grupo="fin")],
    ("inicio_ejecucion", "mandamiento", "pago"): [opt("fin", 0.8, node="end2", grupo="fin")],
}


def expand(prefijo):
    return ESTADOS.get(prefijo, [])


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.arcos = {"ejecutoria": {"inicio_ejecucion": Arco("ejecutoria", "inicio_ejecucion", causas=3, bpmn=True,
                                                              dias=[30, 34, 40], prob=1.0)},
                      "mandamiento": {"conclusion_ejecucion": Arco("mandamiento", "conclusion_ejecucion", causas=1, prob=1.0)},
                      "conclusion_ejecucion": {FIN: Arco("conclusion_ejecucion", FIN, bpmn=True, prob=1.0)}}

    def test_recommended_route_follows_the_harness_and_is_validated(self):
        ruta, validada = planner.search(expand, self.arcos, "ejecutoria", "recomendada")
        self.assertTrue(validada)
        self.assertEqual([e.destino for e in ruta], ["inicio_ejecucion", "mandamiento", "conclusion_ejecucion", FIN])
        d = planner.describe(ruta)
        self.assertEqual(d["pasos"][0]["dias"], 34)                    # mediana del corpus
        self.assertFalse(d["pasos"][0]["dias_supuesto"])
        self.assertTrue(d["pasos"][1]["dias_supuesto"])                # sin datos: supuesto declarado
        self.assertEqual(d["pasos"][-1]["dias"], 0)                    # el FIN coincide con la última actuación
        self.assertFalse(d["depende_de_partes"])

    def test_fast_and_short_routes_and_party_dependency(self):
        for crit in ("rapida", "corta"):
            ruta, _ = planner.search(expand, self.arcos, "ejecutoria", crit)
            self.assertEqual([e.destino for e in ruta], ["pago", FIN], crit)
            self.assertTrue(planner.describe(ruta)["depende_de_partes"])

    def test_blocked_and_generic_options_are_never_steps(self):
        for crit in planner.CRITERIOS:
            ruta, _ = planner.search(expand, self.arcos, "ejecutoria", crit)
            self.assertFalse({"remate", "actuacion"} & {e.destino for e in ruta}, crit)

    def test_exhausted_budget_completes_with_graph_and_says_so(self):
        ruta, validada = planner.search(expand, self.arcos, "ejecutoria", "recomendada", max_expansiones=2)
        self.assertFalse(validada)
        self.assertEqual(ruta[-1].destino, FIN)
        self.assertFalse(all(e.validado for e in ruta))

    def test_unknown_criterion(self):
        with self.assertRaises(ValueError):
            planner.search(expand, self.arcos, "ejecutoria", "magica")

    def test_same_route_reports_only_figures(self):
        corpus = type("K", (), {"timelines": [("A", [("ejecutoria", "2022-01-01", ""), ("pago", "2022-02-01", "")], True),
                                              ("B", [("ejecutoria", "2022-01-01", "")], False)]})()
        out = planner.same_route(corpus, "X", "ejecutoria", ["pago", FIN])
        self.assertEqual(out, {"causas_comparadas": 2, "siguieron_igual": 1, "similitud_maxima": 1.0})


ROUTE = {
    "desde": {"familia": "ejecutoria", "actividad": "EJECUTORIA", "fecha": "2022-06-08", "etapa": "1.5 Ejecutoria"},
    "grafo": {"familias": 5, "arcos": 6, "causas_corpus": 40},
    "rutas": {
        "recomendada": {"pasos": [
            {"familia": "inicio_ejecucion", "actividad": "INICIO DE EJECUCION", "articulos": ["Art. 362"], "probabilidad": 0.7,
             "sustento_harness": 0.84, "causas": 3, "en_bpmn": True, "dias": 34, "dias_supuesto": False, "muestras_dias": 3,
             "nodeId": "n1", "validado": True, "depende_de_partes": False},
            {"familia": "fin", "actividad": "Conclusión", "articulos": [], "probabilidad": 0.6, "sustento_harness": 0.8,
             "causas": 1, "en_bpmn": True, "dias": 0, "dias_supuesto": False, "muestras_dias": 0, "nodeId": "e",
             "validado": True, "depende_de_partes": False}],
            "probabilidad": 0.42, "respaldo_medio": 0.65, "dias": 34, "actuaciones": 2, "depende_de_partes": False,
            "validada_completa": True, "corpus": {"causas_comparadas": 4, "siguieron_igual": 1, "similitud_maxima": 1.0}},
        "rapida": {"pasos": [
            {"familia": "pago", "actividad": "SOLUCION O PAGO", "articulos": [], "probabilidad": 0.2, "sustento_harness": 0.56,
             "causas": 0, "en_bpmn": False, "dias": 21, "dias_supuesto": True, "muestras_dias": 0, "nodeId": "n2",
             "validado": True, "depende_de_partes": True},
            {"familia": "fin", "actividad": "Conclusión", "articulos": [], "probabilidad": 0.6, "sustento_harness": 0.8,
             "causas": 0, "en_bpmn": True, "dias": 0, "dias_supuesto": False, "muestras_dias": 0, "nodeId": "e",
             "validado": True, "depende_de_partes": False}],
            "probabilidad": 0.12, "respaldo_medio": 0.35, "dias": 21, "actuaciones": 2, "depende_de_partes": True,
            "validada_completa": True, "corpus": {"causas_comparadas": 4, "siguieron_igual": 0, "similitud_maxima": 0.3}},
    },
}
ENDINGS = {"flujo": "141", "procedimiento": "SUMARIO", "causas": 40, "concluidas": 10, "duracion_mediana_dias": 15,
           "finales": [{"familia": "archivo_no_completar", "nombre": "Archivo por no completar la demanda", "causas": 7,
                        "porcentaje": 70, "duracion_mediana_dias": 16}],
           "nota": "Duración: desde la primera hasta la última actuación decisiva de cada causa concluida."}


class FakeHarness:
    @staticmethod
    def optimal_route(deps, file):
        return ROUTE

    @staticmethod
    def corpus_endings(deps, file):
        return ENDINGS


class ChatSkillsTest(unittest.TestCase):
    def ask(self, q):
        deps = dataclasses.replace(DEPS, harness=FakeHarness, harness_deps=lambda: object())
        return C.answer(deps, "c.json", q)

    def test_optimal_route_question_is_answered_by_the_harness_hub(self):
        r = self.ask("¿Cual es el camino mas optimo para llegar al Evento FINAL?")
        self.assertEqual(r["intent"], "ruta_optima")
        self.assertEqual((r["skill"]["hub"], r["skill"]["skill"]), ("harness", "ruta_optima"))
        self.assertIn("1. Inicio de ejecución", r["answer"])
        self.assertIn("2. Evento FIN", r["answer"])
        self.assertIn("Ruta más rápida", r["answer"])                  # alternativa distinta
        self.assertIn("depende de que las partes", r["answer"].lower())
        self.assertIn("no una predicción", r["answer"])

    def test_fast_preference_leads_with_the_fast_route(self):
        r = self.ask("¿Cuál es la ruta más rápida para concluir?")
        self.assertIn("ruta más rápida (menos tiempo estimado)", r["answer"])
        self.assertIn("Ruta recomendada", r["answer"])

    def test_endings_are_aggregated(self):
        r = self.ask("¿Cómo suelen terminar causas como esta?")
        self.assertEqual(r["intent"], "finales")
        self.assertIn("70%", r["answer"])
        self.assertIn("cifras agregadas", r["answer"])

    def test_without_harness_it_says_so(self):
        r = C.answer(DEPS, "c.json", "¿Cuál es el camino más óptimo para llegar al FIN?")
        self.assertIn("no está disponible", r["answer"])

    def test_compound_question_runs_two_skills(self):
        r = self.ask("¿En qué estado está la causa? ¿Cómo suelen terminar causas como esta?")
        self.assertEqual([s["skill"] for s in r["skills"]], ["estado", "finales"])
        self.assertIn("— — —", r["answer"])

    def test_every_routed_answer_is_traced(self):
        r = self.ask("¿Cuándo fue la sentencia?")
        self.assertEqual(r["skill"]["skill"], "acto")
        self.assertEqual(r["skill"]["hub_nombre"], "Plazos COGEP")
        self.assertGreater(r["skill"]["puntaje"], hubs.UMBRAL)

    def test_open_question_searches_the_case_file(self):
        r = self.ask("¿Hay alguna razón registrada?")
        self.assertIn(r["intent"], {"busqueda", "fallback", "normativa", "historial"})
        self.assertTrue(r["sugerencias"])


if __name__ == "__main__":
    unittest.main()
