"""Ejecuta la evaluación local sin persistir ni imprimir texto o datos personales."""
import collections
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key, value in {"DATABASE_URL": "sqlite://", "OIDC_ISSUER": "http://test/realm",
                   "OIDC_INTERNAL_BASE": "http://test/realm", "OIDC_CLIENT_SECRET": "test" * 10,
                   "CASE_PSEUDONYM_KEY": "test" * 10, "OPEN_DATA_PSEUDONYM_KEY": "test" * 10}.items():
    os.environ.setdefault(key, value)

import main  # configura los puertos sin abrir conexiones
from pilot.expediente.source import read_case_file
from pilot.workflow.agents import EvaluationContext
from pilot.workflow.orchestrator import run_pipeline

raw = read_case_file(main.EXP_DIR / (sys.argv[1] + ".json"))
ctx = EvaluationContext(case_ref="probe-local", process_code="141", raw_case=raw)
trace = run_pipeline(ctx)
print(json.dumps({"status": ctx.status, "review_required": ctx.human_review_required,
                  "documents": len(ctx.documents),
                  "document_statuses": dict(collections.Counter(d["status"] for d in ctx.documents)),
                  "pages_with_ocr": sum(len(d.get("ocr_pages", [])) for d in ctx.documents),
                  "pages_without_sufficient_text": sum(len(d.get("empty_pages", [])) for d in ctx.documents),
                  "pages_with_ocr_errors": sum(len(d.get("ocr_errors", {})) for d in ctx.documents),
                  "extracted_facts": sum(len(d.get("facts", [])) for d in ctx.documents),
                  "rules": len(ctx.rule_results),
                  "evaluated_rules": sum(r.get("estado") != "NO_EVALUABLE" for r in ctx.rule_results),
                  "trace": [{"agent": t["agent"], "outcome": t["outcome"], "duration_ms": t["duration_ms"]} for t in trace]}))
