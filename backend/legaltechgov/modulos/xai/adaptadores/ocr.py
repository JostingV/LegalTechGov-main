"""Lectura acotada por página; OCR local para páginas sin texto suficiente."""
from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


MAX_PAGES = 200
MIN_TEXT_CHARS = 40
OCR_DPI = 200
OCR_TIMEOUT = 45


@lru_cache(maxsize=1)
def ocr_engine() -> dict:
    version = None
    try:
        result = subprocess.run(["tesseract", "--version"], check=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=5)
        version = result.stdout.decode("utf-8", errors="replace").splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return {"name": "Tesseract", "version": version, "language": "spa", "dpi": OCR_DPI}


def _ocr_page(path: Path, page: int, temp: Path) -> tuple[str, str | None]:
    """No envía documentos fuera del equipo ni modifica el archivo original."""
    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        return "", "OCR_UNAVAILABLE"
    image = temp / "page"
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    try:
        subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(OCR_DPI),
                        "-singlefile", "-png", str(path), str(image)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=OCR_TIMEOUT, env=env)
        result = subprocess.run(["tesseract", str(image.with_suffix('.png')), "stdout", "-l", "spa"],
                                check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=OCR_TIMEOUT, env=env)
        return result.stdout.decode("utf-8", errors="replace"), None
    except (OSError, subprocess.SubprocessError):
        return "", "OCR_FAILED"
    finally:
        image.with_suffix('.png').unlink(missing_ok=True)


def evidence_pages(path: Path, cache_dir: Path | None = None) -> tuple[list[str], str, dict]:
    """Conserva numeración y origen por página; limita recursos y declara omisiones.

    Delega en la lectura del Harness XAI: OCR en paralelo y, si se indica
    ``cache_dir``, caché por hash del archivo compartida con el Harness.
    """
    from legaltechgov.modulos.harness.adaptadores.pdf import read_pages
    reading = read_pages(path, cache_dir=cache_dir, ocr_runner=lambda p, n, t: _ocr_page(p, n, t))
    if reading.get("error"):
        raise ValueError(reading["error"])
    total = reading["total_pages"]
    return reading["pages"], reading["sha256"], {"total_pages": total, "page_sources": reading["sources"],
                                                  "ocr_errors": reading.get("ocr_errors", {}), "truncated": total > MAX_PAGES}
