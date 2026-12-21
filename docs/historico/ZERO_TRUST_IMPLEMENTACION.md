# Implementación de Zero Trust — piloto local

Fecha de revisión: 2026-11-25. Alcance acordado: **piloto local sin Active Directory institucional**.

## Resultado y alcance

Aceptación inicial de seguridad (2026-11-25): **275 comprobaciones aprobadas**. La ampliación de Workflows/Open Data elevó la regresión conjunta a **292** (131 unitarias, 3 del contrato Fabric, 37 de integración Blockchain, 50 del flujo completo, 17 de autorización/recuperación Blockchain, 6 de frontend y 48 escenarios de Zero Trust). Incluyendo las pruebas específicas nuevas y el aislamiento de permisos después de los reinicios, la aceptación consolidada tiene **379 comprobaciones aprobadas**; véase [Workflows y Open Data](WORKFLOWS_OPENDATA_IMPLEMENTACION.md). También se ejecutaron el benchmark local y el mantenimiento. Los servicios quedaron activos tras las pruebas.

El piloto incorpora controles ejecutables de identidad, autorización, aislamiento, cifrado, auditoría y respuesta. No es correcto afirmar que reproduce al 100 % la arquitectura institucional S9/S11/S14. Las adaptaciones y requisitos pendientes están identificados en la matriz de este documento y en [ADR-017](../adr/ADR-017-zero-trust-piloto-local.md).

La evidencia de aceptación es [ZERO_TRUST_VALIDACION.json](evidencias/ZERO_TRUST_VALIDACION.json), con detalle en [ZERO_TRUST_E2E.json](evidencias/ZERO_TRUST_E2E.json). `completed` y `all_passed` deben ser verdaderos antes de presentar una ejecución como terminada. La aprobación de las pruebas significa que los escenarios comprobados funcionaron; no certifica ausencia de vulnerabilidades ni cumplimiento institucional completo.

## Dependencias verificadas

La revisión inicial encontró avisos conocidos en cuatro paquetes. Se actualizaron PyJWT de 2.10.1 a 2.15.1, pypdf de 6.0.0 a 7.1.1, python-multipart de 0.0.20 a 0.0.34 y Starlette de 0.46.2 a 1.10.0, con FastAPI 0.165.0 para mantener compatibilidad. También se fijó cryptography 50.0.2. Las versiones instaladas se conservan como restricciones en `backend/requirements.lock`.

El análisis posterior de `pip-audit` no reportó avisos conocidos en los 66 paquetes Python de la aplicación ni en los 3 del custodio. Evidencias: [aplicación](evidencias/ZERO_TRUST_DEPENDENCIAS.json), [custodio](evidencias/ZERO_TRUST_DEPENDENCIAS_CUSTODIO.json) y [situación previa](evidencias/ZERO_TRUST_DEPENDENCIAS_ANTES.json). El alcance excluye paquetes del sistema operativo, JVM, npm y plataformas externas; no es una garantía de ausencia de vulnerabilidades.

Para repetir la consulta de versiones instaladas, en un contenedor efímero sin datos de casos:

```text
docker run --rm -v ./infrastructure/security:/scripts:ro -v ./docs/evidencias:/evidence --entrypoint python legaltechgov/pilot:week9 /scripts/audit_dependencies.py --output /evidence/ZERO_TRUST_DEPENDENCIAS.json
```

La consulta envía nombres y versiones públicas de paquetes al servicio de avisos de PyPI. No modifica el contenedor de la aplicación en ejecución.

## Fuentes contrastadas

Archivos de `../Componente complementario`:

- `S9 - Arquitectura de seguridad (BORRADOR v2).docx`.
- `S11 - Matriz de controles (BORRADOR).docx`.
- `S14 - Guia de implementacion arquitectonica (BORRADOR).docx`.
- ADRs del componente y ADR-015/ADR-016 del repositorio.

S11 expresa contribución a un marco de seguridad, no certificación organizacional. Los criterios institucionales no se pueden validar con cuentas de demostración.

## Controles que pueden demostrarse

| Capacidad | Comportamiento verificable |
|---|---|
| Identidad | Dos Keycloak en producción; inicio de sesión disponible con cualquiera de los dos nodos detenido |
| Sesión | Código + PKCE S256, estado y nonce; cookie opaca Secure/HttpOnly/SameSite; tokens en el BFF |
| Token | RS256, emisor, audiencia, tiempo y perfil; introspección en cada petición; token de una sesión revocada rechazado antes de su expiración |
| Autorización | Rol y causa asignada; denegación de rutas no registradas; rechazo de acceso cruzado a causas |
| Asignaciones | Caducidad 300 s; conciliación 60 s; revocación por evento aplicada en la siguiente petición; versión e idempotencia |
| Transporte | HTTPS público; mTLS/TLS 1.3 en servicios propios y PostgreSQL; Uvicorn sólo por socket Unix en Compose |
| Certificados | Identidad individual, vida de 24 h, renovación automática, rotación de clave y CRL |
| Aislamiento | Redes privadas por relación y volúmenes separados; sólo el proxy publica puertos en 127.0.0.1 |
| Privilegios SQL | API y trabajador sin credenciales de administrador; migración separada; denegación de modificación de la bitácora y de DDL desde el API |
| Cifrado | AES-256-GCM de contenido sensible, revisión y sal; clave fuera de la base; anclajes históricos conservados |
| Auditoría | Decisiones y finalización de peticiones API, correlación, cadena de hashes y checkpoints anclados |
| Alertas | Denegaciones reiteradas, certificados e integridad; persistencia, evidencia anclable y atención autorizada |
| Contención | Identidad de prueba que intenta entrar por una relación no permitida: rechazo, revocación automática, CRL y alerta |
| Blockchain | Fabric conserva raíces, pruebas y recuperación; testigo local con certificado cliente y credencial independiente |

La renovación automática de certificados está configurada; la prueba de aceptación ejerce rotación/revocación explícita y contención. No equivale a un ensayo de operación de varias semanas.

## Topología implementada

```mermaid
flowchart LR
    U[Navegador] -->|HTTPS| E[Proxy de entrada]
    E -->|mTLS 1.3| P[Proxy del API]
    P -->|Socket Unix| A[API y BFF]
    E -->|mTLS 1.3| K1[Keycloak A]
    E -->|mTLS 1.3| K2[Keycloak B]
    A -->|mTLS 1.3 interno| E
    A -->|Certificado y TLS 1.3| D[(PostgreSQL)]
    W[Trabajador] -->|Certificado y TLS 1.3| D
    K1 -->|Certificado y TLS 1.3| D
    K2 -->|Certificado y TLS 1.3| D
    A -->|mTLS 1.3| G[Gateway Java]
    W -->|mTLS 1.3| G
    G -->|mTLS y firma MSP| F[Fabric: dos peers y un orderer]
    G -->|Lectura histórica privada| B[Besu]
    A -->|mTLS 1.3| T[Testigo local]
    W -->|mTLS 1.3| T
    W -->|mTLS 1.3| C[Custodio local y eventos PKI]
```

`front`, `identity`, `database`, `anchor-api`, `witness-api` y `control` limitan relaciones. La plataforma Fabric/Besu conserva `ltg-net`; no se declara microsegmentación por cada comunicación de ese segmento. El volumen del socket sólo se comparte entre API y su proxy.

## Archivos involucrados

| Ubicación | Función |
|---|---|
| `docker-compose.yml`, `compose.security.yml` | Despliegue, dos IdP, redes, volúmenes, permisos y migración |
| `compose.blockchain.yml` | mTLS nativo de Fabric y testigo |
| `infrastructure/security/authority.py` | CA local, certificados, CRL, renovación, contención y eventos |
| `infrastructure/security/prepare_realm.py` | Preparación del realm migrado, políticas y contraseñas aleatorias locales |
| `infrastructure/security/proxy/` | HTTPS, mTLS, relaciones permitidas, balanceo y recarga de certificados |
| `infrastructure/security/postgres/` | TLS, certificados de clientes, roles y recarga |
| `backend/pilot/security/` | OIDC, sesiones, permisos, gateway, auditoría, cifrado, migración y alertas |
| `backend/pilot/expediente/assignments.py` | Vigencia, conciliación y eventos de asignación |
| `backend/pilot/db.py`, `config.py`, `worker.py` | Persistencia, parámetros, mantenimiento y recolección de eventos |
| `backend/pilot/integrity/`, `infrastructure/fabric/`, `infrastructure/witness/` | Identidades y comunicaciones de integridad |
| `frontend/assets/js/tab-pilot.js` | Sesión y panel de seguridad visible para auditor/operador |
| `backend/tests/test_zero_trust.py` | Regresiones de tokens, cifrado y sesiones concurrentes |
| `backend/tests/security_scenarios.py`, `e2e_zero_trust.py` | Pruebas de infraestructura, asignaciones, contención y continuidad |
| `backend/tests/run_zero_trust_acceptance.py` | Ejecución conjunta y evidencia sin secretos |

`storage/security/` está excluido de Git. Contiene la CA pública exportada, las credenciales locales de demostración y copias de configuración previas. Las claves privadas de los servicios y de cifrado se conservan en volúmenes Docker, no en los JSON de evidencia.

## Cómo utilizar y demostrar el piloto

1. Desde la raíz del repositorio, ejecutar `docker compose up -d --build`.
2. Abrir `https://localhost:8443/pages/workflow.html`. Keycloak se expone en `https://localhost:8444`. Los puertos HTTP anteriores redirigen a HTTPS.
3. Consultar en privado `storage/security/demo-users.json` para las contraseñas locales. No usar las antiguas contraseñas del realm ni incluir este archivo en la tesis, capturas o Git.
4. La CA local no se instala automáticamente en Windows. Importar **únicamente** `storage/security/ca.crt` en el almacén de confianza del usuario si se decide confiar en este laboratorio. Revisar previamente su huella con `certutil -hashfile storage\security\ca.crt SHA256`. No desactivar la validación TLS del navegador o de los clientes.
5. Entrar con `juez.demo` para mostrar las causas asignadas, la evaluación XAI y su anclaje. Entrar con `auditor.demo` para mostrar el panel de seguridad y las alertas.
6. Ejecutar `python backend/tests/run_zero_trust_acceptance.py` para reproducir la aceptación. La suite detiene brevemente nodos locales, usa identidades sintéticas y restaura los servicios. No ejecutar durante una demostración simultánea.

El cliente `legaltech-tests` permite password grant únicamente como instrumento del laboratorio, con secreto privado. El portal utiliza Authorization Code + PKCE. Antes de un despliegue institucional debe retirarse ese cliente de pruebas y reemplazarse la fuente local de asignaciones.

Para crear un operador permanente, el administrador de Keycloak asigna `security-operator` a una cuenta separada. `assignment-manager` permite cambios de asignación y `data-protection-officer` permite el flujo de supresión. No se agregan estos privilegios a la cuenta de juez.

### Operación de certificados

```text
docker compose exec -T security-manager python authority.py rotate app
docker compose exec -T security-manager python authority.py rotate-key app
docker compose exec -T security-manager python authority.py revoke app
```

`rotate` renueva el certificado; `rotate-key` cambia la clave y revoca el certificado anterior; `revoke` retira la identidad y puede dejar el servicio sin acceso. Son acciones del operador del host. Los nombres válidos están en `NAMES` de `authority.py`. La identidad `probe` se usa sólo en pruebas.

Las claves de cifrado incluyen un identificador y permiten leer versiones anteriores. Aún no se automatiza la rotación/re-cifrado global de claves de datos ni de todos los secretos de plataforma; no retirar una clave antigua mientras existan registros cifrados con ella.

### Migración y recuperación

Se exportó el realm con Keycloak detenido. El volumen H2 antiguo se conserva en `kcdata`; no arrancar el perfil antiguo junto al proxy en los mismos puertos. La base anterior se respaldó en `before-zero-trust.dump`, dentro de `pgdata`, antes de cifrar campos. Ese respaldo anterior no adquiere cifrado por la migración y exige protección del host.

La reversión exige recuperar conjuntamente base, configuración, identidades y claves; cambiar sólo la imagen del API dejaría al código anterior sin capacidad de leer los campos cifrados. No borrar volúmenes para reiniciar una demostración. El API mantiene las sesiones en memoria: al reiniciarlo se requiere nuevo inicio de sesión, aunque el IdP tenga dos nodos.

## Matriz de S11

Estados: **I** implementado en el piloto; **A** adaptación explícita; **P** parcial o no validado en todo su alcance; **E** requiere entorno institucional. Estos estados no tienen pesos equivalentes y no se suman como un porcentaje de seguridad.

| CTL | Requisito resumido | Estado | Evidencia o diferencia |
|---|---|---|---|
| 01 | Federación AD | E | El usuario confirmó que no dispone de AD; cuentas locales |
| 02 | Código + PKCE, cliente público | A | BFF confidencial + PKCE S256; tokens fuera del navegador |
| 03 | Tokens cortos y refresh rotatorio | I | 300 s, rotación, rechazo de refresh reutilizado |
| 04 | Firma, emisor, audiencia y expiración | I | Validación JWT y pruebas de perfiles inválidos; introspección |
| 05 | Fuerza bruta | I | Política Keycloak activa y limitación en proxy; sin certificación de resistencia a DDoS |
| 06 | Rol, causa y antigüedad de asignación | I | Autorización en gateway/servicio; caducidad comprobada |
| 07 | Revocación y conciliación | I | Evento versionado; siguiente petición; conciliación no revierte revocación |
| 08 | Rol específico de supresión | I | DPO separado; pruebas de autorización y alcance |
| 09 | No dirigir lotes a un juez | I | Guardián de criterios COGEP; filtros dirigidos rechazados y auditados, ADR-018 |
| 10 | No agregar resultados por juez | I | APIs de lotes y Open Data no admiten dimensiones ni filtros por juez; pruebas negativas |
| 11 | Gobierno de XAI por rol | A | Roles separados para evaluación, revisión y conocimiento; no todo el gobierno institucional |
| 12 | Certificados cortos y rotación | P | Servicios propios con 24 h y renovación; ciclo nativo Fabric separado |
| 13 | mTLS TLS 1.3 entre servicios | P | Aplicado a servicios propios; no se certifica uniformidad de cada enlace nativo de plataforma |
| 14 | Sólo relaciones C4 permitidas | P | Redes y políticas del piloto; segmento Fabric/Besu compartido; no C4 original completo |
| 15 | Cifrado con plataformas | P | PostgreSQL/Keycloak/Fabric protegidos; tramo RPC Besu histórico privado usa HTTP |
| 16 | Gestor de secretos y rotación | P | Custodio local y volúmenes; no Vault/HSM ni rotación global de todo secreto |
| 17 | Identidad de anclaje autorizada | I | Firma MSP y rechazo de escritor no autorizado en contrato real |
| 18 | Credenciales/base por servicio | A | Roles por API, trabajador, migrador e IdP; módulos del monolito comparten proceso |
| 19 | Cifrado en reposo/TDE | P | AES-GCM de campos; no TDE de metadatos, fuente ni respaldo anterior |
| 20 | Hash y sal | I | Esquema S7, JCS, sal aleatoria y prueba de integridad |
| 21 | Testigo externo | A | Recibos firmados de testigo local; independencia institucional pendiente |
| 22 | No persistir copias de anexos | P | Fuentes locales y fragmentos XAI cifrados; diferencia explícita con S9/S14 |
| 23 | Retención | P | Política configurable y supresión autorizada; plazos institucionales no inventados |
| 24 | Juez seudónimo aleatorio por causa | A | UUID aleatorio por caso/lote sin identidad de juez almacenada; apertura por asignación auditada, sin revelar juez en esta adaptación COGEP |
| 25 | Telemetría seudonimizada | A | Alertas con HMAC, logs operativos minimizados; no plataforma central completa |
| 26 | Sin datos personales por correo | I | El piloto no envía correos de casos |
| 27 | Sólo raíces y metadatos en cadena/testigo | I | Validación de esquema; pruebas de rechazo de campos adicionales |
| 28 | Confirmación de supresión | I | Confirmaciones de módulos locales y tombstone; no borrado del SATJE de origen |
| 29 | No enviar datos a LLM externo | I | No hay LLM externo en la evaluación |
| 30 | Auditar accesos permitidos y denegados | A | API protegida y autenticación; salud mínima y recursos estáticos excluidos |
| 31 | Auditar inferencia/evaluación | I | Evaluaciones, trazas y evidencias ancladas |
| 32 | Auditar solicitudes de lotes, incluso rechazadas | I | Lotes COGEP aceptados/rechazados y aperturas auditados; eventos de integridad de rechazos |
| 33 | Verificación periódica | I | Trabajador verifica registros y testigo; recuperación probada |
| 34 | Telemetría común | P | JSON, correlación y auditoría; falta colector OpenTelemetry/SIEM |
| 35 | Alertar mTLS y retirar certificado en <5 min | P | Escenario del portal probado; no todos los extremos/protocolos tienen esa cobertura |
| 36 | Alertas por denegaciones reiteradas | I | Ventana y umbral, persistencia y atención por rol |
| 37 | Alertas de divergencia | I | Verificación periódica emite alerta persistente cuando detecta alteración |
| 38 | LLM sin herramientas autónomas | I | No se utiliza LLM autónomo |
| 39 | Verificación literal de evidencia | I | Comprobaciones XAI y regresiones documentales |
| 40 | Revisión humana | I | Hallazgos sujetos a confirmación y separación de funciones |
| 41 | Cálculos deterministas | I | Reglas y contrafactuales reproducibles |
| 42 | Entrega durable e idempotencia | A | Outbox SQL y trabajador; no Artemis |
| 43 | SATJE de sólo lectura | A | Adaptador de archivos locales; no conexión institucional validada |
| 44 | Disponibilidad de plataforma | P | Dos IdP probados; una base, un API, sin broker activo/pasivo |
| 45 | Estado de workflow persistente | I | Cola nueva con checkpoint cifrado por agente, reanudación y reintentos probados; API síncrona antigua solo por compatibilidad |
| 46 | Inventario | I | Compose y mapa de archivos/activos de este documento |
| 47 | Relaciones arquitectónicas | A | Diagrama del piloto y ADR-017; difiere del C4 complementario |
| 48 | STRIDE | I | Modelo de amenazas y límites en el documento adjunto |
| 49 | Configuración documentada/versionable | I | Archivos Compose, plantillas sin contraseñas de usuarios y pruebas reproducibles |

## Qué presentar al tutor

Una formulación defendible: **«Implementé y validé controles Zero Trust en el piloto local: identidad redundante, autorización continua por rol y causa, mTLS, cifrado de campos, auditoría anclada y contención de una identidad de servicio. La matriz distingue las adaptaciones y los requisitos institucionales pendientes».**

Demostración sugerida (10–15 minutos): iniciar sesión como juez, mostrar causas autorizadas y una evaluación; mostrar en el informe el 403 de otra causa y de una asignación caducada; entrar como auditor y mostrar alertas; enseñar el resultado de revocación y las dos pruebas de caída de Keycloak; cerrar con el diagrama, la matriz y los pendientes.

Para declarar cumplimiento literal completo se necesitan, además de las pruebas locales: resolver las diferencias de servicios/bases/broker y disponibilidad, completar el gobierno y el caso de uso institucional de medidas de protección, protección total en reposo y fuentes, ampliar telemetría y respuesta a todos los extremos, acordar retención y validar las integraciones institucionales autorizadas. Los lotes COGEP ya existen según ADR-018. Agregar más documentos de casos no resuelve las brechas restantes de seguridad.

## Referencias técnicas

- [TLS de Keycloak](https://www.keycloak.org/server/enabletls), [autenticación mutua](https://www.keycloak.org/server/mutual-tls), [caché distribuida](https://www.keycloak.org/server/caching) y [exportación/importación](https://www.keycloak.org/server/importExport).
- [Autenticación PostgreSQL por certificado](https://www.postgresql.org/docs/17/auth-cert.html) y [TLS](https://www.postgresql.org/docs/17/ssl-tcp.html).
- [TLS de NGINX](https://nginx.org/en/docs/http/ngx_http_ssl_module.html).
- [mTLS de Hyperledger Fabric](https://hyperledger-fabric.readthedocs.io/en/latest/enable_tls.html) y [vinculación del certificado cliente del Gateway](https://hyperledger.github.io/fabric-gateway/main/api/java/org/hyperledger/fabric/client/Gateway.Builder.html).
