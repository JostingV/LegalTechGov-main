import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from legaltechgov.modulos.workflow.aplicacion.agentes import DocumentEvidenceAgent, EvaluationContext
from legaltechgov.modulos.workflow.puertos import PORTS


class DuplicateDocumentTests(unittest.TestCase):
    def test_duplicates_are_retained_in_manifest_but_not_counted_as_evidence_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "case1"
            folder.mkdir()
            (folder / "a.txt").write_text("Texto de prueba " * 10, encoding="utf-8")
            (folder / "b.txt").write_bytes((folder / "a.txt").read_bytes())
            ctx = EvaluationContext(case_ref="test", process_code="141",
                                    raw_case={"juicio": "case1", "actividades": []})
            with patch.object(PORTS, "cases_dir", Path(tmp)), patch.object(PORTS, "legal_source", None):
                DocumentEvidenceAgent().run(ctx)
            self.assertEqual(len(ctx.documents), 2)
            self.assertEqual(ctx.documents[0]["status"], "PROCESSED")
            self.assertEqual(ctx.documents[1]["status"], "DUPLICATE")
            self.assertEqual(ctx.documents[1]["duplicate_of"], "a.txt")
            self.assertEqual(ctx.documents[0]["sha256"], ctx.documents[1]["sha256"])
            self.assertEqual(ctx.documents[1]["facts"], [])


if __name__ == "__main__":
    unittest.main()
