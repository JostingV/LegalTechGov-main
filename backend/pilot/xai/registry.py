"""Registro de modelos y componentes de la IA de apoyo (RA-07: modelo y versión de cada inferencia)."""

from __future__ import annotations

from typing import Any

from . import XAI_VERSION
from .extraction import EXTRACTOR_ID, EXTRACTOR_VERSION
from .legal_index import LegalIndex


def model_registry(index: LegalIndex | None = None) -> list[dict[str, Any]]:
    from ..workflow.ports import PORTS, knowledge_fingerprint, implementation_fingerprint
    from ..workflow.mapping import MAPPER_VERSION

    return [
        {"component": "Motor de reglas COGEP", "id": PORTS.engine_version, "kind": "reglas deterministas",
         "decides": "Sí: cumplimiento de términos (resultado revisable por una persona)",
         "version_hash": knowledge_fingerprint(), "implementation_hash": implementation_fingerprint()},
        {"component": "Mapeo de actos", "id": MAPPER_VERSION, "kind": "palabras clave con negación y candidatos explícitos",
         "decides": "No: propone asociaciones revisables"},
        {"component": "Extractor documental", "id": f"{EXTRACTOR_ID}@{EXTRACTOR_VERSION}",
         "kind": "patrones explícitos + verificación literal", "decides": "No: solo extrae hechos con cita"},
        {"component": "OCR local", "id": "tesseract-spa", "kind": "reconocimiento de texto por página",
         "decides": "No: el texto reconocido requiere cotejo humano"},
        {"component": "Recuperador normativo (RAG)", "id": "bm25-cogep@2.1.0", "kind": "recuperación léxica BM25",
         "decides": "No: aporta el texto legal que fundamenta cada regla",
         "source": index.source if index else None, "source_hash": index.source_hash if index else None,
         "articles": len(index.articles) if index else 0},
        {"component": "Generador de explicaciones", "id": XAI_VERSION, "kind": "generación restringida por plantillas",
         "decides": "No: redacta solo con hechos verificados y texto recuperado"},
        {"component": "Modelo de lenguaje (LLM)", "id": None, "kind": "no utilizado",
         "decides": "No aplica: ningún LLM interviene en extracción, cálculo ni decisión"},
    ]
