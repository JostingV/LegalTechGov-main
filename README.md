# MALTG Architecture Validator — LegalTech Edition

Aplicación web (FastAPI + dashboard HTML/JS) que valida la conformidad de una
arquitectura empresarial LegalTech (un **gemelo digital estructural**, SDT)
contra **MALTG**, una ontología de gobernanza multicapa que integra **TOGAF +
COBIT + ITIL + NIST + un dominio LegalTech** propio. El proyecto es la
implementación de soporte de una tesis doctoral sobre gobernanza y validación
adaptativa de arquitecturas LegalTech, centrada en el proceso judicial
ecuatoriano **COGEP** (Código Orgánico General de Procesos).

Además de validar arquitectura, el sistema:

- Analiza expedientes judiciales (causas COGEP) y genera **juicios de valor
  asistidos por IA** sobre actuaciones procesales.
- Calcula **10 dimensiones de conformidad** (8 EA/gobernanza + Interoperabilidad
  + Compliance LegalTech) comparando lo declarado en la ontología contra lo
  medido en el gemelo digital.
- Implementa un **ciclo adaptativo MAPE-K** (Monitor-Analyze-Plan-Execute over
  a Knowledge base) con métricas propias: variabilidad de flujo (IVF), deriva
  procesal, alertas de plazos y seguridad cognitiva.
- Registra una **bitácora hash-encadenada** (append-only) y un ledger con
  **cadena SHA-256 + raíz Merkle**, preparado para un adaptador de anclaje
  Hyperledger Fabric.
- Expone la validación experta del modelo: anotaciones *gold standard*, F1 /
  kappa contra el razonador, AHP de pesos, rúbrica 0-100 por dimensión,
  verificación ontológica externa (HermiT/Pellet/OOPS!) y alineación con
  LKIF-Core / LegalRuleML.
- Aplica un gateway **Zero Trust** con JWT, scopes, autorización por causa y
  auditoría encadenada en modos `audit` y `enforce`.
- Publica vistas **Open Data pseudonimizadas** (JSON-LD / CSV + DCAT), sin
  número real de causa, logins, judicatura ni documentos.

## Stack técnico

| Capa       | Tecnología                                                        |
|------------|---------------------------------------------------------------------|
| Backend    | Python 3.12 · FastAPI 0.165 · Uvicorn (HTTPS, sin recarga en caliente) · arquitectura hexagonal por módulo |
| IA         | API de Anthropic (SDK oficial `anthropic`) para la redacción del Harness XAI; modo simulado por omisión |
| Frontend   | HTML5 + CSS + JavaScript vanilla, visualizaciones D3.js (multi-página, sin build step). Tema claro/oscuro por `data-theme`, sin dependencias |
| Datos      | Archivos JSON / JSON-LD y OWL (RDF/XML) en disco; PostgreSQL para causas, asignaciones, evaluaciones y bitácora de accesos |
| Identidad  | Keycloak (OIDC, dos roles) |
| Blockchain | Hyperledger Fabric (gateway Java) |
| Contenedor | Docker / Docker Compose |

El conocimiento (ontologías, base COGEP, feriados, gemelos digitales, gold standard,
configuración adaptativa) y la bitácora del proyecto se guardan como archivos JSON/OWL
bajo `storage/data/`, montados como volumen dentro del contenedor. PostgreSQL guarda
lo transaccional del piloto (ver [docs/ARQUITECTURA_PILOTO.md](docs/ARQUITECTURA_PILOTO.md)).

## Estructura del proyecto

```
LegalTechGov-main/
├── docker-compose.yml          # Piloto completo: app, Keycloak, PostgreSQL y Fabric (https://localhost:8443)
├── .env.example                # Variables de entorno (copiar a .env)
├── backend/
│   ├── main.py                 # Raíz de composición: arma la app, conecta puertos y adaptadores (~90 líneas)
│   ├── legaltechgov/           # Código de la aplicación (ver docs/ARQUITECTURA_PILOTO.md, «Estructura del código»)
│   │   ├── compartido/         #   núcleo común: configuración, rutas de datos, PostgreSQL, errores, huellas, HTTP
│   │   └── modulos/            #   un paquete por módulo, cada uno con sus capas:
│   │       │                   #     dominio/ (reglas puras) · aplicacion/ (casos de uso) · puertos.py
│   │       │                   #     adaptadores/ (http, archivos, postgres, keycloak, fabric, anthropic…)
│   │       ├── harness/        #   06 · Harness XAI: opciones, ruta al FIN y redacción por la API de Anthropic
│   │       ├── workflow/       #   06 · seis agentes deterministas y revisión del juez
│   │       ├── cogep/          #   07 · base COGEP, razonador de plazos, calendario y Asistente COGEP
│   │       ├── causas/         #   causas del SATJE, seudónimos y asignaciones
│   │       ├── flujos/         #   flujos BPMN de los procedimientos
│   │       ├── xai/            #   extracción documental, OCR, índice del COGEP y explicaciones
│   │       ├── zerotrust/      #   identidad (Keycloak), política, puerta y bitácora de accesos
│   │       ├── blockchain/     #   huella, Merkle, lotes y anclaje en Fabric
│   │       ├── opendata/       #   agregados anónimos y catálogo DCAT
│   │       ├── ontologia/      #   03 · ontología MALTG
│   │       ├── gemelo_digital/ #   04–05 · gemelo digital, scraper y evidencia
│   │       ├── maltg/          #   01, 02 y 05 · metodología y validación
│   │       ├── bitacora/       #   08 · bitácora del proyecto
│   │       ├── adaptativo/     #   09 · capa adaptativa MAPE-K
│   │       ├── experto/        #   10 · validación experta
│   │       └── sistema/        #   salud del servicio y estado de los pilares
│   ├── herramientas/           # Scripts de consulta (auditoría del corpus, vista previa de la IA, OCR previo, enrutamiento del chat)
│   ├── seed/                   # Asignación inicial de causas a los usuarios de prueba
│   ├── tests/                  # Pruebas unitarias (python -m unittest discover -s tests), incluidas las de arquitectura
│   ├── requirements.txt        # Dependencias directas (requirements.lock fija las versiones)
│   └── Dockerfile
├── frontend/
│   ├── index.html              # Inicio: carrusel con los módulos
│   ├── pages/                  # Una página por módulo (multi-page, no SPA)
│   │   ├── methodology.html    #   01 · Metodología
│   │   ├── maltg.html          #   02 · MALTG · Arquitectura
│   │   ├── ontology.html       #   03 · Ontología
│   │   ├── digitalShadowGet.html #  04 · Get Digital Shadow
│   │   ├── digitalShadow.html  #   05 · Digital Shadow Maturity
│   │   ├── workflow.html       #   06 · Workflow · Flujo procesal (BPMN, Harness XAI, chat COGEP)
│   │   ├── cogep.html          #   07 · Ontología COGEP · IA
│   │   ├── bitacora.html       #   08 · Bitácora · Evidencia
│   │   ├── adaptativo.html     #   09 · Adaptativo · MAPE-K
│   │   ├── experto.html        #   10 · Validación Experta
│   │   ├── guia.html           #   11 · Guía del Experimento
│   │   ├── tesis.html          #   12 · Tesis Doctoral
│   │   └── administracion.html #   Administración del piloto (asignaciones, bitácora, blockchain, Open Data)
│   └── assets/
│       ├── css/                # nocturne/aurora (temas), dashboard/inicio/controls (estructura), workflow, administracion
│       ├── js/                 # core.js (runtime común), inicio.js y un tab-*.js por página
│       └── partials/header.html
├── infrastructure/
│   ├── init/                   # CA local, certificados, usuarios de prueba y realm
│   ├── keycloak/               # Plantilla del realm (roles juez y administrador)
│   └── fabric/                 # Red Fabric, chaincode y gateway Java
├── storage/
│   ├── data/                   # Ontologías, base COGEP, feriados, gold standard, ley y causas
│   │   └── LegalCase/          #   causas y PDF (no se versionan: datos personales)
│   ├── workflow/               # Flujo BPMN del Proceso 141 (COGEP.json) y su PDF
│   ├── digitalShadow/          # Módulos 04/05: protocolo, SDT y capturas del scraper
│   └── architecture/           # Diagramas de arquitectura MALTG (PNG)
└── docs/                       # Arquitectura del piloto, ADR, XAI e histórico
```

> Nota: el repositorio contiene además, sólo en local y fuera del control de
> versiones (`.gitignore`), la carpeta `pat_paper/` con la producción académica
> asociada: los papers (`Paper/`, `PaperImplement/`, `PaperWF/`,
> `PaperLegalShadow/`, `PaperLegalShadow_ICI2ST/`), la tesis en LaTeX
> (`tesisLatex_MALTG/`) y los planes de trabajo (`PLAN_*.md`). No forma parte de
> la aplicación desplegable.

## Puesta en marcha

Requiere Docker y Docker Compose.

```bash
copy .env.example .env      # y reemplace los valores
docker compose up -d --build
```

- Portal y módulo 06: `https://localhost:8443/pages/workflow.html`
- Administración (bitácora, blockchain, Open Data): `https://localhost:8443/pages/administracion.html`
- API (Swagger/OpenAPI): `https://localhost:8443/docs`
- Keycloak: `https://localhost:8444`

En el primer arranque se genera una CA local y se exporta a
`storage/security/ca.crt`; el navegador debe confiar en ella. Las contraseñas
de los usuarios de prueba (`juez.demo`, `juez2.demo`, `admin.demo`) quedan en
`storage/security/demo-users.json`, fuera de Git.

## Integración del Plan TIC en el módulo 06

El piloto integra los cuatro pilares sobre una base pequeña y explicable:

- **Zero Trust:** Keycloak, dos roles (juez y administrador), verificación del
  token en cada petición, denegación por defecto y bitácora encadenada.
- **Blockchain:** Hyperledger Fabric (1 canal, 2 pares, orderer Raft). Solo la
  raíz Merkle de cada lote va a la cadena.
- **Workflow:** seis agentes deterministas proponen y el juez confirma, corrige
  o rechaza.
- **Open Data:** agregados anónimos de evaluaciones revisadas, catálogo DCAT y
  verificación contra Fabric.

### IA explicable vía API, sin entrenamiento (Harness XAI)

Sobre el diagrama del procedimiento sumario (flujo 141), el juez elige una
causa y la recorre de tres maneras:

- **Recorrido real:** lo dictado. Cada actuación realizada tiene borde de tinta y
  su número de paso; un clic muestra su providencia.
- **Verificar:** cada clic oculta una actuación más.
- **Continuar:** avanza por una ruta propia hasta el FIN.

**Solo el clic en una actividad siguiente llama a la API** y abre la hoja.
Elegir la causa, Verificar, Continuar, repetir un clic o reabrir lo aceptado no
gasta tokens. En la hoja, el modelo redacta el borrador; el código verifica las
normas citadas y los elementos exigidos, y calcula la confianza con una fórmula
documentada; el juez decide y firma.

Antes de salir, los datos personales se reemplazan por seudónimos, que la hoja
restituye en pantalla. En Verificar, el modelo no recibe nada posterior al punto
elegido.

Configuración en `.env` (ver `.env.example`):

| Variable | Valor por omisión |
|---|---|
| `ANTHROPIC_API_KEY` | vacía; nunca llega al navegador ni a los registros. Basta con ponerla para redactar por la API |
| `HARNESS_IA_MODO` | vacío (automático): `api` si hay clave, `simulado` si no (sin red ni costo, visible en pantalla). `simulado` lo fuerza aunque haya clave |
| `HARNESS_IA_MODELO_AUTO` / `HARNESS_IA_ESFUERZO_AUTO` | `claude-sonnet-5-6` / `medium` (autos, razones, actas, oficios) |
| `HARNESS_IA_MODELO_SENTENCIA` / `HARNESS_IA_ESFUERZO_SENTENCIA` | `claude-opus-5-6` / `high` (sentencias y resoluciones) |
| `HARNESS_IA_MAX_TOKENS_AUTO` / `HARNESS_IA_MAX_TOKENS_SENTENCIA` | `32000` / `64000` |

Tras cambiar la clave: `docker compose up -d app`. El rótulo del Harness pasa de «Modo simulado» a «Vía API de Anthropic».

Cada llamada registra modelo y tokens en la bitácora (`harness_ia` en
`storage/data/bitacora.json`), sin texto de la causa. La vista previa de lo que se enviaría, sin enviarlo:
`docker compose run --rm --no-deps -v ./backend/herramientas:/app/herramientas:ro --entrypoint python app -m herramientas.vista_previa_ia --todas`.
Detalle, fórmula de la confianza y límites: [docs/XAI_IMPLEMENTACION.md, sección 9](docs/XAI_IMPLEMENTACION.md#9-harness-xai-redacción-de-la-providencia-vía-api).

Documentación:

- [Arquitectura del piloto](docs/ARQUITECTURA_PILOTO.md): diagrama, roles, los cuatro pilares, base de datos y guion de demostración.
- [ADR-019](docs/adr/ADR-019-arquitectura-simple-del-piloto.md): decisión de arquitectura y lo que se retiró.
- [ADR-020](docs/adr/ADR-020-estructura-hexagonal-por-modulo.md): estructura hexagonal por módulo y reglas de dependencia.
- [IA explicable (XAI)](docs/XAI_IMPLEMENTACION.md): evaluación determinista y, en la sección 9, la redacción vía API del Harness.
- [Documentos históricos](docs/historico/): la arquitectura anterior (ADR 015–018).

## Navegación y temas

**El carrusel de Inicio es el mapa de navegación completo.** Las páginas del
dashboard no llevan barra de pestañas ni botones sueltos en el header — sólo
el ícono (ya no enlaza a ningún lado: "Home" vive en el menú), el módulo
actual (número + nombre) y, a la derecha, el botón de rayas (☰).

**El botón ☰ despliega un panel con todo lo que antes eran controles
sueltos**: Home (vuelve al carrusel), el conmutador de tema — en caliente,
sin recargar, sincronizando vis-network/Chart.js si la página los usa —, el
punto de estado, y el atajo a los 13 módulos, cada uno con su ícono de línea
(24×24, trazo — `NAV_ICON_PATHS` en `core.js`). Lo arma `initNavMenu()` a
partir de la misma tabla `NAV_PAGES` que rotula el título, resaltando el
módulo activo. El panel es semitransparente (`rgba` + `backdrop-filter:
blur`) en un degradado violeta de colores fijos (no tokens de tema): una
superficie de marca autocontenida, como la carátula del carrusel, pensada
para verse igual — y con el contraste del texto garantizado — en claro y en
oscuro.

El título de la página vive en el header, no en el cuerpo: `core.js` **mueve**
(no copia) el `.stitle` de apertura de `<main>` al header, junto al número de
módulo. Al mover el nodo en vez de duplicar el texto, siguen funcionando los
trozos que cada `tab-*.js` actualiza en vivo dentro del título — `#maltg-name`,
`#wf-proc-name`, `#cogep-validez-chip`, `#ts-live-badge` — sin tocar esos
archivos. Sólo sube el `.stitle` que **encabeza** la sección: el de `dt.html`
está a media página separando dos bloques del mismo módulo, así que se queda
donde está; esa página y las que no tienen `.stitle` (Ontología, Simulación)
muestran el rótulo de `NAV_PAGES`.

La primera tarjeta del carrusel (**00**) es la carátula de la aplicación:
presenta MALTG y aloja los dos controles globales — **cambiar de tema** y
**recargar la aplicación**.

**Dos temas, dos hojas de estilo.** El aspecto de cada tema es CSS puro (nada
de estilos inyectados desde JavaScript); el único trabajo de JS es conmutar
`data-theme` en `<html>` y persistirlo en `localStorage['maltg-theme']`, que
Inicio y las 13 páginas comparten:

| Hoja | Rol |
|------|-----|
| `assets/css/nocturne.css` | **Modo oscuro** (por defecto). Tokens de color de toda la app + la piel Nocturne del dashboard. |
| `assets/css/aurora.css`   | **Modo claro**. Redefine los mismos tokens en claro (estética *Corporate Clean*) y los ajustes de componente que sólo aplican en claro. |
| `assets/css/dashboard.css`| Estructura de las 12 páginas — layout, componentes, animaciones. Sin colores propios. |
| `assets/css/inicio.css`   | Estructura de la pantalla de Inicio — carrusel, carátula y modal de detalle. |
| `assets/css/controls.css` | **Controles de interfaz** — botones (`.ctl-btn`), `.vis-ctrl-btn`, selects, campos de texto, `.searchfield`, `.segmented`, range, file y casillas. Sin literales de color: todo sale de los tokens `--ctl-*`. |

El orden de carga importa: (`dashboard.css` o `inicio.css`) → `nocturne.css` →
`aurora.css` → `controls.css`. Primero la estructura, después las dos pieles y
al final los controles, para que cada capa gane por cascada sin `!important`
extra. Al añadir un componente, usar siempre `var(--token)`; si hace falta un
color nuevo, declararlo en **ambos** temas.

Los controles siguen la geometría de la hoja de especímenes *Careers Explorer*
(píldora de radio completo, campo de búsqueda compuesto, control segmentado,
anillo de foco de 2px, transiciones de .18s) con la paleta de la casa: la
referencia aportó la forma, no el color. Sus tokens son los `--ctl-*` del
bloque **E** de `nocturne.css` / `aurora.css`. En vez de escribir
`<button style="…">` en cada página, usar `.ctl-btn` (+ `--solid`, `--sm`,
`--block` y el tono: `--cyan`, `--green`, `--gold`, `--rose`, `--violet`,
`--indigo`) y `.ctl-input` para los campos. Un `.segmented` con el atributo
`data-segmented` queda cableado solo: `initSegmented()` en `core.js` mueve
`aria-selected` al pulsar.

El modo oscuro es el mismo en toda la aplicación: la pantalla de Inicio y las
13 páginas comparten fondo índigo (`#161826`), superficies planas con filete de
un píxel — el tratamiento de las tarjetas del carrusel — y acento violeta
(`#9184d9`). En esa piel, `--cyan` designa el *rol* de acento de interfaz, no
el tono: lo usan ~50 sitios entre CSS y `tab-*.js`, así que se remapea en vez
de renombrarse. Los colores que codifican significado (estado procesal, capas
de la ontología, series de gráficos) conservan su tono en ambos temas.

**Tipografía.** Toda la aplicación usa una sola familia de texto,
**Plus Jakarta Sans**, y una monoespaciada, **IBM Plex Mono**, para los datos
duros (hashes, IDs de causa, cifras en columna, código). Los cuatro roles de
`dashboard.css` —`--font-display`, `--font-ui`, `--font-accent`, `--font-mono`—
y los dos de `nocturne.css` —`--font-heading`, `--font-body`— se conservan
porque los nombran ~200 sitios entre CSS y `tab-*.js`, pero ya no distinguen
familia sino intención: la jerarquía la llevan el peso y el tracking. Nunca
escribir el nombre de la fuente a mano; usar `var(--font-…)`. Las dos
excepciones son inevitables: el SVG que generan los `tab-*.js` (un atributo de
presentación no resuelve `var()`) y las etiquetas de vis-network (se pintan en
`<canvas>`, que no lee CSS) — ahí va el nombre literal.

**Tablas y grillas** comparten un solo componente, `.dtable` (definido en
`dashboard.css`, tema-aware): fila compacta con separador punteado, columna
primaria en dos líneas (`.dt-primary` — nombre + subtítulo/meta), columnas
numéricas a la derecha (`.dt-num`) y, cuando la tabla tiene un indicador
principal (score, riesgo, índice…), una columna de énfasis (`.dt-emphasis`)
con una franja de fondo continua entre cabecera y cuerpo. Antes cada
`tab-*.js` escribía su propia tabla con estilos inline; las 13 tablas de la
app (ranking de riesgo, evidencia, supuestos, alineación LKIF-Core, tablas de
la tesis…) usan ahora este mismo idioma visual.

## API — áreas principales

El backend expone más de 70 endpoints REST, agrupados por tags en Swagger:

| Tag                     | Endpoints | Qué cubre |
|--------------------------|:---------:|-----------|
| `MALTG Data`             | 12 | Ontología, gemelo digital, validación de 10 dimensiones, expedientes, workflows BPMN |
| `Validez IA`             | 23 | Evaluación gold standard (F1/kappa), rúbrica, AHP, sensibilidad, verificación OWL, alineación LKIF-Core/LegalRuleML |
| `Adaptativo (MAPE-K)`    | 15 | Config adaptativa, feriados, variabilidad de flujo, deriva procesal, ranking, alertas, supuestos del experimento |
| `Evidencia & Bitácora`   | 9  | Corridas de captura, verificación SHA-256, bitácora hash-encadenada |
| `COGEP IA`                | 6  | Base de conocimiento COGEP, juicio de valor IA, chat razonador, análisis de actuaciones |
| `Tecnologías`            | 4  | Cadena SHA-256, raíz Merkle, verificación y Open Data pseudonimizado |
| `Plan TIC Integration`   | 2  | Estado de capacidades y evaluación integrada del módulo 06 |
| `Zero Trust`             | 2  | Contexto de identidad y token local exclusivo del piloto |
| `SDT_CJ`                  | 2  | Scraping del portal del Consejo de la Judicatura → gemelo digital estructural |
| `System`                  | 1  | Health check |

Ver el detalle completo en `/docs` (Swagger UI) una vez levantado el servicio.

## Dimensiones de validación

`TOGAF`, `COBIT`, `ITIL`, `NIST`, `AI` (Integración IA), `BC` (Blockchain
Adoption), `OD` (Open Data Comply), `SEC` (Security Posture), `INTEROP`
(Interoperabilidad) y `LEGALTECH` (LegalTech Compliance).

## Herramientas de recolección de datos

`storage/digitalShadow/tools/scraper_cj.py` captura snapshots verificables de las fuentes
oficiales del Consejo de la Judicatura del Ecuador, con hash SHA-256 por
fuente y registro en la bitácora, para permitir que la captura sea
reproducible por un tercero:

```bash
python storage/digitalShadow/tools/scraper_cj.py                          # corrida con fecha de hoy
python storage/digitalShadow/tools/scraper_cj.py --fecha-corte 2026-07-02  # etiqueta la corrida
python storage/digitalShadow/tools/scraper_cj.py --verificar <run_id>      # re-hash de una corrida
```

Repositorio original: https://github.com/patmic/LegalTechGov  
Esta versión: https://github.com/JostingV/LegalTechGov-main
