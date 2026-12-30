"""Vista previa de lo que el Harness XAI enviaría al modelo, sin enviarlo (cero tokens, cero costo).

No es una prueba unitaria (unittest no la descubre): necesita los expedientes del piloto. Se ejecuta en el
servicio ``app`` con las pruebas montadas, desde la raíz del repositorio:

    docker compose run --rm --no-deps -v ./backend/herramientas:/app/herramientas:ro --entrypoint python app \\
        -m herramientas.vista_previa_ia --causa 01333202200577 --modo validacion --corte seq:10 --completo

Sin --opcion usa la actividad recomendada; sin --corte, en validación corta a la mitad de la causa. Con --todas
recorre todas las causas del flujo 141 (validación a la mitad y continuación) e imprime solo el resumen de la
seudonimización: cuántos datos se reemplazaron, los grupos dudosos que quedaron sin reemplazar y los residuos
(palabras de nombres conocidos que siguen en el mensaje). Con --completo imprime además las instrucciones y el
mensaje exactos. (En Git Bash, anteponga MSYS_NO_PATHCONV=1.) El script solo lee: no escribe en la caché de
generaciones, en la base de datos ni en el expediente.
"""

from __future__ import annotations

import argparse
import json
import sys


def _vista(H, deps, archivo: str, modo: str, opcion: str | None, corte: str | None, ruta: str | None) -> dict:
    if modo == "validacion" and not corte:
        pasos = (deps.load_case(archivo) or {}).get("pasos") or []
        corte = f"seq:{max(1, len(pasos) // 2)}"
    if not opcion:
        opts = H.options(deps, archivo, modo, corte, ruta=ruta)
        opcion = (opts.get("recomendada") or {}).get("nodeId")
        if not opcion:
            raise H.HarnessError("No hay actividad recomendada en este punto.")
    v = H.preview(deps, archivo, modo, opcion, corte, ruta=ruta)
    return {"causa": archivo, "modo": modo, "corte": corte, "opcion": opcion, **v}


def main_cli(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--causa", help="número de causa o nombre del archivo JSON")
    ap.add_argument("--modo", default="validacion", choices=("validacion", "continuacion"))
    ap.add_argument("--opcion", help="nodeId de la actividad (por omisión, la recomendada)")
    ap.add_argument("--corte", help="validación: «seq:<n>» (n actuaciones visibles) o una etapa «1.4»")
    ap.add_argument("--ruta", help="continuación: nodeIds especulados, separados por comas")
    ap.add_argument("--todas", action="store_true", help="todas las causas, solo el resumen")
    ap.add_argument("--completo", action="store_true", help="incluye instrucciones y mensaje exactos")
    a = ap.parse_args(argv)

    sys.path.insert(0, "/app")
    from legaltechgov.compartido.rutas import EXP_DIR
    from legaltechgov.modulos.harness.aplicacion import servicio as H
    from legaltechgov.modulos.harness.composicion import harness_deps

    deps = harness_deps()
    deps.log = None
    if a.todas:
        archivos = sorted(p.name for p in EXP_DIR.glob("*.json"))
        pedidos = [(f, m, None, None, None) for f in archivos for m in ("validacion", "continuacion")]
    elif a.causa:
        f = a.causa if a.causa.endswith(".json") else a.causa + ".json"
        pedidos = [(f, a.modo, a.opcion, a.corte, a.ruta)]
    else:
        ap.error("indique --causa o --todas")
    for f, modo, opcion, corte, ruta in pedidos:
        try:
            v = _vista(H, deps, f, modo, opcion, corte, ruta)
        except Exception as exc:                       # una causa fuera del flujo 141 no detiene el recorrido
            print(json.dumps({"causa": f, "modo": modo, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            continue
        if not a.completo:
            v.pop("sistema"), v.pop("mensaje")
            v["dudosas"] = v["dudosas"][:15]
        print(json.dumps(v, ensure_ascii=False, indent=None if a.todas else 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
