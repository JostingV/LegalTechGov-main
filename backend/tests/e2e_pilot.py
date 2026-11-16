"""Prueba de punta a punta del piloto contra el stack en ejecución (docker compose).

Cubre los escenarios de la semana 9:
  Zero Trust ... 401 sin token / token inválido, 403 por permiso, 403 por causa no
                 asignada (también en endpoints heredados y en el cuerpo del chat).
  WorkFlows ...  evaluación con el orquestador de agentes, idempotencia, revisión
                 humana con separación de funciones.
  Blockchain ... cierre de lote Merkle, anclaje en Besu, prueba de inclusión y
                 verificación contra la raíz leída de la cadena.
  Auditoría ...  bitácora encadenada válida y legible solo por el auditor.

Uso (desde la raíz del repositorio, con el stack levantado):
    python backend/tests/e2e_pilot.py
Variables opcionales: LTG_BASE_URL, LTG_IDP_URL.
Las credenciales de prueba se leen de .env y del realm de Keycloak (entorno local).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _dotenv() -> dict[str, str]:
    values = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


ENV = _dotenv()
BASE = os.getenv("LTG_BASE_URL", f"http://localhost:{ENV.get('LTG_PORT', '8082')}")
IDP = os.getenv("LTG_IDP_URL", f"http://localhost:{ENV.get('KEYCLOAK_PORT', '8180')}/realms/legaltechgov")
REALM = json.loads((ROOT / "infrastructure/keycloak/realm-legaltechgov.json").read_text(encoding="utf-8"))
PASSWORDS = {u["username"]: u["credentials"][0]["value"] for u in REALM["users"]}

RESULTS: list[tuple[str, bool, str]] = []
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def check(name: str, condition: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(condition), detail))
    print(f"[{'OK ' if condition else 'FALLA'}] {name}" + (f" — {detail}" if detail and not condition else ""))
    return bool(condition)


def token_for(username: str) -> str:
    data = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "client_id": "legaltech-tests",
            "client_secret": ENV["LTG_TESTS_CLIENT_SECRET"],
            "username": username,
            "password": PASSWORDS[username],
            "scope": "openid",
        }
    ).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{IDP}/protocol/openid-connect/token", data=data), timeout=15) as r:
        return json.loads(r.read())["access_token"]


def call(method: str, path: str, token: str = "", body=None, headers=None) -> tuple[int, dict]:
    hdrs = {"Accept": "application/json", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return exc.code, {"raw": raw[:200].decode(errors="replace")}


def main() -> int:
    # ── Zero Trust: denegación por defecto ───────────────────────────────
    status, _ = call("GET", "/api/v1/cases")
    check("ZT-01 sin token en API v1 → 401", status == 401, str(status))
    status, _ = call("GET", "/api/expedientes")
    check("ZT-02 sin token en endpoint heredado → 401", status == 401, str(status))
    status, _ = call("POST", "/api/adaptativo/kb-cambio", body={})
    check("ZT-03 sin token, escritura de reglas COGEP → 401", status == 401, str(status))
    status, _ = call("GET", "/api/v1/cases", token="eyJhbGciOiJSUzI1NiJ9.e30.firma-falsa")
    check("ZT-04 token inválido → 401", status == 401, str(status))
    status, _ = call("POST", "/api/security/demo-token", body={"roles": ["admin"]})
    check("ZT-05 emisión de tokens locales retirada (no 200)", status in (401, 410), str(status))
    status, health = call("GET", "/api/health")
    check("ZT-06 health público y en modo enforce", status == 200 and health.get("zero_trust_mode") == "enforce")

    juez, revisor, investigador, auditor = (
        token_for("juez.demo"), token_for("revisor.demo"), token_for("investigador.demo"), token_for("auditor.demo")
    )

    # ── Causas asignadas y saneadas ──────────────────────────────────────
    status, cases = call("GET", "/api/v1/cases", juez)
    juez_refs = {c["case_ref"] for c in cases.get("items", [])}
    check("CASE-01 el juez ve solo sus causas asignadas (12 del proceso 141)",
          status == 200 and len(juez_refs) == 12 and all(c["process_code"] == "141" for c in cases["items"]),
          f"{status} {len(juez_refs)}")
    target = sorted(cases["items"], key=lambda c: -c["activity_count"])[0]
    status, detail = call("GET", f"/api/v1/cases/{target['case_ref']}", juez)
    check("CASE-02 detalle sin datos personales de funcionarios (Login)",
          status == 200 and detail.get("steps") and all("Login" not in s for s in detail["steps"]), str(status))

    status, all_cases = call("GET", "/api/v1/cases", investigador)
    foreign = next((c for c in all_cases.get("items", []) if c["case_ref"] not in juez_refs), None)
    check("CASE-03 el investigador ve todas las causas", status == 200 and foreign is not None)

    # ── Autorización por causa (BOLA) ───────────────────────────────────
    status, body = call("GET", f"/api/v1/cases/{foreign['case_ref']}", juez)
    check("ZT-07 causa no asignada (API v1) → 403", status == 403 and body.get("code") == "case_not_assigned", str(status))
    status, _ = call("POST", "/api/v1/workflow-evaluations", juez, {"case_ref": foreign["case_ref"]})
    check("ZT-08 evaluar causa no asignada → 403", status == 403, str(status))
    status, _ = call("GET", f"/api/expediente?file={urllib.parse.quote(foreign['legacy_file'])}", juez)
    check("ZT-09 causa no asignada (endpoint heredado) → 403", status == 403, str(status))
    status, _ = call("POST", "/api/cogep/chat", juez, {"file": foreign["legacy_file"], "question": "estado"},
                     headers={"Origin": BASE})
    check("ZT-10 causa no asignada en el cuerpo del chat → 403", status == 403, str(status))
    status, legacy_list = call("GET", "/api/expedientes", juez)
    check("ZT-11 listado heredado filtrado por asignación", status == 200 and len(legacy_list.get("files", [])) == 12,
          str(len(legacy_list.get("files", []))))
    status, _ = call("POST", "/api/adaptativo/kb-cambio", juez, {})
    check("ZT-12 juez no puede modificar reglas COGEP → 403", status == 403, str(status))
    status, _ = call("GET", "/api/v1/audit/access-log", juez)
    check("ZT-13 juez no puede leer la auditoría → 403", status == 403, str(status))

    # ── Evaluación con agentes ───────────────────────────────────────────
    key = str(uuid.uuid4())
    status, ev = call("POST", "/api/v1/workflow-evaluations", juez,
                      {"case_ref": target["case_ref"], "purpose": "JUDICIAL_SUPPORT"}, {"Idempotency-Key": key})
    ok = check("WF-01 evaluación creada (201)", status == 201, json.dumps(ev)[:300])
    if not ok:
        return summary()
    agents = [s["agent"] for s in ev["agent_trace"]]
    check("WF-02 traza de 5 agentes en orden fijo",
          agents == ["expediente-ingestion", "act-mapping", "cogep-rules", "xai-explanation", "integrity-registration"],
          str(agents))
    check("WF-03 estado válido y autoridad humana",
          ev["status"] in {"NEEDS_REVIEW", "COMPLETED", "NOT_EVALUABLE"}
          and ev["summary"]["decision_authority"] == "HUMAN_ONLY", ev["status"])
    traces = ev["xai"].get("trace", [])
    check("WF-04 XAI: regla, norma, hechos, cálculo y referencias a actuaciones",
          traces and all({"rule_id", "legal_basis", "facts", "calculation", "evidence_refs"} <= set(t) for t in traces))
    check("WF-05 sin datos personales en la respuesta", "Login" not in json.dumps(ev))
    status, replay = call("POST", "/api/v1/workflow-evaluations", juez,
                          {"case_ref": target["case_ref"], "purpose": "JUDICIAL_SUPPORT"}, {"Idempotency-Key": key})
    check("WF-06 idempotencia: misma clave → misma evaluación",
          status == 201 and replay["evaluation_id"] == ev["evaluation_id"] and replay.get("idempotent_replay"))
    status, again = call("POST", "/api/v1/workflow-evaluations", juez, {"case_ref": target["case_ref"]})
    check("WF-07 reproducibilidad: misma entrada y conocimiento → mismo result_hash",
          status == 201 and again["result_hash"] == ev["result_hash"] and again["evaluation_id"] != ev["evaluation_id"])

    # ── Revisión humana ──────────────────────────────────────────────────
    path = f"/api/v1/workflow-evaluations/{ev['evaluation_id']}/reviews"
    status, _ = call("POST", path, juez, {"decision": "CONFIRMED"})
    check("REV-01 el juez no tiene rol de revisor → 403", status == 403, str(status))
    if ev["review_status"] == "PENDING":
        status, reviewed = call("POST", path, revisor, {"decision": "CONFIRMED", "comment": "Hallazgos verificados"})
        check("REV-02 revisión humana registrada", status == 201 and reviewed["review_status"] == "CONFIRMED", str(status))
        check("REV-03 la revisión genera su propio registro de integridad",
              bool(reviewed["reviews"] and reviewed["reviews"][0]["integrity_record_id"]))
        status, _ = call("POST", path, revisor, {"decision": "REJECTED"})
        check("REV-04 no se puede revisar dos veces → 409", status == 409, str(status))

    # ── Anclaje blockchain y verificación ───────────────────────────────
    status, anchored = call("POST", "/api/v1/integrity/anchor-batches", auditor)
    check("BC-01 lote Merkle cerrado y anclado en Besu",
          status == 200 and any(r.get("status") == "ANCHORED" for r in anchored.get("anchoring", []))
          or status == 200 and anchored.get("closed_batch") is None, json.dumps(anchored)[:300])
    record_id = ev["integrity_record_id"]
    status, proof = call("GET", f"/api/v1/integrity/records/{record_id}/proof", juez)
    check("BC-02 prueba de inclusión con transacción y bloque",
          status == 200 and proof.get("status") == "ANCHORED" and proof.get("tx_hash") and proof.get("block_number"),
          json.dumps(proof)[:300])
    status, verification = call("POST", f"/api/v1/integrity/records/{record_id}/verify", juez)
    check("BC-03 verificación contra la raíz leída de la cadena → VERIFIED",
          status == 200 and verification.get("status") == "VERIFIED", json.dumps(verification)[:300])
    status, integrity = call("GET", f"/api/v1/cases/{target['case_ref']}/integrity", juez)
    check("BC-04 el expediente no cambió desde la evaluación anclada → INTEGRO",
          status == 200 and integrity.get("verdict") == "INTEGRO", json.dumps(integrity)[:300])

    # ── Auditoría ────────────────────────────────────────────────────────
    status, log = call("GET", "/api/v1/audit/access-log?decision=deny&limit=200", auditor)
    reasons = {row["reason"] for row in log.get("items", [])}
    check("AUD-01 las denegaciones quedan registradas con su motivo",
          status == 200 and {"authentication_required", "case_not_assigned", "missing_permission"} <= reasons,
          str(reasons))
    status, chain = call("GET", "/api/v1/audit/verify", auditor)
    check("AUD-02 la bitácora hash-encadenada es íntegra", status == 200 and chain.get("valid"), json.dumps(chain)[:200])
    return summary()


def summary() -> int:
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} verificaciones correctas")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
