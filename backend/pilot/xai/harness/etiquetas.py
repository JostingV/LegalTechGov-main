"""Formato de etiquetas y números de juicio para mostrar."""

from __future__ import annotations

import re


def juicio_fmt(number: str) -> str:
    n = re.sub(r"\W", "", number or "")
    return f"{n[:5]}-{n[5:9]}-{n[9:]}" if len(n) == 14 else number


def nice_label(label: str) -> str:
    """Nombre de actividad en minúsculas de oración y con las tildes más frecuentes («Resolución de…»)."""
    t = (label or "").strip().lower()
    t = re.sub(r"cion\b", "ción", t)
    for a, b in (("unica", "única"), ("razon", "razón"), ("peticion", "petición"), ("avaluo", "avalúo"),
                 ("tramite", "trámite"), ("envio", "envío"), ("dia ", "día ")):
        t = re.sub(rf"\b{a}", b, t)
    return t[:1].upper() + t[1:]
