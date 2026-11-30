"""Prueba local y de solo lectura: imprime métricas, no el contenido de la causa."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot.xai.extraction import extract_document

path = Path(sys.argv[1])
doc = extract_document(path, acts=[], index=None, case_number="")
print(json.dumps({"status": doc["status"], "pages_processed": doc.get("pages"),
                  "total_pages": doc.get("total_pages"), "ocr_pages": len(doc.get("ocr_pages", [])),
                  "empty_pages": len(doc.get("empty_pages", [])), "ocr_errors": doc.get("ocr_errors", {}),
                  "ocr_engine": doc.get("ocr_engine"),
                  "characters": doc.get("chars", 0), "facts": len(doc.get("facts", [])),
                  "verified_facts": sum(bool(f.get("literal_verified")) for f in doc.get("facts", []))}))
