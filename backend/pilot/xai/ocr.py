"""Lectura acotada por página; OCR local para páginas sin texto suficiente."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader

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


def evidence_pages(path: Path) -> tuple[list[str], str, dict]:
    """Conserva numeración y origen por página; limita recursos y declara omisiones."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if path.suffix.lower() == ".txt":
        all_pages = raw.decode("utf-8", errors="replace").split("\f")
        total = len(all_pages)
        pages = all_pages[:MAX_PAGES]
        return pages, digest, {"total_pages": total, "page_sources": ["native"] * len(pages),
                               "ocr_errors": {}, "truncated": total > MAX_PAGES}
    reader = PdfReader(io.BytesIO(raw))
    total = len(reader.pages)
    pages, sources, errors = [], [], {}
    with tempfile.TemporaryDirectory(prefix="ltg-ocr-") as tmp:
        for i in range(min(total, MAX_PAGES)):
            text = reader.pages[i].extract_text() or ""
            source = "native"
            if len(text.strip()) < MIN_TEXT_CHARS:
                recognized, error = _ocr_page(path, i + 1, Path(tmp))
                if error:
                    errors[str(i + 1)] = error
                if len(recognized.strip()) > len(text.strip()):
                    text, source = recognized, "ocr"
                elif not text.strip():
                    source = "empty"
            pages.append(text)
            sources.append(source)
    return pages, digest, {"total_pages": total, "page_sources": sources, "ocr_errors": errors,
                           "truncated": total > MAX_PAGES}
