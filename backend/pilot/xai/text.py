"""Utilidades de texto: lectura de PDF por página, normalización y tokenización."""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from pathlib import Path

STOPWORDS = frozenset(
    """a al ante bajo con contra de del desde durante en entre hacia hasta mediante para por
    segun sin sobre tras el la los las lo un una unos unas y o u e ni que se su sus le les es
    son sera seran ser como cuando donde cual cuales quien este esta estos estas ese esa esos
    esas no si ya mas muy tambien caso dicha dicho dichos dichas misma mismo podra podran
    debe deberan cada otro otra otros otras art articulo articulos numeral""".split()
)


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", strip_accents(text).lower()).strip()


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", strip_accents(text).lower())
    return [w for w in words if len(w) > 2 and w not in STOPWORDS]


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


def sentence_window(text: str, start: int, end: int, limit: int = 320) -> tuple[int, int]:
    """Amplía [start, end) a la oración que lo contiene, sin exceder ``limit`` caracteres."""
    left = max(text.rfind(". ", 0, start), text.rfind("\n\n", 0, start))
    left = 0 if left < 0 else left + 2
    right_candidates = [p for p in (text.find(". ", end), text.find("\n\n", end)) if p >= 0]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    if right - left > limit:
        half = (limit - (end - start)) // 2
        left = max(left, start - max(half, 0))
        right = min(right, end + max(half, 0))
    return left, right
