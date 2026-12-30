"""Lectura del texto de un PDF por página (pypdf) y su huella."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def pdf_pages(raw: bytes, max_pages: int = 400) -> list[str]:
    """Texto de cada página (índice 0 = página 1). Lista vacía si no hay capa de texto."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    return [(page.extract_text() or "") for page in reader.pages[:max_pages]]


def document_pages(path: Path) -> tuple[list[str], str]:
    raw = path.read_bytes()
    if path.suffix.lower() == ".txt":
        pages = raw.decode("utf-8", errors="replace").split("\f")
    else:
        pages = pdf_pages(raw)
    return pages, sha256_bytes(raw)
