# ADR-015 — Arquitectura del piloto: monolito modular hexagonal con plataforma de confianza externa
- **Estado actual (2026-12-20):** reemplazada por [ADR-019](ADR-019-arquitectura-simple-del-piloto.md). Se conserva como registro histórico; describe una arquitectura que ya no se despliega.

- **Estado:** aceptado (semana 9)
- **Fecha:** 2026-11-16
- **Actualización de workflows y Open Data 2026-11-25:** [ADR-018](ADR-018-workflows-opendata-piloto.md) incorpora cola durable con checkpoints por agente, lotes de revisión y catálogo con publicación controlada en el esquema `opendata`.
- **Actualización de seguridad 2026-11-25:** [ADR-017](ADR-017-zero-trust-piloto-local.md) documenta dos Keycloak en producción, mTLS, separación de roles SQL, cifrado de campos y los límites pendientes. Las limitaciones de seguridad al final de esta ADR describen su estado histórico original.
- **Actualización 2026-11-24:** [ADR-016](ADR-016-blockchain-fabric-piloto.md) reemplaza la elección de Besu para nuevos anclajes por Fabric conforme a S7. Esta ADR conserva el contexto y las decisiones históricas; se mantiene el monolito modular y la verificación de Besu histórico.
- **Reemplaza:** las dos versiones anteriores de "ADR-015" que se contradecían:
  - `ARQ-PRODUCTO-PILOTO-PLAN-TIC.md` §13 decía "monolito modular".
  - `GUIA_IMPLEMENTACION_ARQUITECTURA_DISTRIBUIDA_PLAN_TIC.md` §26 decía "servicios de grano grueso orientados a eventos".

## Contexto

- El Plan TIC exige un piloto funcional y contenedorizado que integre IA/ML, blockchain, Zero Trust, workflows multiagente y Open Data. También exige validar interoperabilidad, seguridad y rendimiento en **12 semanas**. La integración corresponde a la semana 9.
- El equipo es una sola persona y la carga del piloto es baja (47 expedientes, usuarios de prueba).
- La topología distribuida de la guía (7 servicios propios y 8 de plataforma) viene del componente complementario S1–S14. Ese componente era de diseño (S2, RO-01: la implementación queda fuera del alcance) y tenía otro caso de uso (medidas de protección).
- Su argumento para descartar el monolito (S12, ADR-001: la IA en Python frente a los servicios en Java) no aplica aquí, porque todo el piloto está en Python.

## Decisión

1. **Un único código desplegable** (FastAPI) organizado en módulos hexagonales por contexto acotado:
   - `expediente`: capa anticorrupción.
   - `workflow`: orquestador de agentes.
   - `integrity`: registro inmutable.
   - `security`: Zero Trust.

   Cada módulo tiene su propio esquema PostgreSQL y no hay claves foráneas entre esquemas. La misma imagen se ejecuta en dos procesos: `app` (API y BFF) y `worker` (anclaje).
2. **Las tecnologías del Plan son sistemas reales separados**, integrados por protocolos estándar:
   - Keycloak: OIDC con RS256/JWKS.
   - Hyperledger Besu: red permisionada QBFT, contrato `AuditAnchor`, JSON-RPC.
   - PostgreSQL.
3. **Comunicación asíncrona sin broker.** Los registros de integridad se escriben en la misma transacción que el hecho de negocio y cumplen la función de bandeja de salida. El `worker` los agrupa en lotes Merkle y los ancla.
4. **El motor de reglas COGEP existente se reutiliza como adaptador** del puerto `RuleEnginePort`, sin reescribirlo.
5. **Los endpoints heredados se conservan** detrás del mismo gateway, con denegación por defecto.

## Alternativas consideradas

| Alternativa | Motivo del descarte |
|---|---|
| Servicios de grano grueso + Artemis + mTLS + base por servicio (guía distribuida) | No es viable para una persona en las 4 semanas restantes. La complejidad que añade (outbox/inbox, DLQ, certificados) solo existe porque el sistema estaría distribuido. |
| Monolito actual con tokens HS256 locales y cadena SHA-256 recalculada | No cumple el Plan: no hay un proveedor de identidad real, no hay blockchain y la integridad no detectaba alteraciones. |
| Hyperledger Fabric | El cliente oficial (Gateway SDK) no existe para Python, lo que obligaba a añadir un servicio en Go o Node. La red tiene un costo de puesta en marcha que no cabe en el calendario. Besu cubre "infraestructura blockchain" con una red permisionada y se integra desde Python con web3. |

## Consecuencias

- **Positivas:**
  - Las cinco capacidades son reales y demostrables.
  - La interoperabilidad se da entre sistemas heterogéneos (OIDC, JSON-RPC/EVM, SQL).
  - Los límites entre módulos son verificables.
  - Cada módulo puede extraerse más adelante como servicio sin rediseñar los datos.
- **Negativas y limitaciones declaradas:**
  - No hay mTLS entre workloads.
  - Las sesiones del BFF viven en la memoria de un único proceso.
  - Keycloak corre en modo `start-dev`.
  - La red Besu tiene un solo validador.
  - Las migraciones se hacen con `create_all`; no hay herramienta de versionado de esquemas.

## Evidencia de validación

- `backend/tests/test_pilot.py`: 19 pruebas unitarias (Merkle RFC 6962, política, saneamiento, orquestador).
- `backend/tests/e2e_pilot.py`: 33 verificaciones de punta a punta contra el stack en ejecución (401/403, BOLA, idempotencia, reproducibilidad, revisión humana, anclaje y verificación contra la cadena, auditoría).
