# Implementación del piloto Blockchain conforme a S7

Actualizado el 24 de noviembre de 2026. El piloto integra **Hyperledger Fabric real**, con dos nodos pares, un nodo de ordenamiento Raft, un canal y el cliente oficial Fabric Gateway para Java. Las nuevas evaluaciones, explicaciones XAI, observaciones documentales, revisiones y puntos de control de auditoría generan evidencia verificable. Los anclajes históricos de Besu conservan su formato y su cadena.

El alcance funcional del laboratorio está implementado y cuenta con pruebas reproducibles. **No se declara un cumplimiento institucional del 100 % de S7:** el testigo HTTPS actual está en este mismo equipo. La independencia prevista por S7 requiere que otra entidad custodie y opere su testigo, sus claves y sus recibos. Los plazos de retención también deben ser definidos por el responsable institucional; el software permite configurarlos sin inventarlos.

## Referencias y decisiones

La referencia principal es `S7 - Registro descentralizado e inmutable (BORRADOR v2).docx`, en la carpeta `Componente complementario` situada fuera de este repositorio. S10, S11 y S14 aportan las condiciones de privacidad, seguridad y despliegue. La elección de Fabric conforme a S7 fue confirmada por el autor del proyecto.

[ADR-016](../adr/ADR-016-blockchain-fabric-piloto.md) reemplaza la elección de Besu para nuevos anclajes de ADR-015. Se conserva el monolito modular Python: una transacción PostgreSQL guarda el hecho de negocio y su registro de integridad; el trabajador funciona como consumidor de una bandeja de salida persistente. El puente Java incorpora el SDK oficial de Fabric. No se ha desplegado la arquitectura completa de microservicios y mensajería de los documentos complementarios.

## Matriz de cumplimiento del piloto

| Requisito de S7 | Implementación y evidencia | Estado |
|---|---|---|
| Registros fuera de cadena; solo raíces y metadatos en cadena | `registry.py`, chaincode `auditanchor`; ningún expediente, explicación, documento o sal se envía a Fabric | Implementado |
| Sobre con ID de registro y evento, tipo, fuente, fecha, versión y referencias | `append_record`; deduplicación transaccional, rechazo de eventos conflictivos y prueba de entrega concurrente | Implementado |
| Canonicalización JCS, sal de 32 bytes, dos etapas SHA-256 | `canonical.py`: `recordHash = SHA256(salt || JCS(record))`; `leaf = SHA256(0x00 || recordHash)` | Implementado para registros nuevos |
| Árbol Merkle y prueba persistida antes del anclaje | `merkle.py`, `close_batch`; nodos con prefijo `0x01`, división del árbol compatible con RFC 9162 | Implementado |
| Huella del documento en la primera observación | `documents.py`; primera huella SHA-256 de bytes originales, referencias desde la evaluación y nueva lectura al verificar | Implementado para PDF/TXT utilizados |
| Un canal, dos pares y un ordenador Raft en el piloto | `compose.blockchain.yml`, `configtx.yaml`; prueba que ambos pares confirman y consultan la misma raíz | Implementado y ejecutado |
| `registrarRaiz` y `consultarRaiz`, escritura única y autor autorizado | `chaincode/anchor.js`; cinco argumentos, MSP y certificado del cliente de anclaje; duplicados e identidad no autorizada rechazados | Implementado y ejecutado |
| Fabric Gateway oficial para Java | `gateway/AnchorGateway.java`, HTTPS hacia Python y gRPC TLS hacia el par; confirmación de transacción válida y número de bloque | Implementado y ejecutado |
| Recuperación sin perder ni duplicar lotes | Identidad y raíz permanecen iguales durante la caída; consulta previa recupera una transacción confirmada cuyo recibo SQL se perdió | Implementado y probado con parada real |
| Testigo periódico por HTTPS con cuatro campos | `witness.py`: ID de lote, raíz, cantidad y cierre; cola duradera, rechazo de conflictos, firma Ed25519 y consulta directa de recibos | Implementado y ejecutado localmente |
| Testigo bajo administración independiente | Servicio y configuración externa preparados; el despliegue actual declara `LOCAL_PILOT` | Pendiente de operación por otra entidad |
| Verificación a demanda y periódica | Recalcula contenido, sal, huella, prueba, metadatos y raíz consultada a la cadena; comprueba documentos, evaluaciones, revisiones y auditoría | Implementado |
| Divergencias y estados pendientes diferenciados | `VERIFIED`, `TAMPERED`, `UNBATCHED`, `ANCHOR_PENDING`, `CHAIN_UNAVAILABLE`, `SUPPRESSED`; estado periódico persistido y alertas en el registro del trabajador | Implementado |
| Supresión autorizada y comprobación posterior de pertenencia | Rol específico, vista previa del alcance, orden idempotente, eliminación lógica de contenido y sal, confirmaciones locales y marcas contra reingesta | Implementado para copias del piloto |
| Tamaño, períodos y retención configurables | Variables de entorno y consulta de candidatos por tipo; una política no borra datos automáticamente | Implementado; plazos institucionales pendientes |
| Pruebas portables y trazabilidad para auditoría | API de procedencia, exportación JSON y verificador con claves públicas obtenidas por un canal separado | Implementado |

Esta matriz separa funciones verificadas de requisitos de operación. Un porcentaje agregado escondería esas diferencias. Tampoco equivale a una certificación de seguridad, cumplimiento jurídico o disponibilidad en producción.

## Flujo integrado

```mermaid
flowchart LR
    S[Expediente y documentos originales] --> E[Evaluación y explicación XAI]
    E --> P[PostgreSQL: resultado y registro en una transacción]
    R[Revisión humana] --> P
    A[Auditoría de accesos] --> P
    P --> W[Trabajador: lote y pruebas persistidos]
    W --> J[Gateway Java por HTTPS]
    J --> F[Fabric: dos pares y un orderer Raft]
    W --> T[Testigo HTTPS: raíz y tres metadatos]
    F --> V[Verificación de contenido y pertenencia]
    T --> V
```

Los accesos se encadenan en la bitácora y un registro `audit_checkpoint` compromete el prefijo completo. La inferencia determinista y su explicación se conservan juntas en `workflow_evaluation`; `human_review` enlaza la evaluación y distingue confirmación, corrección y rechazo. El documento original permanece en la fuente; `document_observation` registra su primera huella. `suppression` enlaza los registros afectados por una orden.

El cierre del lote precede a cualquier llamada de red. Fabric y el testigo pueden estar temporalmente indisponibles sin impedir una nueva evaluación. El trabajador reintenta las dos colas y conserva los errores y el número de intentos. Un único orderer permite demostrar recuperación, pero no aporta tolerancia a la caída del ordenador mientras está detenido.

## Carpetas y archivos involucrados

| Ubicación | Función |
|---|---|
| `backend/pilot/integrity/` | JCS, Merkle, registro, migración, adaptadores Fabric/Besu, documentos, testigo, prueba portable y supresión |
| `backend/pilot/workflow/service.py` | Enlace de evaluación XAI, documentos y revisión humana con los registros |
| `backend/pilot/security/audit.py` y `policy.py` | Auditoría encadenada y permiso de supresión separado |
| `backend/pilot/expediente/source.py` | Fuente de solo lectura y bloqueo de reingesta de causas suprimidas |
| `backend/pilot/api.py`, `config.py`, `db.py`, `worker.py` | API, parámetros, tablas, migración aditiva y trabajo periódico |
| `infrastructure/fabric/` | Identidades, canal, instalación del chaincode, dos pares, orderer y prueba de permisos/replicación |
| `infrastructure/fabric/gateway/` | Puente Java con el cliente oficial Fabric Gateway |
| `infrastructure/trust/` y `infrastructure/witness/` | Credenciales de laboratorio, testigo TLS, recibos firmados y plantilla de despliegue externo |
| `infrastructure/keycloak/realm-legaltechgov.json` | Rol `data-protection-officer`, sin asignación automática a los usuarios de demostración |
| `docker-compose.yml`, `compose.blockchain.yml`, `.env.example` | Despliegue y parámetros del piloto |
| `frontend/assets/js/tab-pilot.js`, `tab-workflow.js`, `frontend/pages/workflow.html` | Red, transacción, bloque, prueba, testigo, procedencia y descarga |
| `backend/tests/test_blockchain.py`, `verify_blockchain_pilot.py`, `e2e_blockchain.py`, `blockchain_scenarios.py` | Pruebas de criptografía, integración, permisos, supresión sintética, caídas y tiempos |
| `backend/tests/run_blockchain_acceptance.py` | Ejecución reproducible y generación de la evidencia de validación |

## Arranque y parámetros

Desde la raíz del proyecto, con Docker Desktop y Compose compatibles con `include`:

```powershell
docker compose up -d --build
docker compose ps
```

En una instalación nueva, preparar primero `.env` a partir de `.env.example` con secretos propios. En una instalación existente, conservar `.env` y todos los volúmenes. Las migraciones añaden columnas sin recalcular ni reemplazar las huellas antiguas. Los procesos de inicialización crean identidades y certificados solamente cuando faltan; los arranques siguientes conservan los ledgers. El portal sigue en `http://localhost:8082/pages/workflow.html`, salvo cambio de `LTG_PORT`.

| Variable | Valor inicial | Efecto |
|---|---:|---|
| `BATCH_MAX_RECORDS` | 50 | Máximo de registros por lote automático |
| `BATCH_MAX_AGE_SECONDS` | 20 | Espera máxima objetivo antes del cierre; un lote lleno cierra antes |
| `WORKER_INTERVAL_SECONDS` | 5 | Pausa entre ciclos, adicional al tiempo de trabajo |
| `INTEGRITY_VERIFY_INTERVAL_SECONDS` | 300 | Antigüedad a partir de la cual un registro vuelve a ser candidato a verificar |
| `INTEGRITY_VERIFY_BATCH_SIZE` | 100 | Registros revisados por ciclo; la carga puede ampliar el intervalo real |
| `WITNESS_PUBLISH_INTERVAL_SECONDS` | 30 | Intervalo mínimo entre intentos automáticos de publicación |
| `RETENTION_DAYS_JSON` | `{}` | Días por tipo autorizado, definidos por el responsable institucional |

Los certificados de laboratorio caducan al año. Su renovación y custodia deben planificarse antes de un uso institucional. Las credenciales del Gateway y del testigo son diferentes. Las identidades MSP administrativas no se montan en el chaincode ni en la aplicación.

## Pruebas y evidencia

Con el stack levantado, ejecutar:

```powershell
python backend/tests/run_blockchain_acceptance.py
```

La batería detiene brevemente el Gateway, el orderer y el testigo, y los arranca de nuevo en un bloque de recuperación. Debe ejecutarse durante una ventana de demostración. La supresión utiliza registros sintéticos y una cuenta privilegiada temporal que se elimina al terminar. Los documentos originales y las causas existentes no se suprimen.

El resultado queda en [evidencias/BLOCKCHAIN_VALIDACION.json](evidencias/BLOCKCHAIN_VALIDACION.json), con fecha, duración, comprobaciones y resultados. Las pruebas abarcan:

- Hashes JCS, sal, formatos históricos, firmas, rotación de claves y documentos originales alterados o ausentes.
- Idempotencia concurrente, rollback, caminos Merkle persistidos, cinco metadatos del contrato y recuperación de recibos.
- Alteraciones de contenido, sal, posición, prueba, metadatos del lote, fecha del acceso y orden de supresión.
- Identidad MSP sin permiso, rechazo de sobrescritura y misma raíz confirmada por ambos pares.
- Testigo: cuatro campos permitidos, credencial separada, repetición idempotente, conflicto y lectura directa autenticada por firma.
- Autorización por causa, rol de protección de datos, alcance aprobado, supresión lógica y prohibición de reingesta.
- Flujo XAI y revisión humana preexistente, comprobación de Besu histórico y recuperación tras una caída real.

Ejecución del 2026-11-24, 15:14, hora de Ecuador:

| Grupo | Resultado |
|---|---:|
| Pruebas unitarias y regresiones | 95/95 |
| Contrato Fabric y ambos pares | 3/3 |
| Integración Blockchain | 37/37 |
| Flujo completo XAI, revisión, seguridad y anclaje | 50/50 |
| Permisos de Blockchain, supresión y caída real | 17/17 |
| Renderizado y escape de interfaz XAI | 6/6 |

La medición de rendimiento usa cinco grupos de diez registros sintéticos e incluye escritura, anclaje, testigo y verificación. Su p95 es descriptivo de esa muestra local; no representa un compromiso de capacidad o disponibilidad institucional.

En esa ejecución los cinco grupos tardaron 1,968; 1,872; 1,816; 1,844 y 1,841 segundos. El p95 de la muestra fue **1,968 segundos por grupo de diez registros**, con las 50 verificaciones correctas.

## Supresión y retención

La API requiere `data-protection-officer` para `POST /api/v1/integrity/suppressions/preview`, `POST /api/v1/integrity/suppressions` y `GET /api/v1/integrity/retention`. Ese rol debe asignarse al responsable correspondiente en Keycloak. Los roles de juez y auditor no lo reciben implícitamente.

La vista previa expande la orden a los registros relacionados de las causas afectadas. La ejecución exige el mismo conjunto en `approved_record_ids` y un UUID `order_id`; si el alcance cambió, responde `409`. En una transacción se eliminan los resultados y revisiones locales, las asignaciones y el índice, y se vacían contenido, sal y referencia de sujeto en los registros. Se conservan hash, hoja, prueba y marca de supresión; la orden genera un nuevo registro auditable para anclaje asíncrono.

`SUPPRESSED` significa que se comprueba la pertenencia del compromiso conservado. Devuelve `valid: false` para el contenido y `membership_valid: true` cuando la prueba sigue siendo correcta. No afirma que se pueda reconstruir lo eliminado. Las confirmaciones abarcan los módulos locales de expediente, workflow e integridad; la fuente externa queda identificada como excluida y de solo lectura. La retención de bitácoras, respaldos y originales institucionales pertenece a la política de sus custodios.

## Testigo externo y cierre institucional

El servicio local demuestra el protocolo. Para satisfacer la independencia de S7, la otra entidad debe desplegar y operar el servicio con **sus propias claves, almacenamiento y administración**. La plantilla `infrastructure/witness/compose.external.example.yml` y el `Dockerfile` permiten desplegarlo sin la aplicación ni las identidades de Fabric.

En el servidor de la entidad operadora:

1. Preparar `tls/server.crt`, `tls/server.key` y `tls/ca.crt`. El certificado debe cubrir el nombre HTTPS externo y `localhost` para el chequeo local. Usar la CA acordada para el piloto.
2. Generar una clave Ed25519 en `tls/signing.key` y entregar únicamente su clave pública al verificador. Crear un token aleatorio exclusivo en `tls/token`.
3. Definir `WITNESS_OPERATOR` y ejecutar `docker compose -f compose.external.example.yml up -d --build` dentro de esa carpeta. El puerto publicado es 443.
4. Entregar por un canal autorizado el certificado CA, el token de publicación y la clave pública. La clave privada de firma permanece con el testigo.

En este proyecto, montar los tres archivos de cliente como solo lectura tanto en `app` como en `worker`, mediante un archivo adicional de Compose. Configurar las rutas dentro de los contenedores:

```dotenv
WITNESS_URL=https://nombre-acordado-del-testigo
WITNESS_TLS_CA=/external-witness/ca.crt
WITNESS_TOKEN_FILE=/external-witness/token
WITNESS_PUBLIC_KEY_FILE=/external-witness/trusted-witnesses.pem
WITNESS_INDEPENDENT=1
```

El PEM de confianza puede contener varias claves públicas. Conservar en él la clave local anterior junto a la nueva permite verificar recibos históricos. No se redistribuyen ni sobrescriben automáticamente las raíces históricas: los nuevos lotes se publican en el destino configurado. `WITNESS_INDEPENDENT=1` declara la configuración; por sí sola no demuestra independencia administrativa.

El cierre institucional debe dejar evidencia de un lote nuevo confirmado en Fabric, su recibo obtenido directamente del testigo externo, la comprobación de firma con una clave entregada por ese operador y una prueba de indisponibilidad y recuperación. Deben quedar identificados el custodio, los plazos de retención y el procedimiento de renovación de claves. Esas decisiones y ese despliegue externo no se pueden sustituir con más documentos de casos judiciales.

## Demostración para el tutor

1. Abrir el portal e iniciar sesión como juez de prueba; seleccionar una causa y pulsar **Evaluar con agentes**.
2. Mostrar la explicación XAI y esperar el anclaje. Señalar **Fabric**, canal, transacción, bloque, raíz y estado del testigo.
3. Pulsar **Verificar explicación y anclaje**. Explicar que la raíz se consulta al ledger y el contenido se recalcula.
4. Mostrar **Ver procedencia del registro** y **Descargar prueba verificable**. La prueba descargada no contiene el documento ni la sal.
5. Presentar el archivo de evidencia de pruebas y destacar manipulación detectada, permisos y recuperación real.
6. Explicar el alcance: piloto funcional local, un orderer y testigo local; la independencia institucional queda como aceptación externa identificada.

Para comprobar una descarga fuera del servidor, instalar las dependencias de `backend/requirements.txt` en un entorno Python y, desde `backend`, ejecutar:

```powershell
python -m pilot.integrity.portable ruta/prueba-integridad.json --witness-public-key ruta/testigo-confiable.pem
```

La clave pública debe recibirse de un custodio confiable por separado. Este comando comprueba pertenencia y firma del testigo; no verifica el contenido eliminado ni consulta en vivo la cadena. La verificación completa se hace desde la API autenticada del piloto.

## Referencias técnicas

- [Fabric Gateway para Java](https://hyperledger.github.io/fabric-gateway/main/api/java/): cliente oficial usado por el puente.
- [Chaincode como servicio externo](https://hyperledger-fabric.readthedocs.io/en/release-2.5/cc_service.html): mecanismo de ejecución del contrato.
- [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785): canonicalización JSON.
- [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162): construcción y pruebas del árbol Merkle.
