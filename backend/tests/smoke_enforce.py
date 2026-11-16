"""Prueba de modo enforce (compatibilidad con el nombre anterior).

Los casos 401/403 (sin token, token inválido, permiso faltante y causa no
asignada, incluidos los endpoints heredados) están en e2e_pilot.py:

    python backend/tests/e2e_pilot.py
"""

import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("e2e_pilot.py")), run_name="__main__")
