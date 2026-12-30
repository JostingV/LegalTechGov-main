# ADR-020 — Estructura hexagonal por módulo

- **Estado:** aceptado e implementado.
- **Fecha:** 2026-12-29.
- **Complementa:** [ADR-019](ADR-019-arquitectura-simple-del-piloto.md) (qué se despliega); este ADR decide cómo se organiza el código.
- **Guía:** [ARQUITECTURA_PILOTO.md, sección 8](../ARQUITECTURA_PILOTO.md#8-estructura-del-código).

## Contexto

El backend tenía dos formas de organizarse a la vez:

- `backend/main.py`, de 3.764 líneas, con unas 110 rutas de 12 áreas
  (ontologías, gemelo digital, COGEP, MAPE-K, validación experta, Harness XAI) y
  su lógica en el mismo archivo;
- `backend/pilot/`, con los cuatro pilares del Plan TIC y el Harness XAI, más
  `backend/integration.py` con utilidades sueltas.

El Harness XAI pasó a redactar con la API de Anthropic. Hacía falta poder
cambiar de proveedor o de modo (simulado / API) sin tocar las reglas que
ordenan las opciones, verifican el borrador y calculan la confianza.

## Decisión

**Un paquete por módulo funcional, con sus capas dentro** (arquitectura
hexagonal por módulo), bajo `backend/legaltechgov/`:

- `compartido/`: configuración, rutas de datos, PostgreSQL, errores, huellas y
  utilidades HTTP.
- `modulos/<módulo>/`: `dominio/`, `aplicacion/`, `puertos.py`, `adaptadores/`
  y, si hace falta, `composicion.py`.
- `main.py` queda como **raíz de composición** (93 líneas): middleware, routers,
  puertos, arranque y portal.

La API de Anthropic es un adaptador de salida (`harness/adaptadores/anthropic.py`)
detrás del puerto `Redactor`. La aplicación lo recibe por `Deps`.

**Criterios:**

- Las URL, los nombres de las operaciones y las respuestas de la API no cambian.
  Se comprobó con una foto de cada respuesta GET y del contrato OpenAPI, antes
  y después.
- Las reglas de dependencia se prueban (`tests/test_arquitectura.py`).
- Lo que no pasa por un puerto queda declarado como excepción, con su paso
  siguiente.

## Qué se retiró

| Retirado | Motivo |
|---|---|
| `backend/pilot/` y `backend/integration.py` | Su contenido pasó a `legaltechgov/`. |
| `Corpus.trajectory_similarity` (y `Corpus.paths`, que solo alimentaba a ese método), `Seudonimos.desconocidos`, `norma.CLASES`, `RedaccionError.publico` | Sin uso en la aplicación; los dos primeros solo los llamaban las pruebas. `seudonimos.marcadores` reemplaza la expresión regular que el servicio repetía a mano. |
| `hxIsAntecedent` (frontend) | Función sin llamadas. |
| `storage/data/encuadre/` | Instrucciones de agentes XAI anteriores a la redacción por API; ningún código las leía. |

## Consecuencias

- Cada archivo dice en su cabecera qué hace y en qué capa está. El Harness se
  puede leer de afuera hacia adentro: HTTP → servicio → dominio, con el
  redactor detrás del puerto.
- Los scripts de consulta pasan de `tests/` a `backend/herramientas/`, junto con
  el OCR previo de las causas (antes `pilot/xai/harness/precompute.py`).
  `tests/` queda solo con pruebas.
- **Deuda conocida:** en los módulos heredados, y en `workflow`, `opendata` y
  `blockchain`, la aplicación importa directamente sus adaptadores de salida
  (archivos, repositorio de PostgreSQL y cliente de Fabric). Varias rutas de
  esos módulos conservan su lógica en `adaptadores/http.py`, tal como estaba en
  `main.py`. El paso siguiente es moverla a `aplicacion/` y poner puertos donde
  haya más de un adaptador.
