"""Caché en disco de las providencias generadas por el modelo.

Clave: causa, modo, punto del recorrido, actividad elegida, modelo, esfuerzo, versión de las
instrucciones y huella de los antecedentes (actuaciones y textos anteriores al punto). No entra la
fecha del día: volver mañana al mismo punto reutiliza la misma generación sin gastar tokens.

Cada entrada guarda la respuesta tal como llegó (con seudónimos) y la tabla para restaurarla, en
``LegalCase/.harness_cache/generaciones/`` (fuera del control de versiones, junto a las causas).

Un candado por clave hace que dos clics simultáneos produzcan una sola llamada: el segundo espera y
lee lo que guardó el primero. Los candados son del proceso: la aplicación corre con un solo proceso
de uvicorn (sin --workers).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any


_GUARDA = threading.Lock()
_CANDADOS: dict[str, threading.Lock] = {}
_CLAVE_RE = re.compile(r"^[0-9a-f]{64}$")


def huella(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


class Generaciones:
    def __init__(self, carpeta: Path):
        self.carpeta = Path(carpeta)

    @staticmethod
    def clave(**partes) -> str:
        return huella({"v": 1, **partes})

    def _ruta(self, clave: str) -> Path:
        if not _CLAVE_RE.match(clave or ""):
            raise ValueError("identificador de generación inválido")
        return self.carpeta / f"{clave}.json"

    def leer(self, clave: str) -> dict | None:
        try:
            ruta = self._ruta(clave)
        except ValueError:
            return None
        if not ruta.exists():
            return None
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def guardar(self, clave: str, valor: dict) -> None:
        ruta = self._ruta(clave)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(valor, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, ruta)                        # escritura atómica: nunca se lee un archivo a medias

    @contextmanager
    def candado(self, clave: str):
        with _GUARDA:
            lock = _CANDADOS.setdefault(clave, threading.Lock())
        with lock:
            yield
        with _GUARDA:
            if len(_CANDADOS) > 1024:
                for k in [k for k, v in _CANDADOS.items() if not v.locked()][:512]:
                    _CANDADOS.pop(k, None)
