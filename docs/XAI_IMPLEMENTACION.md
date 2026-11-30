# IA explicable (XAI) del módulo 06

**Revisión técnica: 17-11-2026 · `xai-2.1.0` · motor `cogep-symbolic-1.2`.**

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

- **No se usa un modelo de lenguaje (LLM).** La "generación" del RAG es restringida y determinista, una decisión de diseño por RA-16 y la LOPDP. Un LLM local podría añadirse para redactar, pero nunca para decidir.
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
docker compose run --rm --no-deps -v ./backend:/app:ro app python tests/audit_xai_corpus.py
node backend/tests/check_xai_frontend.cjs
python backend/tests/e2e_pilot.py
```

La auditoría del corpus es de solo lectura y no imprime datos personales. Las pruebas de punta a punta crean evaluaciones y revisiones de prueba en el stack local y verifican su anclaje. No se modifica SATJE ni los documentos de las causas.
