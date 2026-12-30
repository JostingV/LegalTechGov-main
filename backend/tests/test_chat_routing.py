"""Regresión del enrutamiento del Asistente COGEP: cada pregunta etiquetada debe llegar a su skill.

Pasa por ``asistente.answer`` completo (saludos, preguntas compuestas, búsqueda abierta), con la causa
sintética de test_cogep_chat: no necesita expedientes reales, base de datos ni Harness.
"""

import unittest

from legaltechgov.modulos.cogep.aplicacion import asistente as C
from tests.chat_routing_cases import AJUSTE, PARAFRASIS, skill_of
from tests.test_cogep_chat import DEPS


class ChatRoutingTest(unittest.TestCase):
    def check(self, casos):
        for pregunta, esperada in casos:
            with self.subTest(pregunta=pregunta):
                self.assertEqual(skill_of(C.answer(DEPS, "c.json", pregunta)), esperada)

    def test_tuning_set(self):
        self.check(AJUSTE)

    def test_paraphrase_set(self):
        self.check(PARAFRASIS)

    def test_sets_only_name_registered_skills(self):
        validas = {s.id for s in C.SKILLS} | {"-"}
        self.assertFalse({e for _, e in AJUSTE + PARAFRASIS} - validas)


if __name__ == "__main__":
    unittest.main()
