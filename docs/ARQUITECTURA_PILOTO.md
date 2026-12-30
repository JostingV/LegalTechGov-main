# Arquitectura del piloto — Módulo 06 (Plan TIC)

Esta guía resume qué se construyó, cómo cumple cada pilar y cómo se demuestra en
vivo. La decisión de diseño está en
[ADR-019](adr/ADR-019-arquitectura-simple-del-piloto.md); la organización del código, en
[ADR-020](adr/ADR-020-estructura-hexagonal-por-modulo.md) (sección 8). La arquitectura anterior
se conserva en [docs/historico](historico/).

## 1. Vista general

```mermaid
flowchart LR
    U[Navegador<br>juez o administrador] -- HTTPS --> APP
    U -- HTTPS: inicio de sesión --> KC[Keycloak<br>identidad y roles]
    subgraph APP[app · FastAPI]
      P[Puerta Zero Trust<br>verifica cada petición] --> W[Workflow<br>6 agentes + juez]
      P --> OD[Open Data]
      W --> BC[Registro blockchain<br>huella · lote · Merkle]
      OD --> BC
      P --> BIT[Bitácora encadenada]
    end
    APP -- HTTPS --> KC
    APP --> DB[(PostgreSQL<br>7 tablas)]
    BC -- HTTPS --> GW[Gateway Java<br>Fabric Gateway SDK]
    GW --> PEER0[peer0] & PEER1[peer1]
    PEER0 & PEER1 --> ORD[orderer Raft]
```

| Contenedor | Qué hace |
|---|---|
| `app` | Portal y API (FastAPI). Sirve HTTPS en `https://localhost:8443`. |
| `keycloak` | Identidad: inicio de sesión, roles y emisión de tokens firmados (`https://localhost:8444`). |
| `postgres` | Base de datos, solo accesible dentro de la red de contenedores. |
| `fabric-orderer`, `fabric-peer0`, `fabric-peer1` | Red Hyperledger Fabric: 1 canal, 2 pares, consenso Raft. |
| `fabric-chaincode` | Contrato `auditanchor`: `registrarRaiz` y `consultarRaiz`. |
| `fabric-gateway` | Cliente Java oficial de Fabric que usa la app para escribir y leer raíces. |
| `init`, `fabric-init`, `fabric-setup` | Tareas de un solo uso: CA local, certificados, usuarios de prueba, canal y contrato. |

## 2. Roles

Hay **dos roles** en Keycloak.

| Rol | Puede | No puede |
|---|---|---|
| **Juez** | Ver sus causas asignadas, usar el Harness XAI y el chat COGEP, evaluar con los agentes y decidir (confirmar, corregir o rechazar). | Ver causas de otros jueces, la bitácora o la administración. |
| **Administrador** | Asignar y retirar causas, consultar la bitácora, verificar la blockchain y publicar Open Data. | Abrir expedientes o evaluar causas: la administración no ve contenido judicial. |

Usuarios de prueba: `juez.demo`, `juez2.demo` y `admin.demo`. Sus contraseñas
se generan al desplegar y quedan en `storage/security/demo-users.json`, fuera
de Git.

## 3. Los cuatro pilares

### 3.1 Zero Trust — «nunca confiar, siempre verificar»

**Qué es.** Ninguna petición se considera confiable por venir de dentro de la
red o de una sesión anterior: cada una se verifica, recibe el mínimo permiso
necesario y queda registrada.

**Cómo se cumple.**

1. **Verificar siempre.** La puerta (`backend/legaltechgov/modulos/zerotrust/adaptadores/puerta.py`)
   intercepta **cada** petición a `/api`. Comprueba la firma RS256 del token de
   Keycloak, su vencimiento, el emisor y la audiencia. El token vive en el
   servidor (patrón BFF): el navegador solo tiene una cookie de sesión
   `HttpOnly`, `Secure` y `SameSite`.
2. **Mínimo privilegio.** La política (`backend/legaltechgov/modulos/zerotrust/dominio/politica.py`) es
   una tabla legible de reglas *método + ruta → roles*. Las rutas de una causa
   exigen además que la causa esté asignada al juez. **Lo que no está en la
   tabla se deniega** (`ruta_sin_politica`).
3. **Registrar todo.** Cada decisión, permitida o denegada, se guarda en la
   bitácora (`bitacora_accesos`). Cada entrada incluye el hash de la anterior,
   así que borrar o modificar una rompe la cadena. Cada 5 minutos el último
   hash se ancla en Fabric.

Además, todo el tráfico va cifrado con TLS (app, Keycloak, gateway y chaincode),
con una CA local que se genera al desplegar. Las escrituras exigen el origen
propio del portal (protección CSRF).

**Cómo se demuestra.**

| Prueba | Resultado esperado |
|---|---|
| `GET /api/v1/estado` sin sesión | `401 sin_sesion` |
| `juez.demo` abre una causa de `juez2.demo` | `403 causa_no_asignada` |
| `juez.demo` consulta la bitácora | `403 rol_no_autorizado` |
| `admin.demo` abre un expediente | `403 rol_no_autorizado` |
| Administración → Bitácora → *Verificar cadena* | «Cadena íntegra» y el punto anclado coincide con Fabric. |

### 3.2 Blockchain — integridad verificable (Hyperledger Fabric, según S7)

**Qué es.** Un registro distribuido e inmutable. Si alguien altera un resultado
en la base de datos, la comparación con la blockchain lo revela.

**Cómo se cumple.** En la blockchain solo se guarda **la raíz Merkle** de cada
lote, nunca datos de la causa.

1. **Registrar.** Cada hecho certificable (evaluación, decisión del juez,
   asignación, punto de la bitácora o dataset publicado) se guarda en la tabla
   `registros` con:
   - una **sal** aleatoria de 32 bytes;
   - su **huella** = SHA-256(sal ‖ JSON canónico RFC 8785);
   - su **hoja** = SHA-256(0x00 ‖ huella).
2. **Agrupar.** Cada 15 segundos los registros nuevos forman un **lote**. Se
   calcula su árbol Merkle según RFC 9162.
3. **Anclar.** La raíz se envía al gateway Java, que llama a `registrarRaiz` en
   el canal. Los dos pares la validan y el orderer Raft la ordena en un bloque.
4. **Verificar.** Se hacen tres comprobaciones:
   1. el contenido actual produce la misma huella;
   2. la huella está en el árbol del lote (prueba Merkle);
   3. la raíz recalculada es igual a la leída de Fabric con `consultarRaiz`.

Si Fabric no responde, los lotes quedan *pendientes* y se anclan solos cuando
vuelve.

**Cómo se demuestra.** Evalúe una causa como juez: en *Integridad* aparece
«Anclada en el bloque N». *Verificar* muestra las comprobaciones en verde. En
Administración → Blockchain, *Verificar* en un lote muestra la raíz leída de
Fabric.

### 3.3 Workflow — los agentes proponen, el juez decide

**Qué es.** Un flujo de trabajo de pasos fijos con revisión humana obligatoria.

**Cómo se cumple.**

1. **Seis agentes deterministas, sin LLM**, analizan la causa: actuaciones,
   reglas, documentos, fechas, norma y explicación. Producen una propuesta
   explicada (XAI).
2. El **juez** decide: **confirmar**, **corregir** o **rechazar**. Corregir o
   rechazar exige una justificación.
3. La evaluación y la decisión se registran en la blockchain. La huella del
   expediente (sus PDF) también queda registrada, así que *Verificar
   expediente* detecta si un documento cambió después.

**Cómo se demuestra.** Como `juez.demo`: abra una causa, *Evaluar con agentes*,
revise y *Confirmar*. Intente *Corregir* sin comentario: se rechaza.

### 3.4 Open Data — datos abiertos sin exponer causas

**Qué es.** Publicación de datos reutilizables en formatos abiertos, con un
catálogo estándar.

**Cómo se cumple.**

- Solo se publican **agregados** de evaluaciones ya **revisadas por un juez**:
  conteos por proceso, regla, artículo y resultado.
- Los grupos con **menos de 3 causas se suprimen**, para que no se pueda
  identificar una causa concreta.
- Cada versión publicada se registra en la blockchain (huella del contenido).
- El catálogo es público y sigue **DCAT**, con descarga en **CSV** y **JSON**
  y un botón para verificar el dataset contra Fabric.

**Cómo se demuestra.** Como `admin.demo`: Administración → Open Data → *Vista
previa* y *Publicar*. Sin iniciar sesión, en la misma página, el catálogo
permite descargar el CSV y verificarlo.

## 4. Base de datos

Un solo esquema (`public`) con siete tablas:

| Tabla | Para qué |
|---|---|
| `causas` | Índice de las causas leídas de `storage/data/LegalCase`. Usa un seudónimo opaco (`ref`, HMAC) en lugar del número en las URL. |
| `asignaciones` | Qué juez tiene qué causa: la base del mínimo privilegio. |
| `bitacora_accesos` | Cada decisión de la puerta Zero Trust, encadenada por hash. |
| `evaluaciones` | Resultado de los agentes y la decisión del juez. |
| `registros` | Lo que se certifica: contenido, sal, huella y hoja Merkle. |
| `lotes` | Raíz Merkle de cada lote y su transacción y bloque en Fabric. |
| `datasets` | Versiones publicadas de Open Data. |

```mermaid
erDiagram
    causas ||--o{ asignaciones : "se asigna a"
    causas ||--o{ evaluaciones : "se evalúa en"
    evaluaciones ||--|| registros : "su huella"
    datasets ||--|| registros : "su huella"
    lotes ||--o{ registros : "agrupa"
```

## 5. Puesta en marcha

```bash
copy .env.example .env      # y reemplace los valores
docker compose up -d --build
```

- Portal: `https://localhost:8443/pages/workflow.html`
- Administración: `https://localhost:8443/pages/administracion.html`
- Keycloak: `https://localhost:8444`

El navegador debe confiar en la CA local, que se exporta a
`storage/security/ca.crt` en el primer arranque.

## 6. Guion de demostración (10 minutos)

1. **Zero Trust.** Abra el portal sin sesión: pide iniciar sesión. Entre como
   `juez.demo`: ve solo sus causas.
2. **Workflow.** Abra una causa, *Evaluar con agentes*, lea la explicación y
   *Confirmar*.
3. **Blockchain.** En *Integridad*, espere «Anclada en el bloque N» y pulse
   *Verificar*: las comprobaciones salen en verde.
4. **Mínimo privilegio.** Cierre sesión y entre como `admin.demo`. Asigne una
   causa a `juez2.demo`. Muestre en la bitácora los accesos denegados y
   *Verificar cadena*.
5. **Open Data.** *Vista previa* y *Publicar*; descargue el CSV y verifíquelo
   contra Fabric.

## 7. Pruebas

- `backend/tests/test_pilares.py`: 19 pruebas de los cuatro pilares (política,
  bitácora, huella, Merkle, alteración detectada, Fabric caído y recuperado,
  reglas de revisión, supresión de grupos pequeños y publicación verificable).
- `backend/tests/test_arquitectura.py`: las reglas de dependencia de la sección 8,
  comprobadas sobre las importaciones del código.
- Resto de la suite: Harness XAI, chat COGEP, OCR y explicación de actividades.

## 8. Estructura del código

El backend sigue una **arquitectura hexagonal por módulo**: cada módulo funcional
tiene dentro sus capas, y una sola raíz de composición las conecta.

```
backend/
├── main.py                  raíz de composición: middleware, routers, puertos, arranque y portal
└── legaltechgov/
    ├── compartido/          núcleo común: config, rutas de datos, db (PostgreSQL), errores, huellas, http
    └── modulos/<módulo>/
        ├── dominio/         reglas puras, sin E/S ni bibliotecas web, de base de datos o de API
        ├── aplicacion/      casos de uso: orquestan el dominio y los puertos
        ├── puertos.py       lo que la aplicación necesita del exterior (cuando hay más de un adaptador)
        ├── adaptadores/     http (entrada) · archivos, postgres, keycloak, fabric, anthropic, pdf… (salida)
        └── composicion.py   conecta los puertos del módulo con sus adaptadores (si el módulo la necesita)
```

Un módulo pequeño puede tener una capa en un solo archivo (`dominio.py`,
`aplicacion.py`). Las URL de la API no dependen de esta organización: cada
`adaptadores/http.py` declara sus rutas completas y `main.py` incluye los routers.

| Módulo | Qué contiene |
|---|---|
| `harness` | 06 · Harness XAI: opciones explicadas, ruta al FIN, redacción de la providencia, verificación y confianza |
| `workflow` | 06 · los seis agentes deterministas, el orquestador y la revisión del juez |
| `cogep` | 07 · base COGEP, reglas, calendario judicial, razonador de plazos y Asistente COGEP (sin tokens) |
| `causas` | causas del SATJE: lectura de solo lectura, saneamiento, seudónimo, índice y asignaciones |
| `flujos` | flujos BPMN de los procedimientos (`storage/workflow`) |
| `xai` | extracción documental, OCR, índice del COGEP (BM25), explicaciones y sobre XAI |
| `zerotrust` | identidad (Keycloak), política de roles, puerta en cada petición y bitácora de accesos |
| `blockchain` | huella, árbol Merkle, lotes y anclaje en Hyperledger Fabric |
| `opendata` | agregados anónimos y catálogo DCAT |
| `ontologia`, `gemelo_digital`, `maltg` | 01–05 · metodología, arquitectura, ontología MALTG, gemelo digital y validación |
| `bitacora`, `adaptativo`, `experto` | 08 · bitácora del proyecto · 09 · MAPE-K · 10 · validación experta |
| `sistema` | salud del servicio y estado de los pilares |

### El Harness XAI y la API de Anthropic

La API de Anthropic es un **adaptador de salida** detrás del puerto `Redactor`
(`modulos/harness/puertos.py`). La aplicación no sabe quién redacta: recibe el
redactor por `Deps`, que arma `modulos/harness/composicion.py`.

```mermaid
flowchart LR
    HTTP[adaptadores/http.py<br>/api/harness/*] --> APP[aplicacion/servicio.py<br>opciones · ruta · redacción]
    APP --> DOM[dominio/<br>flujo · ranking · norma · seudónimos<br>verificación · confianza]
    APP -- puerto Redactor --> R{redactores.py<br>según el entorno}
    R --> API[anthropic.py<br>API de Anthropic]
    R --> SIM[simulado.py<br>sin red ni costo]
    COMP[composicion.py] -. arma Deps .-> APP
```

Cambiar de proveedor o de modo (simulado / API) no toca el dominio ni la
aplicación: basta otro adaptador que cumpla `Redactor.generar(...)`.

### Reglas de dependencia

1. **El dominio** solo importa su propio dominio, el dominio de otros módulos y
   `compartido/huellas.py`. Nada de FastAPI, SQLAlchemy, httpx, el SDK de
   Anthropic ni lectura de PDF.
2. **La aplicación del Harness** no importa sus redactores (`anthropic.py`,
   `simulado.py`, `redactores.py`): los recibe por el puerto.
3. **Un adaptador HTTP** no se importa desde otro módulo; solo `main.py` incluye
   los routers.
4. **La composición** solo la usan `main.py`, los adaptadores HTTP y otras
   composiciones; ningún módulo importa `main.py`.

`tests/test_arquitectura.py` comprueba estas cuatro reglas.

**Excepción declarada.** En los módulos heredados (01–05 y 07–12), en
`workflow`, `opendata` y `blockchain`, la aplicación todavía importa
directamente sus adaptadores de salida: `adaptadores/archivos.py` (JSON y OWL en
`storage/data`), el repositorio de PostgreSQL y el cliente de Fabric. En el
Harness pasa lo mismo con la caché de generaciones y la lectura de PDF, cuyas
carpetas llegan por `Deps`. Llevarlos detrás de puertos, como `Redactor`, es el
paso siguiente; hoy cada uno tiene un solo adaptador y las pruebas los
reemplazan con `unittest.mock`.

### Herramientas

`backend/herramientas/` reúne scripts de consulta que no son pruebas unitarias
y necesitan los expedientes del piloto: `audit_xai_corpus.py` (auditoría del
corpus), `vista_previa_ia.py` (lo que el Harness enviaría al modelo, sin
enviarlo), `ocr_previo.py` (OCR de los PDF de las causas antes de abrirlas) y `eval_chat_routing.py` (acierto y latencia del enrutamiento del
Asistente COGEP). Cada uno indica en su cabecera cómo ejecutarlo.
