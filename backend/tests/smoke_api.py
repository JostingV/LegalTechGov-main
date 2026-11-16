"""Prueba rápida del piloto (compatibilidad con el nombre anterior).

La versión anterior usaba tokens HS256 autoemitidos (/api/security/demo-token),
retirados en la semana 9 porque permitían emitir cualquier rol. La prueba vigente
usa identidades reales de Keycloak y cubre XAI, anclaje y Zero Trust:

    python backend/tests/e2e_pilot.py
"""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("e2e_pilot.py")), run_name="__main__")
