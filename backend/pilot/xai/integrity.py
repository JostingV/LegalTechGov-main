"""Compromiso verificable de resultados y explicación, independiente de la revisión posterior."""

from integration import sha256_hex
import hashlib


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


def check_evaluation_content(evaluation: dict, anchored_payload: dict) -> dict:
    if anchored_payload.get("integrity_schema") != "xai-result-v3":
        return {"supported": False, "valid": False, "checks": {}, "status": "LEGACY_UNVERIFIABLE"}
    xai = evaluation.get("xai") or {}
    computed = evaluation_content_hash(evaluation)
    checks = {
        "evaluation_id_matches": evaluation.get("evaluation_id") == anchored_payload.get("evaluation_id"),
        "result_matches_record": computed == anchored_payload.get("result_hash") == evaluation.get("result_hash"),
        "evidence_matches_hash": sha256_hex(xai.get("documents", [])) == xai.get("evidence_hash") == anchored_payload.get("evidence_hash"),
        "schema_matches": xai.get("integrity_schema") == anchored_payload.get("integrity_schema"),
    }
    return {"supported": True, "valid": all(checks.values()), "checks": checks,
            "status": "CONTENT_VERIFIED" if all(checks.values()) else "TAMPERED"}
