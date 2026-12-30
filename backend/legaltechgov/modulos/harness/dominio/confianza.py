"""Confianza de la providencia generada: la calcula el código con cuatro componentes en [0, 1].

    C = Σ wᵢ·cᵢ / Σ wᵢ      sobre los componentes disponibles (los demás no cuentan ni restan)

    componente   peso  qué mide                                                            disponible
    requisitos   0.35  promedio de las precondiciones legales de la actuación (cumple 1,     siempre
                       no verificable 0.5, no cumple 0) y de los elementos exigidos a la
                       clase de documento (presente 1, con datos por completar 0.5,
                       ausente 0)
    articulos    0.25  fracción de artículos citados que existen en el índice oficial y     si cita alguno
                       estaban entre los entregados para esta actuación
    practica     0.15  frecuencia con que otras causas del mismo flujo dictaron esta         si hay causas
                       actuación en el mismo punto (dejar-uno-fuera, sin esta causa)        comparables
    parecido     0.25  efectividad frente a la providencia real (comparacion.py: decisión,  solo en Verificar,
                       contenido, normativa, hechos y estructura)                           con texto real

Sin el parecido (modo Continuar) los pesos efectivos son 0.35/0.75 ≈ 0.47, 0.25/0.75 ≈ 0.33 y
0.15/0.75 = 0.20. La cifra mide el sustento verificable del borrador, no la probabilidad de que el
juez lo firme: los datos entre corchetes no la bajan por sí solos (se cuentan en requisitos solo si
afectan un elemento exigido) y siempre se listan aparte.
"""

from __future__ import annotations


PESOS = {"requisitos": 0.35, "articulos": 0.25, "practica": 0.15, "parecido": 0.25}
FORMULA = "C = Σ wᵢ·cᵢ / Σ wᵢ sobre los componentes disponibles"
DESCRIPCION = {
    "requisitos": "Precondiciones legales de la actuación y elementos exigidos a la clase de documento.",
    "articulos": "Artículos citados que existen en el COGEP y estaban entre los entregados.",
    "practica": "Frecuencia de esta actuación en el mismo punto en otras causas del mismo flujo.",
    "parecido": "Efectividad frente a la providencia real de la causa (solo en Verificar).",
}
_PRECONDICION = {True: 1.0, None: 0.5, False: 0.0}


def requisitos(precondiciones: list[dict], elementos: list[dict]) -> dict:
    items = [{"tipo": "precondicion", "descripcion": c.get("descripcion"), "fuente": c.get("articulo"),
              "valor": _PRECONDICION.get(c.get("cumple"), 0.5)} for c in precondiciones or []]
    items += [{"tipo": "elemento", "descripcion": e["descripcion"], "fuente": e["fuente"], "valor": e["valor"]}
              for e in elementos or []]
    valor = round(sum(i["valor"] for i in items) / len(items), 4) if items else None
    return {"valor": valor, "items": items}


def calcular(*, requisitos: float | None, articulos: float | None, practica: float | None,
             parecido: float | None, detalle: dict | None = None) -> dict:
    valores = {"requisitos": requisitos, "articulos": articulos, "practica": practica, "parecido": parecido}
    usados = {k: v for k, v in valores.items() if v is not None}
    total = sum(PESOS[k] for k in usados)
    c = round(sum(PESOS[k] * v for k, v in usados.items()) / total, 4) if total else None
    componentes = {k: {"valor": None if v is None else round(v, 4), "peso": PESOS[k],
                       "peso_efectivo": round(PESOS[k] / total, 4) if v is not None and total else 0.0,
                       "aporte": round(PESOS[k] * v / total, 4) if v is not None and total else 0.0,
                       "descripcion": DESCRIPCION[k], "disponible": v is not None,
                       **((detalle or {}).get(k) or {})}
                   for k, v in valores.items()}
    return {"valor": c, "porcentaje": None if c is None else round(100 * c), "formula": FORMULA,
            "componentes": componentes, "pesos": PESOS}
