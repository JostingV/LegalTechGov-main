# ADR-017 — Zero Trust en el piloto local
- **Estado actual (2026-12-20):** reemplazada por [ADR-019](ADR-019-arquitectura-simple-del-piloto.md). Se conserva como registro histórico; describe una arquitectura que ya no se despliega.

- Fecha: 2026-11-25.
- Estado: implementado y sometido a pruebas locales; las diferencias respecto de la arquitectura complementaria requieren validación académica.
- Continúa ADR-015 (monolito modular) y ADR-016 (Fabric).
- Decisión del usuario: piloto local, sin acceso a Active Directory institucional.

## Contexto

S9, S11 y S14 piden denegación por defecto, identidad centralizada, control por rol y asignación vigente, protección de comunicaciones, gestión de certificados, auditoría, alertas y dos réplicas de Keycloak incluso en piloto. El repositorio utiliza PostgreSQL y un monolito Python con un trabajador, mientras los documentos complementarios describen servicios separados, MariaDB y un broker.

No se interpreta que una prueba local sustituya la validación de AD, SATJE, una PKI institucional ni un testigo independiente. Tampoco se convierte el porcentaje de pruebas aprobadas en un porcentaje de cumplimiento arquitectónico.

## Decisiones implementadas

1. **Identidad:** dos Keycloak en modo `start`, PostgreSQL y cachés distribuidas `jdbc-ping`, detrás de un proxy HTTPS. El antiguo H2 queda detenido en el perfil `legacy-identity`, conservado para recuperación. Se exportó el realm antes de migrar y se conservaron sus identificadores. Las sesiones anteriores requieren nuevo inicio de sesión.
2. **Navegador:** se mantiene un BFF confidencial con Authorization Code, PKCE S256, `state` y `nonce`. El navegador recibe una cookie opaca Secure/HttpOnly/SameSite; los tokens quedan en el servidor. Es una adaptación del cliente público SPA de S9, no una implementación literal de ese cliente.
3. **Autorización:** JWT firmado con RS256, emisor, audiencia, expiración y perfil comprobados; introspección en cada petición para detectar sesiones revocadas. Asignaciones con vigencia máxima de 300 segundos, conciliación cada 60 segundos y eventos versionados que impiden reactivar una revocación por un evento antiguo.
4. **Red:** proxy público HTTPS, conexión mTLS al proxy del API y socket Unix hacia Uvicorn. Redes privadas por relación con identidad, base, anclaje, testigo y control. El trabajador no pertenece a la red de identidad. Las APIs desconocidas quedan denegadas.
5. **Identidades de servicio:** CA local, certificados de 24 horas para los servicios propios, renovación automática y CRL. Cada proceso recibe su volumen de identidad; la clave de CA permanece en el custodio. Rotación y revocación mediante CLI de operador. Los certificados nativos MSP/TLS de Fabric conservan su ciclo de vida separado.
6. **Base:** autenticación por certificado y TLS 1.3. Roles distintos para API, trabajador, migrador e IdP. El API no puede crear tablas ni modificar o borrar accesos ya auditados; el trabajador no puede escribir evaluaciones. Es separación por proceso, no una base independiente por cada módulo lógico.
7. **Contenido sensible:** AES-256-GCM por campo, con clave fuera de PostgreSQL, nonce aleatorio, dominio autenticado y versión de clave. La migración conserva el valor lógico que se utilizó para los anclajes históricos. No equivale a TDE del volumen, de los metadatos ni de los archivos originales.
8. **Operación:** alertas persistentes por denegaciones repetidas, incidentes de certificados y divergencias de integridad, con registro anclable y rol específico para atenderlas. Se probó contención automática de una identidad de servicio que viola la relación permitida del portal.
9. **Blockchain:** mTLS en la fachada Java, entre el cliente Gateway y peers, y en peers/orderer; se conserva la identidad MSP de firma. El testigo local exige mTLS y credencial de escritura independiente. Besu histórico se consulta a través de una fachada que permite únicamente métodos de lectura.

## Límites que esta ADR no resuelve

- No se validó federación con AD ni lectura de un SATJE institucional en vivo.
- No hay separación de cada contexto de negocio en procesos/bases independientes, broker Artemis ni réplica de PostgreSQL.
- Los documentos fuente locales y ciertos metadatos no están cifrados por esta integración; los fragmentos XAI se conservan cifrados para mantener la explicación verificable. Esto difiere del criterio literal de no persistencia de anexos/fragmentos de S9/S14.
- No se desplegó una plataforma central de OpenTelemetry/SIEM ni se validó revocación en menos de cinco minutos para todas las plataformas y protocolos.
- La red nativa de Fabric mantiene certificados propios y TLS nativo; no se certifica que toda conexión de la plataforma tenga las mismas restricciones/ciclo de vida de TLS 1.3 que los servicios propios. Besu mantiene RPC HTTP en su red privada, accesible desde la fachada de lectura.
- El custodio local no es un HSM ni un gestor institucional de secretos. La protección frente al administrador del host, recuperación de claves y cifrado de copias de respaldo siguen siendo responsabilidades operativas.
- Actualización posterior: [ADR-018](ADR-018-workflows-opendata-piloto.md) implementa lotes COGEP, identificadores aleatorios por caso/lote, guardián de consultas, auditoría y checkpoints. Las reglas y el caso de uso institucional de medidas de protección siguen siendo una adaptación pendiente.

Estas diferencias se registran expresamente. La ADR no declara satisfechos los requisitos ausentes ni modifica por sí sola el Plan de Tesis.

## Verificación

Ejecutor: `backend/tests/run_zero_trust_acceptance.py`. Resultado reproducible y huellas de archivos en `docs/evidencias/ZERO_TRUST_VALIDACION.json`; detalle de seguridad en `ZERO_TRUST_E2E.json`.

Las pruebas cubren TLS y certificado cliente, privilegios SQL, cifrado, sesión BFF, asignaciones caducadas/revocadas, rotación de refresh token, revocación OIDC, contención del certificado de prueba y caída individual de ambos nodos de Keycloak. Incluyen las regresiones de XAI y Blockchain.
