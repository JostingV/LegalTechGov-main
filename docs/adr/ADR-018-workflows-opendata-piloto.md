# ADR-018 — Workflows recuperables y publicación Open Data del piloto
- **Estado actual (2026-12-20):** reemplazada por [ADR-019](ADR-019-arquitectura-simple-del-piloto.md). Se conserva como registro histórico; describe una arquitectura que ya no se despliega.

- Fecha: 2026-11-25.
- Estado: implementado para el piloto local; las adaptaciones se documentan para revisión académica.
- Complementa ADR-015, ADR-016 y ADR-017. No reemplaza el diseño institucional del componente complementario.

## Base y alcance

El Plan TIC pide orquestación mediante arquitectura multiagente, una plataforma Open Data e integración y pruebas de los cinco componentes. S6, S8, S10, S11 y S12 sí establecen una base de workflows: pasos fijos, persistencia de cada paso, revisión humana, lotes por unidad/período/muestreo, selección aleatoria, prioridad explicada y prohibición de dirigir o agregar por juez. S13 propone comprobar el priorizador con 200 resoluciones sintéticas.

Los anexos desarrollan medidas de protección y reglas R-01 a R-07 del COIP. El producto existente analiza el proceso 141 Sumario COGEP. Se reutilizan sus reglas, extracción y explicaciones; no se afirma que esos dos casos de uso sean equivalentes. El Plan exige Open Data, mientras los anexos describen sobre todo un puerto de fuentes de conocimiento. El usuario autorizó completar la implementación de acuerdo con el proyecto cuando faltase especificación.

## Decisiones

1. Mantener el monolito modular aceptado en ADR-015. Los seis agentes de cálculo/extracción explican responsabilidades distintas y tienen contratos de salida comprobados. Un séptimo paso registra el resultado y su compromiso de integridad. Son agentes de software deterministas coordinados, sin negociación autónoma ni un LLM que decida los siguientes pasos.
2. Añadir una cola durable `workflow.runs`. Un ejecutor de fondo del API toma trabajos mediante un bloqueo PostgreSQL por ejecución. Cada paso confirma checkpoint cifrado, traza y evento de integridad en una transacción. Una caída retoma el último paso confirmado. La persistencia del resultado final y el estado del trabajo es atómica. La API síncrona anterior se mantiene por compatibilidad; la interfaz de evaluación utiliza la cola nueva.
3. Priorizar evaluaciones interactivas sobre tareas de lote. No interrumpir un agente que ya está ejecutándose. Limitar a tres intentos automáticos; una entrada, documento, conocimiento o implementación diferente exige otra ejecución. Guardar fallos sin contenido de documentos.
4. Crear lotes solo dentro del proceso 141 y de las causas actualmente asignadas al solicitante. Unidad usa `IdJudicatura`; período significa fechas de actuaciones. Muestreo incluye como mínimo 10 % aleatorio, por defecto 20 %. La prioridad COGEP es: plazo excedido, alerta, falta de evidencia y control de cobertura. Cada prioridad tiene motivo y reglas. No se evalúa el desempeño del juez.
5. Generar un UUID aleatorio por caso y lote, sin almacenar una identidad de juez en el módulo de lotes. Abrir un elemento requiere autorización vigente sobre la causa y queda auditado. No revelar identidad judicial en esta extensión: la vista de causa conserva el saneamiento ya existente. Es una adaptación más restrictiva de IF-03.
6. Ofrecer programación persistente cada 14 días por defecto, configurable entre 1 y 365 días por programación. Todas las reglas COGEP se evalúan juntas. La periodicidad independiente de R-01 a R-07, el SLA de medidas urgentes y Artemis quedan fuera de esta adaptación.
7. Implementar Open Data en su propio esquema lógico `opendata`, con preparación, aprobación/rechazo, publicación y retirada. La preparación selecciona la última evaluación confirmada por causa. El preparador no puede aprobar/publicar su propio candidato. Los datos deben coincidir con su procedencia y las evidencias deben estar ancladas antes de publicación.
8. Publicar exclusivamente conteos por categoría de resultado del proceso 141. Umbral de cinco causas por celda, redondeo inferior a múltiplos de cinco, sin totales complementarios ni filtros públicos. Se excluyen identificadores, fechas judiciales, unidades, jueces, partes, textos, documentos y metadatos libres. Este control reduce exposición, sin ofrecer una garantía universal de anonimato.
9. Usar cohortes sin solapamiento entre versiones. Una causa no contribuye a dos versiones publicadas, incluso si la primera se retira. Esto sacrifica series longitudinales para impedir la comparación de cohortes casi idénticas. La procedencia queda cifrada y no aparece en las rutas públicas.
10. Exponer un catálogo DCAT en JSON-LD, distribuciones CSV/JSON, licencia y diccionario fijos, hashes de los archivos y una prueba de publicación verificable sin conexión usando la clave confiable del testigo. Los metadatos JSON-LD describen el dataset; los registros agregados se descargan en CSV/JSON.
11. Integrar la supresión: borrar checkpoints y enlaces de lotes, retirar datasets afectados y eliminar sus enlaces a las causas suprimidas. Las raíces permanecen. No pueden recuperarse copias que alguien ya descargó.

## Consecuencias y límites

El piloto permite demostrar el recorrido completo desde evaluación hasta publicación controlada, manteniendo los controles de XAI, Fabric y Zero Trust. No añade dependencias ni modelos externos. El ejecutor comparte disponibilidad y recursos con el API; PostgreSQL es una única instancia. No se implementa alta disponibilidad de ese ejecutor ni separación física por dominio.

Los checkpoints nuevos contienen el estado de extracción y explicación cifrado. No corrigen la diferencia anterior de persistencia de fragmentos XAI frente a la invariante institucional de referencias sin copias. No se implementan reglas de violencia/COIP, firma jurídica de resoluciones, integración SATJE/AD real, gobierno institucional completo ni certificación de privacidad.

Un catálogo vacío es correcto mientras no exista un conjunto suficiente de evaluaciones confirmadas y una aprobación de publicación. Las pruebas crean casos sintéticos aislados y retiran sus publicaciones al terminar. No deben presentarse esas revisiones automáticas de prueba como validación jurídica humana de expedientes reales.

## Verificación

El contrato verificable del alcance local y los resultados están en [WORKFLOWS_OPENDATA_IMPLEMENTACION.md](../historico/WORKFLOWS_OPENDATA_IMPLEMENTACION.md) y [WORKFLOWS_OPENDATA_VALIDACION.json](../historico/evidencias/WORKFLOWS_OPENDATA_VALIDACION.json). Los contadores de pruebas no equivalen al porcentaje de cumplimiento de la tesis.

Referencias técnicas: [DCAT 3 del W3C](https://www.w3.org/TR/vocab-dcat-3/) y [bloqueos explícitos de PostgreSQL](https://www.postgresql.org/docs/17/explicit-locking.html).
