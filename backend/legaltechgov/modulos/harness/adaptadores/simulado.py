"""Adaptador de salida sin red ni costo: arma un borrador mínimo y cuenta las llamadas."""

from __future__ import annotations

import json
import re
import threading

from legaltechgov.modulos.harness.puertos import Respuesta


class ClienteSimulado:
    """Sin red ni costo: arma un borrador mínimo con los datos del mensaje y cuenta las llamadas."""
    modo = "simulado"

    def __init__(self):
        self.llamadas = 0
        self.mensajes: list[str] = []
        self._lock = threading.Lock()

    def generar(self, *, modelo, esfuerzo, sistema, mensaje, esquema, max_tokens) -> Respuesta:
        with self._lock:
            self.llamadas += 1
            self.mensajes.append(mensaje)
        tarea = _seccion(mensaje, "tarea") or {}
        normas = _seccion(mensaje, "normas") or []
        exp = _seccion(mensaje, "expediente") or {}
        causa = exp.get("causa") or {}
        persona = re.search(r"\bPERSONA_\d+\b", mensaje)
        citados = [n["articulo"] for n in normas[:2]]
        partes = [f"[SIMULADO · sin llamada a la API] {tarea.get('actividad', 'Providencia')}",
                  f"{causa.get('judicatura') or '[judicatura]'}. {causa.get('ciudad') or '[ciudad]'}, {tarea.get('fecha') or '[fecha]'}.",
                  f"Juicio No. {causa.get('juicio') or '[número de juicio]'}",
                  "VISTOS: Agréguese al proceso lo presentado. En lo principal, considerando los antecedentes que constan "
                  f"en autos y lo dispuesto en {', '.join(citados) or '[norma por verificar]'} del Código Orgánico General de Procesos, "
                  f"se dispone: {tarea.get('actividad', '').lower()}.",
                  f"Intervenga en calidad de parte {persona.group(0) if persona else '[parte]'}. NOTIFÍQUESE Y CÚMPLASE.",
                  "[nombre del juez]\nJUEZ" if tarea.get("clase") != "razon" else "[nombre de la secretaria]\nSECRETARIA"]
        datos = {"documento": "\n\n".join(partes),
                 "articulos_citados": [{"articulo": a, "motivo": "Norma entregada para esta actuación (respuesta simulada)."}
                                       for a in citados],
                 "datos_faltantes": ["nombre del juez" if tarea.get("clase") != "razon" else "nombre de la secretaria"]}
        n_in, n_out = (len(sistema) + len(mensaje)) // 4, len(datos["documento"]) // 4
        return Respuesta(datos=datos, modelo=f"{modelo} (simulado)", stop_reason="end_turn",
                         uso={"input_tokens": n_in, "output_tokens": n_out, "cache_read_input_tokens": 0,
                              "cache_creation_input_tokens": 0, "estimado": True})


def _seccion(texto: str, nombre: str):
    m = re.search(rf"<{nombre}>\n(.*?)\n</{nombre}>", texto, re.S)
    try:
        return json.loads(m.group(1)) if m else None
    except json.JSONDecodeError:
        return None


SIMULADO = ClienteSimulado()
