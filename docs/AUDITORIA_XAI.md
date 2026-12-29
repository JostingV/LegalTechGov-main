# Auditoría e implementación de XAI

> **Nota del 29-12-2026:** esta auditoría es anterior a la redacción de providencias vía API del Harness XAI. Lo que dice sobre la ausencia de LLM sigue siendo válido para la evaluación; la redacción se describe en [XAI_IMPLEMENTACION.md, sección 9](XAI_IMPLEMENTACION.md#9-harness-xai-redacción-de-la-providencia-vía-api).

Fecha de cierre: 17-11-2026. Alcance: arquitectura del repositorio, módulo 06, motor COGEP, análisis documental, API, interfaz, persistencia, revisión humana, integridad y pruebas. Se conservaron los cambios locales preexistentes. No se modificó el Plan TIC ni se incorporaron modelos externos.

## Dictamen

**No estaba implementada de forma completa y verificable.** Existían extracción con citas, recuperación BM25, explicaciones por plantilla, métricas e integración con Besu, pero varias garantías descritas en `XAI_IMPLEMENTACION.md` no se sostenían en casos límite. La revisión corrige esas brechas con pruebas reproducibles.

La versión resultante es XAI determinista funcional dentro del alcance del piloto. No se asigna un porcentaje universal de «XAI completada»: implementar una explicación verificable es distinto de contar con datos suficientes, cobertura de todas las modalidades documentales y validación científica de la interpretación jurídica.

## Arquitectura observada

- **Backend:** FastAPI. `main.py` contiene módulos heredados (ontologías, evaluación arquitectónica, MAPE-K, validación experta y motor procesal). El paquete `pilot` separa expediente, seguridad, workflow, XAI e integridad mediante puertos.
- **Persistencia:** JSON/OWL/PDF como fuentes y PostgreSQL para causas asignadas, evaluaciones, revisiones, auditoría y lotes de integridad. La afirmación histórica del README «no hay base de datos» no representa al piloto actual.
- **IA de apoyo:** mapeo léxico, extracción por patrones, índice normativo BM25 y generación por plantillas. No hay entrenamiento de un modelo estadístico ni LLM. SHAP/LIME no aportan aquí una explicación del motor: las reglas y sus entradas se exponen directamente.
- **Confianza y acceso:** Keycloak OIDC y autorización por rol/causa. Los documentos y explicaciones permanecen fuera de la cadena. Besu almacena el compromiso Merkle; la presencia de una transacción no demuestra corrección jurídica.
- **Frontend:** HTML/CSS/JavaScript sin compilación. La vista del piloto permite desplegar reglas y documentos, revisar hallazgos, consultar normas y verificar contenido y anclaje.
- **Dos rutas heredadas de análisis documental:** antes tenían criterios distintos al piloto. Ahora comparten la extracción verificable y no calculan plazos a partir de fechas descontextualizadas.

## Brechas comprobadas y solución

| Brecha | Implementación resultante | Evidencia principal |
|---|---|---|
| Motor y explicación mapeaban por separado y podían elegir distintas ocurrencias | Mapeador compartido; `source_facts` conserva la ocurrencia exacta y su hora | `workflow/mapping.py`, pruebas del motor real |
| «Falta de contestación» se tomaba como acto existente | Negaciones descartadas y registradas; candidatos y ambigüedad visibles | Regresión de negación y caso local |
| Asociación documental escogía la primera actuación similar | Fecha única para desambiguar; rechazo de otra causa; ambigüedad explícita | Pruebas de actuaciones repetidas y causa ajena |
| Evidencia fallida podía confirmar la fecha o elevar la confianza | Verificación previa; solo evidencia utilizable corrobora el acto | Regresiones de verificación y cobertura |
| Artículo/numeral inexistente podía sustituirse por otro texto | Resolución estricta, página del numeral, separación de disposiciones reformatorias | Pruebas del índice y auditoría del PDF real |
| Citas sin ley se contabilizaban como COGEP | Categoría sin atribución; validación separada de artículo y numeral | Regresiones de citas de cuatro cifras y sin ley |
| Contrafactual y cálculo no comprobaban el resultado del motor | Fidelidad de días/estado, umbrales efectivos y escenario recalculado | 50/50 cálculos reproducidos en el corpus |
| Narrativa no tenía todas sus referencias resolubles | Catálogo de referencias por explicación | Pruebas de todas las frases |
| Huellas excluían narrativa, fragmentos, resumen y estados de verificación | Compromiso completo `xai-result-v3` y comprobación contra anclaje | Pruebas de manipulación y endpoint de verificación |
| Verificación de expediente ignoraba los PDF actuales | Comparación de manifiesto documental: cambios, altas y bajas | Regresión y verificación integrada |
| Revisiones podían aceptar decisiones arbitrarias o correcciones sin motivo | Validación de regla/decisión y justificación de corrección/rechazo | Pruebas de API |
| Cobertura y confianza se podían interpretar como exactitud | Métricas diferenciadas; confianza no probabilística; cobertura documental explícita | API e interfaz |
| PDF aislado producía un término usando fechas mínima y máxima | Solo indicios con página y fragmento; plazos exigen actos del expediente | Regresión con fechas históricas ajenas al acto |

## Límites que el software no puede resolver inventando datos

1. **Validación científica:** el gold standard disponible es simulado. Faltan anotaciones reales de expertos para medir precisión, exhaustividad, F1, concordancia y calibración. No se generaron anotaciones ficticias para aparentar cumplimiento.
2. **Cobertura:** hay 47 causas y seis PDF de dos causas. De 305 instancias de regla, solo 50 disponen de actos/cronología evaluables; una cuenta con evidencia documental utilizable y ninguna tiene ambos extremos documentalmente corroborados.
3. **OCR:** el alcance documentado procesa PDF con texto y TXT. Un escaneado se declara no evaluable; no se incorporó un motor OCR ni se afirma soporte de imágenes.
4. **Normativa histórica:** recuperar un artículo del PDF disponible no valida su vigencia para una fecha pasada ni la interpretación de la regla. Hace falta un corpus normativo versionado y validado por expertos.
5. **Semántica:** coincidencia literal prueba procedencia del fragmento, no que su interpretación sea correcta. El mapeo léxico sigue sujeto a revisión humana.
6. **Evaluaciones anteriores:** no se reescriben registros ya anclados. La garantía nueva exige crear otra evaluación; la verificación identifica registros anteriores como `LEGACY_UNVERIFIABLE`.

Los resultados medidos y los comandos de reproducción se mantienen en [XAI_IMPLEMENTACION.md](XAI_IMPLEMENTACION.md).

## Cierre de implementación

El 17-11-2026 se reconstruyeron y actualizaron los contenedores locales `app` y `worker`. Se aprobaron **82 pruebas unitarias/de regresión, 50 verificaciones de punta a punta y seis comprobaciones de render/escape**. La auditoría de las 47 causas terminó sin errores, recuperó 305/305 referencias normativas y reprodujo 50/50 cálculos evaluables. La verificación contra Besu pasó también después de registrar una revisión humana. El servicio quedó activo en `http://localhost:8082/pages/workflow.html`.

La entrega implementa y verifica las capacidades técnicas descritas, manteniendo explícitos los límites de datos, OCR y validación experta indicados arriba. No equivale a una certificación de exactitud jurídica del 100 %.
