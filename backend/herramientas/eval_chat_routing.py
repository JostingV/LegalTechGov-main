"""Evaluación del enrutamiento del Asistente COGEP sobre una causa real: acierto y latencia por conjunto.

No es una prueba unitaria (unittest no la descubre): necesita los expedientes del piloto. Se ejecuta en el
servicio ``app`` con las pruebas montadas, desde la raíz del repositorio:

    docker compose run --rm --no-deps -v ./backend/tests:/app/tests:ro -v ./backend/herramientas:/app/herramientas:ro \\
        --entrypoint python app -m herramientas.eval_chat_routing --causa 01333202200577

Para comparar con una versión anterior del asistente (por ejemplo, la cadena de «if» previa a las skills):

    git show 6ef2349:backend/pilot/cogep_chat.py > backend/herramientas/_chat_anterior.py
    ... -m herramientas.eval_chat_routing --comparar /app/herramientas/_chat_anterior.py

(En Git Bash, anteponga MSYS_NO_PATHCONV=1 para que no convierta las rutas /app. Los archivos «_*.py» de
esta carpeta están en .gitignore.) La versión anterior se llama con las dependencias que aceptaba entonces.
El script solo lee: no escribe en la base de datos ni en el expediente.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.util
import statistics
import sys
import time

from tests.chat_routing_cases import AJUSTE, PARAFRASIS, skill_of


CONJUNTOS = {"ajuste": AJUSTE, "parafrasis": PARAFRASIS}


def _deps(modulo, comp):
    campos = {f.name for f in dataclasses.fields(modulo.ChatDeps)}
    kw = dict(load_case=comp.cargar_causa, reason=comp.razonar_expediente, kb=comp.load_kb,
              match_act=lambda kb, n, t: comp.match_acto(kb, n, t), business_days=comp.business_days,
              harness=comp.harness, harness_deps=comp.harness_deps)
    if "verify_case" in campos:
        kw["verify_case"] = lambda f: None             # sin base de datos: la integridad no se consulta
    return modulo.ChatDeps(**kw)


def _cargar(ruta: str):
    spec = importlib.util.spec_from_file_location("chat_comparado", ruta)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def evaluar(nombre: str, modulo, deps, causa: str, casos, detalle: bool) -> dict:
    modulo.answer(deps, causa, "¿Qué actuación sigue?")    # calienta corpus, documentos y modelo
    tiempos, fallos = [], []
    for pregunta, esperada in casos:
        t = time.perf_counter()
        obtenida = skill_of(modulo.answer(deps, causa, pregunta))
        tiempos.append(time.perf_counter() - t)
        if obtenida != esperada:
            fallos.append((pregunta, esperada, obtenida))
    ms = sorted(x * 1000 for x in tiempos)
    out = {"version": nombre, "acierto": len(casos) - len(fallos), "total": len(casos),
           "mediana_ms": round(statistics.median(ms)), "p95_ms": round(ms[int(len(ms) * 0.95) - 1]), "max_ms": round(ms[-1])}
    print(f"  [{nombre:9}] acierto {out['acierto']}/{out['total']} = {out['acierto'] / out['total']:.0%} · "
          f"mediana {out['mediana_ms']} ms · p95 {out['p95_ms']} ms · máx {out['max_ms']} ms")
    if detalle:
        for pregunta, esperada, obtenida in fallos:
            print(f"      ✘ {pregunta}  → esperada {esperada}, obtenida {obtenida}")
    return out


def main_cli(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--causa", default="01333202200577", help="número de la causa (sin .json)")
    ap.add_argument("--conjunto", choices=[*CONJUNTOS, "todos"], default="todos")
    ap.add_argument("--comparar", help="ruta a otra versión del asistente (asistente.py, o cogep_chat.py de un commit anterior) para medirla igual")
    ap.add_argument("-q", "--quiet", action="store_true", help="no listar las preguntas falladas")
    args = ap.parse_args(argv)

    from legaltechgov.modulos.cogep import composicion  # dependencias reales del piloto (expedientes, Harness, COGEP)
    from legaltechgov.modulos.cogep.aplicacion import asistente

    versiones = [("actual", asistente)] + ([("comparada", _cargar(args.comparar))] if args.comparar else [])
    causa = args.causa if args.causa.endswith(".json") else args.causa + ".json"
    for nombre_conjunto, casos in CONJUNTOS.items():
        if args.conjunto not in ("todos", nombre_conjunto):
            continue
        print(f"\nConjunto «{nombre_conjunto}» ({len(casos)} preguntas) · causa {causa[:-5]}")
        for nombre, modulo in versiones:
            evaluar(nombre, modulo, _deps(modulo, composicion), causa, casos, not args.quiet)
    return 0


if __name__ == "__main__":
    sys.exit(main_cli())
