"""OCR previo de las causas: `python -m pilot.xai.harness.precompute <causa> [<causa> …]`.

Lee cada PDF una vez (los duplicados por hash se omiten), reconoce con Tesseract las páginas
escaneadas y guarda el texto en la caché del harness. Las consultas a la API reutilizan esa
caché, de modo que el análisis completo con OCR no bloquea la interfaz.
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from pathlib import Path

from .documents import read_pages


def main(argv: list[str]) -> int:
    cases_dir = Path(os.environ.get("HARNESS_CASES_DIR", "/data/LegalCase"))
    cache_dir = cases_dir / ".harness_cache" / "ocr"
    for case in argv or sorted(p.name for p in cases_dir.iterdir() if p.is_dir() and not p.name.startswith(".")):
        folder = cases_dir / case
        if not folder.is_dir():
            print(f"{case}: sin carpeta de documentos", flush=True)
            continue
        seen: set[str] = set()
        started = time.time()
        pages = ocr = 0
        for pdf in sorted(folder.glob("*.pdf")):
            digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            state = read_pages(pdf, cache_dir=cache_dir, ocr=True)
            n_ocr = sum(1 for s in state.get("sources", []) if s == "ocr")
            pages += state.get("total_pages", 0)
            ocr += n_ocr
            print(f"{case}: {pdf.name[:70]} · {state.get('total_pages', 0)} pág. · OCR {n_ocr}", flush=True)
        print(f"{case}: {len(seen)} documentos únicos, {pages} páginas, {ocr} con OCR, {time.time() - started:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
