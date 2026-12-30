"""OCR previo de las causas: lee cada PDF una vez y deja su texto en la caché del Harness XAI.

No es una prueba unitaria: necesita los expedientes del piloto. Se ejecuta en el servicio ``app``,
desde la raíz del repositorio (sin causas, recorre todas las carpetas de LegalCase):

    docker compose run --rm --no-deps -v ./backend/herramientas:/app/herramientas:ro --entrypoint python app \\
        -m herramientas.ocr_previo 01333202200577

Los duplicados (mismo SHA-256) se leen una vez y las páginas escaneadas se reconocen con Tesseract. La caché
(LegalCase/.harness_cache/ocr) es la misma que usa la pantalla, así que el análisis con OCR deja de bloquearla.
(En Git Bash, anteponga MSYS_NO_PATHCONV=1.) Solo escribe en esa caché.
"""

from __future__ import annotations

import hashlib
import sys
import time

from legaltechgov.compartido.rutas import EXP_DIR
from legaltechgov.modulos.harness.adaptadores.pdf import read_pages


def main(argv: list[str]) -> int:
    cache_dir = EXP_DIR / ".harness_cache" / "ocr"
    for case in argv or sorted(p.name for p in EXP_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")):
        folder = EXP_DIR / case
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
