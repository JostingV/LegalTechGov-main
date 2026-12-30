"""Adaptador de salida: redacción con la API de Anthropic (SDK oficial ``anthropic``).

La petición no fija temperatura ni razonamiento (en estos modelos el razonamiento es adaptativo y se
regula con ``output_config.effort``), pide salida estructurada con un esquema JSON y activa el respaldo
del servidor ante un rechazo (``fallbacks="default"``). Se usa streaming: con max_tokens altos la
API lo exige. Antes de leer el contenido se revisa ``stop_reason``: rechazo, límite de tokens o
esquema incumplido detienen la redacción con un mensaje para la hoja.
"""

from __future__ import annotations

import json
import logging

from legaltechgov.modulos.harness.puertos import RedaccionError, Respuesta


log = logging.getLogger(__name__)


BETA_RESPALDO = "server-side-fallback-2026-07-01"


class ClienteAnthropic:
    """Cliente real (SDK oficial ``anthropic``). Solo se crea en modo API con ANTHROPIC_API_KEY."""
    modo = "api"

    def __init__(self, clave: str, timeout: float = 900.0):
        import anthropic
        self._sdk = anthropic
        self._c = anthropic.Anthropic(api_key=clave, timeout=timeout, max_retries=2)

    def generar(self, *, modelo, esfuerzo, sistema, mensaje, esquema, max_tokens) -> Respuesta:
        a = self._sdk
        try:
            with self._c.beta.messages.stream(
                model=modelo, max_tokens=max_tokens,
                betas=[BETA_RESPALDO], fallbacks="default",
                output_config={"effort": esfuerzo, "format": {"type": "json_schema", "schema": esquema}},
                system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": mensaje}],
            ) as stream:
                msg = stream.get_final_message()
        except a.AuthenticationError:
            raise RedaccionError("clave_invalida", "La API rechazó la clave (ANTHROPIC_API_KEY): revise el archivo .env.", estado=503)
        except a.PermissionDeniedError:
            raise RedaccionError("sin_permiso", "La clave no tiene permiso para este modelo o para esta organización.", estado=503)
        except a.NotFoundError:
            raise RedaccionError("modelo_inexistente", f"La API no reconoce el modelo «{modelo}»: revise HARNESS_IA_MODELO_* en .env.", estado=503)
        except a.RateLimitError:
            raise RedaccionError("limite", "La API limitó las solicitudes (cuota o velocidad). Intente en unos minutos.", estado=429)
        except a.BadRequestError as exc:
            raise RedaccionError("solicitud_rechazada", f"La API rechazó la solicitud: {_mensaje_api(exc)}", estado=502)
        except a.APITimeoutError:
            raise RedaccionError("tiempo", "La API no terminó la redacción a tiempo. Intente de nuevo.", estado=504)
        except a.APIConnectionError:
            raise RedaccionError("sin_conexion", "No se pudo conectar con la API de Anthropic.", estado=503)
        except a.APIStatusError as exc:
            # Un error a mitad del streaming llega con el estado 200 de la respuesta ya abierta (p. ej., sobrecarga).
            inicio = ("La API interrumpió la respuesta" if exc.status_code == 200
                      else f"La API respondió con error {exc.status_code}")
            raise RedaccionError("error_api", f"{inicio} ({_mensaje_api(exc)}). Intente de nuevo.", estado=502)
        uso = _uso(msg)
        log.info("harness IA: modelo=%s esfuerzo=%s stop=%s entrada=%s salida=%s cache_lectura=%s cache_escritura=%s",
                 msg.model, esfuerzo, msg.stop_reason, uso["input_tokens"], uso["output_tokens"],
                 uso["cache_read_input_tokens"], uso["cache_creation_input_tokens"])
        if msg.stop_reason == "refusal":
            det = getattr(msg, "stop_details", None)
            categoria = getattr(det, "category", None) if det else None
            raise RedaccionError("rechazo", "El modelo declinó redactar esta providencia" +
                                 (f" (categoría: {categoria})." if categoria else ".") +
                                 " Puede redactarla manualmente o intentar otra actividad.", detalle={"uso": uso})
        if msg.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise RedaccionError("incompleta", "La respuesta se cortó por su extensión (límite de tokens): suba "
                                 "HARNESS_IA_MAX_TOKENS_* o reduzca los antecedentes.", detalle={"uso": uso})
        if msg.stop_reason == "schema_enforcement_failed":
            raise RedaccionError("esquema", "La respuesta no cumplió el formato esperado. Intente de nuevo.", detalle={"uso": uso})
        texto = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), None)
        try:
            datos = json.loads(texto or "")
        except json.JSONDecodeError:
            raise RedaccionError("esquema", "La respuesta no trajo el JSON esperado. Intente de nuevo.", detalle={"uso": uso})
        return Respuesta(datos=datos, modelo=msg.model, stop_reason=msg.stop_reason or "", uso=uso)


def _uso(msg) -> dict:
    u = getattr(msg, "usage", None)
    def g(k):
        return int(getattr(u, k, 0) or 0) if u is not None else 0
    return {"input_tokens": g("input_tokens"), "output_tokens": g("output_tokens"),
            "cache_read_input_tokens": g("cache_read_input_tokens"),
            "cache_creation_input_tokens": g("cache_creation_input_tokens")}


def _mensaje_api(exc) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error") or {}
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:300]
    return str(exc)[:300]
