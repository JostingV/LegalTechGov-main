"""Comprobación local de las causas solicitadas, sin imprimir datos personales."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key, value in {"DATABASE_URL": "sqlite://", "OIDC_ISSUER": "http://test/realm",
                   "OIDC_INTERNAL_BASE": "http://test/realm", "OIDC_CLIENT_SECRET": "test" * 10,
                   "CASE_PSEUDONYM_KEY": "test" * 10, "OPEN_DATA_PSEUDONYM_KEY": "test" * 10}.items():
    os.environ.setdefault(key, value)

import main

for number in sys.argv[1:]:
    case = main.get_expediente(file=number + ".json")
    if "error" in case or case.get("flujo") != "141":
        raise RuntimeError("Causa no disponible en el flujo 141: " + number)
    steps = case.get("pasos") or []
    if any(str(a.get("FechaProvidencia") or "").startswith(("1899-", "1900-")) for a in steps):
        raise RuntimeError("Fecha de origen no resuelta: " + number)
    if any(main._parse_dt_str(a.get("FechaProvidencia")) is None for a in steps):
        raise RuntimeError("Fecha no reconocida: " + number)
    print(json.dumps({"case": number, "flow": case["flujo"], "activities": len(steps),
                      "nodes": len(case.get("nodeRefs") or []),
                      "first_date": steps[0]["FechaProvidencia"][:10] if steps else None}))
