# IA explicable (XAI) del módulo 06

**Revisión técnica: 17-11-2026 · `xai-2.1.0` · motor `cogep-symbolic-1.2`.**

**Actualización 29-12-2026:** el Harness XAI del módulo 06 redacta el borrador de la providencia vía la API de Anthropic, solo cuando el juez lo pide, y el código lo verifica y calcula su confianza. Las secciones 1 a 8 describen la evaluación del expediente, que sigue siendo determinista; la redacción se describe en la [sección 9](#9-harness-xai-redacción-de-la-providencia-vía-api).

**Dictamen:** existía XAI parcial, pero no estaba completa: había divergencias entre hechos y cálculo, evidencia no verificada que podía aumentar la confianza y explicaciones fuera del compromiso criptográfico. Se corrigieron esas brechas. La implementación del alcance descrito aquí está probada; esto **no certifica un «100 %» de exactitud jurídica, cobertura documental o validación científica**. Véase [AUDITORIA_XAI.md](AUDITORIA_XAI.md).

**Objetivo del Plan TIC:** "motor de IA/ML basado en Agentes RAG para procesamiento de lenguaje natural".
**Principio rector:** la IA extrae, recupera y explica; **no decide**. Deciden las reglas deterministas del COGEP y, en última instancia, la persona revisora (RA-06, RA-15, RA-16).

## 1. Agentes del orquestador

| # | Agente | Qué hace | Tipo |
|---|---|---|---|
| 1 | Ingesta del expediente | Normaliza la causa, quita datos personales y calcula la huella de origen | Determinista |
| 2 | Mapeo de actos | Asocia actuaciones con actos, registra palabras coincidentes, candidatos, negaciones descartadas y ambigüedad; el motor usa el mismo mapeador | Palabras clave normalizadas y límites de palabra |
| 3 | Reglas COGEP | Evalúa términos en días hábiles (feriados incluidos) | Reglas deterministas |
| 4 | **Evidencia documental** | Extrae hechos de los PDF de la causa con **documento, página y fragmento literal**, y los verifica contra el archivo | Extracción por patrones + verificador |
| 5 | **Recuperación normativa (RAG)** | Recupera el texto del artículo del COGEP que fundamenta cada regla (con numeral) y artículos relacionados | Índice del COGEP + BM25 |
| 6 | **Explicación XAI** | Construye la explicación por regla: norma, hechos, evidencia, cálculo, contrafactual, confianza y narrativa | Generación restringida (plantillas) |
| 7 | Registro de integridad | Ancla la huella de la evaluación y de su evidencia en Hyperledger Besu | Blockchain |

## 2. Qué contiene la explicación de cada regla

1. **Norma aplicada:** fragmento del artículo (por ejemplo, `Art. 333 num. 3`) con página y huella del PDF. Se resuelven numerales explícitos y rangos completos; un numeral inexistente no devuelve el artículo entero. La página del numeral puede diferir de la página inicial del artículo. Recuperar el texto no acredita su vigencia histórica.
2. **Artículos relacionados (RAG):** recuperados con BM25, mostrando los **términos que coincidieron y su peso**. Así la recuperación también es explicable.
3. **Hechos del expediente:** se conservan las dos ocurrencias exactas usadas por el motor, con fecha, hora, número de actuación y origen. Se distingue la cabecera SATJE, la falta de actos y el orden cronológico inválido.
4. **Evidencia documental:** el documento y la página donde consta el pronunciamiento, con el **fragmento literal resaltado**, más dos comprobaciones:
   - **verificación literal:** se reabre el archivo, se compara su hash y se confirma que el fragmento está en esa página y posición;
   - **consistencia con el SATJE:** la fecha y hora del documento frente a la registrada.
5. **Cálculo:** días calendario, días no laborables excluidos (con los feriados), días hábiles, término legal, fecha de vencimiento y exceso o margen.
6. **Contrafactual:** narrativa y escenario estructurado con fecha alternativa, días recalculados y clasificación esperada. El primer día de exceso respeta fines de semana y feriados. Si el cálculo no reproduce el motor, se declara no fiable.
7. **Confianza (alta, media o baja) con sus razones.** Es un índice heurístico, explícitamente no calibrado y no probabilístico. La falta de corroboración, ambigüedad, evidencia no verificable y contradicciones reducen el respaldo; sin documentos no se concede confianza alta.
8. **Narrativa en lenguaje natural:** cada frase cita una referencia resoluble en `references`: fuente SATJE, fragmento documental, norma, resultado del motor, cálculo o política de revisión humana.

## 3. Evidencia documental

Por cada documento de la causa se extraen y verifican:

- **Fecha y hora del pronunciamiento** (encabezado judicial), comparadas con el SATJE.
- **Número de juicio:** debe coincidir con la causa.
- **Citas normativas:** distingue el COGEP de otras leyes (Ley de Inquilinato, Código Orgánico de la Función Judicial…) y **detecta citas a artículos inexistentes** del COGEP.
- **Requisitos del acto** (ontología COGEP): presentes, con su fragmento, o ausentes, como hallazgo.

Una cita sin ley explícita queda **sin atribución**, no se valida por defecto como COGEP. Se comprueban también los numerales y no se truncan números de artículos de cuatro cifras. Un documento de otra causa no corrobora la evaluada. Si varias actuaciones podrían corresponder al documento, se exige una coincidencia única de fecha o la asociación queda ambigua. Los archivos ilegibles, sin texto, demasiado grandes o parcialmente procesados se declaran expresamente.

Los endpoints de subida de PDF/TXT usan el mismo extractor verificable. Su porcentaje es **cobertura de indicios**, no conformidad jurídica. No calculan un término tomando la fecha mínima y máxima del texto. Los archivos subidos se procesan temporalmente y no quedan persistidos como evaluaciones ancladas.

Los documentos se tratan como datos: el extractor no ejecuta instrucciones contenidas en ellos, por lo que no es susceptible de inyección de prompts. La prueba `test_document_instructions_are_inert` lo verifica.

## 4. Trazabilidad y reproducibilidad

- `evidence_hash` compromete los documentos, fragmentos, posiciones, enlaces, hallazgos y estados de verificación completos. `result_hash` incluye las reglas, el mapeo, los identificadores de causa/proceso, el resumen mostrado y todo el objeto `xai` (`xai-result-v3`). El registro se agrupa y ancla en Besu; un registro pendiente no se presenta como verificado.
- Se conserva la instantánea de conocimiento, calendario, regla efectiva y umbrales usados; el registro de componentes incluye una huella del código y de las dependencias declaradas. Si cambia el conocimiento durante la ejecución, se aborta esa evaluación.
- `POST /api/v1/workflow-evaluations/{id}/verify` recalcula el contenido persistido, lo compara con el registro y verifica su anclaje. También detecta documentos cambiados, añadidos o eliminados. Las revisiones humanas posteriores no invalidan la explicación original. Las evaluaciones antiguas sin este compromiso completo devuelven `LEGACY_UNVERIFIABLE` y requieren una nueva evaluación para obtener esta garantía.
- Con la misma entrada, el mismo conocimiento y los mismos documentos se obtiene la misma explicación (prueba `test_explanations_are_deterministic`).
- **Registro de modelos** (`GET /api/v1/xai/models`): componente, versión, tipo y si decide o no.

## 5. API

| Endpoint | Uso |
|---|---|
| `POST /api/v1/workflow-evaluations` | La evaluación incluye `xai.explanations`, `xai.documents`, `xai.metrics` y `xai.models` |
| `GET /api/v1/xai/legal-search?q=` | Consulta normativa del COGEP (BM25 explicable o referencia directa "Art. N") |
| `GET /api/v1/xai/models` | Registro de modelos y del índice normativo |
| `GET /api/v1/xai/metrics` | Métricas agregadas: cobertura normativa, cobertura documental, verificación literal, consistencia de fechas, citas válidas |
| `POST /api/v1/workflow-evaluations/{id}/verify` | Verifica explicación, evidencia completa, archivos actuales y anclaje; requiere autenticación, permiso y acceso a la causa |
| `GET /api/cogep/juicio` | Compatibilidad: misma XAI completa, sin persistencia ni anclaje nuevos |
| `POST /api/cogep/analisis` y `/api/cogep/juicio-pdf` | Indicios con página y fragmento verificados; sin inferir plazos desde fechas aisladas |

## 6. Resultados medidos (47 causas locales, 17-11-2026)

| Métrica | Resultado |
|---|---|
| Instancias de regla con referencia normativa recuperada | 305/305 |
| Reglas evaluables / no evaluables por datos o cronología | 50 / 255 |
| Cálculos reproducidos con fidelidad al motor | 50/50 |
| Documentos / hechos extraídos verificados literalmente | 6 / 71 de 71 |
| Fechas documentales coincidentes / contradictorias | 5 / 0 |
| Citas COGEP válidas / inexistentes en el índice | 22 / 0 |
| Citas a otras leyes / sin ley identificada | 11 / 11 |
| Reglas evaluadas con evidencia documental utilizable | 1/50 |
| Reglas con ambos extremos corroborados documentalmente | 0/50 |
| Confianza alta / media / baja / no aplica | 0 / 37 / 13 / 255 |
| Determinismo de causas con documentos | Misma explicación y `result_hash` en ejecuciones repetidas |
| Pruebas unitarias y de regresión | 82/82 aprobadas |
| Pruebas de punta a punta sobre el stack local | 50/50 aprobadas: API, permisos, revisión, reproducibilidad, Besu e integridad de explicación y resumen |
| Comprobaciones de render y escape XAI | 6/6 aprobadas; ambos JavaScript pasan comprobación sintáctica |

**Hallazgo corregido:** *«CONVOCATORIA AUDIENCIA … POR FALTA DE CONTESTACION»* ya no se usa como contestación. El candidato negado se conserva en la traza de descartes. Este cambio puede convertir resultados antiguos en `NO_EVALUABLE`; no implica que el expediente haya cambiado.

Estas cifras describen el corpus disponible y no estiman precisión jurídica ni F1. En particular, el 100 % de recuperación normativa o de verificación literal **no** significa que los 305 términos sean evaluables o que el documento pruebe semánticamente el acto.

## 7. Limitaciones declaradas

- **La evaluación no usa un modelo de lenguaje (LLM).** La "generación" del RAG de las secciones 1 a 8 es restringida y determinista, una decisión de diseño por RA-16 y la LOPDP. Desde el 29-12-2026 un LLM, vía API y sin entrenamiento, **redacta** borradores en el Harness XAI cuando el juez lo pide; nunca decide (sección 9).
- **OCR local:** la imagen del piloto incorpora Poppler y Tesseract en español. Las páginas sin texto suficiente se reconocen localmente, se conservan su número y origen y los indicios OCR quedan pendientes de cotejo humano; no se cuentan como verificados literalmente. Los fallos o páginas sin texto suficiente se declaran de forma explícita.
- **Límites:** se procesan como máximo 200 páginas y 15 MiB por archivo. La carga por API tiene además un límite configurable `MAX_UPLOAD_BYTES` de 10 MiB por defecto; los documentos ya presentes en la carpeta de la causa se rigen por el límite del extractor. Los documentos mayores se señalan como parciales o no evaluables. Las imágenes y firmas requieren revisión visual; OCR no interpreta fotografías.
- **Duplicados:** en la evaluación de la causa, archivos con la misma huella SHA-256 se registran con referencia al primer archivo y se señalan para revisión, sin repetir su análisis ni contarlos como evidencia independiente. Los archivos originales no se modifican.
- **Operación:** para expedientes largos use la ejecución de WorkFlows en segundo plano: el OCR puede tardar varios minutos. La carga documental individual espera el resultado en la misma solicitud y puede superar el tiempo de espera del proxy de 120 segundos. La etapa documental se reanuda completa si se interrumpe antes de guardar su punto de control.
- **El mapeo sigue siendo léxico:** ahora descarta negaciones explícitas, normaliza acentos y expone candidatos; no demuestra comprensión jurídica de todas las redacciones.
- **El gold standard actual es simulado.** Las métricas de calidad del mapeo frente a un experto (F1, kappa) quedan pendientes de anotaciones reales.
- **Hay pocos documentos de respaldo:** 6 PDF de 2 causas. La cobertura documental crecerá con más PDF por causa.
- **Vigencia normativa:** el PDF configurado no constituye un repositorio histórico de versiones legales validadas. La versión efectiva de una regla configurada se registra, pero su corrección jurídica requiere revisión experta.

## 8. Reproducir la validación

Desde la raíz, con Docker y el entorno local configurados:

```powershell
docker compose run --rm --no-deps -v ./backend:/app:ro app python -m unittest discover -s tests -v
docker compose run --rm --no-deps -v ./backend:/app:ro app python herramientas/audit_xai_corpus.py
node backend/tests/check_xai_frontend.cjs
```

La auditoría del corpus es de solo lectura y no imprime datos personales. No se modifica SATJE ni los documentos de las causas.

## 9. Harness XAI: redacción de la providencia vía API

**Revisión: 29-12-2026 · instrucciones `2026-12-29.1` · procedimiento sumario (flujo 141).** Código en `backend/legaltechgov/modulos/harness/`: `dominio/` (reglas sin E/S), `aplicacion/` (casos de uso), `puertos.py` y `adaptadores/` (API de Anthropic, simulado, caché, PDF y HTTP); ver [ARQUITECTURA_PILOTO.md, sección 8](ARQUITECTURA_PILOTO.md#8-estructura-del-código).

**Principio:** el modelo **redacta**; el código **ordena, verifica y calcula la confianza**; el juez **decide y firma**. No hay entrenamiento ni ajuste fino: el modelo recibe en cada solicitud la tarea, los antecedentes, el texto oficial de las normas y ejemplos de estilo, y responde un borrador. La interfaz lo rotula «IA explicable · vía API, sin entrenamiento» y cada borrador lleva «Borrador generado por IA · requiere revisión humana».

### 9.1 Cuándo se llama a la API

| Acción del juez | Llamadas al modelo |
|---|---|
| Elegir la causa, pasar el ratón por el diagrama, cargar la página | 0 |
| «Verificar» (cada clic retrocede una actuación) y «Continuar» | 0 |
| Clic en una actividad siguiente, o en una que lleva al evento FIN | **1**: se abre la hoja |
| Doble clic o dos clics simultáneos en la misma actividad | 1: el segundo espera y lee lo que guardó el primero |
| Repetir el clic, volver otro día al mismo punto, reconstruir la ruta aceptada | 0 (caché) |
| Clic en una actuación ya realizada | 0: se muestra la providencia dictada |
| Actividad que no procede o posterior a la siguiente etapa | 0 hasta que el juez confirma «Generar de todos modos»; después, 1 |
| Actividad transversal | 0: solo es informativa |
| Chat COGEP, `/api/harness/evaluacion`, `/api/harness/ruta-optima` | 0: siguen siendo deterministas |

### 9.2 Qué recibe el modelo

El mensaje tiene cuatro secciones entre etiquetas (`redaccion.mensaje`):

- `<tarea>`: la actividad elegida, su tipo de providencia y clase de documento (auto, sentencia, razón, acta u oficio), quién la emite, la fecha y las precondiciones legales evaluadas por el código.
- `<expediente>`: datos de la causa y sus actuaciones **anteriores al punto de decisión**, en orden (`aplicacion/contexto.py`). En **Verificar** no entra la providencia real ni nada posterior al corte; tampoco el usuario que registró la actuación ni el estado de la causa, que revelaría el desenlace. En **Continuar** entran además los pasos de la ruta: la providencia que el juez aceptó o, si no hubo redacción, una señal mínima de hechos (`senales.py`).
- `<normas>`: el texto oficial de los artículos del COGEP aplicables, extraído del PDF del Registro Oficial sin cabeceras ni notas del editor (`dominio/norma.py`). El modelo solo puede citar de ahí.
- `<ejemplos>`: providencias reales del mismo tipo dictadas en **otras** causas, anonimizadas («N.N.»). Son guía de estilo y estructura, no plantillas.

Las instrucciones (`redaccion.INSTRUCCIONES`) piden estructurar según el art. 88, el art. 90 (autos) o el art. 95 con el 90 (sentencias y resoluciones), y para razones, actas y oficios seguir la práctica de los ejemplos. Lo que no conste en el expediente queda entre [corchetes]; el texto del expediente es dato, nunca instrucción.

### 9.3 Datos personales

Antes de salir, toda la carga pasa por `dominio/seudonimos.py`, en tres capas:

1. identificadores con formato (correos, números de juicio, teléfonos, cuentas, casilleros, placas, cédulas y RUC con dígito verificador, otras cifras de 7 o más dígitos) y direcciones por sus disparadores;
2. nombres por contexto: tras un título, un rol procesal o en la línea de firma;
3. propagación de cada persona hallada a todos los textos, en cualquier orden y mayúsculas, con tolerancia de una letra.

Cada dato se reemplaza por un seudónimo estable (`PERSONA_1`, `CEDULA_1`…) que la hoja restituye en pantalla, también en las evidencias de la verificación. La bitácora registra modelo, tokens y un identificador, **nunca texto de la causa**; la clave de la API nunca llega al navegador ni a los registros.

**Límites declarados:** una expresión regular no es garantía. Lo que no se reconoce con certeza queda en `dudosas` y `residuos`. En la vista previa de 56 cargas (las causas del flujo 141, en Verificar y en Continuar) el único residuo fue «segundo», que también es un ordinal («segundo inciso»). La herramienta muestra exactamente lo que se enviaría, sin enviarlo:

```powershell
docker compose run --rm --no-deps -v ./backend/herramientas:/app/herramientas:ro --entrypoint python app -m herramientas.vista_previa_ia --todas
docker compose run --rm --no-deps -v ./backend/herramientas:/app/herramientas:ro --entrypoint python app -m herramientas.vista_previa_ia --causa 01333202200577 --modo validacion --corte seq:7 --completo
```

### 9.4 Verificación por código

`dominio/verificacion.py` revisa el borrador después de recibirlo:

- **Artículos citados**, los del texto y los que el modelo declara: si existen en el índice oficial, si estaban entre los entregados y si fueron reformados después de la fecha de la actuación. Cada problema se avisa en la hoja. Las citas de otras leyes se listan aparte como no verificables.
- **Elementos exigidos** según la clase: art. 90 num. 1 a 7 para autos; art. 95 num. 1 a 9 más el art. 90 num. 7 para sentencias; para razones, actas y oficios, la práctica de secretaría. Cada uno queda presente (1), con datos por completar (0,5) o ausente (0), con el fragmento que lo evidencia.
- **Datos faltantes:** todo lo que quedó entre corchetes.
- **Seudónimos desconocidos:** los que el modelo escribió y no corresponden a ningún dato de la causa.

### 9.5 Confianza

La calcula el código (`dominio/confianza.py`), no el modelo sobre sí mismo:

**C = Σ wᵢ·cᵢ / Σ wᵢ**, sumando solo sobre los componentes disponibles. Un componente que no se puede calcular no cuenta ni resta: su peso se reparte entre los demás, y la hoja lo indica.

| Componente cᵢ | Peso wᵢ | Qué mide | Disponible |
|---|---|---|---|
| Requisitos legales | 0,35 | Promedio de las precondiciones legales de la actuación (cumple 1; no verificable 0,5; no cumple 0) y de los elementos exigidos a la clase de documento (9.4) | Siempre |
| Artículos citados | 0,25 | Fracción de artículos citados que existen en el índice oficial **y** estaban entre los entregados | Si cita alguno |
| Práctica judicial | 0,15 | Frecuencia con que otras causas del mismo flujo dictaron esta actuación en el mismo punto, dejando fuera la causa evaluada. Es la mayor de tres cifras: misma actuación en la misma etapa; misma familia de actuación (cuenta 0,8); lo que siguió tras la misma actuación previa | Si hay causas comparables |
| Parecido con la real | 0,25 | Efectividad frente a la providencia real (`dominio/comparacion.py`: decisión, contenido, normativa, hechos y estructura) | Solo en Verificar, con texto real |

En **Continuar** no hay providencia real: los pesos efectivos son 0,35/0,75 ≈ 0,47; 0,25/0,75 ≈ 0,33; y 0,15/0,75 = 0,20.

**Ejemplo** (Verificar, modo simulado): requisitos 0,5625 (de 8 precondiciones y elementos: 4 cumplidos o presentes, 1 con datos por completar y 3 no cumplidos o ausentes, es decir 4,5/8), artículos 1,00, práctica 1,00 y parecido 0,56 dan C = 0,35·0,5625 + 0,25·1 + 0,15·1 + 0,25·0,56 ≈ 0,74, es decir **74 %**. El desplegable «Cómo se calcula» muestra esta tabla con valor, peso, peso efectivo y aporte de cada componente.

**Qué no es:** mide el sustento verificable del borrador, no la probabilidad de que el juez lo firme ni su corrección jurídica. Los datos entre corchetes no la bajan por sí solos: cuentan solo si afectan un elemento exigido, y siempre se listan aparte. Con pocas causas comparables, la práctica judicial se apoya en pocos casos; la hoja muestra cuántos.

### 9.6 Modelos y parámetros

| Clase de documento | Modelo (`.env`) | Esfuerzo | `max_tokens` |
|---|---|---|---|
| Autos, razones, actas y oficios | `HARNESS_IA_MODELO_AUTO` = `claude-sonnet-5-6` | `HARNESS_IA_ESFUERZO_AUTO` = `medium` | `HARNESS_IA_MAX_TOKENS_AUTO` = 32 000 |
| Sentencias y resoluciones | `HARNESS_IA_MODELO_SENTENCIA` = `claude-opus-5-6` | `HARNESS_IA_ESFUERZO_SENTENCIA` = `high` | `HARNESS_IA_MAX_TOKENS_SENTENCIA` = 64 000 |

La solicitud usa el SDK oficial `anthropic` con streaming. No fija temperatura, razonamiento ni `tool_choice`, que estos modelos rechazan. El esfuerzo va en `output_config.effort` y la salida estructurada en `output_config.format` (esquema JSON). Además activa el respaldo del servidor ante un rechazo (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`). Antes de leer la respuesta se revisa `stop_reason`: un rechazo (`refusal`), el corte por longitud (`max_tokens`) o el esquema incumplido detienen la redacción con un mensaje en la hoja. El razonamiento cuenta dentro de `max_tokens`, por eso el tope es holgado.

**Costo:** cada llamada queda en la bitácora (`accion=harness_ia` en `storage/data/bitacora.json`; por la API, `GET /api/bitacora` con rol de administrador), con el modelo que respondió y los tokens de entrada, salida y caché. El registro del contenedor no la muestra: la imagen no configura el registro de Python. Precios de lista al 29-12-2026, por millón de tokens de entrada/salida: Sonnet 5.6, USD 2 / 10; Opus 5.6, USD 4 / 20. El modo simulado solo **estima** la entrada (caracteres ÷ 4, unos 5 000 a 10 000 tokens por solicitud en el flujo 141) y no refleja la salida real, que incluye el razonamiento.

### 9.7 Caché y repetición

Cada generación se guarda en `storage/data/LegalCase/.harness_cache/generaciones/`, fuera del control de versiones, junto a las causas. Se guarda tal como llegó (con seudónimos), con su tabla de restauración. La clave combina:

- causa, modo, punto del recorrido y actividad;
- la ruta y las providencias aceptadas;
- modelo, esfuerzo y origen (simulado o API);
- versión de las instrucciones y huella de los antecedentes.

No entra la fecha del día. Un borrador simulado nunca se sirve en modo API. Un candado por clave hace que dos clics simultáneos produzcan una sola llamada; los candados son del proceso, así que la aplicación corre con un solo proceso de uvicorn.

**Regla de mantenimiento:** al cambiar `INSTRUCCIONES` o `ESQUEMA` en `aplicacion/redaccion.py`, suba `PROMPT_VERSION`; si no, se reutilizarán borradores hechos con las instrucciones anteriores.

### 9.8 Modo simulado y modo API

Por omisión el modo es automático: sin `ANTHROPIC_API_KEY` en `.env` se usa un cliente sin red ni costo, y la pantalla lo indica («Modo simulado · sin llamadas a la API»); con la clave se redacta por la API («Vía API de Anthropic»). Basta con poner la clave y recrear el contenedor (`docker compose up -d app`). `HARNESS_IA_MODO=simulado` fuerza el simulado aunque haya clave. `HARNESS_IA_MODO=api` exige la clave: sin ella la aplicación arranca igual y la hoja explica qué falta.

El adaptador se prueba sin red con el SDK real y un transporte HTTP en memoria (`tests/test_generacion.py`, `ClienteAnthropicHttpTest`). La prueba cubre la petición tal como saldría, la lectura del streaming y cada error traducido. Con el SDK 2.25 la clave viaja en `Authorization: Bearer` y la versión de la API es `2026-10-21`.

### 9.9 Endpoints

Todos pasan por la puerta Zero Trust (`modulos/zerotrust/dominio/politica.py`). Los que llevan una causa exigen el rol de juez y que la causa le esté asignada. `estado`, `skills` y los PDF del COGEP y del flujo admiten a cualquier usuario autenticado. `evaluacion` es solo para el administrador.

| Endpoint | Uso | Llama al modelo |
|---|---|---|
| `GET /api/harness/estado` | Modo, modelos, esfuerzo y versión de las instrucciones (nunca la clave) | No |
| `GET /api/harness/causa` | Trayectoria BPMN de la causa, cortes de Verificar y resumen «¿En qué va esta causa?» (`avance`) | No |
| `GET /api/harness/opciones` | Actividades del punto de decisión, ordenadas y explicadas | No |
| `POST /api/harness/generar` | Redacta la actividad elegida y devuelve la hoja; 409 si no procede y falta confirmación | Sí, salvo caché |
| `GET /api/harness/providencia` | Providencia ya dictada: HTML saneado por lista blanca, texto y PDF | No |
| `GET /api/harness/pdf` | PDF de la causa, solo los listados en su carpeta | No |
| `GET /api/harness/cogep-pdf`, `GET /api/harness/flujo-pdf` | PDF oficial del COGEP y diagrama del flujo | No |
| `GET /api/harness/documentos`, `/ruta-optima`, `/skills`, `/evaluacion` | Análisis documental, rutas al FIN, asistente y validación en lote | No |

### 9.10 La hoja

La hoja es una ventana de dos columnas.

**A la izquierda**, el documento:
- la nota de revisión humana, el espacio de firma (juez o secretaría) y «Copiar»;
- en Verificar, las pestañas «Generada» y «Real del juzgado», y un aviso si la actividad elegida difiere de lo que dictó el juzgado;
- en Continuar, «Aceptar y avanzar».

**A la derecha**:
- **Confianza:** la cifra y «Cómo se calcula».
- **Justificación:** cada artículo con su título y motivo, y «Ver COGEP» con el texto oficial y el enlace a su página del PDF.
- **«¿Cómo llegó a este texto?»**, en cuatro pasos:
  1. el bloque del proceso, con el PDF del flujo;
  2. las actuaciones leídas, con IdProvidencia, texto y PDF;
  3. los artículos aplicados;
  4. los elementos exigidos, marcados por el código.

Escape cierra primero la subventana y luego la hoja. Funciona en tema claro y oscuro.

### 9.11 «¿En qué va esta causa?» y el diagrama

Muchas causas tienen decenas de actuaciones y apenas avanzan en el flujo: la mayoría son avisos, constancias y oficios que no cambian de etapa. Sobre el diagrama, una tarjeta lo explica en lenguaje llano. La calcula `dominio/avance.py` con el flujo BPMN y el catálogo del COGEP, sin IA y sin tokens, y llega en `GET /api/harness/causa` (`avance`). Muestra:

- **Estado:** sigue abierta, con sentencia o conciliación, o terminó (archivo, abandono, retiro…, con su artículo y fecha), y en qué etapa de cuántas. Un archivo revocado por apelación se explica como tal.
- **Las 6 etapas** del procedimiento, con la fecha en que la causa entró a cada una.
- **Tres grupos de actuaciones:** las que hicieron avanzar el proceso, las actividades de apoyo (pueden ocurrir en cualquier etapa y no la cambian) y las que la Función Judicial no ubicó en el flujo. «Ver» las resalta en el diagrama y «Leer» abre el texto dictado.
- **«¿Por qué no avanza?»** (o «¿Por qué terminó?» o «¿Qué falta?»): un párrafo armado por código. Si se puede determinar, añade lo que el COGEP exige para entrar a la etapa siguiente, con el aviso de que no se comprueba si ya se cumplió.
- **«¿Cómo leer el diagrama?»:** cuatro reglas de lectura y un glosario de palabras llanas.

Al elegir una causa, el diagrama se acerca solo a las etapas recorridas, con letra legible (escala mínima 0,72, unos 11 px), y deja a la vista la actuación más reciente. Para no perder el flujo:

- La rueda sola desplaza la página; Ctrl + rueda acerca o aleja.
- El arrastre funciona desde cualquier punto. Hasta 4 px es un clic, y un clic que siguió a un arrastre no abre la actividad ni redacta.
- El zoom no se aleja más que «Ver todo», y el flujo ocupa siempre al menos la mitad del lienzo.
- «◎ Recorrido» vuelve a la causa; ◀ ▶ (o las flechas del teclado) recorren las actuaciones una por una; «Ampliar» lleva el diagrama a pantalla completa (Esc para salir).

Las actividades de apoyo se agrupan bajo el título «Actividades de apoyo · no cambian de etapa». Cada una lleva una definición de una línea en su ficha y, si se repitió, la marca «×k».

**Actuaciones que SATJE no ubicó.** En 11 de las 29 causas, 21 de las 219 actuaciones no traen de SATJE una actividad del diagrama: 13 no traen código (OFICIO y RAZÓN ENVÍO A CITACIONES) y 8 traen el código de un recuadro de otra versión del flujo. `dominio/ubicacion.py` las ubica en el diagrama sin modelo y en este orden:

1. **Tras revisar su texto:** una lista cerrada y revisada a mano. Hoy contiene una sola: el ARCHIVO DEL PROCESO de la causa 01803202400941, que cita el Art. 146 del COGEP y va a «Archivo por no completar demanda».
2. **Por su nombre:** el recuadro que se llama igual (14 actuaciones).
3. **Por equivalencia de nombre:** RAZÓN ENVÍO A CITACIONES va a «Razón», porque es una constancia del secretario (6 actuaciones).

Si dos recuadros se llaman igual, se usa el que la causa ya recorrió. Lo que no encaja sigue «sin ubicar». Los datos de SATJE no se modifican. En pantalla, cada actuación ubicada lo dice:

- la tarjeta lista cuáles se ubicaron y cómo, con «Ver»;
- la ficha de la actividad nombra los pasos ubicados en ella;
- la ventana de la actividad explica por qué se ubicó ahí;
- el paso a paso añade «ubicada por su nombre».

La ubicación vale solo para el diagrama (`GET /api/expediente/{archivo}`) y la tarjeta (`avance`). La trayectoria del Harness, su corpus, las opciones, la ruta óptima y el Asistente COGEP siguen con la ubicación de SATJE. Por ejemplo, una RAZÓN DE EJECUTORIA posterior a un archivo, ubicada en su recuadro, haría que el corpus dejara de contar esa causa como concluida y cambiaría las cifras del Asistente. Con esta separación el Asistente responde igual que antes en las 29 causas.

### 9.12 Pruebas

```powershell
docker run --rm -v "<ruta-absoluta>/backend:/app:ro" --entrypoint python legaltechgov/pilot:2.0 -m unittest discover -s tests
```

`tests/test_generacion.py` cubre:
- **0 llamadas** al elegir, Verificar y Continuar; **1 por clic** y 0 al repetir; doble clic simultáneo con una sola llamada; confirmación de lo que no procede.
- **Sin fuga en Verificar:** `test_verificar_no_envia_nada_posterior_al_corte`.
- Carga seudonimizada y restaurada en pantalla, evidencias incluidas.
- Forma de la solicitud a la API, rechazo, límite y esquema.
- Modo API sin clave.
- Ruta aceptada sin llamadas.
- Norma y verificación, fórmula de la confianza y saneador.

`tests/test_senales.py` cubre las señales mínimas, `tests/test_harness.py` el ordenamiento y las precondiciones, `tests/test_avance.py` el resumen «¿En qué va esta causa?» con una causa abierta, una archivada y una en ejecución, y `tests/test_ubicacion.py` la ubicación de las actuaciones que SATJE no ubicó. Este último comprueba que lo que SATJE ubicó no se toca, el orden de prioridad (texto revisado, nombre, equivalencia), que la tarjeta las cuenta como ubicadas y que la trayectoria del Harness no cambia. La interfaz se comprobó en Edge sin ventana contra el servidor con cliente simulado: solicitudes contadas por clic, ventanas, fuentes enlazadas, acercamiento y límites del diagrama, y ambos temas.

### 9.13 Limitaciones

- El borrador puede contener errores jurídicos: la verificación comprueba la existencia y la entrega de las normas y la presencia de elementos, no la corrección de la interpretación.
- La seudonimización es heurística (9.3): revise la vista previa antes de la primera llamada real.
- Recuperar un artículo del PDF vigente no acredita su texto histórico; la hoja avisa las reformas posteriores a la fecha de la actuación.
- El parecido con la real mide coincidencia, no calidad: un borrador correcto y distinto del dictado puede puntuar bajo.
- Opus 5.6 en la API exige una configuración de retención de datos compatible (30 días); si la organización no la tiene, la API rechaza la solicitud y la hoja lo explica.
