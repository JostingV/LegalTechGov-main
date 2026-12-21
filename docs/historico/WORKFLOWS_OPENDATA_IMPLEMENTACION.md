# Workflows multiagente y Open Data del piloto

Fecha: 2026-11-25. Alcance: piloto local del proceso 141 Sumario COGEP, con cuentas locales de Keycloak y Fabric. Esta extensión implementa ejecución recuperable, lotes de revisión y publicación controlada de datos agregados. Su decisión arquitectónica es [ADR-018](../adr/ADR-018-workflows-opendata-piloto.md).

**Resultado de la aceptación final (25 de noviembre, 11:32–11:36, Ecuador):** 379 comprobaciones aprobadas: 292 de regresión conjunta, 50 de integración Workflows/Open Data, 25 de su API HTTPS, 9 de interfaz DOM y 3 de permisos de despliegue. La regresión incluye 131 pruebas unitarias, contrato Fabric, Blockchain, XAI y 48 escenarios de Zero Trust. La última medición exploratoria aceptó un trabajo en 203,24 ms y lo completó en 2.623,44 ms. Los hashes de los archivos implementados coinciden con la evidencia consolidada. Se conservan las 47 causas indexadas y no quedan datasets de prueba publicados. La inspección visual en navegador tiene la limitación de confianza de CA descrita más abajo.

## Qué está implementado

- Evaluación asíncrona con seis agentes especializados y un paso final de integridad: ingestión, mapeo, reglas COGEP, evidencia documental, recuperación normativa, explicación XAI y registro de integridad.
- Contratos de salida versionados, checkpoints cifrados por paso, reanudación tras caída, tres intentos máximos, cancelación e idempotencia. No se mezclan versiones de fuentes, documentos, conocimiento o código dentro de una ejecución.
- Lotes manuales y programados, criterios neutrales, selección aleatoria, prioridad explicada y un identificador aleatorio diferente por caso y lote. Apertura de causa autorizada y auditada.
- Preparación de estadísticas de evaluaciones confirmadas, aprobación independiente, publicación y retirada. Catálogo público DCAT, JSON-LD de metadatos, CSV/JSON de datos, diccionario, licencia y evidencia verificable.
- Integración con XAI, permisos Zero Trust, cifrado de campos, eventos y anclajes Fabric, testigo y supresión de datos.

El orquestador usa agentes de software deterministas. No es un sistema de agentes LLM autónomos. Una ejecución técnicamente completa no constituye una decisión judicial; los hallazgos conservan el mecanismo de revisión humana.

## Requisitos y criterios de aceptación del alcance local

El Plan TIC exige las capacidades. Los anexos aportan requisitos de flujo, lotes y seguridad; la publicación concreta se diseña para el piloto. Las siguientes 22 condiciones son verificables y no pretenden reemplazar todos los requisitos institucionales de S1–S14.

| ID | Criterio | Base | Comprobación |
|---|---|---|---|
| WF-01 | Responsabilidades distintas, secuencia fija y contratos versionados | Plan TIC; S8/ADR-008 | Definición API, validación de salidas y traza de siete pasos |
| WF-02 | Estado confirmado después de cada paso y recuperación | S8; CTL-45 | Interrupción después del paso 2 y reanudación sin repetir sus salidas |
| WF-03 | Resultado y evidencia atómicos; sin duplicación | S10/ADR-010 | Idempotencia, solicitudes concurrentes y una evaluación por trabajo |
| WF-04 | Reintento acotado y cancelación | Adaptación local de resiliencia | Fallo transitorio, recuperación y cancelación sin evaluación |
| WF-05 | No mezclar versiones durante un flujo | CTL-49; trazabilidad XAI | Cambio de entrada rechazado; fingerprint de código/conocimiento/documentos |
| WF-06 | Autorización por rol y asignación vigente | S9; CTL-06/07 | Rechazo de causa no asignada y asignación revocada antes de ejecutar |
| WF-07 | Revisión humana independiente | S8; CTL-40 | Auto-revisión denegada; decisión independiente completa el trabajo |
| WF-08 | Lotes solo por unidad, período o muestreo | S6/S10; CTL-09 | Criterios válidos; filtros por juez y campos arbitrarios rechazados |
| WF-09 | Muestreo aleatorio y prioridades explicadas | ADR-011; ESC-16 | Fracción aleatoria y priorizador sobre 200 entradas sintéticas COGEP |
| WF-10 | No agrupar por juez; seudónimo diferente por caso/lote | CTL-10/24 | Sin consulta agregada ni vínculo estable en la lista |
| WF-11 | Programación persistente e idempotente | S6/S12, adaptados | Próxima ejecución guardada; dos ticks no duplican el lote |
| WF-12 | Solicitudes, rechazos y aperturas auditados | CTL-32; IF-03 | Registro del rechazo y auditoría HTTPS de apertura |
| OD-01 | Procedencia desde evaluaciones confirmadas | Plan TIC; diseño local | Validación del resultado, revisión y fuentes antes de publicar |
| OD-02 | Minimización y protección de grupos pequeños | Plan TIC; privacidad | Umbral 5, redondeo, ausencia de totales y lista cerrada de campos |
| OD-03 | Metadatos interoperables y distribuciones reutilizables | Plan TIC; DCAT | Catálogo JSON-LD, CSV/JSON, licencia, diccionario y hashes |
| OD-04 | Preparación y aprobación separadas | Zero Trust; guía del repositorio | Roles diferenciados; auto-aprobación y publicación sin aprobación rechazadas |
| OD-05 | Versiones sin solapamiento de cohortes | Diseño local | Repetición y candidatos concurrentes no reutilizan causas publicadas |
| OD-06 | Anclaje verificable de preparación, aprobación y publicación | Integración S7 | Verificación real Fabric antes de permitir descargas |
| OD-07 | Integridad de archivo comprobable por un tercero | Integración S7/testigo | Verificador sin conexión y rechazo de descarga alterada |
| OD-08 | Acceso público limitado a publicaciones | Plan TIC; Zero Trust | Sin login para catálogo; borradores privados; filtros públicos rechazados |
| OD-09 | Supresión propagada a workflows y publicaciones | CTL-28; S10 | Checkpoints/enlaces borrados, dataset retirado y descarga 410 |
| OD-10 | Regresión e interoperabilidad de los cinco componentes | Plan TIC | Ejecutor consolidado y evidencias de aceptación |

Los estados y resultados efectivos se consultan en los JSON de evidencia: `completed=true`, `all_passed=true` y coincidencia de hashes de código. No declarar una ejecución completa si esos indicadores no están presentes.

## Evidencia reproducible

Desde la raíz del repositorio, con el stack activo:

```powershell
python -X utf8 backend/tests/run_workflows_opendata_acceptance.py
```

El ejecutor guarda:

- [WORKFLOWS_OPENDATA_VALIDACION.json](evidencias/WORKFLOWS_OPENDATA_VALIDACION.json): resultado consolidado, duración, alcance y hashes del código.
- [WORKFLOWS_OPENDATA_INTEGRACION.json](evidencias/WORKFLOWS_OPENDATA_INTEGRACION.json): recuperación, lotes, publicación, alteración y supresión sobre casos sintéticos aislados en PostgreSQL y Fabric reales.
- [WORKFLOWS_OPENDATA_E2E.json](evidencias/WORKFLOWS_OPENDATA_E2E.json): rutas HTTPS, roles Keycloak, ejecución real, catálogo y auditoría; incluye tiempo de aceptación en cola y finalización de un caso.
- [WORKFLOWS_OPENDATA_DESPLIEGUE.json](evidencias/WORKFLOWS_OPENDATA_DESPLIEGUE.json): aislamiento de permisos SQL después de las pruebas de reinicio, inventario de causas y publicaciones activas.
- [ZERO_TRUST_VALIDACION.json](evidencias/ZERO_TRUST_VALIDACION.json): regresión previa completa, incluido XAI y Blockchain.

El priorizador se prueba con 200 entradas sintéticas; no es una ejecución de 200 expedientes contra SATJE. La duración de una evaluación es una medición exploratoria local, no un percentil 95 de carga institucional. El benchmark heredado mide Blockchain, no debe presentarse como rendimiento de todos los workflows.

La inspección visual con el navegador automatizado quedó bloqueada por la falta de confianza de ese navegador en la CA local. Se probaron la API HTTPS con validación de la CA y los contratos DOM de la interfaz. La revisión visual final debe hacerse desde un navegador que confíe en la CA del piloto; no se desactivó la validación TLS.

## Recorrido funcional

```mermaid
flowchart LR
  U[Usuario autorizado] --> Q[Solicitud durable]
  Q --> A[Agentes especializados]
  A --> C[Checkpoint cifrado por paso]
  C --> X[Evaluación y explicación XAI]
  X --> H[Revisión humana independiente]
  H --> P[Preparación de agregados]
  P --> R[Revisión de publicación]
  R --> D[Catálogo DCAT y descargas]
  C --> I[Registro de integridad]
  H --> I
  P --> I
  R --> I
  I --> F[Fabric y testigo]
  F --> D
```

Estados del trabajo: `QUEUED → RUNNING → AWAITING_REVIEW → COMPLETED`. Un resultado que no requiere revisión puede pasar directamente a `COMPLETED`. Fallos transitorios: `RETRY_WAIT`; agotamiento o entrada incompatible: `FAILED`; cancelación: `CANCELLED`. La revisión humana sigue disponible conforme al estado de la evaluación, no a un cambio manual de la cola.

Estados del dataset: `DRAFT → APPROVED → PUBLISHED`, o `DRAFT → REJECTED`. Un aprobado/publicado puede pasar a `WITHDRAWN`. No se modifica el contenido de una versión aprobada. La publicación en el catálogo y el anclaje de su evento son asíncronos: durante ese breve intervalo, las descargas pueden devolver 503 hasta poder verificar todos los registros. La indisponibilidad de Fabric también impide una descarga verificable.

## Cómo usarlo y mostrarlo al tutor

Abrir [Workflows y Open Data](https://localhost:8443/pages/workflow-operations.html). La evaluación por causa está en [Workflows](https://localhost:8443/pages/workflow.html). Las contraseñas locales se conservan en el archivo ignorado `storage/security/demo-users.json`; no copiarlas en informes o diapositivas.

1. **Como `juez.demo`:** evaluar una causa asignada. Mostrar estado en cola, pasos guardados, explicación XAI, necesidad de revisión y evidencia Blockchain. Recargar la página y recuperar el estado de la causa.
2. **Como `investigador.demo`:** solicitar un lote de muestra y justificarlo. Mostrar la fracción aleatoria y los motivos de prioridad. Abrir un caso: se vuelve a comprobar su asignación. La programación guarda el siguiente intervalo; por defecto no hay programaciones creadas automáticamente.
3. **Como `revisor.demo`:** comprobar los hallazgos y revisar las evaluaciones solicitadas por otra persona. También puede confirmar una evaluación cuya revisión el motor marcó como no obligatoria: la confirmación independiente sigue siendo necesaria para Open Data. Una confirmación usada para una publicación real debe ser una revisión real, no un trámite para superar el umbral.
4. **Como `investigador.demo`:** preparar el dataset. Se requieren al menos cinco causas distintas confirmadas en una misma categoría y todavía no publicadas. Si no alcanzan el umbral, la preparación lo indica sin generar datos ficticios.
5. **Como `aprobador.opendata`:** revisar el candidato, escribir el motivo, aprobar o rechazar. Después del anclaje, publicar. La aprobación de publicación está separada de la revisión jurídica de la evaluación.
6. **Sin sesión:** consultar el catálogo y descargar CSV, JSON, metadatos JSON-LD y evidencia. Verificar que no aparecen números de causa, nombres ni textos. Mostrar la prueba de integridad y, si corresponde, el efecto de retirar un dataset de demostración.

Para una exposición sin aprobar expedientes reales, presentar las evidencias de aceptación sintética y ejecutar la prueba de integración. Esta prueba retira sus datasets y suprime solo sus propios casos al terminar. No altera los documentos de los 47 expedientes del piloto ni publica automáticamente sus resultados.

Una explicación defendible: **«Integré agentes deterministas con ejecución recuperable y revisión humana, y una plataforma Open Data que publica agregados solo después de controles de privacidad, aprobación independiente y verificación Blockchain. Validé el alcance local con casos sintéticos y pruebas HTTPS; las adaptaciones institucionales están documentadas».**

## Verificación de una descarga sin conexión

Guardar la distribución JSON y el enlace **Evidencia** como `dataset.json` y `proof.json` dentro de `storage/opendata-demo`. La clave pública confiable del testigo está montada en `/trust/witness.pub` en el trabajador. No confiar en una clave suministrada junto a una descarga desconocida.

```powershell
docker compose run --rm --no-deps -v ./storage/opendata-demo:/exports:ro worker python -m pilot.opendata.verify /exports/dataset.json /exports/proof.json --witness-public-key /trust/witness.pub
```

La comprobación vincula el contenido agregado con el registro publicado, su sal, hoja Merkle, prueba de inclusión y recibo firmado del testigo. No consulta en vivo el ledger. En este despliegue el testigo es local, no una institución independiente. Su recibo puede estar pendiente durante el intervalo de publicación del testigo.

## Archivos y datos involucrados

| Carpeta o archivo | Función |
|---|---|
| `backend/pilot/workflow/agents.py`, `ports.py`, `orchestrator.py`, `service.py` | Agentes y motor existentes; persistencia final y revisión humana |
| `backend/pilot/workflow/contracts.py` | Esquemas y validación de salidas de cada agente |
| `backend/pilot/workflow/runtime.py` | Cola, checkpoints, exclusión mutua, reintentos, cancelación y ejecutor de fondo |
| `backend/pilot/workflow/batches.py` | Guardián de consultas, selección, prioridades y planificador |
| `backend/pilot/workflow/api.py` | Contratos HTTP de trabajos, lotes y programaciones |
| `backend/pilot/opendata/service.py`, `api.py`, `verify.py` | Preparación, gobierno, catálogo, descargas y verificación sin conexión |
| `backend/pilot/db.py` | Tablas nuevas en `workflow` y esquema `opendata` |
| `backend/pilot/api.py` | Composición, arranque del ejecutor y estado de capacidades |
| `backend/pilot/security/policy.py`, `gateway.py`, `bootstrap.py` | Permisos, rutas públicas explícitas y privilegios SQL |
| `backend/pilot/integrity/suppression.py` | Propagación de supresión a trabajos, lotes y datasets |
| `frontend/pages/workflow-operations.html` | Portal de lotes, programación, gobierno y catálogo público |
| `frontend/assets/js/workflow-operations.js`, `frontend/assets/css/workflow-operations.css` | Interacciones y presentación del portal |
| `frontend/assets/js/tab-pilot.js`, `frontend/pages/workflow.html` | Evaluación por cola y enlace desde el módulo existente |
| `backend/tests/test_workflows_opendata.py`, `verify_workflows_opendata.py`, `e2e_workflows_opendata.py`, `check_workflows_frontend.cjs` | Pruebas de contratos, privacidad, recuperación, integración y frontend |
| `backend/tests/run_workflows_opendata_acceptance.py` | Ejecución consolidada y evidencia |
| `backend/tests/check_workflows_deployment.py` | Comprobación final de privilegios SQL e inventario sin modificar datos |

Tablas nuevas: `workflow.runs`, `workflow.review_batches`, `workflow.review_items`, `workflow.schedules` y `opendata.datasets`. No se agregan claves foráneas entre dominios. El API tiene los permisos de esos contextos; el trabajador de integridad no puede leer los checkpoints ni las tablas Open Data. Los campos sensibles usan AES-GCM con claves fuera de PostgreSQL.

## Despliegue de la extensión

No borrar volúmenes. Con la infraestructura existente activa:

```powershell
docker compose build app
docker compose up --no-deps --force-recreate --abort-on-container-exit --exit-code-from db-migrate db-migrate
docker compose up -d --no-deps app worker
```

La migración crea tablas/esquemas y ajusta permisos. Se recrea el contenedor persistente de migración con la imagen actual: ejecutar solamente `run --rm` deja un contenedor anterior que Compose puede volver a iniciar al recuperar dependencias, restaurando permisos antiguos. El chequeo final de despliegue comprueba que el trabajador no lee la cola privada ni la procedencia Open Data, y que el API no borra el historial de publicaciones.

El ejecutor inicia automáticamente con el API; `WORKFLOW_EXECUTOR_ENABLED=0` en el entorno del contenedor permite detener su consumo conservando la cola. Cambios de implementación invalidan los trabajos incompletos que fueron creados con otro fingerprint: se inicia una nueva evaluación en lugar de combinar resultados incompatibles.

## Qué falta fuera del alcance local

No se declara 100 % de la tesis ni reproducción literal de S1–S14. Siguen fuera: reglas COIP de medidas de protección y firma de resoluciones, periodicidad por cada regla institucional, SATJE/AD reales, Artemis y servicios separados, alta disponibilidad del API/DB, gobierno normativo completo, validez jurídica del conjunto de referencia, TDE de host/respaldos, ausencia total de copias de fragmentos, testigo institucional independiente y autorización institucional de difusión.

No necesitas agregar documentos para que existan estos módulos. Para una publicación real necesitas suficientes evaluaciones completas y confirmadas, revisión de privacidad y aprobación de publicación. Más documentos pueden mejorar la evidencia de XAI; no sustituyen esas revisiones ni la validación del tutor sobre las adaptaciones del caso de uso.
