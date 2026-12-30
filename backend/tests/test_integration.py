import unittest

from legaltechgov.compartido.huellas import canonical_json, sha256_hex
from legaltechgov.modulos.xai.dominio.sobre import build_xai_envelope


class CanonicalTests(unittest.TestCase):
    def test_canonical_hash_is_independent_of_key_order(self):
        self.assertEqual(sha256_hex({"b": 2, "a": 1}), sha256_hex({"a": 1, "b": 2}))
        self.assertEqual(canonical_json({"b": 2, "a": 1}), '{"a":1,"b":2}')


class XaiTests(unittest.TestCase):
    def test_xai_trace_contains_rule_facts_and_calculation(self):
        result = {
            "resultados": [
                {
                    "regla": "R01",
                    "articulo": "Art. 333",
                    "estado": "ALERTA",
                    "acto_desde": "demanda",
                    "acto_hasta": "audiencia",
                    "desde_fecha": "2026-01-01",
                    "hasta_fecha": "2026-01-20",
                    "dias": 13,
                    "termino_dias": 10,
                    "exceso": 3,
                    "dictamen": "Requiere revisión.",
                }
            ]
        }
        xai = build_xai_envelope(result, input_payload={"case": "x"}, knowledge_hash="abc")
        self.assertTrue(xai["deterministic"])
        self.assertTrue(xai["human_review_required"])
        self.assertEqual(xai["trace"][0]["rule_id"], "R01")
        self.assertEqual(xai["trace"][0]["calculation"]["excess_days"], 3)


if __name__ == "__main__":
    unittest.main()
