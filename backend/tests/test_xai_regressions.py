"""Casos adversos: fidelidad de la explicación, procedencia y resistencia a alteraciones."""

import copy
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from integration import sha256_hex
from pilot.workflow.mapping import match_activity
from pilot.xai.explain import norm_for_rule, summarize
from pilot.xai.extraction import extract_document, link_activity, date_consistency, verify_facts
from pilot.xai.integrity import evaluation_content_hash, check_evaluation_content, check_document_sources
from pilot.xai.legal_index import build_index, get_index
from pilot.xai.document_analysis import analyze_upload
import test_xai as fixtures
from test_xai import Fixture, ACTS, DOC_TXT, COGEP_TXT


class ReferenceRegressionTests(Fixture):
    def test_explicit_numeral_is_not_a_separate_article(self):
        self.assertEqual([(a.number, n) for a, n in self.index.resolve("Art. 333 num. 3")], [(333, "3")])
        self.assertEqual([(a.number, n) for a, n in self.index.resolve("Art. 333 numeral 4")], [(333, "4")])

    def test_nonexistent_numeral_never_returns_whole_article(self):
        self.assertEqual(self.index.resolve("Art. 333.99"), [])
        self.assertEqual(self.index.get(333).excerpt("99"), "")
        self.assertFalse(norm_for_rule(self.index, "Art. 333.99")["found"])

    def test_partial_reference_not_counted_as_full_norm_coverage(self):
        norm = norm_for_rule(self.index, "Arts. 142-146")
        self.assertFalse(norm["found"])
        self.assertEqual(len(norm["articles"]), 3)

    def test_other_law_never_resolves_as_cogep(self):
        self.assertEqual(self.index.resolve("Art. 146 COFJ"), [])

    def test_reform_provisions_cannot_replace_main_article(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "law.txt"
            path.write_text(COGEP_TXT + "\nDISPOSICIONES REFORMATORIAS\nArt. 146.- Otra ley. " + "falso " * 300, encoding="utf-8")
            self.assertEqual(build_index(path).get(146).text, self.index.get(146).text)

    def test_internal_general_provisions_heading_does_not_cut_off_code(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "law.txt"
            path.write_text("Art. 52.- Ejemplo. Texto.\nDISPOSICIONES GENERALES\nCapítulo I\nArt. 53.- Citación. Texto.", encoding="utf-8")
            self.assertIsNotNone(build_index(path).get(53))

    def test_numeral_page_tracks_page_break(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "law.txt"
            path.write_text("Art. 333.- Procedimiento. Reglas:\n1. Primero.\n\f3. Tercero.\n4. Cuarto.", encoding="utf-8")
            norm = norm_for_rule(build_index(path), "Art. 333.3")
            self.assertEqual(norm["articles"][0]["page"], 2)
            self.assertNotIn("Cuarto", norm["articles"][0]["excerpt"])

    def test_cache_detects_content_change_even_with_same_mtime(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "law.txt"
            path.write_text(COGEP_TXT, encoding="utf-8")
            original = get_index(path).source_hash
            stamp = path.stat().st_mtime_ns
            path.write_text(COGEP_TXT.replace("quince", "veinte"), encoding="utf-8")
            os.utime(path, ns=(stamp, stamp))
            self.assertNotEqual(original, get_index(path).source_hash)

    def test_bm25_contributions_explain_total_score(self):
        result = self.index.search("demanda término contestar procedimiento días audiencia", k=1)[0]
        self.assertAlmostEqual(result["score"], sum(result["matched_terms"].values()), delta=0.01)
        self.assertEqual(result["source_hash"], self.index.source_hash)


class ExtractionRegressionTests(Fixture):
    def extract(self, text):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "document.txt"
            path.write_text(text, encoding="utf-8")
            return extract_document(path, acts=ACTS, index=self.index, case_number="01333202200577")

    def test_unattributed_citation_is_not_validated_as_cogep(self):
        doc = self.extract("Una providencia judicial que cita el artículo 146 sin identificar una ley.")
        fact = next(f for f in doc["facts"] if f["factor"] == "legal_citation")
        self.assertEqual(fact["details"]["law"], "SIN_LEY_EXPLICITA")
        self.assertIsNone(fact["details"]["article_exists"])
        self.assertEqual(summarize([], [doc])["citations_unattributed"], 1)

    def test_four_digit_citation_not_silently_truncated(self):
        doc = self.extract("Una providencia judicial menciona el artículo 1460 del Código Orgánico General de Procesos.")
        fact = next(f for f in doc["facts"] if f["factor"] == "legal_citation")
        self.assertEqual(fact["value"], "Art. 1460")
        self.assertIs(fact["details"]["article_exists"], False)

    def test_invalid_numeral_is_a_finding(self):
        doc = self.extract("Una providencia menciona el artículo 333 numeral 99 del COGEP.")
        self.assertEqual(summarize([], [doc])["citations_cogep_invalid"], 1)

    def test_foreign_case_cannot_corroborate_activity(self):
        doc = copy.deepcopy(self.doc)
        next(f for f in doc["facts"] if f["factor"] == "case_number")["details"]["matches_case"] = False
        self.assertIsNone(link_activity(doc, [{"NombreProvidencia": "CALIFICACION DE SOLICITUD Y/O DEMANDA"}], []))
        self.assertEqual(doc["link_reason"], "CASE_MISMATCH")

    def test_repeated_activity_requires_unique_date_match(self):
        doc = copy.deepcopy(self.doc)
        a = {"NombreProvidencia": "CALIFICACION DE SOLICITUD Y/O DEMANDA", "FechaProvidencia": "2022-02-02 15:43:00"}
        b = {**a, "FechaProvidencia": "2022-03-02 15:43:00"}
        self.assertEqual(link_activity(doc, [b, a], [])["seq"], 2)
        self.assertIsNone(link_activity(doc, [a, a], []))
        self.assertEqual(doc["link_reason"], "AMBIGUOUS")

    def test_unverified_date_is_not_consistent(self):
        doc = copy.deepcopy(self.doc)
        next(f for f in doc["facts"] if f["factor"] == "pronouncement_datetime")["literal_verified"] = False
        linked = {"activity": {"FechaProvidencia": "2022-02-02 15:43:00"}}
        self.assertEqual(date_consistency(doc, linked)["status"], "NOT_VERIFIABLE")

    def test_oversized_document_has_a_stable_identity_and_finding(self):
        with patch("pilot.xai.extraction.MAX_FILE_BYTES", 1):
            doc = extract_document(self.doc_path, acts=ACTS, index=self.index, case_number="01333202200577")
        self.assertEqual(doc["status"], "SKIPPED_TOO_LARGE")
        self.assertTrue(doc["document_id"] and doc["sha256"] and doc["findings"])

    def test_truncation_is_explicit(self):
        with patch("pilot.xai.extraction.MAX_PAGES", 1):
            doc = self.extract(DOC_TXT + "\f" + "segunda página")
        self.assertEqual(doc["status"], "PARTIAL")

    def test_empty_fragment_cannot_pass_verification(self):
        facts = copy.deepcopy(self.doc["facts"])
        facts[0].update(start=0, end=0, fragment="")
        self.assertFalse(verify_facts(self.doc_path, facts)[facts[0]["fact_id"]])

    def test_uploaded_document_has_verified_pages_and_never_pairs_unrelated_dates(self):
        text = DOC_TXT + " Antecedente histórico: 2010-01-01. Fecha de una ley: 2026-12-31."
        result = analyze_upload(text.encode(), "document.txt", acts=ACTS, index=self.index,
                                case_number="01333202200577", act_id="act_calificacion")
        self.assertIsNone(result["termino"])
        self.assertEqual(result["score_kind"], "KEYWORD_EVIDENCE_COVERAGE")
        self.assertTrue(result["xai"]["human_review_required"])
        found = next(h for h in result["hallazgos"] if h.get("fact"))
        self.assertTrue(found["fact"]["literal_verified"])
        self.assertEqual(found["fact"]["page"], 1)

    def test_scanned_upload_reports_not_evaluable(self):
        from pypdf import PdfWriter
        import io
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        stream = io.BytesIO()
        writer.write(stream)
        result = analyze_upload(stream.getvalue(), "scan.pdf", acts=ACTS, index=self.index)
        self.assertEqual(result["estado"], "NO_EVALUABLE")
        self.assertEqual(result["xai"]["documents"][0]["status"], "NO_TEXT_LAYER")


class ExplanationRegressionTests(Fixture):
    explain = fixtures.ExplanationTests.explain

    def setUp(self):
        fixtures.ExplanationTests.setUp(self)
        self.documents = copy.deepcopy(self.documents)

    def test_uses_engine_selected_occurrence_not_first_mapped_event(self):
        self.mapped.insert(0, {**self.mapped[0], "seq": 99, "date": "2022-01-01"})
        self.results[0]["source_facts"] = {
            "from": {"seq": 1, "date": "2022-02-02T15:43:00", "activity": "CALIFICACION"},
            "to": {"seq": 2, "date": "2022-02-09T10:00:00", "activity": "CITACION"},
        }
        self.assertEqual(self.explain()[0]["facts"]["from"]["satje_seq"], 1)

    def test_unverified_evidence_does_not_raise_confidence_or_coverage(self):
        for f in self.documents[0]["facts"]:
            f["literal_verified"] = False
        result = self.explain()[0]
        self.assertFalse(result["document_evidence"][0]["usable"])
        self.assertNotIn("coincide con el SATJE", " ".join(n["text"] for n in result["narrative"]))
        self.assertEqual(summarize([result], self.documents)["rules_with_document_evidence"], 0)

    def test_missing_calculation_is_low_confidence_instead_of_crash(self):
        self.results[0]["desde_fecha"] = "invalid"
        result = self.explain()[0]
        self.assertIsNone(result["calculation"])
        self.assertEqual(result["confidence"]["level"], "BAJA")
        self.assertTrue(result["human_review_required"])

    def test_zero_day_deadline_is_start_date(self):
        self.results[0].update(termino_dias=0, desde_fecha="2022-02-02", hasta_fecha="2022-02-02", estado="CUMPLE")
        self.assertEqual(self.explain()[0]["calculation"]["deadline_date"], "2022-02-02")

    def test_calendar_can_reproduce_engine_days(self):
        self.results[0]["dias"] = 999
        result = self.explain()[0]
        self.assertFalse(result["calculation"]["matches_engine"])
        self.assertEqual(result["confidence"]["score"], 0)
        self.assertIn("no fiable", result["counterfactual"])

    def test_no_document_means_no_high_confidence(self):
        self.documents = []
        self.assertNotEqual(self.explain()[0]["confidence"]["level"], "ALTA")

    def test_confidence_is_explicitly_not_a_probability(self):
        self.assertFalse(self.explain()[0]["confidence"]["calibrated"])

    def test_every_narrative_reference_resolves(self):
        for explanation in self.explain():
            for sentence in explanation["narrative"]:
                self.assertTrue(sentence["refs"])
                self.assertTrue(all(ref in explanation["references"] for ref in sentence["refs"]))

    def test_counterfactual_actually_changes_classification(self):
        for explanation in self.explain()[:2]:
            scenario = explanation["counterfactual_scenario"]
            self.assertTrue(scenario["changes_status"])
            self.assertNotEqual(scenario["expected_status"], explanation["status"])

    def test_weekend_is_not_the_first_breach(self):
        self.results[0].update(desde_fecha="2022-02-03", hasta_fecha="2022-02-04", termino_dias=1)
        self.assertEqual(self.explain()[0]["calculation"]["first_exceedance_date"], "2022-02-07")

    def test_negation_of_another_act_does_not_discredit_selected_act(self):
        self.mapped[0]["activity"] = "CALIFICACION DE SOLICITUD POR FALTA DE CONTESTACION"
        result = self.explain()[0]
        self.assertFalse(any("ausencia del acto" in reason for reason in result["confidence"]["reasons"]))


class MappingRegressionTests(unittest.TestCase):
    def test_negated_contestacion_does_not_become_an_act(self):
        acts = ACTS + [{"id": "act_convocatoria", "keywords": ["CONVOCATORIA AUDIENCIA"]}]
        decision = match_activity(acts, "CONVOCATORIA AUDIENCIA POR FALTA DE CONTESTACIÓN A LA DEMANDA")
        self.assertEqual(decision["act"]["id"], "act_convocatoria")
        self.assertEqual(decision["rejected"][0]["act_id"], "act_contestacion")

    def test_negation_and_word_boundaries(self):
        for text in ("SIN CONTESTACION", "NO CONSTA CONTESTACION", "RECONTESTACION"):
            self.assertIsNone(match_activity(ACTS, text)["act"])

    def test_accented_keywords_and_ambiguous_candidates_are_visible(self):
        decision = match_activity(ACTS, "CONTESTACIÓN Y CITACION")
        self.assertEqual(decision["act"]["id"], "act_contestacion")
        self.assertTrue(decision["ambiguous"])


class IntegrityRegressionTests(unittest.TestCase):
    def setUp(self):
        self.ev = {"evaluation_id": "e1", "case_ref": "c-1", "process_code": "141", "engine_version": "v2",
                   "knowledge_hash": "k", "input_hash": "i", "case_source_root": "s",
                   "rule_results": [{"regla": "r1", "estado": "CUMPLE"}], "mapping": {"coverage": 1},
                   "summary": {"summary": "Resumen original", "health": 60},
                   "xai": {"integrity_schema": "xai-result-v3", "documents": [], "evidence_hash": sha256_hex([]),
                           "explanations": [{"narrative": "original"}], "evaluation_status": "NEEDS_REVIEW"}}
        self.ev["result_hash"] = evaluation_content_hash(self.ev)
        self.record = {"evaluation_id": "e1", "integrity_schema": "xai-result-v3", "result_hash": self.ev["result_hash"],
                       "evidence_hash": self.ev["xai"]["evidence_hash"]}

    def test_original_content_verifies(self):
        self.assertTrue(check_evaluation_content(self.ev, self.record)["valid"])

    def test_changed_narrative_or_facts_fail_even_if_local_hash_is_rewritten(self):
        self.ev["xai"]["explanations"][0]["narrative"] = "alterado"
        self.ev["result_hash"] = evaluation_content_hash(self.ev)
        self.assertFalse(check_evaluation_content(self.ev, self.record)["valid"])

    def test_human_review_does_not_invalidate_original_explanation(self):
        self.ev.update(status="COMPLETED", review_status="CONFIRMED")
        self.assertTrue(check_evaluation_content(self.ev, self.record)["valid"])

    def test_changed_summary_cannot_pass_content_verification(self):
        self.ev["summary"]["health"] = 100
        self.assertFalse(check_evaluation_content(self.ev, self.record)["valid"])

    def test_downgrading_schema_cannot_skip_verification(self):
        self.ev["xai"].pop("integrity_schema")
        self.assertFalse(check_evaluation_content(self.ev, self.record)["valid"])

    def test_legacy_record_is_explicitly_unverifiable(self):
        self.record.pop("integrity_schema")
        self.assertEqual(check_evaluation_content(self.ev, self.record)["status"], "LEGACY_UNVERIFIABLE")

    def test_changed_added_and_removed_document_are_detected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "doc.txt"
            path.write_text("original", encoding="utf-8")
            manifest = [{"file": path.name, "sha256": sha256_hex("original")}]
            self.assertTrue(check_document_sources(manifest, [path])["unchanged"])
            path.write_text("alterado", encoding="utf-8")
            self.assertFalse(check_document_sources(manifest, [path])["unchanged"])
            self.assertFalse(check_document_sources(manifest, [])["unchanged"])
            self.assertFalse(check_document_sources([], [path])["unchanged"])


class RuleEngineRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # El módulo de composición requiere configuración; los tests no abren conexiones.
        defaults = {"DATABASE_URL": "sqlite://", "OIDC_ISSUER": "http://test/realm", "OIDC_INTERNAL_BASE": "http://test/realm",
                    "OIDC_CLIENT_SECRET": "test" * 10, "CASE_PSEUDONYM_KEY": "test" * 10, "OPEN_DATA_PSEUDONYM_KEY": "test" * 10}
        with patch.dict(os.environ, {k: v for k, v in defaults.items() if k not in os.environ}):
            import main
            cls.main = main

    def setUp(self):
        self.kb = {"actos": [{"id": "start", "keywords": ["INICIO"]}, {"id": "end", "keywords": ["CONTESTACION"]}],
                   "procedimientos": [{"id": "SUMARIO", "flujo": "141"}],
                   "reglas": [{"id": "r1", "nombre": "Término", "articulo": "Art. 146", "texto_norma": "cinco días",
                               "acto_desde": "start", "acto_hasta": "end", "termino_dias": 5, "procedimientos": ["SUMARIO"]}]}
        self.case = {"cabecera": {"Tipo Accion": "SUMARIO"}, "actividades": [
            {"FechaProvidencia": "2022-02-02 10:00:00", "NombreProvidencia": "INICIO", "Secuencia": 1},
            {"FechaProvidencia": "2022-02-09 10:00:00", "NombreProvidencia": "CONTESTACION", "Secuencia": 2}]}

    def result(self):
        with patch.object(self.main, "load_kb", return_value=self.kb), patch.object(self.main, "load_adapt_cfg", return_value={}), patch.object(self.main, "_feriados_set", return_value=set()):
            return self.main.razonar_expediente(self.case)["resultados"][0]

    def test_negated_event_is_not_used_by_actual_engine(self):
        self.case["actividades"][1]["NombreProvidencia"] = "POR FALTA DE CONTESTACION"
        result = self.result()
        self.assertEqual(result["estado"], "NO_EVALUABLE")
        self.assertEqual(result["not_evaluable_reason"], "MISSING_EVENTS")

    def test_rule_retains_exact_sources_and_thresholds(self):
        result = self.result()
        self.assertEqual(result["source_facts"]["to"]["seq"], 2)
        self.assertEqual(result["source_facts"]["to"]["date"], "2022-02-09T10:00:00")
        self.assertEqual(result["effective_rule"]["termino_dias"], 5)
        self.assertIn("thresholds", result)

    def test_invalid_chronology_is_distinct_from_missing_event(self):
        self.case["actividades"][1]["FechaProvidencia"] = "2022-02-01 10:00:00"
        result = self.result()
        self.assertEqual(result["not_evaluable_reason"], "INVALID_CHRONOLOGY")
        self.assertTrue(all(result["source_facts"].values()))

    def test_historical_term_is_retained_in_explanation_input(self):
        self.kb["reglas"][0]["historial"] = [{"vigencia_desde": "2020-01-01", "vigencia_hasta": "2023-01-01", "termino_dias": 3}]
        result = self.result()
        self.assertEqual(result["effective_rule"]["termino_dias"], 3)
        self.assertEqual(result["effective_rule"]["_version_vigente_desde"], "2020-01-01")


if __name__ == "__main__":
    unittest.main()
