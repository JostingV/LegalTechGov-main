"""Auditoría de solo lectura del corpus local, sin imprimir datos personales.

docker compose run --rm --no-deps -v ./backend:/app:ro app python herramientas/audit_xai_corpus.py
"""

import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: F401  (raíz de composición: configura los puertos del orquestador)
from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.causas.adaptadores.repositorio import read_case_file
from legaltechgov.modulos.workflow.aplicacion.agentes import EvaluationContext
from legaltechgov.modulos.workflow.aplicacion.orquestador import run_pipeline
from legaltechgov.modulos.xai.aplicacion.explicacion import summarize
from legaltechgov.modulos.xai.dominio.integridad import evaluation_content_hash


def _result_hash(ctx):
    return evaluation_content_hash({"case_ref": ctx.case_ref, "process_code": ctx.process_code, "knowledge_hash": ctx.knowledge_hash,
                                    "input_hash": ctx.input_hash, "case_source_root": ctx.case_source_root,
                                    "rule_results": ctx.rule_results, "mapping": ctx.mapping, "xai": ctx.xai})



def audit():
    explanations, documents, failures = [], [], []
    count, deterministic = 0, True
    for path in sorted(EXP_DIR.glob("*.json")):
        raw = read_case_file(path)
        ctx = EvaluationContext(case_ref="audit-local", process_code="141", raw_case=raw)
        try:
            run_pipeline(ctx)
            count += 1
            explanations.extend(ctx.xai["explanations"])
            documents.extend(ctx.documents)
            if ctx.documents:
                again = EvaluationContext(case_ref="audit-local", process_code="141", raw_case=raw)
                run_pipeline(again)
                deterministic &= _result_hash(ctx) == _result_hash(again)
        except Exception as exc:
            failures.append(type(exc).__name__)
    metrics = summarize(explanations, documents)
    faithful = metrics["rules_with_reproducible_calculation"] == metrics["rules_evaluated"]
    covered = metrics["rules_with_norm_text"] == metrics["rules"] and metrics["rules"] > 0
    report = {"cases": count, "failures": failures, "deterministic_for_document_cases": deterministic,
              "all_evaluated_calculations_reproduced": faithful, "all_rule_references_resolved": covered, "metrics": metrics,
              "interpretation": "Cobertura técnica del corpus local; no mide exactitud jurídica."}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return not failures and deterministic and faithful and covered


if __name__ == "__main__":
    raise SystemExit(0 if audit() else 1)
