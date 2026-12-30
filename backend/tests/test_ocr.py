"""Regresiones del reconocimiento documental y sus límites de evidencia."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from legaltechgov.modulos.xai.adaptadores.ocr import MAX_PAGES, evidence_pages
from legaltechgov.modulos.xai.aplicacion.extraccion import extract_document, verify_facts


class OCRTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "scan.pdf"

    def tearDown(self):
        self.tmp.cleanup()

    def pdf(self, pages):
        writer = PdfWriter()
        for _ in range(pages):
            writer.add_blank_page(width=100, height=100)
        with self.path.open("wb") as out:
            writer.write(out)

    def test_ocr_fact_never_claims_literal_verification(self):
        self.pdf(1)
        recognized = "El documento menciona el Art. 142 del COGEP y contiene información adicional suficiente."
        with patch("legaltechgov.modulos.xai.adaptadores.ocr._ocr_page", return_value=(recognized, None)):
            doc = extract_document(self.path, acts=[], index=None, case_number="")
        self.assertEqual(doc["status"], "OCR_REVIEW")
        self.assertEqual(doc["ocr_pages"], [1])
        self.assertEqual(doc["facts"][0]["details"]["text_source"], "ocr")
        self.assertFalse(doc["facts"][0]["literal_verified"])
        self.assertTrue(doc["facts"][0]["details"]["review_required"])
        self.assertLessEqual(doc["facts"][0]["confidence"], 0.5)
        self.assertFalse(any(verify_facts(self.path, doc["facts"]).values()))

    def test_missing_ocr_and_page_limit_are_both_visible(self):
        self.pdf(MAX_PAGES + 1)
        with patch("legaltechgov.modulos.xai.adaptadores.ocr._ocr_page", return_value=("", "OCR_UNAVAILABLE")):
            doc = extract_document(self.path, acts=[], index=None, case_number="")
        self.assertEqual(doc["status"], "NO_TEXT_LAYER")
        self.assertEqual(doc["total_pages"], MAX_PAGES + 1)
        self.assertEqual(doc["pages"], MAX_PAGES)
        self.assertEqual({f["check"] for f in doc["findings"]} & {"OCR", "Límite de páginas"},
                         {"OCR", "Límite de páginas"})

    def test_pages_after_sixty_are_processed_with_original_number(self):
        self.pdf(130)
        with patch("legaltechgov.modulos.xai.adaptadores.ocr._ocr_page", side_effect=lambda _p, n, _t: (f"Página {n}: " + "texto " * 10, None)):
            pages, _, meta = evidence_pages(self.path)
        self.assertEqual(len(pages), 130)
        self.assertIn("Página 130", pages[129])
        self.assertFalse(meta["truncated"])


if __name__ == "__main__":
    unittest.main()
