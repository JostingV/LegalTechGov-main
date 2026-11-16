import json
import unittest

from integration import (
    build_integrity_ledger,
    build_open_data_dataset,
    build_xai_envelope,
    canonical_json,
    open_data_csv,
    sha256_hex,
    verify_integrity_ledger,
)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            {
                "Secuencia": 1,
                "FechaProvidencia": "2026-01-10 10:00:00",
                "NombreProvidencia": "Ingreso de la demanda",
                "TipoProvidencia": "ACTUACION",
            },
            {
                "Secuencia": 2,
                "FechaProvidencia": "2026-01-12 08:00:00",
                "NombreProvidencia": "Calificación de demanda",
                "TipoProvidencia": "AUTO",
            },
        ]

    def test_canonical_hash_is_independent_of_key_order(self):
        self.assertEqual(sha256_hex({"b": 2, "a": 1}), sha256_hex({"a": 1, "b": 2}))
        self.assertEqual(canonical_json({"b": 2, "a": 1}), '{"a":1,"b":2}')

    def test_ledger_and_merkle_are_valid(self):
        ledger = build_integrity_ledger(self.records)
        self.assertTrue(ledger["valido"])
        self.assertEqual(ledger["longitud"], 2)
        self.assertEqual(len(ledger["root"]), 64)
        self.assertEqual(len(ledger["merkle_root"]), 64)

    def test_tampering_breaks_chain(self):
        ledger = build_integrity_ledger(self.records)
        ledger["bloques"][1]["data_hash"] = "f" * 64
        result = verify_integrity_ledger(ledger["bloques"])
        self.assertFalse(result["valid"])
        self.assertEqual(result["failures"], [1])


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


class OpenDataTests(unittest.TestCase):
    def test_dataset_excludes_direct_identifiers(self):
        data = {
            "juicio": "17230202200123",
            "cabecera": {
                "Materia": "CIVIL",
                "Tipo Accion": "SUMARIO",
                "EstadoProcesal": "EN TRAMITE",
                "NombreJudicatura": "Unidad secreta",
            },
            "actividades": [
                {
                    "Secuencia": 1,
                    "FechaProvidencia": "2026-01-10 10:00:00",
                    "NombreProvidencia": "Calificación",
                    "TipoProvidencia": "AUTO",
                    "Login": "juez.real",
                    "IdJudicatura": 123,
                }
            ],
        }
        dataset = build_open_data_dataset(data, "test-secret")
        serialized = json.dumps(dataset, ensure_ascii=False)
        self.assertNotIn(data["juicio"], serialized)
        self.assertNotIn("juez.real", serialized)
        self.assertNotIn("Unidad secreta", serialized)
        self.assertIn("case-", dataset["schema:identifier"])
        self.assertIn("case_id", open_data_csv(dataset))


if __name__ == "__main__":
    unittest.main()
