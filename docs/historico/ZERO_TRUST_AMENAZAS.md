# Modelo de amenazas del piloto Zero Trust

Fecha: 2026-11-25. Método: STRIDE. Es un análisis del piloto implementado, no un pentest independiente.

## Activos y fronteras

Activos: documentos locales, explicaciones/revisiones, asignaciones, sesiones, bitácora de accesos, raíces y pruebas Merkle, claves de cifrado, CA y certificados, credenciales OIDC, identidades MSP, recibos del testigo y respaldos.

Fronteras: navegador/entrada HTTPS; entrada/proxy del API; API/socket local; aplicación/plataformas; roles de usuario; API/trabajador/migrador SQL; contenedores/host Docker; dominio del registro/dominio del testigo. En este laboratorio ambos dominios están bajo el mismo operador.

| Categoría | Amenaza concreta | Control implementado | Prueba o riesgo residual |
|---|---|---|---|
| Suplantación | JWT falso, otro emisor/audiencia o token ID usado como acceso | Firma RS256, perfil, emisor/audiencia y tiempo; introspección | Pruebas unitarias y revocación real de sesión |
| Suplantación | Servicio no autorizado accede al API | mTLS y relación permitida por identidad | Certificado ausente rechazado; identidad probe contenida |
| Suplantación | Robo/reutilización de refresh token | Tokens en BFF, rotación y sesión corta/inactiva | Reutilización rechazada; un host/BFF comprometido sigue siendo crítico |
| Manipulación | Cambiar contenido, sal, fecha o prueba | AES-GCM, compromisos Merkle, Fabric y testigo | Regresiones detectan alteraciones; administrador del host conserva privilegios amplios |
| Manipulación | Evento antiguo restaura acceso revocado | Versión monotónica, idempotencia y fuente autoritativa local | La conciliación no revierte la revocación |
| Repudio | Borrar o reescribir accesos | Roles SQL sin UPDATE/DELETE en bitácora y checkpoints anclados | Pruebas SQL negativas y verificación de hashes; superusuario requiere controles externos |
| Divulgación | Leer otra causa por identificador | Rol y asignación vigente por petición | BOLA y caducidad probadas; se confía en administración de identidades y fuente local |
| Divulgación | Leer un volcado de contenido sensible | Cifrado de campos con clave fuera de la base | No cubre metadatos, originales, backup previo ni copia del volumen de claves |
| Divulgación | Publicar anexos en Blockchain/testigo | Esquemas restringidos a huellas/metadatos | Pruebas de rechazo de campos adicionales |
| Divulgación | Tokens/datos en telemetría | Cookies HttpOnly, sin access log de Uvicorn, alertas HMAC, logs minimizados | Falta auditoría integral de todas las plataformas y colector central |
| Denegación | Caída de un IdP | Dos nodos, caché distribuida y proxy con timeout de conexión acotado | Login/API probados con cada nodo detenido; host y DB únicos siguen siendo puntos de fallo |
| Denegación | Caída de ledger/testigo | Outbox durable, reintentos y separación de evaluación/anclaje | Prueba de caída y recuperación conserva raíz/registro |
| Denegación | Ataques repetidos a autenticación | Política de fuerza bruta y límites del proxy | No se realizó prueba volumétrica ni validación DDoS |
| Elevación | Juez cambia asignaciones o suprime evidencia | Roles específicos separados y autorización de servicio | Pruebas de denegación; el administrador de Keycloak puede otorgar roles |
| Elevación | API usa privilegios de migrador | Certificados, roles y volúmenes separados | DDL y modificación de auditoría rechazados desde identidad API |

## Respuesta y recuperación

El operador revisa alertas y evidencias, determina el alcance y utiliza revocación/rotación de identidad cuando corresponda. La contención automática del proxy se aplica a una identidad válida que viola una relación de servicio; no revoca certificados por un error de permisos de un usuario final.

Para restaurar: corregir la causa, rotar la identidad afectada, comprobar las conexiones y verificar la integridad. La atención de una alerta registra quién y cuándo la atendió; no demuestra por sí sola que el incidente esté resuelto.

Pendientes: ejercicios de restauración completa desde backup, cifrado del host y respaldos, aislamiento por módulo de negocio, cobertura de incidentes de cada plataforma, colector central, ciclo de claves de datos y certificados nativos Fabric, revisión independiente y pruebas de capacidad. No se declara cobertura total STRIDE por la sola existencia de esta tabla.
