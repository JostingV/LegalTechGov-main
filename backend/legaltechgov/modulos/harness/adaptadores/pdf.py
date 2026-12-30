"""Lectura de los PDF de una causa página por página: texto nativo u OCR con Tesseract, en caché por hash."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from legaltechgov.modulos.xai.adaptadores.ocr import MIN_TEXT_CHARS, OCR_DPI, _ocr_page, ocr_engine


CACHE_VERSION = 1


MAX_PAGES = 200


OCR_WORKERS = max(1, min(6, (os.cpu_count() or 2) // 2))


def _cache_path(cache_dir: Path | None, digest: str) -> Path | None:
    return (cache_dir / f"{digest}.json") if cache_dir else None


def read_pages(path: Path, *, cache_dir: Path | None = None, ocr: bool = True,
               ocr_runner: Callable[[Path, int, Path], tuple[str, str | None]] = _ocr_page) -> dict:
    """Texto por página con su origen (``native``/``ocr``/``empty``/``pending``) y caché por hash."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cached = _cache_path(cache_dir, digest)
    state = None
    if cached and cached.exists():
        try:
            state = json.loads(cached.read_text(encoding="utf-8"))
            if state.get("version") != CACHE_VERSION:
                state = None
        except (OSError, ValueError):
            state = None
    if state is None:
        if path.suffix.lower() == ".txt":
            pages = raw.decode("utf-8", errors="replace").split("\f")
            state = {"pages": pages, "sources": ["native"] * len(pages), "total_pages": len(pages)}
        else:
            from pypdf import PdfReader
            try:
                reader = PdfReader(io.BytesIO(raw))
                total = len(reader.pages)
                pages = [(reader.pages[i].extract_text() or "") for i in range(min(total, MAX_PAGES))]
            except Exception as exc:  # PDF dañado o cifrado: se declara, no se adivina
                return {"sha256": digest, "pages": [], "sources": [], "total_pages": 0, "ocr_errors": {},
                        "error": f"PDF ilegible: {type(exc).__name__}", "bytes": len(raw)}
            sources = ["native" if len(p.strip()) >= MIN_TEXT_CHARS else "pending" for p in pages]
            state = {"pages": pages, "sources": sources, "total_pages": total}
        state.update(version=CACHE_VERSION, ocr_errors={})
    pending = [i for i, s in enumerate(state["sources"]) if s == "pending"]
    if ocr and pending and path.suffix.lower() == ".pdf":
        def work(i: int) -> tuple[int, str, str | None]:
            with tempfile.TemporaryDirectory(prefix="ltg-harness-ocr-") as tmp:
                text, error = ocr_runner(path, i + 1, Path(tmp))
            return i, text, error
        with ThreadPoolExecutor(max_workers=OCR_WORKERS) as pool:
            for i, text, error in pool.map(work, pending):
                native = state["pages"][i]
                if error:
                    state["ocr_errors"][str(i + 1)] = error
                    state["sources"][i] = "empty" if not native.strip() else "native"
                elif len(text.strip()) > len(native.strip()):
                    state["pages"][i], state["sources"][i] = text, "ocr"
                else:
                    state["sources"][i] = "empty" if not native.strip() else "native"
        state["ocr_engine"] = {**ocr_engine(), "dpi": OCR_DPI}
    if cached and (pending or not cached.exists()):
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return {"sha256": digest, "bytes": len(raw), **state}
