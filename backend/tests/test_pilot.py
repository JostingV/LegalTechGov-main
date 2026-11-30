"""Pruebas unitarias del piloto (sin base de datos ni red).

Ejecutar dentro del contenedor, donde están instaladas las dependencias:
    docker compose run --rm --no-deps -v ./backend/tests:/app/tests:ro app \
        python -m unittest discover -s tests -v
"""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from pilot.expediente.source import case_source_root, sanitize_case
from pilot.integrity.merkle import inclusion_proof, leaf_hash, merkle_root, node_hash, verify_inclusion
from pilot.integrity.registry import compute_leaf
from pilot.security.gateway import _match_legacy
from pilot.security.policy import CASE_SCOPED, Perm, Principal
from pilot.workflow import ports
from pilot.workflow.agents import EvaluationContext
from pilot.workflow.orchestrator import run_pipeline

CASE = {
    "juicio": "00000000000001",
    "cabecera": {"Materia": "INQUILINATO", "Tipo Accion": "SUMARIO", "Login": "secretario.x"},
    "actividades": [
        {"Secuencia": 1, "FechaProvidencia": "2026-01-05 09:00:00", "NombreProvidencia": "CALIFICACION DE DEMANDA",
         "TipoProvidencia": "AUTO", "IdGrafoFlujoEstructura": "141-a", "Login": "juez.real"},
        {"Secuencia": 2, "FechaProvidencia": "2026-01-20 09:00:00", "NombreProvidencia": "AUDIENCIA UNICA",
         "TipoProvidencia": "ACTA", "IdGrafoFlujoEstructura": "141-b", "Login": "juez.real"},
        {"Secuencia": 3, "FechaProvidencia": "2026-01-21 09:00:00", "NombreProvidencia": "RAZON",
         "TipoProvidencia": "RAZON", "IdGrafoFlujoEstructura": "141-c", "Login": "secretario.x"},
    ],
}
KB = {"actos": [
    {"id": "act_calificacion", "nombre": "Calificación", "keywords": ["CALIFICACION"], "articulo": "Art. 146"},
    {"id": "act_audiencia", "nombre": "Audiencia única", "keywords": ["AUDIENCIA"], "articulo": "Art. 333"},
]}


def fake_engine(case):
    """Motor determinista de prueba con la misma forma de salida que el razonador COGEP."""
    assert all("Login" not in a for a in case["actividades"]), "el motor nunca debe recibir datos personales"
    result = {"regla": "R-AUD", "nombre": "Audiencia", "articulo": "Art. 333", "estado": "ALERTA",
              "acto_desde": "act_calificacion", "acto_hasta": "act_audiencia", "dias": 11, "termino_dias": 10,
              "desde_fecha": "2026-01-05", "hasta_fecha": "2026-01-20",
              "exceso": 1, "dictamen": "Se excedió en 1 día."}
    return {"resultados": [result], "evaluadas": 1, "procedimiento": {"id": "SUMARIO"},
            "xai": {"trace": [{"rule_id": "R-AUD"}], "human_review_required": True}}


class MerkleTests(unittest.TestCase):
    def test_every_leaf_has_a_valid_inclusion_proof(self):
        for size in range(1, 34):
            leaves = [leaf_hash(f"r{i}".encode()) for i in range(size)]
            root = merkle_root(leaves)
            for index in range(size):
                proof = inclusion_proof(index, leaves)
                self.assertTrue(verify_inclusion(leaves[index], index, size, proof, root))

    def test_altered_leaf_or_wrong_index_is_rejected(self):
        leaves = [leaf_hash(f"r{i}".encode()) for i in range(7)]
        root = merkle_root(leaves)
        proof = inclusion_proof(3, leaves)
        self.assertFalse(verify_inclusion(leaf_hash(b"alterado"), 3, 7, proof, root))
        self.assertFalse(verify_inclusion(leaves[3], 4, 7, proof, root))

    def test_domain_separation_between_leaves_and_nodes(self):
        a, b = leaf_hash(b"a"), leaf_hash(b"b")
        self.assertNotEqual(leaf_hash(a + b), node_hash(a, b))
        self.assertNotEqual(merkle_root([a, b, b]), merkle_root([a, b]))

    def test_registry_leaf_depends_on_payload_and_salt(self):
        payload = {"evaluation_id": "e1", "status": "COMPLETED"}
        salt = "00" * 16
        self.assertEqual(compute_leaf(payload, salt), compute_leaf(dict(reversed(payload.items())), salt))
        self.assertNotEqual(compute_leaf(payload, salt), compute_leaf({**payload, "status": "X"}, salt))
        self.assertNotEqual(compute_leaf(payload, salt), compute_leaf(payload, "11" * 16))


class ExpedienteTests(unittest.TestCase):
    def test_sanitize_removes_personal_fields_without_touching_source(self):
        original = copy.deepcopy(CASE)
        clean = sanitize_case(CASE)
        self.assertNotIn("juez.real", json.dumps(clean))
        self.assertNotIn("secretario.x", json.dumps(clean))
        self.assertEqual(CASE, original)

    def test_source_root_detects_any_change_in_the_case(self):
        root, count = case_source_root(CASE)
        self.assertEqual(count, 3)
        altered = copy.deepcopy(CASE)
        altered["actividades"][1]["FechaProvidencia"] = "2026-01-15 09:00:00"
        self.assertNotEqual(root, case_source_root(altered)[0])


class PolicyTests(unittest.TestCase):
    def test_roles_map_to_least_privilege_permissions(self):
        juez = Principal.from_claims({"preferred_username": "j", "realm_access": {"roles": ["judicial-user"]}}, "bearer")
        self.assertTrue(juez.has(Perm.WORKFLOW_EVALUATE))
        self.assertFalse(juez.has(Perm.WORKFLOW_REVIEW))
        self.assertFalse(juez.has(Perm.AUDIT_READ))
        self.assertFalse(juez.has(Perm.KNOWLEDGE_ADMIN))

    def test_unknown_roles_grant_nothing(self):
        p = Principal.from_claims({"preferred_username": "x", "realm_access": {"roles": ["admin", "offline_access"]}}, "bearer")
        self.assertEqual(p.roles, ())
        self.assertEqual(p.permissions, frozenset({Perm.AUTHENTICATED}))

    def test_case_scoped_permissions(self):
        self.assertTrue({Perm.CASE_READ, Perm.WORKFLOW_EVALUATE, Perm.WORKFLOW_REVIEW} <= CASE_SCOPED)

    def test_legacy_routes_are_denied_by_default(self):
        self.assertEqual(_match_legacy("POST", "/api/adaptativo/kb-cambio").permission, Perm.KNOWLEDGE_ADMIN)
        self.assertIsNone(_match_legacy("POST", "/api/ruta-nueva-sin-mapear"))
        rule = _match_legacy("GET", "/api/expediente")
        self.assertEqual((rule.permission, rule.case_param), (Perm.CASE_READ, "file"))
        self.assertEqual(_match_legacy("GET", "/api/adaptativo/ranking").permission, Perm.RESEARCH_READ)


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        kb_file = Path(self.tmp.name) / "kb.json"
        kb_file.write_text(json.dumps(KB), encoding="utf-8")
        ports.configure(rule_engine=fake_engine, knowledge_loader=lambda: KB, knowledge_files=[kb_file])

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        ctx = EvaluationContext(case_ref="c-test", process_code="141", raw_case=copy.deepcopy(CASE))
        trace = run_pipeline(ctx)
        return ctx, trace

    def test_fixed_agent_sequence_and_status(self):
        ctx, trace = self._run()
        self.assertEqual([t["agent"] for t in trace],
                         ["expediente-ingestion", "act-mapping", "cogep-rules", "document-evidence",
                          "legal-retrieval", "xai-explanation"])
        self.assertEqual(ctx.status, "NEEDS_REVIEW")
        self.assertEqual(ctx.mapping["coverage"], round(2 / 3, 4))
        self.assertEqual(ctx.xai["trace"][0]["evidence_refs"], {"from_act_events": [1], "to_act_events": [2]})
        explanation = ctx.xai["explanations"][0]
        self.assertEqual(explanation["calculation"]["excess_days"], 1)
        self.assertEqual(ctx.xai["decision_authority"], "HUMAN_ONLY")

    def test_same_input_and_knowledge_produce_same_hashes(self):
        first, _ = self._run()
        second, _ = self._run()
        self.assertEqual(first.input_hash, second.input_hash)
        self.assertEqual(first.knowledge_hash, second.knowledge_hash)
        self.assertEqual(first.case_source_root, second.case_source_root)

    def test_knowledge_change_changes_fingerprint(self):
        before = ports.knowledge_fingerprint()
        ports.PORTS.knowledge_files[0].write_text(json.dumps({**KB, "v": 2}), encoding="utf-8")
        self.assertNotEqual(before, ports.knowledge_fingerprint())

    def test_failing_agent_stops_the_pipeline(self):
        ports.configure(rule_engine=lambda case: {"error": "kb"}, knowledge_loader=lambda: KB,
                        knowledge_files=ports.PORTS.knowledge_files)
        from pilot.workflow.orchestrator import OrchestrationError

        ctx = EvaluationContext(case_ref="c-test", process_code="141", raw_case=copy.deepcopy(CASE))
        with self.assertRaises(OrchestrationError) as raised:
            run_pipeline(ctx)
        self.assertEqual(raised.exception.agent, "cogep-rules")
        self.assertEqual(ctx.status, "FAILED")


if __name__ == "__main__":
    unittest.main()
