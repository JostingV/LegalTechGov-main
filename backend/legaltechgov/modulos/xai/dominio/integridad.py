"""Compromiso verificable de resultados y explicación, independiente de la revisión posterior."""

import hashlib

from legaltechgov.compartido.huellas import sha256_hex


def check_document_sources(documents: list[dict], paths: list) -> dict:
    expected = {d["file"]: d.get("sha256") for d in documents}
    current = {}
    for path in paths:
        try:
            with path.open("rb") as stream:
                current[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError:
            current[path.name] = None
    changed = sorted(name for name in expected.keys() | current.keys()
                     if name not in expected or name not in current or not expected[name] or expected[name] != current[name])
    return {"unchanged": not changed, "changed_files": changed, "recorded": len(expected), "current": len(current)}


def evaluation_content_hash(evaluation: dict) -> str:
    return sha256_hex({k: evaluation.get(k) for k in (
        "case_ref", "process_code", "engine_version", "knowledge_hash", "input_hash", "case_source_root",
        "rule_results", "mapping", "xai", "summary",
    )})
