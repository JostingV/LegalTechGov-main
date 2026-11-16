# Guía integral de implementación de la arquitectura distribuida del Plan TIC

> Proyecto: LegalTechGov  
> Producto base: módulo 06 WorkFlows  
> Caso de aplicación: Proceso 141 – Sumario COGEP  
> Arquitectura objetivo: servicios de grano grueso orientados a eventos, DDD, diseño hexagonal y Zero Trust  
> Estado del documento: guía de ejecución  
> Versión: 1.0  
> Fecha de corte: 2026-11-15

---

## 1. Propósito

Este documento establece cómo evolucionar el proyecto existente hasta obtener el producto aprobado en el **Plan TIC - Josting Valeriano**. El Plan es una restricción fija: no se reescribe ni se reduce su alcance. La arquitectura, el código y el despliegue deben adaptarse para integrar:

- Inteligencia artificial y XAI.
- Blockchain y trazabilidad inmutable.
- Ciberseguridad Zero Trust.
- WorkFlows y orquestación.
- Open Data.
- Contenedorización e interoperabilidad.

La base funcional es el módulo 06 WorkFlows. El producto final debe conservar la capacidad actual de representar y analizar el Proceso 141 – Sumario COGEP, pero separar las responsabilidades en servicios desplegables, verificables y auditables.

## 2. Fuentes rectoras

### 2.1 Fuente contractual

El Plan TIC aprobado determina el objetivo, las tecnologías, el producto y las validaciones esperadas. No se debe modificar para ajustarlo al código actual.

### 2.2 Fuente arquitectónica

Los documentos S1-S14 del componente complementario aportan las restricciones y decisiones de integración:

- SATJE de solo lectura.
- Exoarquitectura sin modificación del núcleo heredado.
- Cinco contextos principales: Expediente, IA de Apoyo, Cumplimiento, Registro Inmutable y Portal.
- IA interpretable y autoridad decisoria humana.
- Zero Trust con identidad de usuario y servicio.
- Documentos fuera de blockchain.
- Mensajería, outbox e idempotencia.
- Observabilidad, trazabilidad y validación mediante escenarios.

### 2.3 Fuente de implementación

El repositorio actual contiene:

- Backend FastAPI monolítico.
- Frontend HTML/CSS/JavaScript.
- Módulo 06 para flujo BPMN, expedientes y razonamiento COGEP.
- Base de conocimiento `cogep_kb.json`.
- Flujo `COGEP.json`.
- Expedientes de investigación y documentos anonimizables.
- Cadena SHA-256 y raíz Merkle de piloto.
- Open Data pseudonimizado.
- Gateway Zero Trust local en modos `audit` y `enforce`.

La migración debe ser incremental. No se debe detener el módulo actual mientras se extraen los servicios.

---

## 3. Decisión arquitectónica

### 3.1 Arquitectura seleccionada

Se adopta una **arquitectura distribuida de servicios de grano grueso orientada a eventos**, con:

- DDD para delimitar capacidades.
- Diseño hexagonal dentro de cada servicio.
- REST para consultas y operaciones que requieren respuesta inmediata.
- Eventos para desacoplar evaluaciones, auditoría, blockchain y publicación.
- API Gateway/BFF como único punto de entrada del frontend.
- Keycloak para identidad.
- ActiveMQ Artemis para mensajería.
- Hyperledger Fabric para anclaje inmutable.
- OpenTelemetry para observabilidad.
- Docker Compose como orquestador del piloto.

### 3.2 Por qué servicios de grano grueso

El Plan necesita demostrar interoperabilidad real entre tecnologías distintas. Un único proceso no permite validar suficientemente identidad entre servicios, mTLS, aislamiento de fallos, eventos o despliegue independiente.

Sin embargo, decenas de microservicios elevarían innecesariamente el costo operativo de una tesis. Por ello, cada capacidad principal se implementa como un servicio completo y cohesivo.

### 3.3 Regla de granularidad

Se crea un servicio solamente cuando exista al menos una de estas razones:

1. Ciclo de vida independiente.
2. Requisitos de seguridad diferentes.
3. Tecnología o almacenamiento especializado.
4. Escalamiento diferente.
5. Responsabilidad de negocio claramente delimitada.
6. Necesidad de aislamiento ante fallos.

---

## 4. Objetivos arquitectónicos

| ID | Objetivo | Evidencia esperada |
|---|---|---|
| OA-01 | Ejecutar el Proceso 141 como conocimiento versionado | API, versión, hash y grafo del proceso |
| OA-02 | Evaluar expedientes sin escribir en SATJE | Adaptador de solo lectura y pruebas de contrato |
| OA-03 | Producir explicaciones XAI reproducibles | Traza de hechos, reglas, cálculos y fuentes |
| OA-04 | Controlar cada acceso mediante identidad y política | Tokens, scopes, causa, mTLS y logs |
| OA-05 | Demostrar integridad mediante anclaje verificable | SHA-256, Merkle, Fabric y prueba de inclusión |
| OA-06 | Publicar únicamente datos autorizados y minimizados | Dataset pseudonimizado y revisión de privacidad |
| OA-07 | Desacoplar capacidades mediante eventos | Broker, outbox, idempotencia y DLQ |
| OA-08 | Ejecutar todo el piloto mediante contenedores | Compose, health checks y documentación |
| OA-09 | Medir calidad técnica y jurídica | Pruebas, gold standard y métricas |

## 5. Invariantes

Estas condiciones no pueden romperse durante la implementación:

1. Ningún servicio escribe en SATJE.
2. La autoridad decisoria permanece en el usuario humano.
3. Un LLM no decide el cumplimiento de una regla.
4. Un documento completo nunca se almacena en blockchain.
5. Open Data nunca reutiliza directamente el modelo interno del expediente.
6. Cada evaluación identifica la versión del proceso y de las reglas.
7. Cada llamada protegida tiene identidad, autorización y correlación.
8. Cada consumidor de eventos es idempotente.
9. Cada servicio es propietario de sus datos.
10. Una falla de IA, blockchain u Open Data no corrompe el expediente.
11. La ausencia de evidencia produce `NOT_EVALUABLE`, no una conclusión inventada.
12. Los resultados críticos requieren revisión humana.

---

## 6. Vista de contexto

```mermaid
flowchart LR
    U[Usuario judicial o investigador]
    P[Portal / BFF]
    G[API Gateway / Policy Enforcement Point]
    IDP[Keycloak / Identity Provider]
    EXP[Servicio Expediente / ACL]
    WF[Servicio WorkFlows]
    XAI[Servicio XAI]
    REG[Registro Inmutable]
    OD[Publicador Open Data]
    BUS[ActiveMQ Artemis]
    SATJE[SATJE / CLEX1]
    FAB[Hyperledger Fabric]
    CAT[Catálogo Open Data autorizado]

    U -->|OIDC + PKCE| P
    P --> G
    IDP -->|Tokens / JWKS| G
    G --> EXP
    G --> WF
    G --> XAI
    SATJE -->|Solo lectura| EXP
    EXP --> BUS
    BUS --> WF
    WF --> XAI
    WF --> BUS
    BUS --> REG
    BUS --> OD
    REG --> FAB
    OD --> CAT
```

## 7. Vista de contenedores

```mermaid
flowchart TB
    subgraph Acceso
        WEB[portal-bff]
        GW[api-gateway]
        KC[keycloak]
    end

    subgraph Dominio
        EX[expediente-service]
        WFS[workflow-service]
        AIS[xai-service]
        IRS[immutable-registry-service]
        ODS[open-data-service]
    end

    subgraph Plataforma
        MQ[artemis]
        DB[(mariadb)]
        OBS[otel-collector]
        VAULT[secrets]
    end

    subgraph Blockchain
        PEER1[peer0.orgcj]
        PEER2[peer1.orgcj]
        ORD[orderer]
        CA[Fabric CA / MSP]
    end

    WEB --> GW
    GW --> KC
    GW --> EX
    GW --> WFS
    GW --> AIS
    EX --> MQ
    WFS --> MQ
    AIS --> MQ
    IRS --> MQ
    ODS --> MQ
    EX --> DB
    WFS --> DB
    AIS --> DB
    IRS --> DB
    ODS --> DB
    IRS --> PEER1
    PEER1 --> ORD
    PEER2 --> ORD
    CA --> PEER1
    CA --> PEER2
    OBS -. trazas .-> GW
    OBS -. trazas .-> EX
    OBS -. trazas .-> WFS
    OBS -. trazas .-> AIS
    OBS -. trazas .-> IRS
    OBS -. trazas .-> ODS
```

---

## 8. Catálogo de servicios

### 8.1 `portal-bff`

**Responsabilidad:** experiencia del usuario y composición de respuestas.

Debe:

- Servir la interfaz del módulo 06.
- Implementar OIDC Authorization Code + PKCE.
- Mantener tokens fuera del JavaScript cuando sea posible.
- Componer respuestas para el frontend.
- Ocultar la topología interna.
- Propagar `traceparent` y `X-Correlation-ID`.

No debe:

- Ejecutar reglas COGEP.
- Consultar directamente las bases de datos.
- Firmar transacciones Fabric.
- Publicar datos sin pasar por el servicio Open Data.

### 8.2 `api-gateway`

**Responsabilidad:** punto de aplicación de políticas.

Debe:

- Validar token, emisor, audiencia y expiración.
- Aplicar rate limits.
- Verificar scopes.
- Encauzar tráfico.
- Registrar accesos y rechazos.
- Aplicar cabeceras de seguridad.
- Terminar TLS externo.

El control por causa debe confirmarse también dentro del servicio de destino. El gateway no reemplaza la autorización del dominio.

### 8.3 `expediente-service`

**Bounded context:** Expediente.

Responsabilidades:

- Acceder a SATJE/CLEX1 mediante adaptadores de solo lectura.
- Transformar datos heredados al modelo canónico.
- Pseudonimizar referencias cuando salgan del contexto.
- Detectar cambios y publicar eventos.
- Conservar referencias, no copias innecesarias de documentos.
- Autorizar por asignación a la causa.

Puertos:

- `CaseQueryPort`
- `DocumentReferencePort`
- `AssignmentQueryPort`
- `CaseEventPublisherPort`

Adaptadores iniciales:

- Archivos JSON del repositorio.
- Datos sintéticos.
- Futura réplica o bus institucional.

### 8.4 `workflow-service`

**Bounded context:** Cumplimiento / Conocimiento Procesal.

Responsabilidades:

- Mantener procesos y versiones.
- Publicar etapas, actos y transiciones.
- Recibir eventos normalizados.
- Mapear actuaciones a actos canónicos.
- Reconstruir el recorrido de la causa.
- Validar transiciones.
- Calcular plazos.
- Ejecutar reglas deterministas.
- Solicitar revisión humana.
- Publicar el resultado de evaluación.

Puertos:

- `ProcessDefinitionRepository`
- `RuleRepository`
- `CalendarPort`
- `EvidenceExtractionPort`
- `EvaluationEventPublisher`
- `AuditRegistrationPort`

### 8.5 `xai-service`

**Bounded context:** IA de Apoyo.

Responsabilidades:

- Extraer hechos de documentos.
- Conservar fragmentos y localización.
- Validar correspondencia literal.
- Ejecutar clasificadores o recuperación semántica.
- Construir explicaciones estructuradas.
- Mantener modelos, prompts y versiones.
- Declarar confianza y limitaciones.

No puede:

- Firmar o modificar actuaciones.
- Cambiar una regla jurídica.
- Emitir una resolución.
- Ocultar la evidencia usada.

### 8.6 `immutable-registry-service`

**Bounded context:** Registro Inmutable.

Responsabilidades:

- Recibir registros de evaluación.
- Canonicalizar JSON.
- Calcular SHA-256.
- Gestionar sal cuando corresponda.
- Construir lotes y árboles de Merkle.
- Anclar raíces en Fabric.
- Consultar transacciones.
- Emitir pruebas de inclusión.
- Administrar supresión off-chain.

### 8.7 `open-data-service`

**Bounded context:** Publicación controlada.

Responsabilidades:

- Consumir eventos autorizados.
- Construir una proyección independiente.
- Pseudonimizar y minimizar datos.
- Aplicar reglas de divulgación.
- Publicar JSON-LD, CSV y metadatos DCAT.
- Versionar datasets.
- Registrar quién aprobó una publicación.

---

## 9. Modelo de dominio del WorkFlow

```mermaid
erDiagram
    PROCESS_DEFINITION ||--o{ PROCESS_VERSION : tiene
    PROCESS_VERSION ||--o{ STAGE : contiene
    STAGE ||--o{ ACT : agrupa
    PROCESS_VERSION ||--o{ TRANSITION : define
    PROCESS_VERSION ||--o{ RULE : aplica
    RULE }o--|| ACT : inicia_en
    RULE }o--|| ACT : finaliza_en
    RULE }o--|| LEGAL_SOURCE : fundamenta
    PROCESS_VERSION ||--o{ PROCESS_PUBLICATION : publica
    CASE_EVALUATION }o--|| PROCESS_VERSION : utiliza
    CASE_EVALUATION ||--o{ MAPPED_EVENT : reconstruye
    CASE_EVALUATION ||--o{ RULE_RESULT : genera
    CASE_EVALUATION ||--o{ REVIEW_DECISION : revisada_por
```

### 9.1 Entidades

#### `ProcessDefinition`

- `process_code`
- `name`
- `jurisdiction`
- `description`

#### `ProcessVersion`

- `version`
- `effective_from`
- `effective_to`
- `status`
- `content_hash`
- `approved_by`
- `approved_at`

Estados:

- `DRAFT`
- `IN_REVIEW`
- `APPROVED`
- `PUBLISHED`
- `RETIRED`

#### `Stage`

- `stage_id`
- `name`
- `ordinal`
- `entry_criteria`
- `exit_criteria`

#### `Act`

- `act_id`
- `name`
- `actor_type`
- `legal_basis`
- `keywords`
- `required_evidence`

#### `Transition`

- `source_act`
- `target_act`
- `condition`
- `optional`
- `repeatable`
- `maximum_occurrences`

#### `Rule`

- `rule_id`
- `name`
- `legal_basis`
- `from_act`
- `to_act`
- `operator`
- `threshold`
- `calendar_id`
- `severity`
- `effective_period`

### 9.2 Evaluación

Estados:

- `RECEIVED`
- `NORMALIZING`
- `MAPPING`
- `EVALUATING`
- `NEEDS_REVIEW`
- `COMPLETED`
- `NOT_EVALUABLE`
- `AUDIT_PENDING`
- `AUDITED`
- `FAILED`

---

## 10. Contratos HTTP

Todos los contratos se versionan desde la URL y el esquema.

### 10.1 Expediente

```http
GET /v1/cases/{case_ref}
GET /v1/cases/{case_ref}/events
GET /v1/cases/{case_ref}/documents
GET /v1/cases/{case_ref}/assignments
```

Respuesta canónica de evento:

```json
{
  "event_id": "evt-uuid",
  "case_ref": "case-pseudonym",
  "occurred_at": "2026-01-15T10:30:00-05:00",
  "source_system": "SATJE_READ_MODEL",
  "source_reference": "opaque-reference",
  "name": "CALIFICACION DE DEMANDA",
  "type": "PROVIDENCIA",
  "document_ref": "doc-opaque-reference",
  "source_hash": "sha256:..."
}
```

### 10.2 WorkFlows

```http
GET  /v1/process-definitions/141
GET  /v1/process-definitions/141/versions/{version}
GET  /v1/process-definitions/141/stages
GET  /v1/process-definitions/141/acts
GET  /v1/process-definitions/141/transitions
GET  /v1/process-definitions/141/rules
POST /v1/workflow-evaluations
GET  /v1/workflow-evaluations/{evaluation_id}
POST /v1/workflow-evaluations/{evaluation_id}/reviews
```

Solicitud de evaluación:

```json
{
  "request_id": "uuid",
  "case_ref": "case-pseudonym",
  "process_code": "141",
  "process_version": null,
  "evaluation_at": "2026-11-15T12:00:00-05:00",
  "event_refs": ["evt-1", "evt-2"],
  "requested_by": "user-subject",
  "purpose": "RESEARCH_VALIDATION"
}
```

Respuesta:

```json
{
  "evaluation_id": "uuid",
  "status": "COMPLETED",
  "process_code": "141",
  "process_version": "2026.1",
  "knowledge_hash": "sha256:...",
  "input_hash": "sha256:...",
  "current_stage": "AUDIENCIA",
  "mapped_events": [],
  "unmapped_events": [],
  "transition_findings": [],
  "rule_results": [],
  "human_review_required": true,
  "audit_status": "PENDING"
}
```

### 10.3 XAI

```http
POST /v1/extractions
GET  /v1/extractions/{extraction_id}
POST /v1/explanations
GET  /v1/models
GET  /v1/models/{model_id}/versions/{version}
```

Hecho extraído:

```json
{
  "fact_id": "uuid",
  "factor": "hearing_date",
  "value": "2026-01-15",
  "document_ref": "doc-opaque-reference",
  "page": 3,
  "fragment": "...fragmento exacto...",
  "extractor": "model-or-rule-id",
  "extractor_version": "1.2.0",
  "confidence": 0.94,
  "literal_verified": true,
  "human_status": "PENDING"
}
```

### 10.4 Registro inmutable

```http
POST /v1/records
GET  /v1/records/{record_id}
POST /v1/anchor-batches
GET  /v1/anchor-batches/{batch_id}
GET  /v1/proofs/{record_id}
POST /v1/proofs/{record_id}/verify
POST /v1/records/{record_id}/suppress
```

### 10.5 Open Data

```http
POST /v1/publication-candidates
GET  /v1/publication-candidates/{candidate_id}
POST /v1/publication-candidates/{candidate_id}/approve
POST /v1/datasets
GET  /v1/datasets/{dataset_id}
GET  /v1/datasets/{dataset_id}.jsonld
GET  /v1/datasets/{dataset_id}.csv
```

---

## 11. Arquitectura orientada a eventos

### 11.1 Sobre del evento

Todos los eventos usan el mismo sobre:

```json
{
  "event_id": "uuid",
  "event_type": "WorkflowEvaluationCompleted.v1",
  "occurred_at": "2026-11-15T12:00:00-05:00",
  "producer": "workflow-service",
  "correlation_id": "uuid",
  "causation_id": "uuid",
  "subject_ref": "case-pseudonym",
  "schema_version": 1,
  "classification": "RESTRICTED",
  "payload": {}
}
```

### 11.2 Catálogo de eventos

| Evento | Productor | Consumidor principal | Clasificación |
|---|---|---|---|
| `CaseNormalized.v1` | Expediente | WorkFlows | Restringido |
| `CaseActivityDetected.v1` | Expediente | WorkFlows | Restringido |
| `DocumentExtractionRequested.v1` | WorkFlows | XAI | Restringido |
| `DocumentFactsExtracted.v1` | XAI | WorkFlows | Restringido |
| `WorkflowEvaluationRequested.v1` | Portal/BFF | WorkFlows | Restringido |
| `WorkflowEvaluationCompleted.v1` | WorkFlows | Portal, Registro | Restringido |
| `WorkflowEvaluationNeedsReview.v1` | WorkFlows | Portal | Restringido |
| `HumanReviewCompleted.v1` | Portal | WorkFlows, Registro | Restringido |
| `EvaluationReadyForAnchoring.v1` | WorkFlows | Registro | Confidencial |
| `MerkleRootAnchored.v1` | Registro | WorkFlows, Portal | Interno |
| `OpenDataProjectionRequested.v1` | WorkFlows | Open Data | Restringido |
| `OpenDataCandidateCreated.v1` | Open Data | Revisor | Restringido |
| `OpenDataDatasetPublished.v1` | Open Data | Portal/Catálogo | Público |
| `ProcessDefinitionPublished.v1` | WorkFlows | Todos | Interno |

### 11.3 Reglas de mensajería

- Entrega al menos una vez.
- Consumidores idempotentes.
- `event_id` como clave de deduplicación.
- Transactional outbox en productores.
- Inbox o tabla de eventos procesados en consumidores.
- Reintentos con backoff exponencial.
- Dead-letter queue por tipo de evento.
- No incluir documentos ni PII innecesaria.
- Cifrado en tránsito.
- Política de retención documentada.

### 11.4 Orden

El orden se garantiza únicamente dentro de la partición lógica de una causa. La clave de partición es `subject_ref`.

---

## 12. Arquitectura XAI

### 12.1 Flujo

```mermaid
flowchart LR
    DOC[Documento] --> EXT[Extracción]
    EXT --> LIT[Verificación literal]
    LIT --> FACT[Hechos estructurados]
    FACT --> RULE[Reglas deterministas]
    RULE --> TRACE[Traza de cálculo]
    TRACE --> EXP[Explicación]
    EXP --> HUMAN[Revisión humana]
```

### 12.2 Capas

1. **Ingesta:** PDF/TXT/OCR.
2. **Extracción:** reglas, NLP o LLM restringido.
3. **Verificación:** correspondencia literal con la fuente.
4. **Normalización:** fechas, actos, sujetos y unidades.
5. **Evaluación:** reglas deterministas.
6. **Explicación:** hechos, cálculo, regla y norma.
7. **Revisión:** aceptación, corrección o rechazo humano.
8. **Registro:** hashes, versiones y resultado.

### 12.3 Límites del RAG/LLM

Permitido:

- Recuperar artículos o fragmentos.
- Clasificar documentos.
- Proponer un acto procesal.
- Extraer hechos con cita.
- Resumir evidencia para revisión.

Prohibido:

- Inventar una fuente.
- Emitir resolución.
- Determinar responsabilidad disciplinaria.
- Modificar el expediente.
- Activar automáticamente una sanción.
- Ocultar incertidumbre.

### 12.4 Explicación mínima

```json
{
  "result": "ALERTA",
  "rule_id": "R-PLAZO-AUDIENCIA",
  "legal_basis": "Art. ... COGEP",
  "facts": {
    "from_date": "2026-01-01",
    "to_date": "2026-01-15"
  },
  "calculation": {
    "business_days": 10,
    "deadline_days": 8,
    "excess_days": 2
  },
  "evidence_refs": ["fact-1", "fact-2"],
  "knowledge_version": "2026.1",
  "human_review_required": true
}
```

### 12.5 Métricas

- Precisión, recall y F1 del mapeo de actos.
- Matriz de confusión.
- Cobertura de reglas.
- Porcentaje `NOT_EVALUABLE`.
- Fidelidad de citas.
- Acuerdo humano-modelo.
- Cohen kappa entre revisores.
- Reproducibilidad.
- Tiempo por documento.

---

## 13. Arquitectura Zero Trust

### 13.1 Componentes

- Policy Enforcement Point: API Gateway y cada servicio.
- Policy Decision Point: Keycloak + políticas de dominio.
- Identity Provider: Keycloak.
- Workload identity: certificados por servicio.
- Secret management: Docker secrets en piloto; Vault institucional como evolución.
- Auditoría: eventos hash-encadenados y trazas.

### 13.2 Realm y clientes Keycloak

Realm sugerido: `legaltechgov`.

| Cliente | Tipo | Uso |
|---|---|---|
| `portal-bff` | Confidential | Inicio de sesión del usuario |
| `api-gateway` | Confidential | Validación y token exchange |
| `expediente-service` | Service account | Lectura y publicación de eventos |
| `workflow-service` | Service account | Evaluación |
| `xai-service` | Service account | Extracción |
| `immutable-registry-service` | Service account | Anclaje |
| `open-data-service` | Service account | Publicación |

### 13.3 Roles

- `judicial-user`
- `reviewer`
- `researcher`
- `knowledge-editor`
- `knowledge-approver`
- `security-auditor`
- `open-data-reviewer`
- `platform-admin`

### 13.4 Scopes

- `case:read`
- `case:documents:read`
- `workflow:read`
- `workflow:evaluate`
- `workflow:review`
- `workflow:admin`
- `xai:extract`
- `integrity:append`
- `integrity:verify`
- `opendata:prepare`
- `opendata:approve`
- `opendata:read`
- `audit:read`

### 13.5 Matriz mínima

| Operación | Scope | Condición adicional |
|---|---|---|
| Consultar causa | `case:read` | Asignación vigente |
| Leer documento | `case:documents:read` | Propósito autorizado |
| Evaluar WorkFlow | `workflow:evaluate` | Acceso a la causa |
| Revisar hallazgo | `workflow:review` | Separación de funciones |
| Publicar proceso | `workflow:admin` | Aprobación jurídica |
| Registrar evidencia | `integrity:append` | Identidad de workload |
| Aprobar dataset | `opendata:approve` | Rol revisor |

### 13.6 mTLS

- Certificado individual por servicio.
- Rotación planificada.
- Verificación mutua.
- No confiar por nombre DNS únicamente.
- Revocación documentada.
- TLS 1.2 mínimo; preferir TLS 1.3.

### 13.7 Auditoría

Registrar:

- Sujeto.
- Workload.
- Acción.
- Recurso pseudonimizado.
- Decisión de política.
- Scope.
- Causa de rechazo.
- IP técnica cuando esté permitida.
- `trace_id` y `correlation_id`.
- Timestamp confiable.

Nunca registrar tokens, contraseñas, claves o contenido documental completo.

---

## 14. Arquitectura blockchain

### 14.1 Registro off-chain

El registro completo permanece en MariaDB o almacenamiento de objetos cifrado:

- ID de evaluación.
- Referencias pseudonimizadas.
- Hashes de entrada y conocimiento.
- Resultado y explicación.
- Revisión humana.
- Versiones.
- Sal cuando corresponda.

### 14.2 Canonicalización

1. Eliminar campos no deterministas.
2. Ordenar claves.
3. Usar UTF-8.
4. Separadores compactos.
5. Normalizar fechas a ISO 8601.
6. Calcular SHA-256.

### 14.3 Lotes Merkle

- Agrupar registros por periodo o tamaño.
- Construir hojas con hash de registro.
- Duplicar la última hoja si el nivel es impar.
- Conservar prueba de inclusión.
- Anclar únicamente la raíz.

### 14.4 Topología Fabric del piloto

| Componente | Piloto | Evolución |
|---|---:|---:|
| Organizaciones | 1 | 2 o más |
| Peers | 2 | 2+ por organización |
| Orderers Raft | 1 | 3 |
| Canal | `legaltech-audit` | Por política institucional |
| Chaincode | `audit-anchor` | Versionado y gobernado |
| CA/MSP | 1 | Una por organización |

### 14.5 Chaincode

Operaciones mínimas:

```text
RegisterRoot(batchId, merkleRoot, recordCount, createdAt, metadataHash)
GetRoot(batchId)
VerifyRoot(batchId, merkleRoot)
GetRootHistory(batchId)
```

No recibe:

- Documentos.
- Nombres.
- Número real de causa.
- Texto de decisiones.
- Credenciales.

### 14.6 Verificación

1. Recuperar registro off-chain.
2. Recalcular hash canónico.
3. Validar prueba Merkle.
4. Consultar raíz en Fabric.
5. Comparar raíz y metadatos.
6. Verificar identidad de la transacción.
7. Emitir reporte verificable.

### 14.7 Supresión

Cuando proceda una supresión:

- Borrar contenido off-chain y sal.
- Conservar hash y prueba.
- Registrar el acto de supresión.
- No afirmar que el contenido puede reconstruirse.

---

## 15. Arquitectura Open Data

### 15.1 Flujo de publicación

```mermaid
flowchart LR
    E[Evento interno] --> P[Proyección]
    P --> M[Minimización]
    M --> PS[Pseudonimización]
    PS --> R[Revisión de divulgación]
    R -->|Aprobado| D[Dataset versionado]
    R -->|Rechazado| X[No publicar]
    D --> J[JSON-LD / DCAT]
    D --> C[CSV]
```

### 15.2 Datos excluidos

- Número real de causa.
- Nombres de partes.
- Cédulas.
- Domicilios.
- Correos y teléfonos.
- Login del juzgador.
- Identificadores internos de judicatura.
- Documentos y fragmentos.
- Firmas.
- Metadatos que permitan reidentificación directa.

### 15.3 Transformaciones

- HMAC-SHA256 con clave independiente para identificadores.
- Generalización de fechas.
- Agrupación de ubicación.
- Supresión de campos libres.
- Categorías controladas.
- Umbral mínimo para agregaciones.

### 15.4 Metadatos DCAT

- Título.
- Descripción.
- Publicador real del piloto.
- Fecha de emisión.
- Fecha de modificación.
- Versión.
- Tema.
- Palabras clave.
- Formato.
- Licencia o derechos.
- Periodicidad.
- Procedencia.
- Restricciones.
- Endpoint del servicio de datos.

### 15.5 Regla de publicación

La existencia técnica de un endpoint no implica autorización para publicar. El estado predeterminado es `DRAFT_RESTRICTED`.

---

## 16. Persistencia

### 16.1 Propiedad

| Servicio | Base lógica | Contenido |
|---|---|---|
| Expediente | `expediente_db` | Referencias y read model mínimo |
| WorkFlows | `workflow_db` | Procesos, reglas, evaluaciones |
| XAI | `xai_db` | Extracciones, modelos y trazas |
| Registro | `registry_db` | Registros, lotes y pruebas |
| Open Data | `opendata_db` | Candidatos y datasets |
| Keycloak | `keycloak_db` | Identidad y configuración |

En el piloto pueden compartir una instancia MariaDB, pero cada servicio usa credenciales, esquema y migraciones diferentes.

### 16.2 Prohibiciones

- Consultas SQL entre servicios.
- Claves foráneas entre bases lógicas.
- Tablas compartidas.
- Acceso del frontend a la base.
- Uso de la base de otro servicio como API.

---

## 17. Resiliencia y degradación

| Falla | Respuesta |
|---|---|
| SATJE no disponible | Última copia autorizada con antigüedad o error controlado |
| XAI no disponible | Evaluar solo eventos estructurados |
| LLM no disponible | Reglas y extracción determinista continúan |
| Broker no disponible | Outbox conserva eventos |
| Fabric no disponible | Estado `ANCHOR_PENDING`; reintento posterior |
| Open Data no disponible | No afecta evaluación |
| Keycloak no disponible | Sesiones existentes hasta expiración; nuevas denegadas |
| Regla desconocida | `NOT_EVALUABLE` |
| Acto ambiguo | `NEEDS_REVIEW` |
| Evento duplicado | Consumidor idempotente lo ignora |
| Hash inválido | Bloquear uso y alertar |

Patrones:

- Timeout explícito.
- Circuit breaker.
- Bulkhead.
- Retry con backoff y jitter.
- Dead-letter queue.
- Health y readiness separados.
- Compensación para operaciones distribuidas.

---

## 18. Observabilidad

### 18.1 Trazas

OpenTelemetry debe propagar:

- `trace_id`
- `span_id`
- `correlation_id`
- `evaluation_id`
- `event_id`
- referencia pseudonimizada de causa

### 18.2 Métricas

#### Técnicas

- Latencia p50, p95 y p99.
- Tasa de errores.
- Disponibilidad.
- Tamaño de colas.
- Edad del mensaje más antiguo.
- Reintentos.
- DLQ.
- Tiempo de anclaje.

#### De dominio

- Evaluaciones por estado.
- Actos no mapeados.
- Reglas no evaluables.
- Revisiones humanas.
- Correcciones de mapeo.
- Datasets rechazados.

No crear rankings individuales de jueces.

### 18.3 Logs

- JSON estructurado.
- Sin PII innecesaria.
- Nivel y código de evento.
- Identidad pseudonimizada.
- Correlación.
- Retención y acceso definidos.

---

## 19. Despliegue del piloto

### 19.1 Docker Compose

Perfiles recomendados:

| Perfil | Servicios |
|---|---|
| `core` | Portal, Gateway, Expediente, WorkFlows, XAI |
| `security` | Keycloak, base Keycloak, certificados |
| `messaging` | Artemis |
| `blockchain` | Fabric CA, peers, orderer, CLI |
| `opendata` | Open Data |
| `observability` | OTel Collector, métricas y trazas |

### 19.2 Topología mínima ejecutable

```text
portal-bff
api-gateway
keycloak
expediente-service
workflow-service
xai-service
immutable-registry-service
open-data-service
artemis
mariadb
otel-collector
fabric-ca
fabric-peer0
fabric-peer1
fabric-orderer
```

### 19.3 Variables

```env
ENVIRONMENT=development
LOG_LEVEL=INFO

KEYCLOAK_URL=https://keycloak:8443
KEYCLOAK_REALM=legaltechgov
OIDC_AUDIENCE=legaltech-api

ARTEMIS_URL=tcp://artemis:61616
ARTEMIS_USER=service-account

WORKFLOW_DB_URL=mysql://workflow_user:secret@mariadb/workflow_db
XAI_DB_URL=mysql://xai_user:secret@mariadb/xai_db
REGISTRY_DB_URL=mysql://registry_user:secret@mariadb/registry_db
OPENDATA_DB_URL=mysql://opendata_user:secret@mariadb/opendata_db

FABRIC_CHANNEL=legaltech-audit
FABRIC_CHAINCODE=audit-anchor

OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
```

Los valores reales deben ir en `.env` ignorado, Docker secrets o un gestor de secretos.

---

## 20. Estructura objetivo del repositorio

```text
LegalTechGov-main/
├── apps/
│   ├── portal-bff/
│   └── api-gateway/
├── services/
│   ├── expediente-service/
│   ├── workflow-service/
│   ├── xai-service/
│   ├── immutable-registry-service/
│   └── open-data-service/
├── packages/
│   ├── event-contracts/
│   ├── api-contracts/
│   ├── observability/
│   └── testing/
├── infrastructure/
│   ├── compose/
│   ├── keycloak/
│   ├── artemis/
│   ├── fabric/
│   ├── mariadb/
│   └── observability/
├── data/
│   ├── workflow/
│   ├── legal-sources/
│   └── synthetic-cases/
├── tests/
│   ├── contract/
│   ├── integration/
│   ├── security/
│   ├── performance/
│   └── legal-validation/
└── docs/
    ├── architecture/
    ├── adr/
    ├── api/
    └── runbooks/
```

No es obligatorio mover todos los archivos al inicio. La estructura se adopta por fases.

---

## 21. Migración desde el proyecto actual

### Fase 0 — Congelar la línea base

Objetivo: preservar lo que ya funciona.

Tareas:

- Inventariar endpoints.
- Ejecutar pruebas existentes.
- Registrar hashes de datos.
- Documentar limitaciones.
- Crear smoke tests.
- Etiquetar versión base.

Criterio de salida:

- El módulo 06 se ejecuta localmente.
- Las pruebas XAI, integridad, Zero Trust y Open Data pasan.

### Fase 1 — Modularización interna

Objetivo: separar dominio e infraestructura sin distribuir todavía.

Tareas:

- Extraer modelos de proceso.
- Extraer motor de reglas.
- Extraer seguridad.
- Extraer integridad.
- Extraer Open Data.
- Definir interfaces Python.
- Eliminar dependencias circulares.

Criterio de salida:

- `main.py` compone módulos; no contiene toda la lógica.
- Cada módulo tiene pruebas unitarias.

### Fase 2 — Contratos

Objetivo: estabilizar APIs y eventos.

Tareas:

- OpenAPI por servicio.
- JSON Schema de eventos.
- Versionamiento.
- Pruebas de contrato.
- Catálogo de errores.

Criterio de salida:

- Los contratos no dependen de rutas de archivos locales.

### Fase 3 — Extraer WorkFlows

Objetivo: primer servicio independiente.

Tareas:

- Crear `workflow-service`.
- Migrar proceso, reglas y evaluación.
- Crear base propia.
- Mantener adaptador compatible para frontend.

Criterio de salida:

- El frontend consume WorkFlows mediante API.
- El monolito no ejecuta reglas directamente.

### Fase 4 — Extraer XAI

Objetivo: aislar extracción y modelos.

Tareas:

- Crear `xai-service`.
- Separar extracción y reglas.
- Implementar evidencias y versiones.
- Añadir límites de tamaño y tiempo.

Criterio de salida:

- La caída de XAI no impide evaluar eventos estructurados.

### Fase 5 — Zero Trust real

Objetivo: identidad externa y políticas.

Tareas:

- Desplegar Keycloak.
- Configurar realm, clientes y roles.
- Integrar JWT/JWKS.
- Implementar autorización por causa.
- Añadir mTLS.
- Probar 401, 403 y separación de funciones.

Criterio de salida:

- No existe endpoint protegido accesible anónimamente.

### Fase 6 — Mensajería

Objetivo: desacoplar efectos secundarios.

Tareas:

- Desplegar Artemis.
- Implementar outbox/inbox.
- Publicar eventos versionados.
- Configurar reintentos y DLQ.
- Añadir trazas distribuidas.

Criterio de salida:

- Una caída del consumidor no pierde eventos.

### Fase 7 — Registro inmutable

Objetivo: anclaje verificable.

Tareas:

- Extraer `immutable-registry-service`.
- Persistir registros off-chain.
- Crear lotes Merkle.
- Desplegar Fabric.
- Implementar chaincode.
- Crear pruebas de inclusión.

Criterio de salida:

- Una evaluación puede verificarse contra una raíz anclada.

### Fase 8 — Open Data

Objetivo: publicación gobernada.

Tareas:

- Extraer `open-data-service`.
- Implementar flujo de aprobación.
- Añadir DCAT 3.
- Validar anonimización.
- Publicar dataset de prueba.

Criterio de salida:

- El dataset no contiene identificadores directos y tiene aprobación registrada.

### Fase 9 — Validación integral

Objetivo: producir evidencia de tesis.

Tareas:

- Pruebas funcionales.
- Pruebas de contrato.
- Pruebas de seguridad.
- Pruebas de rendimiento.
- Pruebas de fallos.
- Validación jurídica.
- Medición de métricas.
- Análisis de amenazas a la validez.

---

## 22. Plan sugerido de 16 semanas

| Semana | Resultado |
|---:|---|
| 1 | Línea base, inventario y criterios |
| 2 | Bounded contexts y ADR |
| 3 | Contratos HTTP y eventos |
| 4 | Modelo versionado del Proceso 141 |
| 5 | `workflow-service` inicial |
| 6 | Reglas, plazos y transiciones |
| 7 | `xai-service` inicial |
| 8 | Evidencias y explicación XAI |
| 9 | Keycloak, roles y scopes |
| 10 | Gateway, autorización por causa y mTLS |
| 11 | Artemis, outbox, inbox y DLQ |
| 12 | Registro off-chain y Merkle |
| 13 | Fabric y chaincode de anclaje |
| 14 | Open Data y DCAT |
| 15 | Pruebas integrales y rendimiento |
| 16 | Validación experta, métricas y cierre |

El calendario debe ajustarse a la disponibilidad de infraestructura y expertos, pero no se deben ejecutar en paralelo tareas que dependan de contratos aún inestables.

---

## 23. Estrategia de pruebas

### 23.1 Pirámide

| Nivel | Objetivo |
|---|---|
| Unitarias | Reglas, hashes, pseudonimización, políticas |
| Componentes | Servicio con dependencias simuladas |
| Contratos | Productor/consumidor y OpenAPI |
| Integración | MariaDB, Artemis, Keycloak y Fabric |
| End-to-end | Flujo usuario → evaluación → anclaje → publicación |
| Jurídicas | Corrección del modelo y reglas |

### 23.2 Casos obligatorios

#### WorkFlows

- Proceso válido completo.
- Acto ausente.
- Acto duplicado.
- Transición inválida.
- Retroceso permitido.
- Evento no mapeado.
- Cambio de versión normativa.
- Feriado y suspensión.

#### XAI

- PDF de texto.
- PDF sin texto.
- Acto ambiguo.
- Fecha inválida.
- Evidencia contradictoria.
- Prompt injection en documento.
- Fuente ausente.
- Explicación reproducible.

#### Zero Trust

- Sin token: 401.
- Token inválido: 401.
- Scope incorrecto: 403.
- Causa no asignada: 403.
- Workload no reconocido: 401/403.
- Rol incompatible: 403.
- Token expirado: 401.
- Acceso rechazado auditado.

#### Blockchain

- Hash reproducible.
- Registro alterado.
- Prueba Merkle válida.
- Prueba Merkle inválida.
- Fabric no disponible.
- Reintento idempotente.
- Duplicación de lote.

#### Open Data

- Número real ausente.
- Logins ausentes.
- Campos libres eliminados.
- Fechas generalizadas.
- Dataset rechazado.
- Versión y procedencia presentes.

### 23.3 Rendimiento inicial

Metas de piloto, sujetas a medición:

- Consulta simple p95 < 500 ms.
- Evaluación estructurada p95 < 2 s.
- Análisis documental p95 < 15 s.
- Publicación de evento < 500 ms.
- Verificación Merkle < 1 s.
- Sin pérdida de eventos ante reinicio controlado.

---

## 24. Criterios de aceptación del producto

### Funcionales

- Seleccionar una causa del flujo 141.
- Visualizar su recorrido.
- Identificar actos y etapa.
- Evaluar reglas y plazos.
- Analizar un documento.
- Explicar resultados.
- Revisar hallazgos.
- Verificar integridad.
- Generar Open Data autorizado.

### Arquitectónicos

- Servicios desplegados en contenedores independientes.
- Gateway como entrada única.
- Bases lógicas separadas.
- Eventos versionados.
- Outbox e idempotencia.
- Identidad de usuario y servicio.
- Trazas distribuidas.

### Seguridad

- Denegación por defecto.
- Acceso por causa.
- Secretos fuera del código.
- TLS/mTLS.
- Logs sin PII innecesaria.
- Open Data revisado.

### XAI

- Hash de entrada y conocimiento.
- Regla y fundamento.
- Hechos y cálculo.
- Evidencia localizable.
- Versión del motor.
- Revisión humana.

### Blockchain

- Registro off-chain.
- Raíz Merkle.
- Transacción Fabric.
- Prueba de inclusión.
- Verificación reproducible.

---

## 25. Riesgos

| ID | Riesgo | Impacto | Mitigación |
|---|---|---|---|
| R-01 | Alcance excesivo | Alto | Servicios de grano grueso y fases |
| R-02 | Reglas jurídicas incorrectas | Alto | Revisión experta y versionamiento |
| R-03 | Reidentificación Open Data | Alto | Minimización, HMAC y aprobación |
| R-04 | Falsa afirmación de blockchain | Alto | Diferenciar local, pendiente y anclado |
| R-05 | LLM alucina | Alto | Citas, verificación literal y reglas |
| R-06 | Microservicios retrasan entrega | Medio | Extraer uno por vez |
| R-07 | Mensajes duplicados | Medio | Outbox, inbox e idempotencia |
| R-08 | Keycloak bloquea desarrollo | Medio | Perfil local y pruebas aisladas |
| R-09 | Fabric consume recursos | Medio | Perfil opcional y lotes pequeños |
| R-10 | Falta de datos reales | Alto | Datos sintéticos y limitación explícita |
| R-11 | Sesgo por muestra | Alto | Caracterización y amenazas a validez |
| R-12 | Perfilamiento de juzgadores | Alto | Agregación y prohibición expresa |

---

## 26. ADR requeridos

1. ADR-015: servicios de grano grueso orientados a eventos.
2. ADR-016: propiedad de datos por servicio.
3. ADR-017: contratos REST y eventos versionados.
4. ADR-018: límites de IA/LLM y autoridad humana.
5. ADR-019: Keycloak, mTLS y autorización por causa.
6. ADR-020: outbox, inbox y semántica de entrega.
7. ADR-021: registro off-chain y anclaje Merkle/Fabric.
8. ADR-022: pseudonimización y aprobación Open Data.
9. ADR-023: OpenTelemetry y política de logs.
10. ADR-024: Docker Compose para piloto y ruta a producción.

Cada ADR debe contener contexto, decisión, alternativas, consecuencias, estado y evidencia de validación.

---

## 27. Definition of Done

Una historia o componente no está terminado hasta que:

- Tiene criterios de aceptación cumplidos.
- Tiene pruebas automatizadas.
- No introduce hallazgos críticos de seguridad.
- Propaga correlación.
- Tiene documentación OpenAPI o de eventos.
- No registra PII innecesaria.
- Tiene health y readiness.
- Define comportamiento degradado.
- Registra decisiones importantes.
- Está incluido en Compose.
- Tiene evidencia reproducible.
- Fue revisado contra los invariantes.

---

## 28. Operación

### 28.1 Arranque

```powershell
Copy-Item .env.example .env
docker compose --profile core --profile security --profile messaging up -d --build
```

### 28.2 Verificación

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8082/api/health
Invoke-RestMethod http://127.0.0.1:8082/api/integration/status
```

### 28.3 Pruebas

```powershell
docker exec -w /app maltg-v2-validator-local python -m unittest discover -s tests -v
docker exec maltg-v2-validator-local python /app/tests/smoke_api.py
docker exec maltg-v2-validator-local python /app/tests/smoke_enforce.py
```

### 28.4 Incidente

1. Capturar `correlation_id`.
2. Consultar trazas.
3. Identificar servicio.
4. Revisar DLQ y outbox.
5. Confirmar versión de proceso y modelo.
6. Verificar hashes.
7. No modificar datos manualmente sin registrar el procedimiento.

---

## 29. Compatibilidad con la arquitectura complementaria

| Arquitectura propuesta | Componente complementario | Compatibilidad |
|---|---|---|
| `expediente-service` | Expediente / ACL | Directa |
| `workflow-service` | Cumplimiento | Directa |
| `xai-service` | IA de Apoyo | Directa |
| `immutable-registry-service` | Registro Inmutable | Directa |
| `portal-bff` | Portal | Directa |
| `api-gateway` + Keycloak | Seguridad transversal | Directa |
| Artemis | Mensajería/outbox | Directa |
| Open Data | Puerto de fuentes/publicación | Requiere aclarar dirección del flujo |

La única precisión necesaria es Open Data: una fuente externa de conocimiento y un publicador de datasets son responsabilidades diferentes. Deben usar contratos separados aunque compartan vocabularios.

---

## 30. Entregables finales

1. Código fuente de los servicios.
2. Dockerfiles y Compose.
3. Configuración Keycloak exportable.
4. Configuración Artemis.
5. Red Fabric y chaincode.
6. Migraciones de bases.
7. Contratos OpenAPI.
8. JSON Schema de eventos.
9. Base versionada del Proceso 141.
10. Suite de pruebas.
11. Gold standard y reporte de métricas.
12. Dataset Open Data de demostración.
13. Evidencia de seguridad.
14. Evidencia de anclaje y verificación.
15. ADR y diagramas.
16. Manual de despliegue y operación.
17. Informe de resultados y amenazas a la validez.

---

## 31. Referencias técnicas principales

- Plan TIC - Josting Valeriano, documento aprobado.
- Documentos S1-S14 del componente complementario LegalTechGov.
- ISO/IEC/IEEE 42010, Architecture Description.
- NIST SP 800-207, Zero Trust Architecture.
- NIST SP 800-207A, Cloud-Native Application Access Control.
- NIST SP 800-204, Security Strategies for Microservices.
- OMG BPMN 2.0.
- Hyperledger Fabric Documentation.
- W3C DCAT 3.
- OpenTelemetry Specification.

---

## 32. Resultado esperado

Al concluir esta guía, el proyecto debe demostrar un flujo completo:

1. Un usuario autenticado solicita evaluar una causa autorizada.
2. Expediente obtiene datos de solo lectura y los normaliza.
3. WorkFlows reconstruye el Proceso 141.
4. XAI extrae evidencia cuando es necesaria.
5. Las reglas deterministas producen resultados explicables.
6. Un humano revisa las alertas.
7. Registro Inmutable genera y ancla la raíz Merkle.
8. Open Data crea una proyección pseudonimizada y gobernada.
9. Todo el recorrido queda correlacionado y auditable.

Ese flujo constituye el producto integrado exigido por el Plan TIC.
