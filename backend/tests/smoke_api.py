"""Prueba rápida de la integración contra una instancia HTTP en ejecución."""

import json
import os
import urllib.request


BASE = os.getenv("SMOKE_BASE_URL", "http://127.0.0.1:8080")


def request(path, *, method="GET", payload=None, token=""):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


health = request("/api/health")
status = request("/api/integration/status")
token_response = request("/api/security/demo-token", method="POST", payload={})
token = token_response["access_token"]
security = request("/api/security/context", token=token)

files_payload = request("/api/expedientes", token=token)
files = files_payload.get("files", files_payload if isinstance(files_payload, list) else [])
if not files:
    raise RuntimeError("No hay expedientes disponibles para la prueba")
first = files[0]
case_file = first.get("file") if isinstance(first, dict) else first

judgement = request(f"/api/cogep/juicio?file={case_file}", token=token)
ledger = request(f"/api/ledger?file={case_file}", token=token)
open_data = request(f"/api/v1/opendata?file={case_file}", token=token)
integrated = request(f"/api/integration/evaluation?file={case_file}", token=token)

assert health["integration"] == "module06-plan-tic-v1"
assert status["capabilities"]["xai"]["status"] == "IMPLEMENTED"
assert security["identity"]["authenticated"] is True
assert judgement["xai"]["deterministic"] is True
assert len(ledger["merkle_root"]) == 64 and ledger["valido"] is True
assert str(open_data.get("schema:identifier", "")).startswith("case-")
assert str(first.get("juicio", "") if isinstance(first, dict) else "") not in json.dumps(open_data)
assert integrated["integrity"]["valid"] is True
assert integrated["zero_trust"]["identity"]["authenticated"] is True

print(
    json.dumps(
        {
            "ok": True,
            "case_file": case_file,
            "xai_rules": len(judgement["xai"]["trace"]),
            "ledger_blocks": ledger["longitud"],
            "merkle_root": ledger["merkle_root"],
            "open_data_id": open_data["schema:identifier"],
            "zero_trust_subject": security["identity"]["subject"],
        },
        ensure_ascii=False,
        indent=2,
    )
)
