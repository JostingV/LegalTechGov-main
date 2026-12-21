# Arquitectura del producto piloto del Plan TIC

**Base de desarrollo:** módulo 06 WorkFlows  
**Caso de aplicación:** Proceso 141 - Sumario COGEP  
**Estado:** arquitectura evolutiva implementable  
**Versión:** 1.0  
**Fecha:** 2026-11-15

## 1. Fuente de requisitos

El Plan TIC aprobado es el contrato de alcance y no se modifica. Exige un piloto funcional que integre IA/ML, blockchain, ciberseguridad Zero Trust, WorkFlows, Open Data y contenedores para validar interoperabilidad, seguridad, trazabilidad y eficiencia en el contexto SATJE.

Los documentos S1-S14 del componente complementario aportan las restricciones arquitectónicas: SATJE de solo lectura, decisión humana, IA explicable, registro fuera de cadena, identidad verificable, separación de responsabilidades, trazabilidad y validación mediante escenarios.

Esta arquitectura toma el módulo 06 existente como base del producto y añade los límites, contratos y controles necesarios para cumplir ambos marcos.

## 2. Objetivo del producto

Construir un piloto ejecutable que permita seleccionar una causa del flujo 141, reconstruir su recorrido, evaluar reglas y plazos del COGEP, explicar cada resultado, verificar la integridad de las actuaciones, controlar el acceso y publicar una vista pseudonimizada de datos abiertos.

El producto no modifica SATJE, no automatiza decisiones judiciales y no almacena documentos ni datos personales en blockchain.

## 3. Estilo arquitectónico

La primera versión es un **monolito modular con puertos y adaptadores** porque el proyecto existente usa un único backend FastAPI y un frontend web estático. Esta decisión permite desarrollar y validar el producto sin introducir prematuramente la complejidad operativa de microservicios.

Los módulos internos conservan límites que permiten extraerlos posteriormente como servicios:

1. Workflow y conocimiento procesal.
2. XAI y análisis documental.
3. Integridad y adaptador blockchain.
4. Gateway Zero Trust y auditoría.
5. Publicador Open Data.

## 4. Vista de contexto

```mermaid
flowchart LR
    U[Usuario investigador o judicial] -->|HTTPS / OIDC| P[Portal módulo 06]
    P --> API[API integrada LegalTech]

    S[SATJE / CLEX1] -->|Solo lectura| ACL[Adaptador de expediente]
    ACL --> API

    API --> WF[Workflow 141]
    API --> XAI[XAI explicable]
    API --> ZT[Zero Trust]
    API --> BC[Integridad blockchain]
    API --> OD[Open Data]

    BC -->|Raíz Merkle| RI[Registro Inmutable / Fabric]
    ZT -->|OIDC / JWKS| KC[Keycloak institucional]
    OD -->|JSON-LD / CSV / DCAT| CA[Catálogo autorizado]
```

## 5. Vista de componentes

```mermaid
flowchart TB
    UI[workflow.html + tab-workflow.js] --> GW[Gateway Zero Trust]
    GW --> F[API de evaluación integrada]

    F --> E[Adaptador de expediente]
    F --> W[Motor WorkFlows]
    W --> K[(Base de conocimiento COGEP)]
    W --> R[Motor de reglas y plazos]

    F --> D[Analizador documental]
    D --> X[Constructor XAI]
    R --> X

    F --> I[Servicio de integridad]
    I --> H[Cadena SHA-256]
    I --> M[Raíz Merkle]
    I --> A[Puerto de anclaje]

    F --> O[Publicador Open Data]
    O --> PS[Pseudonimización HMAC]
    O --> LD[JSON-LD / DCAT / CSV]

    GW --> AU[(Auditoría hash-encadenada)]
```

## 6. Capacidades del Plan TIC

### 6.1 WorkFlows

El núcleo del producto continúa siendo el módulo 06:

- lectura y normalización del flujo BPMN 141;
- visualización de etapas y actividades;
- asociación de actuaciones reales con nodos del flujo;
- reconstrucción cronológica de la causa;
- validación de actos, transiciones, plazos y reglas;
- manejo explícito de resultados no evaluables.

### 6.2 XAI

La IA se divide en dos responsabilidades:

- **Extracción asistida:** identifica fechas, acto, causa, juzgador y fragmentos del documento. Puede evolucionar hacia RAG/LLM, pero debe conservar documento, página, fragmento, modelo y confianza.
- **Evaluación determinista:** aplica reglas versionadas del COGEP. No depende de texto generado por un LLM.

Cada respuesta XAI registra:

- hash de entrada;
- hash y versión del conocimiento;
- regla y fundamento legal;
- hechos utilizados;
- cálculo realizado;
- explicación;
- necesidad de revisión humana;
- limitaciones declaradas.

Los “agentes” del Plan se implementan como componentes especializados coordinados por un orquestador determinista. No poseen autonomía para decidir o modificar el expediente.

### 6.3 Blockchain e integridad

El piloto implementa dos niveles:

1. **Evidencia local:** JSON canónico, SHA-256, encadenamiento de actuaciones y raíz Merkle.
2. **Puerto de anclaje:** contrato para publicar únicamente la raíz Merkle en el Registro Inmutable/Hyperledger Fabric.

El estado `LOCAL_NOT_ANCHORED` distingue una evidencia calculada localmente de una prueba anclada externamente. No se afirma blockchain institucional mientras el adaptador Fabric no esté desplegado.

### 6.4 Zero Trust

El gateway verifica cada solicitud protegida:

- firma y expiración del token;
- emisor y audiencia;
- scope requerido;
- rol;
- causa autorizada;
- correlación y auditoría de acceso.

Modos:

| Modo | Uso | Comportamiento |
|---|---|---|
| `off` | Diagnóstico excepcional | No aplica controles |
| `audit` | Desarrollo local | Permite la solicitud y registra si habría sido denegada |
| `enforce` | Validación de seguridad | Deniega por defecto sin token, scope o causa |

El piloto valida JWT HS256 sin dependencias externas. El adaptador objetivo es Keycloak OIDC/JWKS y mTLS entre workloads.

### 6.5 Open Data

La publicación nunca reutiliza directamente el expediente. Construye una vista nueva que:

- sustituye el número de causa por un pseudónimo HMAC-SHA256;
- excluye partes, logins, judicatura y documentos;
- limita fechas a día y metadatos procesales;
- declara restricciones de uso;
- publica JSON-LD/DCAT y CSV;
- separa el dataset académico de cualquier catálogo institucional.

## 7. Flujo principal

```mermaid
sequenceDiagram
    actor U as Usuario
    participant Z as Zero Trust Gateway
    participant E as Expediente
    participant W as Workflow/XAI
    participant B as Integridad
    participant O as Open Data

    U->>Z: Solicitar evaluación de causa
    Z->>Z: Verificar identidad, scope y causa
    Z->>E: Leer expediente normalizado
    E-->>W: Actuaciones canónicas
    W->>W: Mapear actos y reconstruir flujo
    W->>W: Evaluar reglas y construir explicación
    W->>B: Hashes de entrada, conocimiento y resultado
    B->>B: Cadena SHA-256 + raíz Merkle
    W->>O: Proyección mínima autorizada
    O->>O: Pseudonimizar y eliminar PII
    W-->>U: Resultado integrado para revisión humana
```

## 8. Contratos implementados

| Endpoint | Capacidad | Estado |
|---|---|---|
| `GET /api/integration/status` | Estado real de la arquitectura | Implementado |
| `GET /api/integration/evaluation` | Fachada XAI + integridad + Open Data + Zero Trust | Implementado |
| `GET /api/cogep/juicio` | Evaluación simbólica y traza XAI | Implementado |
| `POST /api/cogep/analisis` | Análisis documental explicable | Implementado |
| `GET /api/ledger` | Cadena y raíz Merkle | Implementado |
| `GET /api/ledger/verify` | Verificación de integridad | Implementado |
| `GET /api/v1/opendata` | JSON-LD/DCAT pseudonimizado | Implementado |
| `GET /api/security/context` | Identidad y modo Zero Trust | Implementado |
| `POST /api/security/demo-token` | Token exclusivo del piloto local | Implementado |

## 9. Estructura del código

| Archivo | Responsabilidad |
|---|---|
| `backend/main.py` | Casos de uso, endpoints existentes y composición |
| `backend/integration.py` | XAI, SHA-256/Merkle, Zero Trust y Open Data |
| `backend/tests/test_integration.py` | Pruebas de las capacidades integradas |
| `frontend/pages/workflow.html` | Vista de las cinco capacidades |
| `frontend/assets/js/tab-workflow.js` | Consumo y presentación integrada |
| `storage/data/cogep_kb.json` | Conocimiento y reglas COGEP |
| `storage/workflow/COGEP.json` | Flujo BPMN de origen |

## 10. Despliegue

```mermaid
flowchart LR
    B[Browser] -->|8080| C[Contenedor maltg]
    C --> D[(Volumen /data)]
    C --> W[(Volumen /workflow)]
    C -. futuro .-> K[Keycloak]
    C -. futuro .-> F[Hyperledger Fabric]
    C -. futuro .-> Q[Broker / Registro Inmutable]
```

El contenedor actual ejecuta el piloto completo. Las integraciones institucionales se añaden como adaptadores y perfiles de despliegue, sin reescribir el dominio WorkFlows.

## 11. Criterios de aceptación

- La misma entrada y las mismas versiones producen el mismo resultado.
- Toda evaluación expone hashes de entrada y conocimiento.
- Toda alerta identifica regla, artículo, hechos, cálculo y explicación.
- Alterar un bloque rompe la verificación de la cadena.
- La vista Open Data no contiene número real de causa, login ni judicatura.
- En modo `enforce`, un usuario sin token, scope o causa recibe 401/403.
- La caída del anclaje externo no pierde la evaluación: queda `LOCAL_NOT_ANCHORED`.
- Ninguna función escribe en SATJE ni toma una decisión judicial.

## 12. Evolución pendiente

1. Versionar formalmente `cogep_kb.json` con estados borrador, revisión, aprobación y publicación.
2. Incorporar validación de transiciones además de plazos.
3. Sustituir JWT local por Keycloak OIDC/JWKS y mTLS.
4. Implementar el adaptador de anclaje Hyperledger Fabric y testigo externo.
5. Separar extracción documental y evaluación en contratos independientes.
6. Construir un conjunto de referencia revisado por expertos para medir precisión, cobertura y falsos positivos.
7. Añadir pruebas de contrato, carga, seguridad y degradación.

## 13. Decisión arquitectónica

**ADR-015 — Producto integrado sobre el módulo 06.**  
Se adopta un monolito modular con puertos y adaptadores para materializar, dentro del piloto, todas las capacidades aprobadas en el Plan TIC. La separación inicial es lógica y comprobable mediante contratos y pruebas. Keycloak, Fabric y mensajería son adaptadores de evolución, no prerrequisitos para ejecutar localmente el producto. Esta decisión maximiza la reutilización del código existente y mantiene una ruta verificable hacia la arquitectura complementaria.
