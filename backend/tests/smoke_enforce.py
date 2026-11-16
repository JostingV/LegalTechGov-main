"""Comprueba la denegación por defecto del gateway en modo enforce."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["ZERO_TRUST_MODE"] = "enforce"
os.environ["ZERO_TRUST_SECRET"] = "test-only-zero-trust-secret-with-at-least-32-characters"
os.environ["ZERO_TRUST_DEMO_TOKENS"] = "0"

from fastapi.testclient import TestClient

import main


client = TestClient(main.app)

unauthenticated = client.get("/api/cogep/kb")
assert unauthenticated.status_code == 401, unauthenticated.text

read_token = main.SECURITY.issue_demo_token(scopes=["workflow:read"], cases=["*"])
authorized = client.get("/api/cogep/kb", headers={"Authorization": "Bearer " + read_token})
assert authorized.status_code == 200, authorized.text

wrong_scope_token = main.SECURITY.issue_demo_token(scopes=["opendata:read"], cases=["*"])
forbidden = client.get("/api/cogep/kb", headers={"Authorization": "Bearer " + wrong_scope_token})
assert forbidden.status_code == 403, forbidden.text

print(
    {
        "ok": True,
        "unauthenticated": unauthenticated.status_code,
        "authorized": authorized.status_code,
        "wrong_scope": forbidden.status_code,
        "mode": main.SECURITY.mode,
    }
)
