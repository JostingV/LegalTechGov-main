"""Reglas de dependencia de la arquitectura hexagonal (docs/ARQUITECTURA_PILOTO.md, «Estructura del código»).

Se comprueban leyendo las importaciones del código, sin ejecutarlo:
  · el dominio no importa aplicación, adaptadores, composición ni bibliotecas de E/S (web, base de datos, API);
  · la aplicación del Harness XAI no conoce a sus redactores (API de Anthropic o simulado): los recibe por el puerto;
  · un adaptador HTTP no se importa desde otro módulo: solo main.py incluye los routers;
  · la composición solo la usan main.py, los adaptadores HTTP y otras composiciones;
  · toda importación del paquete apunta a un módulo y a un nombre que existen, también las que están dentro de
    una función (esas solo fallarían al llamar a la ruta que las usa).
"""

import ast
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
PAQUETE = RAIZ / "legaltechgov"
E_S = ("fastapi", "starlette", "sqlalchemy", "httpx", "anthropic", "pypdf", "pytesseract", "jwt", "urllib.request")
# Lo que el dominio sí puede usar fuera de su módulo: el núcleo compartido de huellas y el dominio de otros módulos.
DOMINIO_PERMITIDO = ("legaltechgov.compartido.huellas",)


def _modulo(ruta: Path) -> str:
    partes = ruta.relative_to(RAIZ).with_suffix("").parts
    return ".".join(partes[:-1] if partes[-1] == "__init__" else partes)


def _importaciones(ruta: Path) -> list[str]:
    """Módulos importados (también dentro de funciones); para «from m import x» se cuenta «m.x»."""
    out = []
    for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
        if isinstance(nodo, ast.Import):
            out += [a.name for a in nodo.names]
        elif isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0:
            out += [f"{nodo.module}.{a.name}" for a in nodo.names]
    return out


def _capa(modulo: str) -> tuple[str, str]:
    """legaltechgov.modulos.<módulo>.<capa>… → (módulo, capa)."""
    p = modulo.split(".")
    if len(p) >= 3 and p[1] == "modulos":
        return p[2], (p[3] if len(p) > 3 else "")
    return "", p[1] if len(p) > 1 else ""


def _nombres(ruta: Path) -> set[str]:
    """Nombres que un módulo define o importa en su nivel superior (también dentro de if/try)."""
    nombres: set[str] = set()

    def recorrer(cuerpo):
        for nodo in cuerpo:
            if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                nombres.add(nodo.name)
            elif isinstance(nodo, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                objetivos = nodo.targets if isinstance(nodo, ast.Assign) else [nodo.target]
                nombres.update(n.id for t in objetivos for n in ast.walk(t) if isinstance(n, ast.Name))
            elif isinstance(nodo, (ast.Import, ast.ImportFrom)):
                nombres.update(a.asname or a.name.split(".")[0] for a in nodo.names)
            elif isinstance(nodo, (ast.If, ast.Try)):
                recorrer(nodo.body + nodo.orelse + getattr(nodo, "finalbody", [])
                         + [n for h in getattr(nodo, "handlers", []) for n in h.body])

    recorrer(ast.parse(ruta.read_text(encoding="utf-8")).body)
    return nombres


ARCHIVOS = {_modulo(r): r for r in sorted(PAQUETE.rglob("*.py"))}


class ReglasDeDependenciaTest(unittest.TestCase):
    def test_el_dominio_no_depende_de_capas_externas(self):
        faltas = []
        for modulo, ruta in ARCHIVOS.items():
            _, capa = _capa(modulo)
            if capa != "dominio":
                continue
            for imp in _importaciones(ruta):
                if any(imp == lib or imp.startswith(lib + ".") for lib in E_S):
                    faltas.append(f"{modulo} → {imp}")
                elif imp.startswith("legaltechgov.") and not imp.startswith(DOMINIO_PERMITIDO):
                    m, c = _capa(imp)
                    if not m or c not in ("dominio", ""):
                        faltas.append(f"{modulo} → {imp}")
        self.assertEqual(faltas, [])

    def test_la_aplicacion_del_harness_recibe_el_redactor_por_el_puerto(self):
        prohibidos = tuple(f"legaltechgov.modulos.harness.adaptadores.{a}" for a in ("anthropic", "simulado", "redactores", "http"))
        faltas = [f"{m} → {i}" for m, r in ARCHIVOS.items() if _capa(m)[0] == "harness" and _capa(m)[1] in ("dominio", "aplicacion")
                  for i in _importaciones(r) if i.startswith(prohibidos) or i.split(".")[0] == "anthropic"]
        self.assertEqual(faltas, [])

    def test_solo_main_incluye_los_adaptadores_http(self):
        faltas = [f"{m} → {i}" for m, r in ARCHIVOS.items() for i in _importaciones(r)
                  if ".adaptadores.http" in i and not m.endswith(".adaptadores.http")]
        faltas += [f"{m} → {i}" for m, r in ARCHIVOS.items() if m.endswith(".adaptadores.http") for i in _importaciones(r)
                   if ".adaptadores.http" in i]
        self.assertEqual(faltas, [])

    def test_la_composicion_no_se_usa_desde_dentro(self):
        faltas = [f"{m} → {i}" for m, r in ARCHIVOS.items() for i in _importaciones(r)
                  if ".composicion" in i and _capa(m)[1] not in ("composicion", "adaptadores")]
        self.assertEqual(faltas, [])

    def test_ningun_modulo_importa_la_raiz_de_composicion(self):
        self.assertEqual([m for m, r in ARCHIVOS.items() if "main" in {i.split(".")[0] for i in _importaciones(r)}], [])

    def test_las_importaciones_internas_existen(self):
        nombres = {m: _nombres(r) for m, r in ARCHIVOS.items()}
        fuentes = [*ARCHIVOS.values(), RAIZ / "main.py", *sorted((RAIZ / "herramientas").glob("*.py")),
                   *sorted((RAIZ / "tests").glob("*.py"))]
        faltas = []
        for ruta in fuentes:
            sitio = ruta.relative_to(RAIZ).as_posix()
            for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
                if isinstance(nodo, ast.ImportFrom) and nodo.level:
                    faltas.append(f"{sitio}:{nodo.lineno} importación relativa")
                elif isinstance(nodo, ast.ImportFrom) and (nodo.module or "").split(".")[0] == "legaltechgov":
                    if nodo.module not in ARCHIVOS:
                        faltas.append(f"{sitio}:{nodo.lineno} {nodo.module}")
                        continue
                    faltas += [f"{sitio}:{nodo.lineno} {nodo.module}.{a.name}" for a in nodo.names
                               if a.name not in nombres[nodo.module] and f"{nodo.module}.{a.name}" not in ARCHIVOS]
                elif isinstance(nodo, ast.Import):
                    faltas += [f"{sitio}:{nodo.lineno} {a.name}" for a in nodo.names
                               if a.name.split(".")[0] == "legaltechgov" and a.name not in ARCHIVOS]
        self.assertEqual(faltas, [])


if __name__ == "__main__":
    unittest.main()
